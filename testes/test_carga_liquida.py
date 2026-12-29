"""Carga líquida e PLD estimado sobre um sistema de regra conhecida, e o teste em dias passados, que não pode olhar para a frente."""
import json
import re
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from central import carga_prevista, config, estatico, liquida, painel, pld_estimado as pld, prova, servidor, vento
from central.fontes import vento as fonte
from test_analises import SUBS, fatos, horas, serie  # noqa: F401
from test_vento import HOJE, gravar_conta, rodada

PERFIL = np.array([0, 0, 0, 0, 0, 0, 2, 4, 6, 6, 6, 6, 6, 6, 6, 6, 8, 12, 18, 20, 20, 16, 8, 2]) * 1000.0  # o que a carga soma à base em cada hora
SOL = np.array([0] * 7 + [20] * 10 + [0] * 7) * 1000.0
PISO = 57.31


def base(d) -> float:
    """MW da carga na madrugada: 70 GW nos dias úteis, um a mais em cada dia da semana, e 60 no fim de semana."""
    return 60000 if d.day_of_week > 4 else 70000 + 1000 * d.day_of_week


@pytest.fixture
def sistema(bruto, serie, monkeypatch):  # noqa: F811
    """Programa do ONS até `fim`, com 4 GW de eólica, e PLD no piso até 80 GW de carga líquida; dali em diante, R$ 40 a mais por GW."""
    def montar(fim="2026-12-28", dias=70, preco_ate="2026-12-28", limiar=80.0, carga=None):
        eixo, h = pd.date_range(end=fim, periods=dias), pd.DataFrame({"hora": range(24), "perfil": PERFIL, "sol": SOL})
        t = pd.DataFrame({"dia": eixo, "base": [base(d) for d in eixo]}).merge(h, how="cross")
        t["data"], t["carga"] = t["dia"] + pd.to_timedelta(t["hora"], unit="h"), t["base"] + t["perfil"]
        from central.deposito import con, gravar_tabela
        meia = pd.concat([t.assign(data=t["data"] + pd.Timedelta(minutes=m)) for m in (0, 30)])
        pasta = lambda c: config.BRUTO / c / "tudo.parquet"
        for c in ("carga_api", "programa", "previsto"):
            pasta(c).parent.mkdir(parents=True, exist_ok=True)
        gravar_tabela(pd.concat([meia.assign(dim=s, mw=meia["carga"] / 4)[["data", "dim", "mw"]] for s in ("SE", "S", "NE", "N")]), config.BRUTO / "carga_api" / "programada.parquet", dias=False)
        p = pd.concat([t.assign(patamar=2 * t["hora"] + q) for q in (1, 2)])
        # As usinas solares dão metade do sol; a outra metade é a geração distribuída, que só aparece no programa por fonte.
        gravar_tabela(p.assign(dim="SE", fonte="solar", usina=None, programado=p["sol"])[["dia", "patamar", "dim", "fonte", "usina", "programado"]].astype({"usina": "string"}), pasta("programa"))
        gravar_tabela(pd.concat([p.assign(fonte="solar", previsto=p["sol"] / 2, programado=p["sol"] / 2), p.assign(fonte="eolica", previsto=4000.0, programado=3000.0)])[["dia", "patamar", "fonte", "previsto", "programado"]], pasta("previsto"))
        q = t[t["dia"] <= preco_ate]
        x = (q["carga"] - q["sol"] - 4000) / 1000
        preco = q.assign(pld=PISO + 40 * np.maximum(x - limiar, 0))
        with con() as c:
            c.register("preco", preco[["data", "pld"]])
            c.execute(f"copy (select p.data, q dim, p.pld from preco p, {SUBS}) to '{(config.BRUTO / 'preco.parquet').as_posix()}' (format parquet)")
        serie("pld.horario", f"select * from read_parquet('{(config.BRUTO / 'preco.parquet').as_posix()}')")
        futuro = pd.date_range(pd.Timestamp(fim) + pd.Timedelta(days=1), periods=16)
        monkeypatch.setattr(liquida, "_carga_do_dia", lambda: pd.Series([base(d) + PERFIL.mean() for d in futuro], index=futuro) if carga is None else carga)

    gravar_conta()
    fonte._gravar("gefs", {HOJE - timedelta(days=k): rodada(8) for k in range(12)})
    return montar


def ventar(rodadas) -> None:
    """Troca as rodadas guardadas. Na central, quem avisa que o dado mudou é o manifesto da coleta."""
    fonte._gravar("gefs", rodadas)
    for f in (liquida.prever, liquida.prevista, pld.prever, pld.resumo):
        f.cache_clear()


# ---------------------------------------------------------------- o que se mediu

