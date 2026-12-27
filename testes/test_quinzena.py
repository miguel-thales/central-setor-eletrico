"""Próximos 15 dias: semanas operativas, comparação com a média do próprio modelo, o que mudou e o que vai para a tela."""
import base64
import json
import re
from datetime import date, timedelta

import numpy as np
import pytest

from central import grades, medias, quinzena, series
from central.fontes import chuva

HOJE = date(2026, 12, 27)  # domingo: a semana operativa em curso acaba em 01/01, e a seguinte vai de 02/01 a 08/01
ONTEM = HOJE - timedelta(days=1)
N = grades.DIARIA[2] * grades.DIARIA[5]
BACIAS = list(grades.BACIAS)


def campo(padrao: float, **bacias: float) -> np.ndarray:
    """Um valor por célula: `padrao`, menos dentro das bacias dadas (o nome com _ no lugar do espaço)."""
    v = np.full(N, float(padrao))
    for b, x in bacias.items():
        v[grades.pesos_diaria()[BACIAS.index(b.replace("_", " "))] > 0] = x
    return v


class Rodadas:
    """Grava rodadas prontas, sem GRIB nem rede. mm(dia da rodada) para o GEFS; mm(dia, cenário) para o ECMWF."""

    def media(self, gefs=10.0, ecmwf=8.0):
        np.savez(medias.ARQUIVO, **{m: np.broadcast_to(v, (2, 12, N)).astype(np.float16) for m, v in (("gefs", gefs), ("ecmwf", ecmwf))})

    def gefs(self, rodada, mm):
        chuva._salvar("gefs", rodada, mm=np.array([np.broadcast_to(mm(k), N) for k in range(1, 16)]).astype(np.float16))

    def ecmwf(self, rodada, mm):
        dias = [0, *chuva.fins_de_semana_operativa(rodada)]
        j = np.array([[sum(np.broadcast_to(mm(k, c), N) for k in range(a + 1, b + 1)) for c in range(1, 51)] for a, b in zip(dias, dias[1:])])
        chuva._salvar("ecmwf", rodada, dias=np.array(dias), cenarios=grades.media_bacias(j).astype(np.float32), media=j.mean(axis=1).astype(np.float16))

    def observada(self, dia, mm):
        chuva._salvar("observada", dia, mm=np.broadcast_to(mm, N).astype(np.float16))


@pytest.fixture
def rodadas(monkeypatch):
    class Hoje(date):
        @classmethod
        def today(cls):
            return HOJE

    monkeypatch.setattr(quinzena, "date", Hoje)
    r = Rodadas()
    r.media()
    return r


def montar() -> dict:
    assert quinzena.derivar() == {}
    return quinzena.resumo()


# ---------------------------------------------------------------- janelas e contas

def test_semanas_operativas_somam_os_dias_certos(rodadas):
    rodadas.gefs(HOJE, lambda k: k)
    r = montar()
    assert [(j["inicio"], j["fim"], j["dias"]) for j in r["janelas"]] == [
        ("2026-12-28", "2027-01-01", 5), ("2027-01-02", "2027-01-08", 7), ("2027-01-09", "2027-01-10", 2), ("2026-12-28", "2027-01-10", 14)]
    assert [j["modelos"]["gefs"]["mm"]["GRANDE"] for j in r["janelas"]] == [[15], [63], [27], [105]]  # 1 a 5, 6 a 12, 13 e 14
    assert [j["modelos"]["gefs"]["media"]["GRANDE"] for j in r["janelas"]] == [[50], [70], [20], [140]]
    assert r["principal"] == 1 and r["rodadas"] == {"gefs": ["2026-12-27"]}


def test_faixa_dos_14_dias_sai_da_soma_de_cada_cenario(rodadas):
    """Cenário par chove só na primeira janela, e ímpar só na segunda: somados, todos dão o mesmo."""
    rodadas.gefs(HOJE, lambda k: 5)
    rodadas.ecmwf(HOJE, lambda k, c: (14 if k <= 5 else 0) if c % 2 == 0 else (10 if 5 < k <= 12 else 0))
    j = montar()["janelas"]
    faixa = lambda i: [j[i]["modelos"]["ecmwf"][c]["XINGU"][0] for c in ("mm", "p10", "p90")]
    assert faixa(0) == [35, 0, 70] and faixa(1) == [35, 0, 70] and faixa(3) == [70, 70, 70]


