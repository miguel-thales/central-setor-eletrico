"""Chuva por bacia, rodadas guardadas, RONI previsto e a ENA que combina com a chuva: contas refeitas passo a passo."""
import statistics

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from central import chuva_mensal, config, grades, previsao, series, servidor
from central.deposito import brutos
from central.painel import MESES
from chuva_falsa import guardar_mes, historico
from monitor_falso import MonitorFalso
from test_indices import DIMS, episodios, montar

REF = pd.Timestamp("2026-12-25")
BACIAS = {d: [b for b, (_, s) in grades.BACIAS.items() if s == d] for d in DIMS}
MLT = {b: {m: 50 * (i + 1) * (1 + 0.5 * np.cos(m + i)) for m in range(1, 13)} for i, b in enumerate(grades.BACIAS)}


def monitor(chuva: float = 0, **k) -> MonitorFalso:
    """Mar parado e, em todas as bacias, a mesma chuva prevista: `chuva` mm por dia acima da média de 5."""
    m = MonitorFalso(**k)
    m.mar[:], m.mar_recente[:] = 0, 0
    for c in ("nmme", "europeus"):
        m.previsto[c, "prate"][:] = chuva
    return m


def observada(**fora: float) -> None:
    """Média de 5 mm por dia: 6 nos anos ímpares e 4 nos pares; em 2026, 5, menos nos meses dados em mm. Novembro ainda é o preliminar."""
    historico(lambda mes: (6 if mes.year % 2 else 4) * mes.days_in_month)
    for m in range(1, 12):
        guardar_mes(f"2026-{m:02d}", fora.get(MESES[m - 1], 5 * pd.Period(f"2026-{m:02d}").days_in_month), definitivo=m < 11)
    assert chuva_mensal.derivar() == {}


def baixar(m: MonitorFalso) -> None:
    m.guardar()
    assert previsao.derivar() == {}


def ena_por_bacia(bruto):
    linhas = ", ".join(f"(date '{(pd.Period('2025-12', 'M') + k).end_time.date()}', '{b}', {MLT[b][(11 + k) % 12 + 1]})" for b in MLT for k in range(12))
    bruto("ena_bacia", f"""select data ena_data, dim nom_bacia, v ena_bruta_bacia_mwmed, 100.0 ena_bruta_bacia_percentualmlt, v ena_armazenavel_bacia_mwmed,
                                  100.0 ena_armazenavel_bacia_percentualmlt from (values {linhas}) t(data, dim, v)""")


# ---------------------------------------------------------------- do pacote às séries

def test_chuva_prevista_e_a_media_mais_a_diferenca_e_nunca_negativa():
    m = monitor(chuva=1.0)
    m.previsto["nmme", "prate"][3] = -9.0
    baixar(m)
    observada(novembro=210, outubro=0)
    erros = series.construir()
    assert not {"chuva.bacia", "chuva.prevista", "clima.nino_previsto", "clima.nino_longo", "clima.mar", "clima.padroes", "clima.qbo"} & set(erros)
    t = series.ler("chuva.bacia", "IGUACU")
    assert (t.loc["2026-11-01", "mm"], t.loc["2026-11-01", "normal"]) == (pytest.approx(210), pytest.approx(150)) and t.loc["2026-10-01", "mm"] == 0
    assert t.loc["2024-02-01", "normal"] == pytest.approx(145) and len(t) == 923  # janeiro de 1950 a novembro de 2026
    p = series.ler("chuva.prevista", "XINGU")
    assert (p["nmme"].iloc[0], p["nmme_pct"].iloc[0], p["europeus_pct"].iloc[0]) == (pytest.approx(186), pytest.approx(120), pytest.approx(120))
    assert p.loc["2027-03-01", "nmme"] == 0 and len(p) == 9 and p["europeus"].notna().sum() == 6
    assert previsao.trimestre_previsto(REF)["europeus"]["XINGU"] == pytest.approx(120)
    assert previsao.trimestre_previsto(REF)["nmme"]["XINGU"] == pytest.approx(120 * 59 / 90)  # março sem chuva