@pytest.fixture
def balanco(serie):  # noqa: F811
    """Dois anos de balanço: carga de 100 GW, que sobe 4 na última semana; solar de 60 das 9h às 15h, metade em 2025; eólica de 10, e 12 na última semana."""
    def montar(sem="date '1900-01-01'"):
        nova = "h >= timestamp '2026-12-20'"
        serie("balanco.horario", f"""select h as data, q dim, case when {nova} then 104000.0 else 100000.0 end carga, case when hour(h) between 9 and 15 then case when year(h) = 2025 then 30000.0 else 60000.0 end else 0 end solar,
                                            case when {nova} then 12000.0 else 10000.0 end eolica from {horas('2025-01-01', '2026-12-26')}, (values ('SIN'), ('SE'), ('S'), ('NE'), ('N')) s(q)
                                     where cast(h as date) <> {sem} and not (cast(h as date) = date '2026-12-22' and q = 'S' and hour(h) > 5)""")
    return montar


def test_carga_liquida_medida(balanco):
    balanco()
    r = liquida.medida("SIN")
    f = fatos(r)
    assert (r["ate"], len(r["dias"]), r["dias"][-1]) == ("2026-12-26", 120, "2026-12-26") and r["carga"][-1] == 104000 and r["eolica"][-1] == 12000 and r["solar"][-1] == 17500
    assert (r["minimo"][-1], r["maximo"][-1], r["rampa"][-1]) == (32000, 92000, 60000) and 9 <= r["hora_minimo"][-1] <= 15
    assert f["Última semana medida"] == "Na semana de 20/12 a 26/12 a carga global do SIN foi de 104,0 GWmed. Eólica e solar atenderam 28% dela, e sobraram 74,5 GWmed de carga líquida."
    assert f["Contra a semana anterior"] == "A carga líquida subiu 2,0 GWmed: a carga subiu 4,0 GWmed e a eólica gerou 2,0 a mais."
    assert r["mudou"][-1] == {"nome": "Contra a mesma semana de 2025", "carga": 4000, "eolica": -2000, "solar": -8750, "liquida": -6750, "de": 81250}
    assert f["Contra um ano antes"] == "A carga líquida caiu 6,8 GWmed: a solar gerou 8,8 GWmed a mais, a carga subiu 4,0 e a eólica gerou 2,0 a mais."
    for m in r["mudou"]:  # as três partes fecham a conta
        assert m["carga"] + m["eolica"] + m["solar"] == m["liquida"]
    m = r["mes"]
    assert list(m["perfis"]) == ["2025", "2026"] and m["perfis"]["2025"][12] == 60000 and m["meses"][0] == "2025-01" and m["rampa_maxima"][-1] == 60000
    assert f["Dentro do dia"].startswith("Em dezembro de 2026, até o dia 26, a carga líquida do SIN variou em média 60,0 GW dentro do dia, de 30,5 a 90,5 GW; um ano antes, 30,0 GW.")
    assert m["no_por_do_sol"] and f["Dentro do dia"].endswith("quase sempre no fim da tarde: é o que hidrelétricas e térmicas entregam quando o sol se põe.")  # a solar acaba às 16h
    assert len(r["horas"]["carga"]) == 24 * liquida.HORAS and [x["dim"] for x in r["subsistemas"]] == list(liquida.DIMS) and "subsistemas" not in liquida.medida("SE")
    assert next(x for x in r["subsistemas"] if x["dim"] == "S")["liquida"] == 74500  # o dia quebrado do Sul não entra


def test_dia_que_o_ons_nao_publicou_sai_dos_dois_lados(balanco):
    balanco("date '2026-12-24'")
    r = liquida.medida("SIN")
    assert r["semana"]["faltam"] == ["2026-12-24"] and "2026-12-24" not in r["dias"] and r["mudou"][0]["liquida"] == 2000
    assert fatos(r)["Última semana medida"].startswith("Na semana de 20/12 a 26/12, ainda sem 24/12, a carga global")
    inicio = (date(2026, 12, 24) - date.fromisoformat(r["horas"]["inicio"])).days * 24
    assert r["horas"]["carga"][inicio : inicio + 24] == [None] * 24  # nas horas ele abre um buraco, em vez de encolher o eixo


def test_carga_liquida_negativa_e_energia_que_sai(serie):  # noqa: F811
    serie("balanco.horario", f"select h as data, 'NE' dim, 14000.0 carga, 6000.0 solar, 12000.0 eolica from {horas('2026-11-01', '2026-12-26')}")
    f = fatos(liquida.medida("NE"))
    assert f["Última semana medida"].endswith("a carga líquida ficou em −4,0 GWmed, energia que segue para os outros subsistemas.")
    assert f["Contra a semana anterior"] == "A carga líquida ficou no mesmo nível."  # nada mudou, e não há o que listar
    assert f["Dentro do dia"].endswith("é o que hidrelétricas, térmicas e intercâmbio precisam entregar nesse tempo.")  # sem subida no fim da tarde, não se fala do sol