def test_cada_modelo_contra_a_media_dele(rodadas):
    rodadas.gefs(HOJE, lambda k: 5)          # 50% de 10
    rodadas.ecmwf(HOJE, lambda k, c: 12)     # 150% de 8
    r = montar()
    j = r["janelas"][1]["modelos"]
    assert [100 * j[m]["mm"]["GRANDE"][0] / j[m]["media"]["GRANDE"][0] for m in ("gefs", "ecmwf")] == [50, 150]
    assert r["fatos"][1]["texto"] == "Na semana operativa de 02/01 a 08/01, GEFS e ECMWF não apontam juntos chuva 20% ou mais fora da média em nenhuma bacia."


def test_frase_diz_onde_os_dois_concordam(rodadas):
    rodadas.gefs(HOJE, lambda k: campo(10, TOCANTINS=5, JACUI=16))
    rodadas.ecmwf(HOJE, lambda k, c: campo(8, XINGU=2, JACUI=12, TOCANTINS=5.6))  # no Xingu só o ECMWF aponta
    f = montar()["fatos"]
    assert f[1]["tema"] == "02/01 a 08/01"
    assert f[1]["texto"] == "Na semana operativa de 02/01 a 08/01, GEFS e ECMWF preveem chuva abaixo da média em Tocantins (50% a 70%) e acima da média em Jacuí (150% a 160%)."
    assert f[0]["texto"].startswith("De 28/12 a 01/01, GEFS e ECMWF preveem")
    assert len(f) == 2  # os dois dias soltos do fim não viram frase, e com uma rodada só nada mudou
    assert quinzena.destaque() == {"tema": "Chuva em 15 dias", "texto": f[1]["texto"]}


def test_parana_nao_repete_as_bacias_de_cima(rodadas):
    rodadas.gefs(HOJE, lambda k: campo(10, PARANA=5))
    assert "Paraná até Itaipu (50%)" in montar()["fatos"][1]["texto"]
    rodadas.gefs(HOJE, lambda k: campo(10, PARANA=9, PARANAIBA=2))
    texto = montar()["fatos"][1]["texto"]
    assert re.search(r"o GEFS prevê chuva abaixo da média em Paranaíba \(2\d%\)\.$", texto)  # o Paraná, com uns 70%, não é citado nem alarga a faixa


def test_na_seca_a_porcentagem_nao_vira_noticia(rodadas):
    rodadas.media(gefs=campo(0.4, URUGUAI=5), ecmwf=8)
    rodadas.gefs(HOJE, lambda k: campo(4, URUGUAI=9))  # dez vezes a média, mas são 4 mm onde quase nunca chove
    assert montar()["fatos"][1]["texto"].endswith("o GEFS prevê chuva acima da média em Uruguai (180%).")
    rodadas.media(gefs=0.4, ecmwf=0.4)
    assert montar()["fatos"] == [] and quinzena.destaque() is None


# ---------------------------------------------------------------- de uma rodada para outra

def test_o_que_mudou_compara_a_mesma_semana(rodadas):
    rodadas.gefs(ONTEM, lambda k: campo(10, IGUACU=10))
    rodadas.gefs(HOJE, lambda k: campo(10, IGUACU=13, XINGU=7))
    rodadas.ecmwf(ONTEM, lambda k, c: 8)
    rodadas.ecmwf(HOJE, lambda k, c: 8.5)
    r = montar()
    assert r["fatos"][-1] == {"tema": "O que mudou", "texto": "Para 02/01 a 08/01. GEFS, desde a rodada de 26/12: mais chuva em Iguaçu (+21 mm) e menos em Xingu (−21 mm). "
                                                             "ECMWF, desde a rodada de 26/12: menos de 10 mm de diferença em todas as bacias."}
    assert r["janelas"][1]["modelos"]["gefs"]["rodadas"] == ["2026-12-26", "2026-12-27"] and r["janelas"][1]["modelos"]["gefs"]["mm"]["IGUACU"] == [70, 91]