def test_cada_rodada_fica_guardada():
    observada()
    baixar(monitor(chuva=0, fim="2026-10", rodada="2026-11"))
    feitos = config.BRUTO / "previsao" / "nmme_2026-11.parquet"
    antes = feitos.stat().st_mtime_ns
    assert previsao.derivar() == {} and feitos.stat().st_mtime_ns == antes  # pacote igual não refaz nada
    baixar(monitor(chuva=1.0))
    assert {a.stem for a in brutos("previsao")} == {"nmme_2026-11", "nmme_2026-12", "europeus_2026-11", "europeus_2026-12"}
    series.construir()
    assert list(previsao.trimestre_previsto(REF)["nmme"].values()) == [pytest.approx(120)] * len(grades.BACIAS)  # as séries mostram só a última


def test_rodadas_vao_para_o_repositorio_e_voltam_dele():
    baixar(monitor(chuva=0, fim="2026-10", rodada="2026-11"))
    baixar(monitor(chuva=1.0))
    nomes = ["europeus_2026-11", "europeus_2026-12", "nmme_2026-11", "nmme_2026-12"]
    assert previsao.arquivar() == nomes and previsao.arquivar() == []  # sem novidade, nada a gravar no repositório
    antes = {a.stem: previsao.ler_parquet([a]) for a in brutos("previsao")}
    with previsao.con() as c:
        tabela = lambda n: c.execute(f"select * replace (round(valor, 3) as valor) from {antes[n]} order by all").fetchall()
        guardadas = {n: tabela(n) for n in nomes}
        for a in brutos("previsao"):
            a.unlink()
        previsao.derivar()  # como em um computador novo, que só tem o repositório
        assert {n: tabela(n) for n in nomes} == guardadas and all(guardadas.values())


def test_rodada_refeita_pelo_monitor_troca_so_o_arquivo_dela():
    baixar(monitor(chuva=0))
    previsao.arquivar()
    baixar(monitor(chuva=1.0))
    assert previsao.arquivar() == ["europeus_2026-12", "nmme_2026-12"]
    assert "chuva" in (previsao.ARQUIVO / "nmme_2026-12.csv").read_text("utf-8")


def test_pacote_ruim_avisa_e_nao_derruba():
    m = monitor()
    del m.indices["n34"]
    m.guardar()
    assert list(previsao.derivar()) == ["monitor"]
    assert previsao.derivar()["monitor"].startswith("KeyError")  # não marca como feito: tenta de novo


# ---------------------------------------------------------------- texto da chuva

def prevista(**fora):
    """100% em todas as bacias, menos as dadas: BACIA=(NMME, europeus), com None onde o conjunto não cobre."""
    v = {b: (100, 100) for b in grades.BACIAS} | {b.replace("_", " "): x for b, x in fora.items()}
    return {c: {b: x[i] for b, x in v.items() if x[i] is not None} for i, c in enumerate(previsao.CONJUNTOS)}


def test_sinal_so_quando_os_dois_conjuntos_concordam():
    texto, sem = previsao._frase_da_chuva(prevista(IGUACU=(130, 120), JACUI=(137, 154), XINGU=(80, 85), TIETE=(130, 95), GRANDE=(109, 125), TELES_PIRES=(None, 80)), REF)
    assert texto == ("De janeiro a março, NMME e modelos europeus preveem chuva acima da média em Jacuí (137% e 154%) e Iguaçu (130% e 120%); "
                     "abaixo da média em Xingu (80% e 85%).")
    assert "Tietê" in sem and "Grande" in sem and "Iguaçu" not in sem and "Teles Pires" not in sem


def test_sem_sinal_comum_o_texto_diz():
    texto, sem = previsao._frase_da_chuva(prevista(TIETE=(130, 70)), pd.Timestamp("2026-11-30"))
    assert texto == "De dezembro a fevereiro, NMME e modelos europeus não apontam juntos chuva fora da média em nenhuma bacia." and sem == []
    assert previsao._frase_da_chuva({"nmme": prevista()["nmme"]}, REF) is None  # um conjunto só não confirma nada