# ---------------------------------------------------------------- o programa e o que vem depois dele

def test_programa_soma_a_geracao_distribuida_e_usa_o_vento_antes_do_corte(sistema):
    sistema(dias=10)
    p = liquida.programado()
    assert (p["eolica"].to_numpy() == 4000).all() and p["solar"].iloc[0].tolist() == SOL.tolist() and p["carga"].loc["2026-12-28"].tolist() == (70000 + PERFIL).tolist()
    assert liquida.conhecida(p).loc["2026-12-28", 19] == 86000


def test_dias_a_frente_seguem_a_conta(sistema):
    sistema()
    r = liquida.prevista()
    d = {x["dia"]: x for x in r["dias"]}
    assert (r["programa"], r["rodadas"], r["dias"][0]["dia"], r["dias"][-1]["dia"]) == ("2026-12-28", {"gefs": "2026-12-28"}, "2026-12-29", "2027-01-11")
    terca = d["2026-12-29"]
    assert (terca["carga"], terca["eolica"], terca["solar"], terca["do_ons"], terca["feriado"]) == (round(71000 + PERFIL.mean()), 4000, round(SOL.mean()), [], False)
    assert (terca["hora_minimo"], terca["hora_maximo"], terca["maximo"]) == (7, 19, 87000) and terca["semana"] == 0 and d["2027-01-01"]["feriado"]
    assert terca["folga"] == 1280 and d["2027-01-11"]["folga"] == round(1280 * 3.5)
    # A forma do feriado é a do domingo, e o nível é o que se deu para o dia.
    horas_ = dict(zip(r["horas"]["dias"], r["horas"]["carga"]))
    assert np.array(horas_["2027-01-01"]) / np.mean(horas_["2027-01-01"]) == pytest.approx(np.array(horas_["2027-01-03"]) / np.mean(horas_["2027-01-03"]), abs=1e-3)
    f = fatos(r)
    assert f["Próximo dia"].startswith("Carga líquida do SIN em 29/12: 65,2 GWmed, estimada pela central, com folga de 1,3 GWmed para cada lado, contra 64,2 GWmed no programa de 28/12. Vai de 51,0 GW às 7h a 87,0 GW às 19h.")
    assert f["Próximos sete dias"].startswith("O dia mais pesado deve ser 01/01") and f["Segunda semana"].startswith("De 05/01 a 11/01 a média estimada é de ") and "O que mudou desde a rodada anterior" not in f
    assert f["Quanto a conta erra"] == "Em dias passados, a carga líquida do dia seguinte errou em média 1,0 GWmed, contra 4,0 de repetir a do dia; a de seis dias à frente, 2,0, contra 8,0 de repetir a da semana anterior."
    assert liquida.destaque() == {"tema": "Carga líquida", "texto": f"{f['Próximo dia']} {f['Segunda semana']}", "deck": None}
    assert r["deck"] is None and r["usa_deck"] and "O que o DESSEM traz" not in f and all(x["sem_deck"] is None for x in r["dias"])  # sem deck no disco, a conta é a de sempre


def test_parte_que_o_programa_ja_traz_fica_como_esta(sistema):
    """A carga programada costuma chegar antes da eólica e da solar."""
    sistema()
    p = liquida.programado()
    p["eolica"], p["solar"] = p["eolica"].iloc[:-1], p["solar"].iloc[:-1]
    e = liquida.estimar(p, pd.Series(1e5, index=pd.date_range("2026-12-28", periods=2)), {"gefs": {HOJE: rodada(10)}}, pd.date_range("2026-12-28", periods=2))
    assert e["carga"].loc["2026-12-28"].tolist() == p["carga"].loc["2026-12-28"].tolist() and e["carga"].loc["2026-12-29"].mean() == pytest.approx(1e5) and e["eolica"].iloc[0].mean() == pytest.approx(5000)


def test_mudanca_do_vento_entre_rodadas_vai_para_o_texto(sistema):
    sistema()
    ventar({HOJE - timedelta(days=1): rodada(8), HOJE: rodada(lambda p: np.where((p >= 12) & (p <= 16), 14.0, 8.0))})  # mais vento em 31/12
    r = liquida.prevista()
    assert fatos(r)["O que mudou desde a rodada anterior"] == "A maior revisão do vento foi a de 31/12: 3,0 GWmed de eólica a mais, o que tira a mesma quantidade na carga líquida."
    d = {x["dia"]: x for x in r["dias"]}
    assert (d["2026-12-31"]["eolica"], d["2026-12-31"]["vento_antes"]) == (7000, 4000) and d["2027-01-11"]["vento_antes"] is None  # a rodada anterior acaba um dia antes


