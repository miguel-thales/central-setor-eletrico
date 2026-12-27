"""Arquivos da NOAA: trechos reais de cada formato, e arquivo estranho nunca troca o que já está guardado."""
import dataclasses
from types import SimpleNamespace

import pytest

from central import config, series
from central.deposito import manifesto
from central.fontes import clima
from central.rede import FalhaRede

RONI = "SEAS   YR  ANOM\r\nDJF  1950 -1.19\r\nNDJ  1950 -0.70\r\nSON  2026  2.15\r\n"
ONI = " SEAS  YR   TOTAL   ANOM\n  DJF 1950  25.01  -1.32\n  SON 2026  29.44   2.73\n"
SEMANAL = """ Weekly SST data starts week centered on 2Sept1981\r
\r
                Nino1+2      Nino3        Nino34        Nino4\r
 Week          SST SSTA     SST SSTA     SST SSTA     SST SSTA\r
 02SEP1981     20.6-0.1     24.8-0.1     26.5-0.2     28.3-0.3\r
 16DEC2026     28.8 6.0     30.1 4.9     30.2 3.6     29.9 1.4\r
"""
SEMANAL_REL = """Weekly Relative SST data starts week centered on 9Sept1981

                Nino1+2      Nino3      Nino34     Nino4
 Week             SSTA       SSTA       SSTA       SSTA
 16DEC2026         5.3        4.1        2.6        0.0
"""
MENSAL = """YR MON  NINO1+2   ANOM   NINO3    ANOM   NINO4    ANOM NINO3.4    ANOM\r
2026  11   27.30    5.68   29.61    4.41   30.04    1.36   30.02    3.20\r
"""
MENSAL_REL = """YEAR  MON  rNINO1+2   rNINO3   rNINO4  rNINO3.4
1981    9     -0.29    -0.10    -0.11     -0.08
2026   11      4.97     3.69     0.14      2.29
"""
_CHEIO = "".join(f"{v:6.1f}" for v in (2.5, 1.5, -0.2, -0.5, -1.1, 0.3, -1.7, -0.4, -1.8, -1.6, -1.3, -1.2))
SOI = f"""(STAND TAHITI - STAND DARWIN)  SEA LEVEL PRESS
                        ANOMALY
YEAR   JAN   FEB   MAR   APR   MAY   JUN   JUL   AUG   SEP   OCT   NOV   DEC
1951{_CHEIO}
            STANDARDIZED    DATA
YEAR   JAN   FEB   MAR   APR   MAY   JUN   JUL   AUG   SEP   OCT   NOV   DEC
2026   1.0   0.9   0.1   0.0  -0.5  -0.8  -1.0  -1.2  -1.3  -1.1  -1.1-999.9
2027-999.9-999.9-999.9-999.9-999.9-999.9-999.9-999.9-999.9-999.9-999.9-999.9
"""
PDO = """ ERSST PDO Index:\r
Year  Jan   Feb   Mar   Apr   May   Jun   Jul   Aug   Sep   Oct   Nov   Dec\r
2026 -1.24 -1.00 -1.42 -1.62 -1.68 -1.72 -2.16 -1.88 -1.52 -2.23 -1.55 99.99\r
"""
TNA = """  1948         2026\r
 1948    -0.08   -0.18    0.10   -0.28   -0.27   -0.13   -0.34   -0.53   -0.60   -0.52   -0.23   -0.29\r
 2026     0.31    0.40    0.52    0.55    0.61    0.70    0.75    0.80    0.82    0.69  -99.99  -99.99\r
  -99.99\r
 SST Anom 5.5N-23.5N; 15W-57.5W\r
  Using HadISST1.1: Climo 1991-2020\r
  https://psl.noaa.gov/data/timeseries/month/\r
"""
AAO = " 1979    1    0.2088\r\n 2026   10    0.3619\r\n 2026   11    0.9945\r\n"


def test_trimestre_movel_vai_para_o_mes_central():
    assert clima.trimestral(RONI) == [("1950-01-01", -1.19), ("1950-12-01", -0.70), ("2026-10-01", 2.15)]
    assert clima.trimestral(ONI)[-1] == ("2026-10-01", 2.73)  # a anomalia, não a temperatura


