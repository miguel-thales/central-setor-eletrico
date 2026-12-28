"""O deck do DESSEM nas duas contas: a previsão oficial na carga líquida, o CMO na curva do PLD, o preço do primeiro dia e o quanto tudo isso ainda vale."""
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from central import config, dessem, liquida, painel, pld_estimado as pld, prova, vento
from central.deposito import gravar_tabela
from central.fontes import acervo
from deck_falso import deck
from test_analises import fatos, serie  # noqa: F401
from test_carga_liquida import MANHA, PERFIL, SOL, historia, sistema  # noqa: F401
from test_vento import gravar_conta

VENTO_E_SOL = lambda eolica, sol=1: [("PARQUE_UEE", "NE", lambda h: eolica), ("PAINEL_UFV", "NE", lambda h: sol * SOL[int(h % 24)])]
CARGA = 71000 + PERFIL  # o que a central prevê para a terça, 29/12, na base de test_carga_liquida: com 4 GW de eólica e o mesmo sol de todo dia


def reler() -> None:
    """Na central, quem avisa que o dado mudou é o manifesto da coleta."""
    for f in (liquida.prever, liquida.prevista, pld.prever, pld.resumo):
        f.cache_clear()


def chegar(dia: str, dias: int, eolica: float = 8000, carga=lambda s, h: 20000, sol: float = 1, **op) -> dessem.Deck:
    """Põe no disco o que a coleta teria trazido: 80 GW de carga no SIN o tempo todo, o sol de sempre e o dobro da eólica."""
    dia = date.fromisoformat(dia)
    gravar_tabela(acervo.ler(*deck(dia, dias, carga, VENTO_E_SOL(eolica, sol), **op), dia), acervo.arquivo(dia), dias=False)
    reler()
    return dessem.ler(dia)


# ---------------------------------------------------------------- o deck

def test_deck_lido_do_disco():
    assert dessem.abrir() is None
    chegar("2026-12-26", 7)
    d = chegar("2026-12-28", 5, cmo=lambda s, h: {"SE": 100, "S": 90, "NE": 80, "N": 70}[s] + h, rodou=datetime(2026, 12, 27, 17, 40))
    assert dessem.abrir().dia == d.dia == pd.Timestamp("2026-12-28") and d.dias[-1] == pd.Timestamp("2027-01-01")  # vale o mais novo
    assert {c: t.shape for c, t in d.partes.items()} == {c: (5, 24) for c in dessem.PARTES} and (d.partes["carga"] == 80000).all(axis=None) and d.partes["solar"].loc["2026-12-30"].tolist() == SOL.tolist()
    assert d.cmo["S"].loc["2026-12-29", 5] == 90 + 26 and d.pld["SE"].tolist() == pytest.approx([100.25 + h for h in range(24)])
    c = d.carimbo()
    assert (c["dia"], c["ate"], c["rodou"]) == ("2026-12-28", "2027-01-01", "2026-12-27T17:40") and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", c["lido"])


def test_carga_liquida_do_deck_e_a_de_cada_estagio():
    """O modelo atende a média do estágio: é ela, e não a de cada hora, que faz par com o CMO."""
    x = chegar("2026-12-28", 3).liquida()
    assert x.loc["2026-12-28"].tolist() == (72000 - SOL).tolist()  # no primeiro dia, de meia em meia hora
    assert x.loc["2026-12-29"].tolist() == pytest.approx([72000] * 2 + [72000 - SOL[2:17].mean()] * 15 + [72000] * 7)


@pytest.mark.parametrize("ultimo, vale", [("2026-12-27", 1), ("2026-12-28", 1), ("2026-12-29", 1 / 2), ("2026-12-31", 1 / 4), ("2027-01-01", 0)])
def test_deck_pesa_menos_conforme_envelhece(ultimo, vale):
    d = chegar("2026-12-28", 5)
    assert d.frescor(pd.Timestamp(ultimo)) == vale
    x = pd.DataFrame(4000.0, d.dias, range(24))
    terca = d.misturar("eolica", x, pd.Timestamp(ultimo)).loc["2026-12-29"]
    assert terca.tolist() == pytest.approx([4000 + 4000 * .7 * vale] * 24) and (x == 4000).all(axis=None)  # e a conta da central fica como estava