def test_diferenca_da_frase_e_a_dos_numeros_da_tabela(rodadas):
    """22,4 e 32,6 mm aparecem como 22 e 33: a diferença mostrada é 11, e não os 10,2 da conta exata."""
    rodadas.gefs(ONTEM, lambda k: campo(10, XINGU=22.4 / 7))
    rodadas.gefs(HOJE, lambda k: campo(10, XINGU=32.6 / 7))
    r = montar()
    assert [round(x, 1) for x in r["janelas"][1]["modelos"]["gefs"]["mm"]["XINGU"]] == [22.4, 32.6]
    assert r["fatos"][-1]["texto"].endswith("mais chuva em Xingu (+11 mm).")
    rodadas.gefs(ONTEM, lambda k: campo(10, XINGU=2.78515625))  # soma 19,496: vai para a tela como 19,5 e aparece como 20
    rodadas.gefs(HOJE, lambda k: campo(10, XINGU=31 / 7))
    r = montar()
    assert [round(x, 1) for x in r["janelas"][1]["modelos"]["gefs"]["mm"]["XINGU"]] == [19.5, 31]
    assert r["fatos"][-1]["texto"].endswith("mais chuva em Xingu (+11 mm).")


def test_rodada_que_nao_alcanca_o_periodo_fica_fora_dele(rodadas):
    for k in range(4):
        rodadas.gefs(HOJE - timedelta(days=k), lambda _: 10)
        rodadas.ecmwf(HOJE - timedelta(days=k), lambda *_: 8)
    j = montar()["janelas"]
    # O GEFS vai a 15 dias: a de 25/12 alcança 09/01, e não o período até 10/01. O ECMWF só tem as semanas da própria rodada.
    assert j[2]["modelos"]["gefs"]["rodadas"] == ["2026-12-26", "2026-12-27"] and j[1]["modelos"]["gefs"]["rodadas"] == [f"2026-12-{d}" for d in (24, 25, 26, 27)]
    assert j[1]["modelos"]["ecmwf"]["rodadas"] == ["2026-12-25", "2026-12-26", "2026-12-27"] and j[0]["modelos"]["ecmwf"]["rodadas"] == ["2026-12-27"]


def test_ecmwf_da_vespera_serve_e_o_mais_velho_nao(rodadas):
    rodadas.gefs(HOJE, lambda k: 5)
    rodadas.ecmwf(ONTEM, lambda k, c: 4)
    r = montar()
    assert "ecmwf" not in r["janelas"][0]["modelos"] and "ecmwf" in r["janelas"][1]["modelos"]  # a primeira janela de ontem começava ontem
    assert r["fatos"][0]["texto"].startswith("De 28/12 a 01/01, o GEFS prevê") and "GEFS e ECMWF preveem" in r["fatos"][1]["texto"]
    (chuva.pasta("ecmwf") / f"{ONTEM}.npz").unlink()
    rodadas.ecmwf(HOJE - timedelta(days=2), lambda k, c: 4)
    assert montar()["rodadas"] == {"gefs": ["2026-12-27"]}


def test_previsao_velha_sai_da_mesa_mas_fica_na_pagina(rodadas):
    assert quinzena.destaque() is None  # sem nenhuma
    with pytest.raises(FileNotFoundError, match="Ainda sem dados"):
        quinzena.resumo()
    rodadas.gefs(HOJE - timedelta(days=3), lambda k: 5)
    montar()
    assert quinzena.destaque()
    (chuva.pasta("gefs") / f"{HOJE - timedelta(days=3)}.npz").rename(chuva.pasta("gefs") / f"{HOJE - timedelta(days=4)}.npz")
    assert montar()["rodada"] == "2026-12-23" and quinzena.destaque() is None


# ---------------------------------------------------------------- dia a dia, séries e mapas

