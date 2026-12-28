"""Carga para 15 dias: calendário, a correção pelo nível e pelo programa do ONS, e a previsão sobre uma carga de regra conhecida."""
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from central import ajuste, carga_prevista as cp, series, temperatura
from central.deposito import gravar, gravar_tabela
from test_temperatura import HOJE, conta, rodada_ecmwf, rodada_gefs  # noqa: F401

FIM = HOJE - timedelta(days=1)
BASE = {"SE": 50000, "S": 15000, "NE": 14000, "N": 8000}


# ---------------------------------------------------------------- calendário

def test_feriados_que_andam_com_a_pascoa():
    assert [cp.pascoa(a) for a in (2024, 2025, 2026, 2027)] == [date(2024, 3, 31), date(2025, 4, 20), date(2026, 4, 5), date(2027, 3, 28)]
    f = cp.feriados(2026)
    assert {date(2026, 2, 16), date(2026, 2, 17), date(2026, 4, 3), date(2026, 6, 4), date(2026, 11, 20)} <= f and date(2026, 2, 18) not in f and len(f) == 13


def test_calendario_poe_cada_dia_em_uma_classe_so():
    dias = pd.date_range("2026-12-18", "2027-01-08")
    c = pd.DataFrame(cp._calendario(dias)[:, :13], index=dias.strftime("%d/%m"), columns=[*"stqqsx", "feriado", "util", "depois", "ponte", "recesso", "vespera", "natal"])
    c.columns = ["seg", "ter", "qua", "qui", "sex", "sab", "feriado", "feriado util", "depois", "ponte", "recesso", "vespera", "natal"]
    assert c.loc["24/12", "vespera"] == 1 and c.loc["24/12"].sum() == 1 and c.loc["25/12", "natal"] == 1 and c.loc["25/12"].sum() == 1 and c.loc["01/01", "natal"] == 1
    assert c.loc["28/12", ["seg", "recesso"]].tolist() == [1, 1] and c.loc["27/12"].sum() == 0  # domingo fica fora de tudo
    q = pd.DataFrame(cp._calendario(d := pd.date_range("2026-10-05", "2026-10-14"))[:, :13], index=d, columns=c.columns)  # 12/10 é segunda
    assert q.loc["2026-10-12", ["seg", "feriado", "feriado util"]].tolist() == [0, 1, 1] and q.loc["2026-10-13", ["ter", "depois"]].tolist() == [1, 1] and q.loc["2026-10-09"].sum() == 1


# ---------------------------------------------------------------- a correção

def test_correcao_leva_o_nivel_e_apaga_o_desvio_dos_ultimos_dias():
    resto, sem = np.r_[np.zeros(12), .1, .1], np.full(4, np.nan)
    media = .2 / 14
    assert cp._correcao(resto, sem) == pytest.approx([.9 * media + (.1 - media) * .7 ** k for k in (1, 2, 3, 4)])
    # O programa do ONS cobre o primeiro dia: ali vale a média, e dali em diante o desvio que se apaga é a média dos dois.
    com = cp._correcao(resto, np.array([.04, np.nan, np.nan, np.nan]))
    sozinha = .9 * media + (.1 - media) * .7
    assert com[0] == pytest.approx((sozinha + .04) / 2) and com[1:] == pytest.approx([.9 * media + (.07 - media) * .7 ** k for k in (1, 2, 3)])


def test_dia_sem_boletim_de_uma_cidade_vale_o_desvio_das_outras(conta, serie_de_temperatura):
    serie_de_temperatura(lambda d: 25.0)
    antes, _ = cp._medida(pd.date_range("2026-12-01", "2026-12-10"))
    a = temperatura.HISTORIA
    tirar = {c.estacao for c in ajuste.cidades() if c.id in ("presidente-prudente", "campinas", "guarulhos")}
    from central.deposito import con
    with con() as c:
        t = c.execute(f"select * from read_parquet('{a.as_posix()}')").df()
    t.loc[~t["estacao"].isin(tirar) & (t["dia"] == "2026-12-05"), "media"] += 2
    gravar_tabela(t[~(t["estacao"].isin(tirar) & (t["dia"] == "2026-12-05"))], a)
    m, _ = cp._medida(pd.date_range("2026-12-01", "2026-12-10"))
    assert m[0, 4] == pytest.approx(27) and m[0, 3] == antes[0, 3] == 25  # três cidades de São Paulo faltam, e o SE/CO segue as que ficaram


# ---------------------------------------------------------------- a previsão