# ---------------------------------------------------------------- na carga líquida

def test_previsao_oficial_se_mistura_a_da_central(sistema):  # noqa: F811
    sistema()
    antes = liquida.prevista()
    chegar("2026-12-28", 5)
    r = liquida.prevista()
    v, era = ({x["dia"]: x for x in q["dias"]} for q in (r, antes))
    terca, sexta, sabado = (v[d] for d in ("2026-12-29", "2027-01-01", "2027-01-02"))
    # No segundo dia do deck, 60% da carga, 70% da eólica e toda a solar são dele; na sexta, 40% e 60%; no sábado ele já acabou.
    assert (terca["carga"], terca["eolica"], terca["solar"]) == (round(.6 * 80000 + .4 * CARGA.mean()), 6800, round(SOL.mean())) and sexta["eolica"] == 6400
    assert terca["liquida"] == pytest.approx(terca["carga"] - 6800 - SOL.mean(), abs=1) and terca["sem_deck"] == era["2026-12-29"]["liquida"] and terca["do_ons"] == []
    assert sabado == era["2027-01-02"] and sabado["sem_deck"] is None
    # Dentro de cada estágio a forma da carga é a da central.
    horas = dict(zip(r["horas"]["dias"], r["horas"]["carga"]))["2026-12-29"]
    assert np.ptp((np.array(horas) / CARGA)[17:]) < 1e-4 and np.ptp((np.array(horas) / CARGA)[2:17]) < 1e-4 and np.ptp(np.array(horas) / CARGA) > .02
    assert (r["programa"], r["rodadas"]) == (antes["programa"], antes["rodadas"]) and {"dia": "2026-12-28", "ate": "2027-01-01", "no_programa": False}.items() <= r["deck"].items()


def test_folga_encolhe_so_onde_o_teste_mostrou(sistema):  # noqa: F811
    sistema()
    era = {x["dia"]: x["folga"] for x in liquida.prevista()["dias"]}
    chegar("2026-12-28", 5)
    folga = {x["dia"]: x["folga"] for x in liquida.prevista()["dias"]}
    assert folga["2026-12-29"] == era["2026-12-29"] / 2 == 640 and folga["2027-01-01"] == round(era["2027-01-01"] * .75) and folga["2027-01-02"] == era["2027-01-02"]
    assert liquida.desvio(3, "dia", .5, 3) == liquida.desvio(3, "dia") * .75  # deck de um dia atrás: metade do ganho
    z = dict(vento.abrir())
    np.savez(vento.ARQUIVO, **z | {"erro_liquida_deck": 2 * z["erro_liquida_sem_deck"]})
    assert liquida.desvio(3, "dia", 1, 3) == liquida.desvio(3, "dia")  # se no teste ele não ajudou, a folga não encolhe nem cresce
    np.savez(vento.ARQUIVO, **{k: v for k, v in z.items() if not k.endswith("_deck")})
    reler()
    r = liquida.prevista()
    assert r["dias"][0]["folga"] == 1280 and r["erro_deck"] is None and "DESSEM" not in fatos(r)["Quanto a conta erra"]  # sem o teste, não se promete ganho


def test_primeiro_dia_do_deck_faz_as_vezes_do_programa(sistema):  # noqa: F811
    """O deck sai à tarde e o programa do ONS, à noite: são os mesmos números."""
    sistema()
    chegar("2026-12-29", 4)
    r = liquida.prevista()
    assert (r["programa"], r["dias"][0]["dia"], r["deck"]["no_programa"], r["antes"]["eolica"][-2:], r["antes"]["carga"][-1]) == ("2026-12-29", "2026-12-30", True, [4000, 8000], 80000)
    assert fatos(r)["Próximo dia"].startswith("Carga líquida do SIN em 30/12: ") and "no programa de 29/12." in fatos(r)["Próximo dia"]
    sistema(fim="2026-12-29")
    reler()
    r = liquida.prevista()
    assert (r["programa"], r["deck"]["no_programa"], r["antes"]["eolica"][-1]) == ("2026-12-29", False, 4000)  # quando o ONS publica, vale o dele