def test_previsao_para_no_primeiro_buraco(sistema):
    futuro = pd.date_range("2026-12-29", periods=16)
    sistema(carga=pd.Series(75000.0, index=futuro).where(futuro != "2027-01-04"))
    assert liquida.prevista()["dias"][-1]["dia"] == "2027-01-03"


@pytest.mark.parametrize("fim, primeiro", [("2026-12-29", "2026-12-30"), ("2026-12-26", "2026-12-27"), ("2026-12-20", "2026-12-21")])
def test_programa_adiantado_ou_atrasado(sistema, fim, primeiro):
    """À noite o programa já traz amanhã; com o ONS fora do ar ele fica para trás. O texto fala do próximo dia, não do que já passou."""
    sistema(fim=fim)
    r = liquida.prevista()
    assert r["dias"][0]["dia"] == primeiro and [x for x in r["dias"] if x["liquida"] is None] == []
    assert fatos(r)["Próximo dia"].startswith(f"Carga líquida do SIN em {'30/12' if fim > '2026-12-28' else '29/12'}:")
    fatos(pld.resumo())


def test_sem_programa_sem_vento_ou_sem_carga_a_pagina_avisa(sistema, monkeypatch):
    for f in (liquida.prevista, pld.resumo, lambda: liquida.medida("SIN")):
        with pytest.raises(FileNotFoundError, match="Ainda sem dados"):
            f()
    assert liquida.destaque() is None and pld.destaque() is None and pld.derivar() == {}
    sistema()
    monkeypatch.setattr(liquida, "_carga_do_dia", lambda: pd.Series(np.nan, index=pd.date_range("2026-12-29", periods=3)))
    with pytest.raises(FileNotFoundError, match="Ainda sem dados do vento e da carga"):
        liquida.prevista()
    fonte.arquivo("gefs").unlink()
    liquida.prever.cache_clear()
    with pytest.raises(FileNotFoundError, match="Ainda sem dados do vento previsto"):
        liquida.prever()


# ---------------------------------------------------------------- a curva do preço

def curva_de_teste(dias=45):
    """Carga líquida de 40 a 100 GW em todo dia, e preço que sai do piso em 80."""
    x = np.tile(np.linspace(40, 100, 24), (dias, 1)) + np.random.default_rng(5).uniform(-1, 1, (dias, 24))
    return x, PISO + 40 * np.maximum(x - 80, 0), np.full(dias, PISO), np.arange(dias)[::-1]


def test_estimativa_segue_a_curva_dos_ultimos_dias():
    q, chance = pld.estimar(np.array([50.0, 95]), PISO, 1611.04, *curva_de_teste(), 1)
    assert q[0].tolist() == pytest.approx([PISO] * 4) and chance[0] < .001 and chance[1] > .999
    assert q[1, 1] == pytest.approx(PISO + 40 * 15, rel=.1) and q[1, 0] < q[1, 1] < q[1, 2]


def test_quanto_mais_longe_mais_aberta_a_faixa_e_a_chance():
    x, y, pisos, idade = curva_de_teste()
    perto, longe = (pld.estimar(np.array([74.0, 88]), PISO, 1611.04, x, y, pisos, idade, k) for k in (1, 14))
    assert longe[1][0] > perto[1][0] + .05 and longe[1][1] < perto[1][1] - .02  # a chance cresce de um lado da curva e cai do outro
    assert (longe[0][:, 2] - longe[0][:, 0] >= perto[0][:, 2] - perto[0][:, 0]).all()
    assert longe[0][0, 1] == PISO and longe[0][0, 3] > PISO + 1  # perto da beirada a mediana fica no piso, e o valor esperado já conta o risco


def test_piso_e_teto_sao_os_do_dia_estimado():
    """Em janeiro a hora que estava no piso velho passa a valer o novo; nenhum preço passa do teto."""
    x, y, pisos, idade = curva_de_teste()
    q, _ = pld.estimar(np.array([50.0, 99]), 46.32, 500.0, x, y, pisos, idade, 4)
    assert q[0].tolist() == pytest.approx([46.32] * 4) and q[1].max() == 500


def test_nivel_do_ultimo_dia_entra_na_conta():
    x, y, pisos, idade = curva_de_teste()
    y[-1] = np.where(y[-1] > PISO + 1, y[-1] * 1.5, y[-1])
    antes, _ = pld.estimar(np.array([95.0]), PISO, 1611.04, x[:-1], y[:-1], pisos[:-1], idade[:-1], 1)
    depois, _ = pld.estimar(np.array([95.0]), PISO, 1611.04, x, y, pisos, idade, 1)
    assert 1.2 < depois[0, 1] / antes[0, 1] < 1.6