@pytest.fixture
def serie_de_temperatura(monkeypatch):
    """media(dia) em todas as cidades, com 5 °C para cima e 5 para baixo, da época da geração distribuída até a véspera."""
    monkeypatch.setattr(cp, "date", type("D", (date,), {"today": classmethod(lambda c: HOJE)}))

    def montar(media, fim=FIM):
        estacoes = sorted({c.estacao or c.id for c in ajuste.cidades()})
        dias = pd.date_range("2024-06-01", fim)
        v = np.array([media(d) for d in dias])
        t = pd.concat([pd.DataFrame({"dia": dias, "estacao": e, "media": v, "max": v + 5, "min": v - 5}) for e in estacoes])
        gravar_tabela(t, temperatura.HISTORIA)
        m = temperatura.medida()
        longo = pd.concat([pd.DataFrame({"data": m["media"].index, "dim": d, **{k: m[k][d].to_numpy() for k in ajuste.MEDIDAS}}) for d in ("SIN", *series.SUBSISTEMAS)])
        gravar_tabela(longo, series.arquivo("temperatura.medida"))

    return montar


def regra(dia, t):
    """Quanto a carga foge da base: 3% por °C acima de 24 e 10% a menos no domingo."""
    return (1 + .03 * max(t - 24, 0)) * (.9 if dia.weekday() == 6 else 1)


@pytest.fixture
def carga(conta, serie_de_temperatura, bruto):
    """Carga de regra conhecida, com a temperatura variando de 21 a 29 °C, e 28 °C previstos a partir de 02/01."""
    clima = lambda d: 25 + 4 * np.sin(d.day_of_year * 2.39996)  # nunca repete a mesma sequência

    def montar(oficial=FIM, api=None, programa=None, desde="2024-06-03"):
        serie_de_temperatura(clima)
        linhas = [(d, s, b * regra(d, clima(d))) for d in pd.date_range(desde, oficial) for s, b in BASE.items()]
        gravar_tabela(pd.DataFrame(linhas, columns=["data", "dim", "mwmed"]), series.arquivo("carga.diaria"))
        if api:
            dias = pd.date_range(HOJE - timedelta(days=60), HOJE + timedelta(days=1))
            t = pd.DataFrame([(d, s, programa(d, b * regra(d, clima(d))) if programa else np.nan, b * regra(d, clima(d)) * api if d.date() <= FIM else np.nan) for d in dias for s, b in BASE.items()], columns=["data", "dim", "programada", "verificada"])
            gravar_tabela(t, series.arquivo("carga.programada"))
        for r in (rodada_gefs, lambda q, m: rodada_ecmwf(q, lambda k, c: m(k))):
            r(HOJE, lambda k: 28 if HOJE + timedelta(days=k) >= date(2027, 1, 2) else 25)

    return montar


def esperada(dia, t):
    return sum(BASE.values()) * regra(dia, t)


def test_previsao_recupera_a_regra(carga):
    carga()
    r = cp.resumo()
    json.dumps(r, allow_nan=False)
    s = dict(zip(r["dias"], r["locais"]["SIN"]["centro"]))
    for dia, t in ((date(2027, 1, 5), 28), (date(2027, 1, 8), 28), (date(2027, 1, 10), 28)):  # terça, sexta e domingo
        assert s[dia.isoformat()] == pytest.approx(esperada(dia, t), rel=.02), dia
    assert r["medido_ate"] == r["oficial_ate"] == "2026-12-26" and r["programados"] == [] and s["2026-12-26"] is None
    assert r["por_grau"]["SIN"] == pytest.approx(.03 * sum(BASE.values()), rel=.35) and sum(r["por_grau"][x] for x in BASE) == pytest.approx(r["por_grau"]["SIN"], abs=3)
    w = next(x for x in r["semanas"] if x["inicio"] == "2027-01-02")["valores"]["SIN"]
    assert w["centro"] - w["normal"] == pytest.approx(.09 * sum(BASE.values()), rel=.25) and w["p10"] < w["centro"] < w["p90"] and w["gefs"] == pytest.approx(w["ecmwf"], rel=.001)
    f = {x["tema"]: x["texto"] for x in r["fatos"]}
    assert f["Carga em 15 dias"].startswith("Na semana operativa de 02/01 a 08/01, a carga do SIN deve ficar em ") and f["Peso da temperatura"].startswith("Na mesma semana, a temperatura prevista soma ")
    assert cp.destaque() == {"tema": "Carga em 15 dias", "texto": f["Carga em 15 dias"]}
    assert r["mes"]["fecha"] and r["mes"]["medidos"] == 26 and f["O mês"].startswith("Dezembro deve fechar em ")
    e = r["erro"]
    assert e["origens"] >= 100 and all(a < b for a, b in zip(e["valores"]["SIN"]["previsao"][:3], e["valores"]["SIN"]["semana"][:3])) and e["valores"]["SIN"]["programa"] == [None] * 5