def test_deck_completa_so_a_parte_que_o_ons_ainda_nao_publicou(sistema, monkeypatch):  # noqa: F811
    """A carga programada costuma chegar antes da eólica e da solar."""
    sistema(fim="2026-12-29")
    p = liquida.programado()
    monkeypatch.setattr(liquida, "programado", lambda: {c: t if c == "carga" else t.iloc[:-1] for c, t in p.items()})
    chegar("2026-12-29", 4)
    r = liquida.prevista()
    assert r["deck"]["no_programa"] and r["antes"]["carga"][-1] == round(CARGA.mean()) and r["antes"]["eolica"][-1] == 8000


@pytest.mark.parametrize("dia, dias, fim", [("2026-12-26", 1, "2026-12-28"), ("2026-12-26", 7, "2026-12-30"), ("2026-12-31", 2, "2026-12-28")])
def test_deck_que_nao_serve_mais_sai_da_conta(sistema, dia, dias, fim):  # noqa: F811
    """O de sexta só tem a sexta, o de quatro dias atrás está velho, e um dia no meio do caminho sem programa não se pula."""
    sistema(fim=fim)
    antes = liquida.prevista(), pld.resumo()
    chegar(dia, dias, cmo=lambda s, h: 900)
    r, q = liquida.prevista(), pld.resumo()
    if dia < fim:
        assert r == antes[0] and q == antes[1] and r["deck"] is None and "O que o DESSEM traz" not in fatos(r)
    else:
        assert r["dias"][0] == antes[0]["dias"][0] and [x["dia"] for x in r["dias"] if x["sem_deck"] is not None] == ["2026-12-31", "2027-01-01"] and not r["deck"]["no_programa"] and not q["deck"]["pld"]


def test_desligado_o_deck_que_esta_no_disco_nao_entra(sistema, monkeypatch):  # noqa: F811
    sistema()
    antes = liquida.prevista(), pld.resumo()
    chegar("2026-12-28", 5, cmo=lambda s, h: 900)
    monkeypatch.setitem(config.CFG["ccee"], "deck", False)
    assert liquida.prevista() == antes[0] | {"usa_deck": False} and pld.resumo() == antes[1] | {"usa_deck": False}


def test_textos_da_carga_liquida_dizem_o_que_veio_do_deck(sistema):  # noqa: F811
    sistema()
    chegar("2026-12-28", 5)
    f = fatos(r := liquida.prevista())
    assert "estimada pela central com o deck do DESSEM, com folga de 0,6 GWmed para cada lado" in f["Próximo dia"]
    pior = max((x for x in r["dias"] if x["sem_deck"] is not None), key=lambda x: abs(x["liquida"] - x["sem_deck"]))
    n = lambda v: f"{v / 1000:.1f}".replace(".", ",")
    assert f["O que o DESSEM traz"] == (f"O deck de 28/12 traz a carga, a eólica e a solar que o ONS previu até 01/01, e a conta da central se mistura com elas. A maior diferença é a de {pior['dia'][8:]}/{pior['dia'][5:7]}: "
                                        f"a central sozinha daria {n(pior['sem_deck'])} GWmed de carga líquida, e a mistura dá {n(pior['liquida'])}.")
    assert f["Quanto a conta erra"].endswith("Com o deck do dia, em 47 sábados de teste, o erro de cada hora caiu 50% até o terceiro dia e 25% do quarto ao sexto.")
    assert liquida.destaque()["deck"] == r["deck"]
    chegar("2026-12-28", 2, 4000, lambda s, h: CARGA.mean() / 4)  # o mesmo que a central acha para a terça
    assert fatos(liquida.prevista())["O que o DESSEM traz"].endswith("previu até 29/12, e a conta da central se mistura com elas. As duas previsões dão quase a mesma carga líquida.")


# ---------------------------------------------------------------- no PLD