def test_dia_a_dia_emenda_observado_e_previsto(rodadas):
    for k in range(2, 9):
        rodadas.observada(HOJE - timedelta(days=k), campo(3, XINGU=np.nan))
    rodadas.gefs(HOJE - timedelta(days=2), lambda k: 20 + k)
    rodadas.gefs(HOJE, lambda k: k)
    d = montar()["diario"]
    assert (d["dias"][0], d["dias"][-1], len(d["dias"]), d["observado_ate"]) == ("2026-12-21", "2027-01-11", 22, "2026-12-25")
    # 26 e 27/12 ainda não foram medidos: vale a rodada mais nova que os previu, a de 25/12.
    assert d["origem"] == [None] * 5 + ["2026-12-25"] * 2 + ["2026-12-27"] * 15
    assert d["mm"]["GRANDE"] == [3] * 5 + [21, 22] + list(range(1, 16)) and d["media"]["GRANDE"] == [None] * 5 + [10] * 17
    assert d["mm"]["XINGU"][:6] == [None] * 5 + [21]
    json.dumps(quinzena.resumo(), allow_nan=False)


def test_series_de_chuva_por_dia(rodadas):
    rodadas.observada(ONTEM, 3)
    rodadas.gefs(ONTEM, lambda k: 20)
    rodadas.gefs(HOJE, lambda k: 6)
    assert quinzena.derivar() == {}
    erros = series.construir()
    assert not {"chuva.observada", "chuva.gefs"} & set(erros)
    g = series.ler("chuva.gefs", "GRANDE")
    assert g["mm"].tolist() == pytest.approx([20] + [6] * 15) and g["media"].tolist() == pytest.approx([10] * 16)  # cada dia, da rodada mais nova
    assert series.ler("chuva.observada", "TOCANTINS")["mm"].tolist() == pytest.approx([3])


def test_mapa_devolve_os_mm_de_cada_periodo(rodadas):
    rodadas.media(gefs=np.where(np.arange(N) < 990, np.nan, 10), ecmwf=8)
    rodadas.gefs(HOJE, lambda k: k * (1 + np.arange(N) / N))
    rodadas.ecmwf(HOJE, lambda k, c: 4)
    m = quinzena.mapa()
    celulas = np.array(m["grade"]["celulas"])
    assert celulas[0] == 990 and len(celulas) == N - 990 and m["grade"]["n"] == 4  # só onde há média
    abrir = lambda c: np.frombuffer(base64.b64decode(c["b64"]), np.int8).reshape(4, -1) * np.array(c["escala"])[:, None]
    g = m["modelos"]["gefs"]
    for i, (soma, media) in enumerate(((15, 50), (63, 70), (27, 20), (105, 140))):
        np.testing.assert_allclose(abrir(g["mm"])[i], soma * (1 + celulas / N), atol=0.6 * g["mm"]["escala"][i] + 0.02 * soma)
        np.testing.assert_allclose(abrir(g["media"])[i], media, rtol=0.01)
    np.testing.assert_allclose(abrir(m["modelos"]["ecmwf"]["mm"]).mean(axis=1), [20, 28, 8, 56], rtol=0.01)
    (chuva.pasta("ecmwf") / f"{HOJE}.npz").unlink()
    assert list(quinzena.mapa()["modelos"]) == ["gefs"]


# ---------------------------------------------------------------- montagem

def test_montagem_so_refaz_o_que_mudou_e_isola_o_erro(rodadas):
    rodadas.gefs(HOJE, lambda k: 5)
    rodadas.observada(ONTEM, 3)
    avisos = []
    assert quinzena.derivar(avisos.append) == {} and len(avisos) == 1
    assert quinzena.derivar(avisos.append) == {} and len(avisos) == 1  # nada mudou
    rodadas.media(gefs=20)  # média nova refaz as três
    assert quinzena.derivar(avisos.append) == {} and quinzena.resumo()["janelas"][0]["modelos"]["gefs"]["media"]["GRANDE"] == [100]
    medias.ARQUIVO.unlink()
    rodadas.observada(HOJE, 4)
    erros = quinzena.derivar()
    assert list(erros) == ["chuva_gefs"] and len(quinzena._tabela("observada")) == 2 * len(BACIAS)