def test_regioes_nino_seguem_o_cabecalho():
    """O arquivo mensal traz Niño 4 antes de Niño 3.4; o semanal, depois."""
    s = {(d, r): v for d, r, *v in clima.nino(SEMANAL)}
    assert s["1981-09-02", "Niño 1+2"] == [20.6, -0.1] and s["2026-12-16", "Niño 3.4"] == [30.2, 3.6] and len(s) == 8
    m = {r: v for d, r, *v in clima.nino(MENSAL)}
    assert m == {"Niño 1+2": [27.30, 5.68], "Niño 3": [29.61, 4.41], "Niño 4": [30.04, 1.36], "Niño 3.4": [30.02, 3.20]}
    assert {r: v for d, r, v in clima.nino(MENSAL_REL) if d == "2026-11-01"} == {"Niño 1+2": 4.97, "Niño 3": 3.69, "Niño 4": 0.14, "Niño 3.4": 2.29}
    assert {r: v for _, r, v in clima.nino(SEMANAL_REL)} == {"Niño 1+2": 5.3, "Niño 3": 4.1, "Niño 3.4": 2.6, "Niño 4": 0.0}


def test_mes_sem_dado_nao_vira_valor():
    s = clima.soi(SOI)  # só o bloco padronizado, e o ano de 2027 vem inteiro sem dado
    assert s[0] == ("2026-01-01", 1.0) and s[-1] == ("2026-11-01", -1.1) and len(s) == 11
    assert clima.anual(PDO)[-1] == ("2026-11-01", -1.55) and len(clima.anual(PDO)) == 11
    t = clima.anual(TNA)
    assert t[0] == ("1948-01-01", -0.08) and t[-1] == ("2026-10-01", 0.69) and len(t) == 22
    assert clima.mensal(AAO) == [("1979-01-01", 0.2088), ("2026-10-01", 0.3619), ("2026-11-01", 0.9945)]


# ---- atualização

TEXTOS = {"roni": RONI, "oni": ONI, "nino_mensal": MENSAL, "nino_mensal_rel": MENSAL_REL, "nino_semanal": SEMANAL, "nino_semanal_rel": SEMANAL_REL,
          "soi": SOI, "aao": AAO, "pdo": PDO, "tna": TNA, "tsa": TNA}


@pytest.fixture
def noaa(monkeypatch):
    """Respostas da NOAA por chave; exceção no lugar do texto simula falha."""
    respostas = dict(TEXTOS)
    por_url = {a.url: a.chave for a in clima.ARQUIVOS}

    class Falso:
        politica = SimpleNamespace(paralelo=2)

        def __init__(self, fonte):
            assert fonte == "noaa"

        def pedir(self, url):
            r = respostas[por_url[url]]
            if isinstance(r, Exception):
                raise r
            return SimpleNamespace(content=r.encode(), text=r, headers={"Last-Modified": "hoje"})

    monkeypatch.setattr(clima, "Cliente", Falso)
    monkeypatch.setattr(clima, "ARQUIVOS", [dataclasses.replace(a, minimo=1) for a in clima.ARQUIVOS])
    return respostas


def test_baixa_uma_vez_e_depois_so_o_que_mudou(noaa):
    assert set(noaa) == {a.chave for a in clima.ARQUIVOS}
    r = clima.atualizar()
    assert (len(r.novos), r.iguais, r.falhas) == (11, 0, [])
    r = clima.atualizar()
    assert (len(r.novos), r.iguais) == (0, 11)
    noaa["roni"] = RONI + "OND  2026  2.20\r\n"
    assert clima.atualizar().novos == ["roni/atual.parquet"]
    erros = series.construir()
    assert not {s.id for s in series.SERIES if s.fonte == "NOAA" and s.id.startswith("clima.")} & set(erros)
    assert series.ler("clima.roni", "Niño 3.4")["anomalia"].iloc[-1] == 2.20


@pytest.mark.parametrize("ruim, trecho", [
    ("<html>Service unavailable</html>", "mudou de formato"), ("SEAS YR ANOM\nSON 2026 27.0\n", "valor impossível"), ("SEAS YR ANOM\nJJA 2026 1.36\n", "termina antes"),
    (FalhaRede("NOAA: HTTP 503"), "503")])
def test_arquivo_estranho_nao_troca_o_guardado(noaa, ruim, trecho):
    clima.atualizar()
    antes = manifesto()["roni/atual.parquet"]
    noaa["roni"] = ruim
    r = clima.atualizar()
    assert [f[0] for f in r.falhas] == ["roni"] and trecho in r.falhas[0][1] and r.iguais == 10  # as outras seguem
    assert manifesto()["roni/atual.parquet"] == antes
    series.construir()
    assert series.ler("clima.roni", "Niño 3.4")["anomalia"].iloc[-1] == 2.15


def test_minimo_de_linhas_de_verdade():
    """Sem afrouxar os mínimos, um trecho curto é recusado em todos os arquivos."""
    for a in clima.ARQUIVOS:
        with pytest.raises(FalhaRede, match="mudou de formato"):
            clima._guardar(a, TEXTOS[a.chave], "NOAA")
        assert not (config.BRUTO / a.chave / "atual.parquet").exists()
