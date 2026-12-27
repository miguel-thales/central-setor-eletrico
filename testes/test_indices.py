"""Página Clima: cada episódio com a ENA dos meses certos, relação que só vale quando passa do acaso e textos."""
import statistics

import numpy as np
import pandas as pd
import pytest

from central import historico, indices, series
from central.deposito import gravar

DIMS = ("SE", "S", "NE", "N")


def montar(bruto, ate: str, conta, roni: dict[str, float], nino3: dict[str, float] | None = None):
    """ENA com uma linha por mês, no último dia (o mês de `ate` para no próprio dia), e índices mensais."""
    fim, ena = pd.Timestamp(ate), {}
    for p in pd.period_range("1970-01", fim, freq="M"):
        for d in DIMS:
            ena[d, p.year, p.month] = float(conta(d, p.year, p.month))
    dia = lambda a, m: min(pd.Period(year=a, month=m, freq="M").end_time.normalize(), fim).date()
    linhas = lambda vale: ", ".join(f"(date '{dia(a, m)}', '{d}', {v})" for (d, a, m), v in ena.items() if vale(a))
    gravar(f"select *, 100.0 mlt from (values {linhas(lambda a: a < 2000)}) t(data, dim, mwmed)", historico.ARQUIVO)
    bruto("ena_sub", f"""select data ena_data, dim id_subsistema, v ena_bruta_regiao_mwmed, v ena_bruta_regiao_percentualmlt, v ena_armazenavel_regiao_mwmed,
                                v ena_armazenavel_regiao_percentualmlt from (values {linhas(lambda a: a >= 2000)}) t(data, dim, v)""")
    mes = lambda s: ", ".join(f"(date '{k}-01', {v})" for k, v in s.items())
    bruto("roni", f"select * from (values {mes(roni)}) t(data, anomalia)")
    if nino3:  # as regiões Niño da NOAA, para o quadro, e as do monitor, que recuam mais e entram na relação
        bruto("monitor", f"select data, id, v valor from (values {mes(nino3)}) t(data, v), (values ('n3'), ('n3_rel')) i(id)")
        bruto("nino_mensal", f"select data, 'Niño 3' dim, 25.0 tsm, v anomalia from (values {mes(nino3)}) t(data, v)")
        bruto("nino_mensal_rel", f"select data, 'Niño 3' dim, v relativa from (values {mes(nino3)}) t(data, v)")
    erros = series.construir()
    assert not {"ena.longa", "clima.roni"} & set(erros), erros
    return ena


def episodios(anos: dict[int, float], ate: str, desde="1950-01") -> dict[str, float]:
    """RONI quase neutro, com pico em dezembro nos anos dados, crescendo e caindo 0,2 por mês."""
    s = {str(p): 0.1 for p in pd.period_range(desde, ate, freq="M")}
    for ano, pico in anos.items():
        for k in range(-5, 6):
            p = str(pd.Period(f"{ano}-12", "M") + k)
            if p in s:
                s[p] = round(pico - np.sign(pico) * 0.2 * abs(k), 2)
    return s