def test_limiar():
    x, y, pisos, idade = curva_de_teste()
    assert pld.limiar(x, y, pisos, idade) == pytest.approx(80, abs=1)
    assert pld.limiar(x, np.full_like(y, PISO), pisos, idade) is None and pld.limiar(x, y + 100, pisos, idade) == np.floor(x.min())


def test_ano_sem_limite_definido_fica_com_o_ultimo():
    piso, teto = pld._limites(pd.DatetimeIndex(["2026-12-31", "2027-01-01", "2031-01-01"]))
    assert piso.tolist() == [57.31, 46.32, 46.32] and teto.tolist() == [1611.04, 1688.63, 1688.63]


# ---------------------------------------------------------------- a página do PLD

def test_pld_estimado_dos_proximos_dias(sistema):
    sistema()
    r = pld.resumo()
    f = fatos(r)
    assert (r["ultimo"], r["dias"][0], r["dias"][3]["piso"], len(r["dias"])) == ("2026-12-28", {"dia": "2026-12-29", "piso": 57.31, "teto": 1611.04, "do_ons": False, "do_deck": False}, 46.32, 14) and r["deck"] is None
    t = {x["dia"]: x for x in r["submercados"]["SE"]["tabela"]}
    # Terça: 87 GW às 19h e às 20h, 85 às 18h e 83 às 21h. O preço de terças assim foi de R$ 337 no pico.
    assert t["2026-12-29"]["hora_maximo"] in (19, 20) and t["2026-12-29"]["maximo"] == pytest.approx(PISO + 40 * 7, rel=.15) and t["2026-12-29"]["pico"] == 87000
    domingo = t["2027-01-03"]
    assert domingo["media"] == 46.3 and domingo["fora"] < 1 and domingo["esperado"] >= domingo["media"]
    for s in r["submercados"].values():
        for a, b, c in zip(s["p10"], s["p50"], s["p90"]):
            assert all(x <= y <= z for x, y, z in zip(a, b, c)) and min(a) >= 46.3
        assert [x["esperado"] for x in s["tabela"]] == pytest.approx([np.mean(h) for h in s["esperado"]], abs=.11)  # a média do dia é a das 24 horas
    for s, medias in r["real"]["medias"].items():
        assert medias == pytest.approx([np.mean(h) for h in r["real"]["submercados"][s]], abs=.06) and medias[-1] > PISO
    assert f["Próximo dia sem preço"].startswith("Na terça, 29/12, com a carga líquida que a central estima, o PLD de SE/CO deve ficar em R$ ") and "A mediana sai do piso das 1" in f["Próximo dia sem preço"]
    assert f["Onde o preço sai do piso"].startswith("O PLD de SE/CO vem saindo do piso quando a carga líquida do SIN passa de 80 GW.") or "passa de 81 GW" in f["Onde o preço sai do piso"]
    assert f["Submercados"] == "Nos próximos sete dias, as medianas dos quatro submercados andam juntas, a menos de R$ 5/MWh na média do dia."
    assert f["Segunda semana"].startswith("De 05/01 a 11/01, o dia de maior risco em SE/CO é a ") and f["Quanto a conta erra"].startswith("Em 200 dias passados, a estimativa do dia seguinte para SE/CO errou em média R$ 20/MWh por hora")
    assert len(r["conferencia"]["dias"]) == 30 and max(r["conferencia"]["submercados"]["SE"]["erro"][-7:]) < 25 and r["placar"]["dias"] == []
    pior = max(range(14), key=lambda i: r["submercados"]["SE"]["tabela"][i]["esperado"])
    assert pld.destaque()["texto"] == f"{f['Próximo dia sem preço']} {f['Segunda semana' if pior >= 7 else 'Sete dias']}"


def test_semana_toda_no_piso(sistema):
    sistema(limiar=200.0)
    f = fatos(pld.resumo())
    assert f["Próximo dia sem preço"] == "Na terça, 29/12, com a carga líquida que a central estima, o PLD de SE/CO deve ficar no piso, R$ 57,31/MWh, em todas as horas; em nenhuma delas a chance de sair dele chega a 5%."
    assert f["Sete dias"].startswith("Até segunda, 04/01, a mediana de SE/CO fica no piso em todas as horas.") and f["Onde o preço sai do piso"].startswith("Nos últimos dias, nem as horas de maior carga líquida saíram do piso")


@pytest.mark.parametrize("horas_, texto", [([17, 18, 19], "das 17h às 19h"), ([7, 18, 19], "às 7h e das 18h às 19h"), ([22, 23], "das 22h às 23h"), ([0], "às 0h")])
def test_horas_em_trechos(horas_, texto):
    assert pld._janela_de(horas_) == texto