def test_cmo_entra_na_curva_de_cada_submercado(sistema):  # noqa: F811
    """Nos dias passados o preço nunca saiu do piso. O DESSEM vê o Nordeste caro, e só ele."""
    sistema(limiar=200.0)
    antes = pld.resumo()
    chegar("2026-12-28", 5, 4000, cmo=lambda s, h: 900 if s == "NE" else 20)
    r = pld.resumo()
    ne, se = r["submercados"]["NE"], r["submercados"]["SE"]
    assert max(ne["chance"][0]) > 50 and ne["tabela"][0]["maximo"] > 500 and max(se["chance"][0]) < 5 and max(se["p90"][0]) == 57.3  # CMO abaixo do piso vale o piso
    assert [d["dia"] for d in r["dias"] if d["do_deck"]] == ["2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01"]
    for s in ("SE", "NE"):  # o que a central daria sozinha continua à vista
        assert [(x["sem_deck"], x["sem_deck_esperado"]) for x in r["submercados"][s]["tabela"]] == [(x["media"], x["esperado"]) for x in antes["submercados"][s]["tabela"]]
    assert ne["tabela"][-1]["esperado"] > ne["tabela"][-1]["sem_deck_esperado"]  # longe, as horas do deck valem menos, mas valem
    assert (r["conferencia"], r["erro"]) == (antes["conferencia"], antes["erro"]) and {"dia": "2026-12-28", "pld": False}.items() <= r["deck"].items()
    json.dumps(r, allow_nan=False)


def test_hora_do_dia_estimado_vale_mais_que_a_dos_outros():
    d = chegar("2026-12-28", 5, cmo=lambda s, h: 5000 if h > 80 else 10 * h)
    x, y, piso, valem = pld.do_deck(d, "SE", pd.Timestamp("2026-12-28"), pd.Timestamp("2026-12-30"))
    assert valem.tolist() == [.5, 4, .5, .5] and x.shape == y.shape == (4, 24) and piso.tolist() == [57.31, 57.31, 57.31, 46.32]
    assert y[0, 0] == 240 and y[2, 23] == 1611.04 and y[3, 23] == 1688.63  # entre o piso e o teto do ano de cada dia
    assert pld.do_deck(d, "SE", pd.Timestamp("2026-12-29"), pd.Timestamp("2026-12-30"))[3].tolist() == [2, .25, .25]  # um dia mais velho, metade do peso
    assert pld.do_deck(None, "SE", d.dia, d.dia) is None and pld.do_deck(d, "SE", pd.Timestamp("2027-01-01"), pd.Timestamp("2027-01-02")) is None


def test_pld_do_primeiro_dia_vem_no_resultado(sistema):  # noqa: F811
    """A CCEE publica o preço no Acervo antes de levá-lo ao portal de dados abertos."""
    sistema()
    preco = {"SE": 300.0, "S": 290.0, "NE": 100.0, "N": 100.0}
    chegar("2026-12-29", 4, cmo=lambda s, h: preco[s])
    r = pld.resumo()
    assert (r["ultimo"], r["real"]["dias"][-1], r["dias"][0]["dia"], r["deck"]["pld"]) == ("2026-12-29", "2026-12-29", "2026-12-30", True)
    assert {s: r["real"]["submercados"][s][-1] for s in preco} == {s: [v] * 24 for s, v in preco.items()} and not pld.guardar(MANHA)  # amanhã já tem preço
    sistema(fim="2026-12-29", preco_ate="2026-12-29")
    reler()
    r = pld.resumo()
    assert not r["deck"]["pld"] and r["real"]["submercados"]["SE"][-1][3] == 57.3  # quando o portal traz, vale o de lá


def test_textos_do_pld_dizem_o_que_o_deck_mudou(sistema):  # noqa: F811
    sistema(limiar=200.0)
    chegar("2026-12-28", 5, 4000, cmo=lambda s, h: 900)
    r = pld.resumo()
    f, t = fatos(r), {x["dia"]: x for x in r["submercados"]["SE"]["tabela"]}
    assert f["Próximo dia sem preço"].startswith("Na terça, 29/12, com a carga líquida que a central estima e o CMO do DESSEM, o PLD de SE/CO deve ficar em R$ ")
    assert f["O que o DESSEM já calculou"].startswith("O deck de 28/12 já tem o custo marginal de cada hora até 01/01. A maior diferença em SE/CO é a de ") and re.search(r"sem ele, a mediana do dia seria de R\$ (57|46)/MWh; com ele, é de R\$ \d{3}\.$", f["O que o DESSEM já calculou"])
    assert f["Quanto a conta erra"].endswith("Com o deck do dia, em 47 sábados de teste, o erro por hora de um a seis dias à frente caiu de R$ 40 para R$ 30.") and t["2026-12-29"]["sem_deck"] == 57.3
    assert pld.destaque()["deck"] == r["deck"]
    chegar("2026-12-28", 5, 4000, cmo=lambda s, h: 0)
    assert fatos(pld.resumo())["O que o DESSEM já calculou"].endswith("Para esses dias ele confirma a estimativa de SE/CO: sem ele, a mediana mudaria menos de R$ 3/MWh na média do dia.")