def test_verificada_da_api_completa_os_dias_que_faltam_no_nivel_da_diaria(carga):
    """A série diária parou em 23/12, e a API mede 2% a mais do que ela em todo dia."""
    carga(oficial=date(2026, 12, 23), api=1.02)
    b = cp._Base()
    assert (str(b.oficial.date()), str(b.dias[-1].date())) == ("2026-12-23", "2026-12-26")
    assert b.carga[-1].sum() == pytest.approx(esperada(date(2026, 12, 26), 25 + 4 * np.sin(pd.Timestamp("2026-12-26").day_of_year * 2.39996)), rel=1e-6) and b.provisoria.max() < 1e-9


def test_programa_do_ons_divide_o_primeiro_dia_com_a_regressao(carga):
    carga(api=1.0, programa=lambda d, x: x * (1.2 if d.date() == HOJE else 1.0))
    r = cp.resumo()
    k = r["dias"].index(HOJE.isoformat())
    assert r["programados"] == ["2026-12-27", "2026-12-28"]
    sem = esperada(HOJE, 25)
    assert r["locais"]["SIN"]["centro"][k] > 1.06 * sem  # o programa pede 20% a mais; a previsão vai até o meio do caminho
    assert r["erro"]["valores"]["SIN"]["programa"][0] is not None and r["erro"]["valores"]["SIN"]["programa"][1] is None


def test_na_regua_do_programa(carga):
    """O ONS vem programando 4% a menos do que se mede: a mesma previsão, 4% menor. É a que entra na carga líquida."""
    carga(api=1.0, programa=lambda d, x: x * .96)
    t, r = cp.na_regua_do_programa(), cp.resumo()
    centro = dict(zip(r["dias"], r["locais"]["SIN"]["centro"]))
    assert list(t.columns) == list(series.SUBSISTEMAS) and str(t.index[0].date()) == "2026-12-27"  # do dia seguinte ao último medido em diante
    for dia in ("2026-12-29", "2027-01-05"):
        assert t.sum(axis=1)[dia] == pytest.approx(.96 * centro[dia], rel=1e-3)


def test_simulada_diz_o_que_se_diria_em_cada_dia(carga):
    carga(api=1.0, programa=lambda d, x: x * .96)
    quais = pd.DatetimeIndex(["2026-11-20", "2026-11-25", "2026-12-24"])
    t = cp.simulada(quais)
    assert list(t.index) == list(quais[:2])  # a terceira não tem 14 dias medidos pela frente
    dias = [[o + pd.Timedelta(days=k) for k in range(t.shape[1])] for o in t.index]
    certo = np.array([[.96 * esperada(d, 25 + 4 * np.sin(d.day_of_year * 2.39996)) for d in l] for l in dias])
    assert np.abs(t.to_numpy() / certo - 1).mean() < .04  # erra o que a temperatura prevista costuma errar


def test_sem_historia_ou_sem_previsao_a_pagina_avisa(carga):
    with pytest.raises(FileNotFoundError, match="Ainda sem dados"):
        cp.resumo()
    assert cp.destaque() is None
    carga(desde="2026-06-01")
    with pytest.raises(FileNotFoundError, match="mais de um ano"):
        cp.resumo()
    assert cp.destaque() is None


def test_um_modelo_so_e_rodada_velha(carga):
    carga()
    for a in (temperatura.fonte.pasta("ecmwf")).iterdir():
        a.unlink()
    r = cp.resumo()
    assert list(r["rodadas"]) == ["gefs"] and "ecmwf" not in r["locais"]["SIN"]


def test_carga_do_pmo_so_onde_se_compara(bruto):
    bruto("pmo", """select '2026-12' pmo, date '2026-12-01' mes, q dim, v variavel, 100.0 media from (values ('SE'), ('S'), ('NE'), ('N'), ('SIN')) s(q), (values ('MERL'), ('GUNS'), ('CMO')) w(v)""")
    assert cp._carga_do_pmo(pd.Period("2026-12", "M")) == {"S": 200, "NE": 200, "N": 200} and cp._carga_do_pmo(pd.Period("2027-01", "M")) == {}