@pytest.mark.parametrize("dia, antes, texto", [("2026-12-29", "Na", "Na terça, 29/12"), ("2027-01-02", "Na", "No sábado, 02/01"), ("2027-01-03", "a", "o domingo, 03/01"), ("2027-01-03", "na", "no domingo, 03/01"), ("2027-01-04", "a", "a segunda, 04/01"), ("2027-01-02", "", "sábado, 02/01")])
def test_dia_da_semana_no_genero_certo(dia, antes, texto):
    assert pld._nome(dia, antes) == texto


@pytest.mark.parametrize("ate", ["2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03"])
def test_frases_perto_do_fim_de_semana(sistema, ate):
    """O primeiro dia sem preço cai no sábado, no domingo ou na virada do ano: a frase continua em português."""
    sistema(fim=ate, preco_ate=ate, limiar=70.0)
    r = pld.resumo()
    frases = " ".join(f["texto"] for f in r["fatos"])
    assert r["real"]["pisos"] == [PISO if d < "2027" else 46.32 for d in r["real"]["dias"]]
    assert not re.search(r"\b(a|na|Na) (sábado|domingo)|\b(o|no|No) (segunda|terça|quarta|quinta|sexta)", frases), frases


def test_poucos_dias_com_preco_nao_dao_curva(sistema):
    sistema(preco_ate="2026-10-25")
    with pytest.raises(FileNotFoundError, match="Ainda sem dados"):
        pld.resumo()


def test_buraco_no_preco_nao_derruba_a_conta(sistema, serie):  # noqa: F811
    from central.series import arquivo
    sistema()
    a = arquivo("pld.horario").as_posix()
    serie("pld.horario", f"select data, dim, pld from (from read_parquet('{a}')) where cast(data as date) not in (date '2026-12-20', date '2026-12-27') and not (dim = 'N' and data = timestamp '2026-12-10 05:00')")
    r = pld.resumo()
    assert "2026-12-27" not in r["real"]["dias"] and "2026-12-10" not in r["passado"]["dias"] and fatos(r)["Próximo dia sem preço"]


# ---------------------------------------------------------------- o que a central estimou antes de o preço sair

MANHA = datetime(2026, 12, 28, 6, 40)


def test_guarda_a_estimativa_so_antes_de_o_preco_sair(sistema):
    sistema()
    assert pld.guardar(MANHA) and not pld.guardar(MANHA + timedelta(hours=2))  # nada mudou: `feita` continua a ser a primeira
    t = pld.estimado()
    assert t["dia"].unique().tolist() == [pd.Timestamp("2026-12-29")] and len(t) == 24 and str(t["feita"][0]) == "2026-12-28 06:40:00" and list(t.columns) == pld._COLUNAS
    assert t.loc[19, "liquida"] == 87000 and t["SE_p50"].max() == pytest.approx(pld.resumo()["submercados"]["SE"]["tabela"][0]["maximo"], abs=.06)
    ventar({HOJE - timedelta(days=1): rodada(8), HOJE: rodada(6)})  # menos vento: a carga líquida sobe 1 GW
    assert not pld.guardar(MANHA.replace(hour=16)) and pld.guardar(MANHA.replace(hour=15))
    t = pld.estimado()
    assert len(t) == 24 and t.loc[19, "liquida"] == 88000 and str(t["feita"][0]) == "2026-12-28 15:40:00"


def test_preco_ja_publicado_nao_vira_estimativa(sistema):
    sistema(fim="2026-12-29", preco_ate="2026-12-29")
    assert not pld.guardar(MANHA) and pld.estimado().empty


def test_placar_compara_com_o_que_saiu(sistema, serie):  # noqa: F811
    sistema()
    pld.guardar(MANHA)
    sistema(fim="2026-12-29", preco_ate="2026-12-29")
    r = pld.resumo()["placar"]
    se = r["submercados"]["SE"]
    assert (r["dias"], r["feita"]) == (["2026-12-29"], ["2026-12-28T06:40"]) and se["erro"][0] < se["repetir"][0] and se["real"][0] == pytest.approx(PISO + 40 * (7 + 7 + 5 + 3) / 24, abs=.06)


def test_estimativas_vao_para_o_repositorio_de_sete_em_sete(sistema):
    sistema()
    pld.guardar(MANHA)
    um = pld._ler_csv(pld._aberto())
    t = pd.concat([um.assign(dia=d, feita=d - pd.Timedelta(hours=17)) for d in pd.date_range("2026-12-27", "2027-01-03")], ignore_index=True)
    pld._gravar_csv(t, pld._aberto())
    assert pld.arquivar(date(2027, 1, 2)) == []  # só seis dias já passaram
    assert pld.arquivar(date(2027, 1, 3)) == ["PLD estimado de 2026-12", "PLD estimado de 2027-01"] and pld.arquivar(date(2027, 1, 4)) == []
    dezembro = (pld.ARQUIVO / "2026-12.csv").read_text("utf-8")
    assert dezembro.startswith("dia;hora;feita;deck;liquida;SE_p10;SE_p50;SE_p90;SE_esperado;S_p10") and dezembro.count("\n") == 1 + 5 * 24 and dezembro.splitlines()[1].startswith("2026-12-27;0;2026-12-26T07:00;;")
    pld._aberto().unlink()
    assert pld.estimado()["dia"].nunique() == 7  # sem o disco, vale o que foi para o repositório