# ---------------------------------------------------------------- RONI previsto

def test_escala_do_roni_e_previsao_em_trimestre_movel():
    m = monitor()
    rng = np.random.default_rng(5)
    m.indices["n34"] = np.round(rng.normal(0, 1, len(m.meses)), 2)
    m.mar[:] = 0.5  # o oceano inteiro meio grau mais quente: a anomalia relativa desconta
    g = m.guardar()
    v = pd.Series(m.indices["n34"], index=m.meses)
    fatores = {k: 0.7 + 0.02 * k for k in range(1, 13)}
    roni = pd.Series({p: fatores[p.month] * (v[p - 1] + v[p] + v[p + 1] - 1.5) / 3 for p in m.meses[1:-1]})
    relativo, fator, erro, folga = previsao._escala(g, roni)
    assert relativo.iloc[-1] == pytest.approx(v.iloc[-1] - 0.5, abs=1e-6) and dict(fator) == pytest.approx(fatores, abs=1e-6) and (erro, folga) == (pytest.approx(0, abs=1e-6), pytest.approx(0, abs=1e-6))


def test_previsao_emenda_no_observado_e_a_folga_se_desfaz_em_tres_meses():
    mes = lambda t: pd.Period(t, "M")
    relativo = pd.Series(1.0, index=pd.period_range("2026-01", "2026-11", freq="M"))
    previsto = pd.Series(2.0, index=pd.period_range("2026-11", "2027-05", freq="M"))  # novembro já foi observado: vale o observado
    r = previsao._roni_previsto(previsto, relativo, pd.Series(0.9, index=range(1, 13)), mes("2026-10"), 0.3)
    assert r == {"2026-11": round(0.9 * 4 / 3 + 0.2, 2), "2026-12": round(0.9 * 5 / 3 + 0.1, 2), "2027-01": 1.8, "2027-02": 1.8, "2027-03": 1.8, "2027-04": 1.8}


# ---------------------------------------------------------------- ENA que combina com a chuva

@pytest.fixture
def conta(bruto):
    """Chuva sorteada por bacia. A ENA de jan a mar sai dela e da ENA de dezembro, com ruído pequeno; nos outros meses é sorteio."""
    rng = np.random.default_rng(11)
    chuva = {(b, p.year, p.month): float(np.exp(0.3 * rng.normal())) * 100 for p in pd.period_range("1968-01", "2026-11", freq="M") for b in grades.BACIAS}
    linhas = ", ".join(f"(date '{a}-{m:02d}-01', '{b}', {v * (100 + 10 * m) / 100}, {100.0 + 10 * m})" for (b, a, m), v in chuva.items())
    bruto("chuva_mensal", f"select * from (values {linhas}) t(data, dim, mm, normal)", "bacias")
    ena_por_bacia(bruto)

    def tri(d, a, meses):
        """Chuva do trimestre em % da média: cada bacia e mês com o peso da sua MLT."""
        bs = list(grades.BACIAS) if d == "SIN" else BACIAS[d]
        return sum(chuva[b, a, m] * MLT[b][m] for b in bs for m in meses) / sum(MLT[b][m] for b in bs for m in meses)

    feita = {}

    def ena(d, a, m):
        if m <= 3 and (d, a - 1, 12) in feita:
            v = 10 + 0.3 * feita[d, a - 1, 12] + 0.6 * tri(d, a, (1, 2, 3)) + (feita.setdefault((d, a, "ruído"), 2 * rng.normal()))
        else:
            v = 100 + 20 * rng.normal()
        feita[d, a, m] = round(float(v), 4)
        return feita[d, a, m]

    return montar(bruto, "2026-12-25", ena, episodios({1997: 2.4}, "2026-10")), tri


