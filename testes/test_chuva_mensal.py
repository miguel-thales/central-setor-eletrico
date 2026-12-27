"""Chuva de cada mês: a emenda das duas fontes, os mapas, a tabela por bacia e a chegada dos meses novos."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from central import chuva_mensal, config, grades, series
from central.deposito import anotar, manifesto
from central.fontes import chuva
from chuva_falsa import N, Nuvem, arquivo_chirps, guardar_mes, historico

LAT, LON = grades.DIARIA[0] + 0.5 * (np.arange(N) // 99), grades.DIARIA[3] + 0.5 * (np.arange(N) % 99)
CINCO = lambda mes: 5 * mes.days_in_month
HOJE = date(2026, 3, 20)


# ---------------------------------------------------------------- uma série só, desde 1950

def test_antes_de_1981_a_outra_fonte_vem_no_nivel_do_chirps():
    """3 mm por dia onde a média dela é 2 e a do CHIRPS é 4: a razão entre as médias, com o piso somado às duas."""
    historico(lambda mes: 4 * mes.days_in_month, precl=3, precl_normal=2)
    c = chuva_mensal.abrir()
    assert (str(c.meses[0]), str(c.meses[-1]), len(c.meses)) == ("1950-01", "2025-12", 912) and c.preliminares == ()
    por_dia = pd.Series(c.mm[:, 4000] / grades.dias(c.meses), index=c.meses)
    assert por_dia[:"1980-12"].to_numpy() == pytest.approx(3 * (4 + 0.3) / (2 + 0.3), rel=1e-4) and por_dia["1981-01":].to_numpy() == pytest.approx(4)
    np.testing.assert_allclose(c.normal, 4)


def test_onde_nao_chove_a_emenda_nao_explode():
    historico(lambda mes: 0, precl=0.5, precl_normal=0)
    assert chuva_mensal.abrir().mm[0, 0] == pytest.approx(0.5 * 31)


def test_meses_novos_entram_depois_do_historico():
    historico(CINCO)
    guardar_mes("2025-12", 999)  # o histórico já tem este mês: vale o dele
    guardar_mes("2026-01", 200)
    guardar_mes("2026-03", 300, definitivo=False)
    c = chuva_mensal.abrir()
    assert [str(p) for p in c.meses[-4:]] == ["2025-12", "2026-01", "2026-02", "2026-03"] and c.preliminares == ("2026-03",)
    assert c.mm[[-4, -3, -1], 0].tolist() == [155, 200, 300] and np.isnan(c.mm[-2]).all()  # fevereiro não veio: fica em branco
    guardar_mes("2026-03", 310)
    assert chuva_mensal.abrir().preliminares == () and chuva_mensal.abrir().mm[-1, 0] == 310


# ---------------------------------------------------------------- mapas

def test_diferenca_em_celulas_maiores():
    """Blocos de três por três. Num plano inclinado, a média do bloco é o valor no centro dele: grade fora do lugar aparece."""
    historico(CINCO)
    mm = 28 * (5 + 0.05 * LAT - 0.02 * (LON - 300))
    mm[(LAT < -34.8) & (LON < 279.3)] = np.nan          # o bloco do canto é mar
    mm[(LAT < -34.8) & (LON > 279.3) & (LON < 280.3)] = np.nan  # do vizinho falta mais da metade
    guardar_mes("2026-02", mm)
    c = chuva_mensal.abrir().diferenca("2026-01", 3)
    assert c.grade == (-35.5, 1.5, 29, 278.5, 1.5, 33) and [str(p) for p in c.meses] == ["2026-01", "2026-02"]
    assert np.isnan(c.v[0]).all() and not {0, 1} & set(c.celulas) and len(c.celulas) == 29 * 33 - 2
    np.testing.assert_allclose(c.v[1], 0.05 * c.lat - 0.02 * (c.lon - 300), atol=c.q)


def test_diferenca_na_grade_fina():
    historico(CINCO)
    guardar_mes("2026-01", np.where(LON > 300, 31 * 7, 31 * 4))
    c = chuva_mensal.abrir().diferenca("2025-12")
    assert c.grade == grades.DIARIA and len(c.celulas) == N and (c.v[0] == 0).all()
    np.testing.assert_allclose(c.v[1], np.where(c.lon > 300, 2, -1), atol=c.q)


# ---------------------------------------------------------------- por bacia

def test_tabela_por_bacia_so_se_refaz_quando_algo_muda():
    historico(CINCO)
    guardar_mes("2026-02", np.where(LAT < -20, 280, 70))
    assert chuva_mensal.derivar() == {}
    series.construir()
    t = series.ler("chuva.bacia", "JACUI")
    assert t.loc["2026-02-01"].tolist() == pytest.approx([280, 140]) and t.loc["2025-12-01"].tolist() == pytest.approx([155, 155])
    assert len(t) == 913  # janeiro não veio: não vira zero
    assert series.ler("chuva.bacia", "XINGU").loc["2026-02-01", "mm"] == pytest.approx(70)
    feito = chuva_mensal.pasta() / "bacias.parquet"
    antes = feito.stat().st_mtime_ns
    assert chuva_mensal.derivar() == {} and feito.stat().st_mtime_ns == antes
    guardar_mes("2026-01", 100)
    assert chuva_mensal.derivar() == {} and feito.stat().st_mtime_ns > antes


def test_problema_no_historico_avisa_e_nao_derruba():
    assert chuva_mensal.derivar()["chuva_mensal"].startswith("FileNotFoundError")
    historico(CINCO)
    assert chuva_mensal.derivar() == {}  # não ficou marcado como feito


# ---------------------------------------------------------------- de onde vem

@pytest.mark.parametrize("grade, imagem", [(chuva._LATINA, False), (chuva._MUNDO, True)], ids=["definitivo", "preliminar"])
def test_arquivo_fica_de_pe_na_grade(grade, imagem):
    """Os dois começam pelo norte. Um valor que depende da posição mostra se ficou de cabeça para baixo ou deslocado."""
    v = chuva.ler_chirps(arquivo_chirps(lambda lat, lon: np.where(lat < -35, -9999, 200 + lat + lon / 10), grade, imagem), grade)
    dentro = (LAT > -34.8) & (LON < 325.8)  # onde o arquivo definitivo acaba, já no mar
    np.testing.assert_allclose(v[dentro], (200 + LAT + LON / 10)[dentro], atol=0.01)
    assert np.isnan(v[LAT < -35.2]).all()


@pytest.fixture
def nuvem(monkeypatch):
    """Em 20/03/2026: janeiro já é definitivo, fevereiro só tem o preliminar."""
    historico(CINCO)
    n = Nuvem().ligar(monkeypatch, HOJE)
    n.chirps("2026-01", 100)
    n.chirps("2026-02", 200, preliminar=True)
    return n


def guardado(mes: str) -> tuple[float, bool]:
    with np.load(chuva_mensal.pasta() / f"{mes}.npz") as z:
        return float(np.nanmax(z["mm"])), bool(z["definitivo"])


def test_preliminar_vale_ate_sair_o_definitivo(nuvem):
    r = chuva.mensal()
    assert sorted(r.novos) == ["chuva_mensal/2026-01.npz", "chuva_mensal/2026-02.npz"] and not r.falhas  # março ainda não acabou
    assert guardado("2026-01") == (100, True) and guardado("2026-02") == (200, False) and chuva_mensal.abrir().preliminares == ("2026-02",)
    nuvem.pedidos.clear()
    r = chuva.mensal()
    assert (r.novos, r.iguais, r.falhas) == ([], 2, []) and nuvem.pedidos == [chuva.DEFINITIVO.format(pd.Timestamp("2026-02"))]  # um pedido só: o definitivo já saiu?
    nuvem.chirps("2026-02", 210)
    assert chuva.mensal().novos == ["chuva_mensal/2026-02.npz"] and guardado("2026-02") == (210, True) and chuva_mensal.abrir().preliminares == ()
    nuvem.pedidos.clear()
    assert chuva.mensal().iguais == 2 and not nuvem.pedidos  # os dois são definitivos e foram conferidos há pouco


def test_definitivo_e_conferido_de_tempos_em_tempos(nuvem):
    nuvem.chirps("2026-02", 210)
    chuva.mensal()
    velho = (datetime.now() - timedelta(days=config.CFG["atualizacao"]["revisar_historico_dias"], minutes=1)).isoformat(timespec="seconds")
    anotar({k: v | {"conferido": velho} for k, v in manifesto().items()})
    nuvem.chirps("2026-01", 120)  # a universidade refez janeiro
    r = chuva.mensal()
    assert r.novos == ["chuva_mensal/2026-01.npz"] and r.iguais == 1 and guardado("2026-01") == (120, True) and guardado("2026-02") == (210, True)
    nuvem.pedidos.clear()
    assert chuva.mensal().iguais == 2 and not nuvem.pedidos  # o que não mudou também ficou conferido


def test_preliminar_nao_apaga_o_definitivo(nuvem):
    nuvem.chirps("2026-02", 210)
    chuva.mensal()
    velho = (datetime.now() - timedelta(days=60)).isoformat(timespec="seconds")
    anotar({k: v | {"conferido": velho} for k, v in manifesto().items()})
    nuvem.arquivos = {u: v for u, v in nuvem.arquivos.items() if "/prelim/" in u}  # o portal tirou os definitivos do ar
    r = chuva.mensal()
    assert (r.novos, r.falhas) == ([], []) and guardado("2026-02") == (210, True)


def test_mes_que_ainda_nao_saiu_nao_e_falha(nuvem):
    nuvem.arquivos.clear()
    r = chuva.mensal()
    assert (r.novos, r.falhas, r.iguais) == ([], [], 2) and not chuva_mensal._guardados()


def test_arquivo_ruim_nao_entra(nuvem):
    nuvem.chirps("2026-01", 9999)
    nuvem.arquivos[chuva.PRELIMINAR.format(pd.Timestamp("2026-02"))] = b"<html>em manutencao</html>"
    r = chuva.mensal()
    assert r.novos == [] and dict(r.falhas)["mês 01/2026"] == "a chuva do mês não faz sentido" and "mês 02/2026" in dict(r.falhas) and not chuva_mensal._guardados()


def test_portal_fora_do_ar_guarda_o_que_tinha(nuvem):
    chuva.mensal()
    nuvem.erros["https://data.chc"] = 503
    r = chuva.mensal()
    assert r.novos == [] and [c for c, _ in r.falhas] == ["mês 02/2026"] and guardado("2026-02") == (200, False)


# ---------------------------------------------------------------- o que acompanha a central

def test_historico_que_acompanha_a_central(monkeypatch):
    monkeypatch.setattr(chuva_mensal, "ARQUIVO", config.RAIZ / "referencias" / "chuva_mensal.npz")
    c = chuva_mensal.abrir()
    dentro = grades.pesos_diaria().any(axis=0)
    assert np.isfinite(c.mm[:, dentro]).all() and np.nanmin(c.mm) == 0 and np.nanmax(c.mm) < 2500 and str(c.meses[0]) == "1950-01" and c.meses[-1] >= pd.Period("2025-12")
    b = dict(zip(grades.BACIAS, grades.media_bacias(c.normal).T))
    assert b["PARANAIBA"][0] > 6 and b["PARANAIBA"][6] < 0.7 and b["JACUI"].min() > 3  # janeiro molhado e julho seco; no Sul chove o ano todo
    normal = grades.media_bacias(c.normal)[c.meses.month - 1] * grades.dias(c.meses)[:, None]
    choveu = lambda de, ate: 100 * grades.media_bacias(c.mm)[(c.meses.year >= de) & (c.meses.year <= ate)].sum(axis=0) / normal[(c.meses.year >= de) & (c.meses.year <= ate)].sum(axis=0)
    assert (abs(choveu(1971, 1980) - choveu(1981, 1990)) < 10).all() and (abs(choveu(1951, 1980) - 100) < 10).all()  # a emenda não deixa degrau