def test_falha_na_estimativa_vira_aviso_sem_parar_a_montagem(sistema, monkeypatch):
    monkeypatch.setattr(pld, "guardar", lambda: 1 / 0)
    assert pld.derivar() == {"pld.estimado": "ZeroDivisionError: division by zero"}


# ---------------------------------------------------------------- nas telas

def test_rotas_e_mesa(sistema, balanco, monkeypatch):
    sistema()
    balanco()
    monkeypatch.setattr(painel, "reservatorios", lambda: {"itens": []})
    rotas = estatico.rotas()
    for nome in ("carga-liquida/sin", "carga-liquida/ne", "carga-liquida-prevista", "pld-estimado"):
        json.dumps(rotas[nome](), allow_nan=False)
    assert servidor.ROTAS["carga-liquida"]("se")["dim"] == "SE" and servidor.ROTAS["pld-estimado"]()["ultimo"] == "2026-12-28" and servidor.ROTAS["carga-liquida-prevista"]()["programa"] == "2026-12-28"
    temas = [t for g in painel.GRUPOS.values() for t in g]
    assert {liquida.destaque()["tema"], pld.destaque()["tema"]} <= set(temas)
    da_aneel = estatico.LICENCAS.split("Estes arquivos")[0].split("Todos estes arquivos")[0]
    assert all(nome in da_aneel for nome in ("carga-liquida-prevista", "pld-estimado", "pronto/vento_"))  # levam o lugar e a potência dos parques do cadastro dela
    assert "carga-liquida-prevista, pld-estimado e intercambio usam também o deck do DESSEM" in estatico.LICENCAS and "ccee.org.br/web/guest/termos-de-uso" in estatico.LICENCAS  # que não é dado aberto


# ---------------------------------------------------------------- o teste em dias passados

@pytest.fixture
def historia(monkeypatch):
    """Quatro meses em que o vento dos modelos diz a geração e a carga muda de dia para dia."""
    monkeypatch.setattr(prova, "BASTA", 8)
    n, sorte = 130, np.random.default_rng(11)
    dias, vento_ = pd.date_range("2026-01-01", periods=n), 8 + 2 * np.sin(np.arange(n + 15) * .9) + sorte.normal(0, .4, n + 15)
    parques = pd.DataFrame({"regiao": ["RN", "BA", "CE", "PI", "PE", "MA", "RS"], "lat": [-5.0, -12, -3.5, -8, -8.5, -2.5, -30], "lon": [-36.0, -42, -39, -41, -37, -43, -50], "mw": 1500.0, "inicio": pd.Timestamp("2020-01-01")})
    eolica = pd.DataFrame(np.repeat((vento.curva(vento_[:n]) * 10500)[:, None], 24, axis=1), index=dias, columns=range(24))
    carga = pd.DataFrame([[base(d) + 3000 * np.sin(i / 9) + x for x in PERFIL] for i, d in enumerate(dias)], index=dias, columns=range(24))
    solar = pd.DataFrame(np.tile(SOL, (n, 1)), index=dias, columns=range(24))
    x = (carga - eolica - solar) / 1000
    precos = {s: PISO + 40 * (x - 78 - i).clip(lower=0) for i, s in enumerate(("SE", "S", "NE", "N"))}
    rodadas = {}
    for m, altura in (("gefs", 1.35), ("ecmwf", 1.0)):
        rodadas[m] = {}
        for i in range(0, n - 15, 5):
            v = np.repeat(vento_[i : i + 16], 4)[:61] / altura
            rodadas[m][dias[i].date()] = rodada(v)
            rodadas[m][dias[i].date()][:, :, 0] = vento.curva(v * altura)[:, None]
    previsao = pd.DataFrame(np.stack([np.r_[carga.mean(axis=1).to_numpy(), np.full(16, np.nan)][i : i + 16] for i in range(n - 15)]), index=dias[: n - 15])
    return {"carga": carga, "eolica": eolica, "solar": solar}, precos, rodadas, parques, previsao