@pytest.mark.parametrize("mes, seguintes, primeiro, ultimo", [(12, (1, 2, 3), 1970, 2025), (6, (7, 8, 9), 1970, 2026)])
def test_regressao_e_erro_sem_o_proprio_ano(conta, mes, seguintes, primeiro, ultimo):
    ena, tri = conta
    r = previsao._relacao_com_ena(mes, 2026, previsao._versao())
    for d in ("SIN", "S", "N"):
        do = lambda a, m: statistics.mean(ena[q, a, m] for q in (DIMS if d == "SIN" else (d,)))
        anos = list(range(primeiro, ultimo + 1))
        passo = 1 if mes == 12 else 0  # os meses seguintes a dezembro caem no outro ano
        x = np.array([[1, do(a, mes), tri(d, a + passo, seguintes)] for a in anos])
        y = np.array([statistics.mean(do(a + passo, m) for m in seguintes) for a in anos])
        sem = lambda i, v: np.delete(v, i, axis=0)
        erros = [abs(y[i] - x[i] @ np.linalg.lstsq(sem(i, x), sem(i, y), rcond=None)[0]) for i in range(len(y))]
        assert r[d]["anos"] == len(anos) and r[d]["erro"] == pytest.approx(statistics.mean(erros), abs=1e-6)
        assert r[d]["erro_mediana"] == pytest.approx(statistics.mean(abs(np.median(sem(i, y)) - y[i]) for i in range(len(y))), abs=1e-6)
        assert r[d]["b"] == pytest.approx(np.linalg.lstsq(x, y, rcond=None)[0], abs=1e-6) and r[d]["agora"] == pytest.approx(do(2026, mes))
        # Mediana e extremos usam todos os trimestres desde 1970, como as outras páginas; a regressão precisa também do mês anterior a eles.
        historia = {a: statistics.mean(do(a, m) for m in seguintes) for a in range(1970, 2027)}
        assert r[d]["mediana"] == pytest.approx(statistics.median(historia.values()), abs=1e-6)
        for lado, f in (("minimo", min), ("maximo", max)):
            ano = f(historia, key=historia.get)
            assert r[d][lado] == {"valor": pytest.approx(historia[ano], abs=1e-3), "ano": ano}
    if mes == 12:  # a conta acha o que foi posto nos dados
        assert r["S"]["b"][1:] == pytest.approx([0.3, 0.6], abs=0.05) and r["S"]["erro"] < 3 < r["S"]["erro_mediana"]


def test_ena_para_a_chuva_prevista_pesa_bacia_e_mes(conta):
    ena, _ = conta
    meses = pd.period_range("2026-12", periods=6, freq="M")
    pct = pd.DataFrame({b: [100.0 + 5 * i + 10 * k for k in range(6)] for i, b in enumerate(grades.BACIAS)}, index=meses)
    r = previsao._ena_que_combina({"nmme": pct, "europeus": pct.iloc[:3]}, REF)["S"]
    peso = {(b, m): MLT[b][m] for b in BACIAS["S"] for m in (1, 2, 3)}
    chuva = sum(pct.loc[f"2027-{m:02d}", b] * w for (b, m), w in peso.items()) / sum(peso.values())
    b = previsao._relacao_com_ena(12, 2026, previsao._versao())["S"]["b"]
    assert r["chuva"] == {"nmme": pytest.approx(chuva, abs=1e-3)}  # os europeus param em fevereiro: sem o trimestre inteiro não há conta
    assert r["ena"] == {"nmme": pytest.approx(b @ [1, ena["S", 2026, 12], chuva], abs=1e-3)}


def test_aviso_quando_a_conta_sai_da_historia():
    linha = lambda nmme, europeus: {"ena": {"nmme": nmme, "europeus": europeus}, "minimo": {"valor": 40.2, "ano": 1971}, "maximo": {"valor": 210.0, "ano": 1983}}
    assert previsao._fora_do_visto({"SE": linha(110, 90), "N": linha(40.4, 39.6)}) == ""  # na tela, os três são 40
    assert previsao._fora_do_visto({"S": linha(190, 214), "N": linha(41, 39)}) == (
        " Em S ficaria acima do maior valor desde 1970 (210%, em 1983); em N ficaria abaixo do menor valor desde 1970 (40%, em 1971): "
        "ali a conta sai do que já foi visto e só a direção vale.")


