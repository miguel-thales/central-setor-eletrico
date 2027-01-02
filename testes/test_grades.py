"""Grades do monitor: decodificação, recorte, média por bacia com os contornos de verdade."""
import base64

import numpy as np
import pandas as pd
import pytest

from central import grades, mapas
from chuva_falsa import guardar_mes, historico
from monitor_falso import EUROPEUS, MAR4, MonitorFalso, posicoes

# Centro aproximado de cada bacia (latitude, longitude), tirado do mapa.
CENTROS = {"PARANAIBA": (-18, -49), "GRANDE": (-21, -46), "TIETE": (-22, -49), "PARANAPANEMA": (-23, -50), "PARANA": (-20.5, -50), "MADEIRA": (-13, -65), "TELES PIRES": (-11.5, -55.5),
           "IGUACU": (-26, -52), "URUGUAI": (-28, -53), "JACUI": (-29, -53), "SAO FRANCISCO": (-14, -44), "TOCANTINS": (-10, -49), "XINGU": (-8, -53)}
PREC = (88.75, -2.5, 72, 1.25, 2.5, 144)  # uma grade grossa de verdade, a da PREC/L


@pytest.mark.parametrize("bacia", grades.BACIAS)
def test_peso_da_bacia_cai_no_lugar_certo(bacia):
    f = grades._fracoes(bacia, PREC)
    i, w = np.array(list(f)), np.array(list(f.values()))
    lat, lon = PREC[0] + PREC[1] * (i // 144), PREC[3] + PREC[4] * (i % 144) - 360
    assert w.sum() == pytest.approx(1) and (w > 0).all()
    assert (lat @ w, lon @ w) == (pytest.approx(CENTROS[bacia][0], abs=2), pytest.approx(CENTROS[bacia][1], abs=2.5))


def test_parana_soma_as_bacias_de_cima():
    partes = [grades._fracoes(b, PREC) for b in ("PARANAIBA", "GRANDE", "TIETE", "PARANAPANEMA")]
    assert set().union(*partes) <= set(grades._fracoes("PARANA", PREC))


def test_media_ignora_falta_e_desiste_quando_falta_metade():
    c = grades.Campo((10, -10, 3, 0, 10, 1), np.arange(3), pd.period_range("2026-01", periods=3, freq="M"), np.array([[10, 20, 30], [10, -128, 30], [10, -128, -128]], np.int8), 0.1)
    v = c.media(np.array([1.0, 1.0, 2.0]))
    assert v[0] == pytest.approx(2.25) and v[1] == pytest.approx((1 + 2 * 3) / 3) and np.isnan(v[2])


def test_le_o_que_o_monitor_publica():
    m = MonitorFalso()
    m.mar[-1, 3], m.previsto["europeus", "prate"][2] = np.nan, 1.5
    g = m.guardar()
    assert (str(g.mar.meses[0]), str(g.mar.meses[-1]), str(g.mar_recente.meses[0])) == ("1950-01", "2026-11", "2024-12")
    np.testing.assert_allclose(g.mar.v, m.mar, atol=1e-6)
    assert np.isnan(g.mar.v[-1, 3])
    assert set(g.previstos) == {("nmme", "prate"), ("nmme", "tmpsfc"), ("europeus", "prate"), *((k, "tmpsfc") for k in ("europeus", *EUROPEUS))}
    p = g.previstos["europeus", "prate"]
    assert (len(p.meses), str(p.meses[2]), g.rodada("nmme"), g.rodada("europeus")) == (6, "2027-02", "2026-12", "2026-12") and p.v[2, 0] == pytest.approx(1.5)
    lat, lon = posicoes(MAR4)
    np.testing.assert_array_equal(g.mar.lat, lat[m.oceano])
    np.testing.assert_array_equal(g.mar.lon, lon[m.oceano])


def test_metadados_de_um_dia_com_matriz_de_outro_nao_passam():
    m = MonitorFalso()
    arquivos = m.arquivos()
    novo = MonitorFalso(fim="2026-12").arquivos()
    m.arquivos = lambda: arquivos | {"fields.json": novo["fields.json"]}
    with pytest.raises(ValueError, match="os metadados pedem"):
        m.guardar().mar


def test_recorte_para_a_tela():
    g = MonitorFalso().guardar()
    c = g.mar.recorte((-30, 10, 180, 240), "1968-01")
    t = c.tela()
    assert ((c.lat >= -30) & (c.lat <= 10) & (c.lon >= 180) & (c.lon <= 240)).all() and len(c.celulas) == 4 * 6
    assert (t["inicio"], t["n"], t["celulas"]) == ("1968-01", len(c.meses), c.celulas.tolist())
    volta = np.frombuffer(base64.b64decode(t["b64"]), np.int8).reshape(t["n"], -1) * t["q"]
    np.testing.assert_allclose(volta[-1], g.mar.v[-1][np.isin(g.mar.celulas, c.celulas)], atol=1e-6)


def test_mapas_dos_meses_so_levam_mar_no_mar():
    m = MonitorFalso()
    m.guardar()
    historico()
    guardar_mes("2026-11", 180)
    t = mapas.MAPAS["meses"]()
    assert t["chuva"]["observado"]["n"] == 12 and t["chuva"]["observado"]["inicio"] == "2025-12" and (t["chuva"]["nmme"]["n"], t["chuva"]["europeus"]["n"]) == (9, 6)
    assert set(t["mar"]["nmme"]["celulas"]) <= set(m.oceano2.tolist()) and t["mar"]["observado"]["inicio"] == "2025-12"
    assert {b["id"] for b in mapas.MAPAS["contornos"]()["bacias"]} == set(grades.BACIAS)


def test_numero_de_cada_bacia_fica_dentro_dela_e_longe_dos_outros():
    bacias = mapas.MAPAS["contornos"]()["bacias"]
    for b in bacias:
        x, y = (np.array([v]) for v in b["numero"])
        assert sum(bool(grades._dentro(x, y, anel)[0]) for anel in b["aneis"]) == 1, b["id"]
    for i, a in enumerate(bacias):
        for b in bacias[i + 1 :]:  # com sinal e três algarismos, um número ocupa 4,2° por 1,4° no mapa do celular
            assert abs(a["numero"][0] - b["numero"][0]) > 4.19 or abs(a["numero"][1] - b["numero"][1]) > 1.4, (a["id"], b["id"])


def test_sem_o_monitor_o_mapa_explica():
    historico()
    for nome in ("mar", "meses"):
        with pytest.raises(FileNotFoundError, match="Ainda sem dados"):
            mapas.MAPAS[nome]()
    assert mapas.MAPAS["chuva"]()["n"] == 12 * 58  # a chuva por mês, de 1968 a 2025, não depende dele


# As grades de verdade: GEFS, ECMWF, análise de pluviômetros da NOAA e CHIRPS v3.
@pytest.mark.parametrize("grade", [(90, -0.5, 361, 0, 0.5, 720), (90, -0.25, 721, -180, 0.25, 1440), (89.75, -0.5, 360, 0.25, 0.5, 720), (59.975, -0.05, 2400, -179.975, 0.05, 7200)])
def test_grade_diaria_conserva_a_media_da_grade_de_origem(grade):
    lat, lon = grade[0] + grade[1] * np.arange(grade[2]), (grade[3] + grade[4] * np.arange(grade[5])) % 360
    d = grades.DIARIA
    # Num plano inclinado, a média de cada célula é o valor no centro dela: erro de meia célula ou de sinal aparece na hora.
    plano = lambda la, lo: 50 + 0.7 * la[:, None] - 0.1 * lo[None, :]
    saida = grades.para_diaria(plano(lat, lon), grade).reshape(d[2], d[5])
    np.testing.assert_allclose(saida, plano(d[0] + d[1] * np.arange(d[2]), d[3] + d[4] * np.arange(d[5])), atol=1e-9)


def test_grade_diaria_desiste_da_celula_quando_falta_mais_da_metade():
    grade, d = (90, -0.25, 721, 0, 0.25, 1440), grades.DIARIA
    v = np.full((721, 1440), 2.0)
    # Em volta de (0, 300): um quarto da área sem dado; em volta de (-10, 300): tudo menos a faixa do meio, que é metade; em volta de (-20, 300): só um canto.
    v[360, 1201] = np.nan
    v[[399, 401], 1199:1202] = np.nan
    v[439:442, 1199:1202] = np.nan
    v[439, 1199] = 2
    saida = grades.para_diaria(v, grade).reshape(d[2], d[5])
    linha, coluna = lambda la: round((la - d[0]) / d[1]), round((300 - d[3]) / d[4])
    assert saida[linha(0), coluna] == saida[linha(-10), coluna] == pytest.approx(2) and np.isnan(saida[linha(-20), coluna])


def test_grade_fina_conserva_a_media_e_cabe_na_diaria():
    """A mesma chuva nas duas grades: quatro células finas em volta de uma de 0,5° dão o que ela tem."""
    g = (-60.05, 0.1, 924, 239.95, 0.1, 1001)  # a do MERGE por dia
    v = np.add.outer(g[0] + g[1] * np.arange(g[2]), (g[3] + g[4] * np.arange(g[5])) / 10)
    fino, diario = grades.para_grade(v, g, grades.FINA).reshape(grades.FINA[2], -1), grades.para_diaria(v, g).reshape(grades.DIARIA[2], -1)
    np.testing.assert_allclose(fino[2:-2:2, 2:-2:2], diario[1:-1, 1:-1], atol=1e-6)
    assert fino[0, 0] == pytest.approx(-36 + 27.8, abs=0.01)


def test_terra_firme_deixa_o_mar_de_fora():
    for grade in (grades.DIARIA, grades.FINA):
        lat0, dlat, nlat, lon0, dlon, nlon = grade
        dentro = lambda lat, lon: round((lat - lat0) / dlat) * nlon + round((lon + 360 - lon0) / dlon) in set(grades.terra(grade).tolist())
        assert all(dentro(*p) for p in ((-15.5, -47.5), (-12, -76), (-33, -56), (-3, -44.5))) and not any(dentro(*p) for p in ((-25, -44), (-10, -35), (-20, -75), (4, -45)))
        assert 0.55 < len(grades.terra(grade)) / (nlat * nlon) < 0.65


def test_peso_diario_soma_um_e_cai_no_lugar_certo():
    w, d = grades.pesos_diaria(), grades.DIARIA
    i = np.arange(w.shape[1])
    lat, lon = d[0] + d[1] * (i // d[5]), d[3] + d[4] * (i % d[5]) - 360
    np.testing.assert_allclose(w.sum(axis=1), 1)
    for k, b in enumerate(grades.BACIAS):
        assert (lat @ w[k], lon @ w[k]) == (pytest.approx(CENTROS[b][0], abs=1.5), pytest.approx(CENTROS[b][1], abs=1.5)), b


def test_area_desenhada_do_parana_fica_sem_as_bacias_de_cima():
    toda, so, ordem = grades.pesos_diaria(), grades.pesos_contorno(), list(grades.BACIAS)
    k, cinco = ordem.index("PARANA"), [ordem.index(b) for b in grades.A_MONTANTE["PARANA"]]
    np.testing.assert_allclose(so.sum(axis=1), 1)
    np.testing.assert_array_equal(np.delete(so, k, 0), np.delete(toda, k, 0))
    partes = np.linalg.lstsq(so[cinco].T, toda[k], rcond=None)[0]
    np.testing.assert_allclose(partes @ so[cinco], toda[k], atol=1e-9)  # as cinco áreas, cada uma com o seu tamanho, fazem a bacia até Itaipu
    assert partes.sum() == pytest.approx(1) and partes[-1] == pytest.approx(0.35, abs=0.02)


def test_media_da_bacia_usa_so_as_celulas_com_dado():
    w = grades.pesos_diaria()
    k = list(grades.BACIAS).index("GRANDE")
    campo = np.zeros((2, 3, w.shape[1])) + np.arange(6).reshape(2, 3, 1)
    np.testing.assert_allclose(grades.media_bacias(campo), np.repeat(np.arange(6), len(w)).reshape(2, 3, -1))
    dentro = np.flatnonzero(w[k])
    um = np.full(w.shape[1], 4.0)
    um[dentro[: len(dentro) // 4]] = np.nan  # falta um quarto: vale a média do resto
    assert grades.media_bacias(um)[k] == pytest.approx(4)
    um[dentro[: len(dentro) * 3 // 4]] = np.nan
    assert np.isnan(grades.media_bacias(um)[k]) and grades.media_bacias(um)[list(grades.BACIAS).index("XINGU")] == pytest.approx(4)