def test_prova_mede_o_que_a_conta_acerta(historia):
    p, precos, rodadas, parques, carga = historia
    t = prova.testar(p, precos, rodadas, parques, carga)
    r = prova.resumir(t, liquida.conhecida(p), precos)
    assert list(t) == [1, 3, 6, 9, 10, 14] and r["erro_liquida"].shape == (6, len(prova.COLUNAS_LIQUIDA)) and r["erro_pld"].shape == (6, 4, len(prova.COLUNAS_PLD)) and r["chances"].shape == (6, 4, 6, 3)
    e = pd.DataFrame(r["erro_liquida"], index=r["antecedencias"], columns=r["colunas_liquida"])
    assert (e["dia"] < e["repetir_dia"]).all() and e.loc[1, "dia"] < 700 and e.loc[1, "carga_dia"] < 1 and e.loc[1, "solar_dia"] == 0
    c = pd.DataFrame(r["erro_pld"][:, 0], index=r["antecedencias"], columns=r["colunas_pld"])
    assert c.loc[1, "hora"] < c.loc[1, "repetir_hora"] and c.loc[1, "piso"] > 90 and (c["real"] > PISO).all()
    assert r["chances"][0, 0, :, 0].sum() == 24 * r["casos"][0]  # cada hora testada está em uma faixa só


def test_prova_so_ve_o_que_se_sabia_no_dia(historia):
    """Estraga tudo o que vem depois de uma data: o que foi previsto até ela tem de sair igual."""
    p, precos, rodadas, parques, carga = historia
    corte = pd.Timestamp("2026-04-05")
    antes = prova.testar(p, precos, rodadas, parques, carga)
    ruim = lambda t: pd.concat([t[t.index <= corte], 1.3 * t[t.index > corte] + 500])
    depois = prova.testar({c: ruim(t) for c, t in p.items()}, {s: ruim(t) for s, t in precos.items()}, {m: {r: x if pd.Timestamp(r) <= corte else 0.5 * x for r, x in t.items()} for m, t in rodadas.items()}, parques, carga)
    for k in antes:
        n = int((antes[k]["origem"] <= corte).sum())
        assert n >= 3 and (depois[k]["origem"][:n] == antes[k]["origem"][:n]).all()
        np.testing.assert_allclose(depois[k]["previsto_liquida"][:n], antes[k]["previsto_liquida"][:n])
        for s in precos:
            np.testing.assert_allclose(depois[k]["pld"][s][:n], antes[k]["pld"][s][:n])


def test_celulas_dos_parques():
    p = pd.DataFrame({"regiao": ["RN", "RN", "RN", *vento.REGIOES[1:]], "lat": [-5.1, -5.2, -6.0, *[-12.4] * 6], "lon": [-36.1, -36.2, -36.0, *[-42.1] * 6], "mw": [100.0, 200, 100, *[50.0] * 6]})
    onde, peso, posicao = prova.celulas(p, g := prova.GRADE["gefs"])
    assert onde.tolist() == [[-12.5, 318.0], [-6.0, 324.0], [-5.0, 324.0]] and peso[0].tolist() == [0, .25, .75] and (peso[1:] == [1, 0, 0]).all()
    assert [g[0] + g[1] * (i // g[5]) for i in posicao] == [-12.5, -6.0, -5.0]


def test_parques_do_cadastro_da_aneel(tmp_path):
    a = tmp_path / "siga.csv"
    linha = lambda nome, uf, tipo, fase, kw, lat, lon: f"{nome};{uf};{tipo};{fase};{kw};{lat};{lon};2020-05-01"
    a.write_text("\n".join(["NomEmpreendimento;SigUFPrincipal;SigTipoGeracao;DscFaseUsina;MdaPotenciaFiscalizadaKw;NumCoordNEmpreendimento;NumCoordEEmpreendimento;DatEntradaOperacao",
                            linha("A", "PB", "EOL", "Operação", "30.000,00", "-6,9", "-36,7"), linha("B", "PI", "EOL", "Operação", "20.000,00", "-2,9", "-41,7"), linha("C", "PE", "EOL", "Operação", "10.000,00", "-7,6", "-40,4"),
                            linha("D", "BA", "EOL", "Construção", "10.000,00", "-12,0", "-42,0"), linha("E", "BA", "UFV", "Operação", "10.000,00", "-12,0", "-42,0"), linha("F", "BA", "EOL", "Operação", "10.000,00", "0,0", "0,0")]), "utf-8")
    p = prova.parques(a)
    assert p[["regiao", "mw"]].values.tolist() == [["RN", 30.0], ["CE", 20.0], ["PI", 10.0]] and prova.potencia(p, ["2019-01-01", "2021-01-01"]).tolist()[1] == 60


def test_ano_novo_entra_como_feriado_na_forma():
    dias = pd.DatetimeIndex(["2026-12-24", "2026-12-25", "2026-12-28", "2026-12-31", "2027-01-01", "2027-01-02"])
    assert liquida._tipo(dias).tolist() == [5, 6, 0, 5, 6, 5] and date(2027, 1, 1) in carga_prevista.feriados(2027)