@pytest.mark.parametrize("x, y, fase", [(-1, -0.5, 1), (-0.5, -1, 2), (0.5, -1, 3), (1, -0.5, 4), (1, 0.5, 5), (0.5, 1, 6), (-0.5, 1, 7), (-1, 0.5, 8)])
def test_fase_da_mjo(x, y, fase):
    assert previsao.fase_mjo(x, y) == fase


# ---------------------------------------------------------------- a página

def test_pagina_com_duas_rodadas(conta, bruto):
    ena, _ = conta
    observada()  # no lugar da chuva sorteada
    baixar(monitor(chuva=0, fim="2026-10", rodada="2026-11"))
    baixar(monitor(chuva=1.0))
    erros = series.construir()
    assert not {"chuva.bacia", "chuva.prevista"} & set(erros)
    web = TestClient(servidor.app)
    r = web.get("/dados/previsao.json").json()
    assert (r["referencia"], r["observada_ate"], r["trimestre"]) == ("2026-12-25", "2026-11", ["2027-01", "2027-02", "2027-03"]) and r["preliminares"] == ["2026-11"]
    assert r["eixo"][0] == "2026-09" and r["eixo"][-1] == "2027-08" and len(r["eixo"]) == 12
    assert r["rodadas"] == {"nmme": "2026-12", "europeus": "2026-12"} and r["rodadas_antes"] == {"nmme": "2026-11", "europeus": "2026-11"}
    b = next(b for b in r["bacias"] if b["id"] == "IGUACU")
    assert b["trimestre"] == {"nmme": 120, "europeus": 120} and b["trimestre_antes"] == {"nmme": 100, "europeus": 100}
    assert b["previsto"]["nmme"][:4] == [None, None, None, 31] and b["antes"]["nmme"][3] == 0 and b["observado"][2] is not None and b["observado"][3] is None
    assert b["normal"][3:6] == [155, 155, 140]
    fatos = {f["tema"]: f["texto"] for f in r["fatos"]}
    assert set(fatos) == {"Chuva", "ENA", "Previsão", "Duas semanas"}
    assert "MJO na fase 3, amplitude 1,6 em 26/12" in fatos["Duas semanas"] and "de 27/12 a 10/01 para +0,5" in fatos["Duas semanas"]
    assert set(r["ena"]) == {"SIN", *DIMS} and r["ena"]["S"]["chuva"] == {"nmme": 120, "europeus": 120}
    assert previsao.destaque(REF)["texto"].startswith("De janeiro a março, NMME e modelos europeus preveem chuva acima da média em ")
    for nome, campo in (("mar", "celulas"), ("chuva", "celulas"), ("meses", "chuva"), ("series", "indices"), ("contornos", "bacias")):
        assert web.get(f"/dados/mapa/{nome}.json").json()[campo]
    s = web.get("/dados/mapa/series.json").json()
    assert (s["ano0"], s["mes"], s["ano"]) == (1968, 12, 2026) and s["ena"]["S"][2025 - 1968][11] == pytest.approx(statistics.mean(ena["S", 2026, m] for m in (1, 2, 3)), abs=0.051)


def test_sem_os_europeus_a_pagina_segue(conta):
    m = monitor(chuva=1.0)
    m.europeus = False
    observada()
    baixar(m)
    series.construir()
    web = TestClient(servidor.app)
    r = web.get("/dados/previsao.json").json()
    assert r["rodadas"] == {"nmme": "2026-12"} and r["bacias"][0]["trimestre"] == {"nmme": 120} and list(r["nino"]["curvas"]) == ["nmme"]
    fatos = {f["tema"]: f["texto"] for f in r["fatos"]}
    assert fatos["Chuva"].startswith("De janeiro a março, só há previsão do NMME.") and fatos["ENA"].startswith("Se a chuva prevista pelo NMME se confirmar, a ENA de janeiro a março")
    assert previsao.destaque(REF) is None  # na Mesa, só o que os dois conjuntos confirmam
    assert web.get("/dados/mapa/meses.json").json()["chuva"]["europeus"] is None