def test_registro_diz_que_deck_entrou(sistema):  # noqa: F811
    sistema()
    chegar("2026-12-28", 5)
    assert pld.guardar(MANHA) and set(pld.estimado()["deck"]) == {"2026-12-28"}
    pd.read_csv(pld._aberto(), sep=";", dtype=str).drop(columns="deck").to_csv(pld._aberto(), sep=";", index=False)  # como a central anotava antes do deck
    assert set(pld.estimado()["deck"]) == {""} and pld.guardar(MANHA + timedelta(hours=1))
    sistema(fim="2026-12-29", preco_ate="2026-12-29")
    reler()
    assert pld.resumo()["placar"]["deck"] == ["2026-12-28"]


def test_mesa_leva_a_data_do_deck(sistema):  # noqa: F811
    sistema()
    chegar("2026-12-28", 5)
    linhas = [{"grupo": g} | d for d in (liquida.destaque(), pld.destaque()) for g, temas in painel.GRUPOS.items() if d["tema"] in temas]
    assert len(linhas) == 2 and all(d["deck"]["dia"] == "2026-12-28" and d["deck"]["rodou"] == "2026-12-27T17:40" for d in linhas)


def test_carga_e_eolica_do_deck_so_aparecem_misturadas(sistema):  # noqa: F811
    """O deck não é dado aberto: com o programa do ONS em dia, a página leva a mistura, por hora ou por dia."""
    sistema()
    d = chegar("2026-12-28", 5, 8765, lambda s, h: 20321.5)
    assert d.partes["carga"].iloc[1, 3] == 81286 and d.liquida().iloc[1, 0] == 72521
    for r in (liquida.prevista(), pld.resumo()):
        assert not [n for n in ("8765", "81286", "72521", "72.5") if n in json.dumps(r)]


@pytest.mark.parametrize("dia, sem_mistura", [
    ("2026-12-28", {("solar", "2026-12-29"), ("solar", "2026-12-30"), ("solar", "2026-12-31")}),
    ("2026-12-29", {("carga", "2026-12-29"), ("eolica", "2026-12-29"), ("solar", "2026-12-29"), ("solar", "2026-12-30"), ("solar", "2026-12-31"), ("solar", "2027-01-01")})])
def test_o_que_do_deck_aparece_sem_mistura(sistema, dia, sem_mistura):  # noqa: F811
    """A solar do segundo ao quarto dia e o primeiro dia que o ONS ainda não publicou: o README promete que é só isso."""
    sistema()
    d = chegar(dia, 5, 8765, lambda s, h: 20321.5, 1.1)
    h = liquida.prevista()["horas"]
    assert {(c, x) for c in dessem.PARTES for x, v in zip(h["dias"], h[c]) if pd.Timestamp(x) in d.dias and np.abs(np.array(v, float) - d.partes[c].loc[x]).max() < 1} == sem_mistura


# ---------------------------------------------------------------- na prova

def certeiro(p, precos, dia: date, dias: int = 4) -> dessem.Deck:
    """Um deck que já sabe tudo o que vai acontecer, com um estágio por hora."""
    eixo = pd.date_range(dia, periods=dias)
    return dessem.Deck(eixo[0], eixo[0] - pd.Timedelta(hours=6), {c: t.loc[eixo] for c, t in p.items()}, pd.DataFrame(np.arange(24 * dias).reshape(dias, 24), eixo, range(24)),
                       {s: t.loc[eixo] for s, t in precos.items()}, {s: t.loc[eixo[0]].to_numpy() for s, t in precos.items()})