def tres(ena, d, a, m):
    """ENA dos três meses que começam em m/a, em % da MLT (a MLT do teste é sempre 100)."""
    dims = DIMS if d == "SIN" else (d,)
    return pytest.approx(statistics.mean(ena[q, a + (m - 1 + k) // 12, (m - 1 + k) % 12 + 1] for k in range(3) for q in dims), abs=0.001)


def test_episodios_de_el_nino_em_dezembro(bruto):
    # 2004 fica em 0,9 e não entra; 1986 bate em 1,0 e entra; 1965 é anterior à ENA.
    picos = {1965: 1.8, 1972: 1.7, 1982: 2.1, 1986: 1.0, 1991: 1.6, 1997: 2.4, 2004: 0.9, 2015: 2.3, 1988: -1.7, 2026: 2.6}
    ena = montar(bruto, "2026-12-25", lambda d, a, m: 100 + 3 * (a % 11) + m + 20 * DIMS.index(d) + (90 if d == "S" and m <= 3 and a - 1 in picos else 0), episodios(picos, "2026-10"))
    r = indices.resumo()
    e = r["episodios"]
    assert (r["referencia"], e["tipo"], e["atual"], e["antes"], e["depois"]) == ("2026-12-25", "El Niño", 2026, "set a nov", "jan a mar")
    linhas = {l["ano"]: l for l in e["linhas"]}
    assert list(linhas) == [1965, 1972, 1982, 1986, 1991, 1997, 2015, 2026]
    assert (linhas[1997]["pico"], linhas[1997]["mes_pico"]) == (2.4, "1997-12-01") and (linhas[2026]["pico"], linhas[2026]["mes_pico"]) == (2.2, "2026-10-01")
    assert linhas[1997]["roni"][11] == 2.4 and linhas[1997]["roni"][13] == 2.0 and linhas[2026]["roni"][10:] == [None] * 8
    for d in ("SIN", *DIMS):
        assert (linhas[1997]["antes"][d], linhas[1997]["depois"][d]) == (tres(ena, d, 1997, 9), tres(ena, d, 1998, 1))
        assert (linhas[2026]["antes"][d], linhas[2026]["depois"][d]) == (tres(ena, d, 2026, 9), None)
        jan_mar = {a: tres(ena, d, a, 1).expected for a in range(1970, 2027)}
        assert e["mediana"]["depois"][d] == pytest.approx(statistics.median(jan_mar[a + 1] for a in (1972, 1982, 1986, 1991, 1997, 2015)), abs=0.001)
        assert e["todos"]["depois"][d] == pytest.approx(statistics.median(jan_mar.values()), abs=0.001)
    assert linhas[1965]["depois"]["S"] is None
    fatos = {f["tema"]: f["texto"] for f in r["fatos"]}
    # Em outubro de 1997 o índice do teste valia 2,0.
    assert fatos["Pacífico"] == "RONI em +2,20 °C de set a nov: El Niño muito forte, o maior valor para a época desde 1950. Está há 4 trimestres móveis seguidos acima de +0,5."
    assert fatos["Episódios"].startswith("Mediana da ENA de jan a mar nos 6 casos de El Niño moderado ou mais forte desde 1970: SE/CO ")
    assert set(fatos) == {"Pacífico", "Relação", "Episódios"}  # sem os outros índices, a página diz só o que sabe
    assert [l["nome"] for l in r["relacoes"]["linhas"]] == ["ENA do mês", "RONI"] and "o RONI não se distingue do acaso" in fatos["Relação"]


def test_episodios_de_la_nina_em_fevereiro(bruto):
    """Em fevereiro, o episódio atual é o que cresceu no ano anterior."""
    picos = {1973: -1.8, 1975: -1.5, 1988: -1.7, 1998: -1.4, 2010: -1.5, 2015: 2.3, 2025: -1.2}
    ena = montar(bruto, "2026-02-20", lambda d, a, m: 80 + 5 * (a % 7) + 2 * m + 10 * DIMS.index(d), episodios(picos, "2025-12"))
    r = indices.resumo()
    e = r["episodios"]
    assert (e["tipo"], e["atual"], e["antes"], e["depois"]) == ("La Niña", 2025, "nov a jan", "mar a mai")
    linhas = {l["ano"]: l for l in e["linhas"]}
    assert list(linhas) == [1973, 1975, 1988, 1998, 2010, 2025] and linhas[1988]["pico"] == -1.7
    for d in ("SIN", *DIMS):
        assert (linhas[1988]["antes"][d], linhas[1988]["depois"][d]) == (tres(ena, d, 1988, 11), tres(ena, d, 1989, 3))
        assert (linhas[2025]["antes"][d], linhas[2025]["depois"][d]) == (tres(ena, d, 2025, 11), None)
    fatos = {f["tema"]: f["texto"] for f in r["fatos"]}
    assert "La Niña moderada" in fatos["Pacífico"] and "abaixo de −0,5" in fatos["Pacífico"]
    assert "nos 5 casos de La Niña moderada ou mais forte" in fatos["Episódios"]


def test_relacao_so_aparece_quando_passa_do_acaso(bruto):
    """No teste, o Niño 3 de novembro empurra a ENA do Sul para cima e a do Norte para baixo; SE/CO e Nordeste são sorteio."""
    rng = np.random.default_rng(3)
    nino3 = {str(p): round(float(rng.normal()), 2) for p in pd.period_range("1981-09", "2026-11", freq="M")}
    sinal = {"S": 0.35, "N": -0.35}
    ena = montar(bruto, "2026-12-25", lambda d, a, m: round(100 * np.exp(0.15 * rng.normal() + (sinal.get(d, 0) * nino3.get(f"{a - 1}-11", 0) if m <= 3 else 0)), 2),
                 episodios({1997: 2.4}, "2026-10"), nino3)
    r = indices.resumo()
    rel = r["relacoes"]
    # O ONI repete o RONI, e as regiões Niño entram pela série mais longa: a mesma coisa duas vezes contaria dobrado.
    assert rel["mes"] == 12 and [l["id"] for l in rel["linhas"]] == ["ena", "roni", "n3"] and [i["id"] for i in r["indices"]] == ["roni", "nino3"]
    i = 2
    celula = {d: rel["dims"][d][i][11] for d in DIMS}
    assert celula["S"]["firme"] and celula["S"]["r"] > 0.6 and celula["N"]["firme"] and celula["N"]["r"] < -0.6
    assert not celula["SE"]["passa"] and not celula["NE"]["passa"]
    # O mesmo número pela fórmula da correlação parcial: índice de novembro e ENA de jan a mar, sem a tendência dos anos.
    anos = [a for a in range(1981, 2026)]
    x, y, t = [nino3[f"{a}-11"] for a in anos], [statistics.mean(ena["S", a + 1, m] for m in (1, 2, 3)) for a in anos], anos
    c = lambda a, b: float(np.corrcoef(a, b)[0, 1])
    parcial = (c(x, y) - c(x, t) * c(y, t)) / ((1 - c(x, t) ** 2) * (1 - c(y, t) ** 2)) ** 0.5
    assert celula["S"]["anos"] == 45 and celula["S"]["r"] == pytest.approx(parcial, abs=0.0051)
    texto = {f["tema"]: f["texto"] for f in r["fatos"]}["Relação"]
    assert f"no Sul, com Niño 3 (+{celula['S']['r']:.2f}".replace(".", ",") in texto and "no Norte, com Niño 3 (−0," in texto
    assert "No SE/CO e no Nordeste, nenhum dos 2 índices se distingue do acaso." in texto
    celulas = [c for l in rel["dims"].values() for linha in l[1:] for c in linha if c]
    assert rel["contagem"] == {"celulas": len(celulas), "passam": sum(c["passa"] for c in celulas), "firmes": sum(c["firme"] for c in celulas)} and rel["contagem"]["firmes"] < rel["contagem"]["passam"]


@pytest.mark.parametrize("n, r", [(20, 0.456), (33, 0.349), (57, 0.263), (103, 0.195)])
def test_limite_da_correlacao(n, r):
    """Tabela de correlação crítica a 5%, com n - 3 graus de liberdade: 17, 30, 54 e 100."""
    assert indices._limite(n) == pytest.approx(r, abs=0.0006)


def test_poucos_anos_ou_indice_parado_nao_viram_relacao():
    x = np.arange(19.0)
    assert indices._relacao(x, x) is None
    assert indices._relacao(np.full(40, 0.1), np.arange(40.0) ** 2) is None


def test_controle_de_falsas_descobertas():
    """Exemplo clássico de Benjamini e Hochberg, com 10% de falsas aceitas: o quinto passa e leva junto o terceiro e o quarto."""
    p = [0.216, 0.041, 0.001, 0.074, 0.008, 0.039, 0.205, 0.042, 0.061, 0.212]
    celulas = [{"p": v, "passa": True} for v in p]
    indices._marcar_firmes(celulas)
    assert [v for v, c in zip(p, celulas) if c["firme"]] == [0.041, 0.001, 0.008, 0.039, 0.042] and "p" not in celulas[0]
    sorteio = [{"p": (k + 1) / 101, "passa": k < 5} for k in range(100)]  # cem testes sem nada por trás: cinco passam do limite e nenhum fica
    indices._marcar_firmes(sorteio)
    assert not any(c["firme"] for c in sorteio)