def test_prova_compara_os_mesmos_dias_com_o_deck_e_sem_ele(historia):  # noqa: F811
    gravar_conta()
    p, precos, rodadas, parques, carga = historia
    decks = {d: certeiro(p, precos, d) for d in list(rodadas["gefs"])[12:]}
    com, sem = (prova.testar(p, precos, rodadas, parques, carga, decks, (1, 2, 3), x) for x in (decks, None))
    r = prova.tabelas_do_deck(com, sem, liquida.conhecida(p), precos)
    assert set(r) == {k for k in vento.abrir() if k.endswith("_deck")}  # é por esse fim de nome que refazer() as reconhece
    assert r["casos_deck"].tolist() == [len(decks)] * 3 and r["origens_deck"].tolist() == [str(d) for d in decks]
    assert (r["erro_liquida_deck"][:, 0] < .8 * r["erro_liquida_sem_deck"][:, 0]).all() and (r["erro_pld_deck"][:, :, 0] < r["erro_pld_sem_deck"][:, :, 0]).all()
    np.savez(vento.ARQUIVO, **dict(vento.abrir()) | r)
    t = dessem.teste()
    assert (t["antecedencias"], t["testados"], t["so_sabado"]) == ([1, 2, 3], f"{len(decks)} dias", False) and list(liquida._erros_do_deck()["com"]) == ["hora", "dia"]
    assert pld._erros_do_deck()["submercados"]["N"]["sem"]["hora"] == [round(float(v), 1) for v in r["erro_pld_sem_deck"][:, 3, 0]]


def test_decks_do_teste_ficam_a_cinco_dias_ou_mais_um_do_outro():
    acervo.pasta().mkdir(parents=True, exist_ok=True)
    for d in ("2026-12-19", "2026-12-20", "2026-12-23", "2026-12-24", "2026-12-26", "2026-12-28", "2026-12-29"):
        (acervo.pasta() / f"{d}.parquet").touch()
    assert [str(d) for d in prova._com_deck()] == ["2026-12-19", "2026-12-24", "2026-12-29"]


@pytest.mark.parametrize("guardados, refaz", [(46, False), (47, True)])
def test_refazer_em_maquina_com_menos_decks_mantem_o_teste_deles(monkeypatch, tmp_path, sistema, guardados, refaz):  # noqa: F811
    """O teste com deck precisa dos arquivos do Acervo, que não vão para o repositório."""
    destino, chamado = tmp_path / "conta.npz", {}
    destino.write_bytes(vento.ARQUIVO.read_bytes())
    dias = [date(2026, 1, 3) + timedelta(days=7 * i) for i in range(guardados)]
    monkeypatch.setattr(acervo, "guardados", lambda: dias)
    monkeypatch.setattr(prova, "_datas", lambda ate: [date(2026, 1, 1)])
    monkeypatch.setattr(prova, "_parques", lambda pasta: None)
    monkeypatch.setattr(prova, "_baixar_carga", lambda pasta, hoje: None)
    monkeypatch.setattr(prova, "_baixar_programa", lambda pasta, aviso: (None, None))
    monkeypatch.setattr(prova, "_baixar_rodada", lambda cliente, m, r, pasta, tem_deck: chamado.setdefault((m, r), tem_deck) and "")
    monkeypatch.setattr(prova.liquida, "programado", lambda *a: {"carga": pd.DataFrame(index=[pd.Timestamp("2025-01-01")])})
    monkeypatch.setattr(prova.pld_estimado, "precos", lambda desde: {})
    monkeypatch.setattr(prova.carga_prevista, "simulada", lambda dias: None)
    monkeypatch.setattr(prova, "calcular", lambda *a: {"antecedencias": np.array([1]), **({"origens_deck": np.array(["novo"])} if a[-1] else {})})
    prova.refazer(tmp_path, lambda _: None, destino)
    with np.load(destino) as z:
        assert z["antecedencias"].tolist() == [1] and (z["origens_deck"].tolist() == ["novo"]) == refaz and "erro_pld_sem_deck" in z.files and "conta_gefs" not in z.files
    assert chamado["gefs", date(2026, 1, 1)] is False and sum(chamado.values()) == (2 * guardados if refaz else 0)


# ---------------------------------------------------------------- o ensaio no GitHub

def test_ensaio_em_outro_ramo_nao_deixa_o_site_para_baixar():
    """Em repositório público, qualquer um baixa os artefatos: o site com o deck só sai pela main."""
    t = (Path(config.__file__).parent.parent / ".github/workflows/atualizar.yml").read_text("utf-8")
    for passo in ("actions/upload-pages-artifact", "actions/upload-artifact"):
        assert re.search(passo + r"@v\d+\n\s+if: .*github\.ref == 'refs/heads/main'", t), passo
