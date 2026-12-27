"""Previsão e chuva observada: campos em GRIB2, dias de pluviômetro, rodada que ainda não saiu e servidor que falha."""
from datetime import date, timedelta

import numpy as np
import pytest

from central import atualizacao, config, grades, grib
from central.deposito import manifesto
from central.fontes import chuva
from chuva_falsa import Nuvem
from chuva_falsa import grib as campo

pytest.importorskip("eccodes")
HOJE = date(2026, 12, 27)  # domingo
ONTEM = HOJE - timedelta(days=1)


@pytest.fixture
def nuvem(monkeypatch):
    return Nuvem().ligar(monkeypatch, HOJE)


def abrir(fonte, dia):
    with np.load(chuva.pasta(fonte) / f"{dia}.npz") as z:
        return {k: z[k] for k in z.files}


# ---------------------------------------------------------------- GRIB2

def test_campo_traz_periodo_unidade_e_posicao():
    v = np.arange(101 * 111).reshape(101, 111) / 100
    c = grib.abrir(campo(v, "mm", HOJE, 12, 18) + b"resto")
    assert (c.nome, c.unidade, c.rodada, c.de, c.ate) == ("tp", "kg m**-2", "2026122700", 12, 18) and c.grade == (10, -0.5, 101, 275, 0.5, 111)
    np.testing.assert_allclose(c.v, v, atol=0.002)  # 16 bits


@pytest.mark.parametrize("dado, motivo", [(b"<html>", "GRIB2"), (campo(1, "mm", HOJE, 0, 6)[:-9], "cortado"), (b"GRIB" + b"\0" * 3 + b"\x01" + b"\0" * 40, "GRIB2")])
def test_arquivo_estranho_sobe_erro(dado, motivo):
    with pytest.raises(ValueError, match=motivo):
        grib.abrir(dado)


def test_sem_a_biblioteca_o_resto_da_central_segue(nuvem, monkeypatch):
    nuvem.gefs(HOJE, lambda hora: 1)

    def falta():
        raise grib.SemLeitor("a biblioteca eccodes não carregou")

    monkeypatch.setattr(grib, "_biblioteca", falta)
    r = chuva.gefs()
    assert not r.novos and len(r.falhas) == 1 and "eccodes" in r.falhas[0][1]  # uma falha só: não tenta as outras rodadas


# ---------------------------------------------------------------- GEFS

def test_dia_do_pluviometro_soma_das_12z_as_12z(nuvem):
    nuvem.gefs(HOJE, lambda hora: hora / 6)
    r = chuva.gefs()
    mm = abrir("gefs", HOJE)["mm"].astype(float)
    assert mm.shape == (15, 89 * 99) and not r.falhas and r.novos == ["chuva_gefs/2026-12-27.npz"]
    # O dia 28 vai das 12Z do dia 27 (hora 12) às 12Z do dia 28 (hora 36): blocos que terminam em 18, 24, 30 e 36 horas.
    assert np.nanmax(np.abs(mm[0] - (3 + 4 + 5 + 6))) < 0.01 and np.nanmax(np.abs(mm[14] - (59 + 60 + 61 + 62))) < 0.2
    assert not any("f006" in u or "f012" in u for u in nuvem.pedidos)  # a chuva de antes das 12Z é do dia anterior


def test_rodada_que_ainda_nao_saiu_inteira_nao_entra(nuvem):
    nuvem.gefs(HOJE, lambda hora: 1, ate=240)
    nuvem.gefs(ONTEM, lambda hora: 2)
    r = chuva.gefs()
    assert chuva.guardadas("gefs") == [ONTEM] and not r.falhas
    assert sum(f"gefs.{HOJE:%Y%m%d}" in u for u in nuvem.pedidos) == 1  # pergunta pelo último passo e desiste


def test_rodada_guardada_nao_se_baixa_de_novo(nuvem):
    nuvem.gefs(HOJE, lambda hora: 1)
    chuva.gefs()
    nuvem.pedidos.clear()
    assert not chuva.gefs().novos and not any(f"gefs.{HOJE:%Y%m%d}" in u for u in nuvem.pedidos)


def test_indice_de_outro_passo_nao_passa(nuvem):
    nuvem.gefs(HOJE, lambda hora: 1)
    base = f"{chuva.GEFS}/gefs.{HOJE:%Y%m%d}/00/atmos/pgrb2ap5/geavg.t00z.pgrb2a.0p50"
    nuvem.arquivos[f"{base}.f120"] = nuvem.arquivos[f"{base}.f126"]
    r = chuva.gefs()
    assert not chuva.guardadas("gefs") and "de 120 a 126 h" in r.falhas[0][1]


# ---------------------------------------------------------------- ECMWF

@pytest.mark.parametrize("rodada, dias", [(date(2026, 12, 27), [5, 12, 14]), (date(2026, 12, 25), [7, 14]), (date(2026, 12, 26), [6, 13, 14]), (date(2026, 12, 24), [1, 8, 14])])
def test_semana_operativa_termina_na_sexta(rodada, dias):
    assert chuva.fins_de_semana_operativa(rodada) == dias
    assert all((rodada + timedelta(days=n)).weekday() == 4 for n in dias[:-1])


HORAS = [12, 12 + 24 * 5, 12 + 24 * 12, 12 + 24 * 14]


def test_ecmwf_vira_chuva_por_janela_em_cada_cenario(nuvem):
    nuvem.ecmwf(HOJE, HORAS, lambda hora, n: (hora - 12) / 24 * n + 7)  # 7 mm antes das 12Z, que não contam; depois, n mm por dia
    r = chuva.ecmwf()
    z = abrir("ecmwf", HOJE)
    assert r.novos == ["chuva_ecmwf/2026-12-27.npz"] and not r.falhas and z["dias"].tolist() == [0, 5, 12, 14]
    assert z["cenarios"].shape == (3, 50, 13)
    np.testing.assert_allclose(z["cenarios"][:, 9], np.array([[50], [70], [20]]) * np.ones((1, 13)), atol=0.05)  # cenário 10: 10 mm por dia
    np.testing.assert_allclose(np.nanmean(z["media"].astype(float), axis=1), [5 * 25.5, 7 * 25.5, 2 * 25.5], rtol=0.002)


def test_ecmwf_vai_para_a_origem_quando_o_espelho_cai(nuvem):
    nuvem.ecmwf(HOJE, HORAS, lambda hora, n: hora, base=chuva.ECMWF[1])
    nuvem.erros[chuva.ECMWF[0]] = 503
    r = chuva.ecmwf()
    assert r.novos and manifesto()["chuva_ecmwf/2026-12-27.npz"]["url"].startswith(chuva.ECMWF[1])
    chuva.pasta("ecmwf").joinpath("2026-12-27.npz").unlink()
    nuvem.erros[chuva.ECMWF[1]] = 503
    assert "503" in chuva.ecmwf().falhas[0][1]


def test_ecmwf_com_poucos_cenarios_ou_desligado(nuvem, monkeypatch):
    nuvem.ecmwf(HOJE, HORAS, lambda hora, n: hora, cenarios=12)
    assert "12 cenários" in chuva.ecmwf().falhas[0][1] and not chuva.guardadas("ecmwf")
    nuvem.pedidos.clear()
    monkeypatch.setitem(config.CFG, "previsao", {"ecmwf": False})
    assert not chuva.ecmwf().falhas and not nuvem.pedidos
    assert "ecmwf" not in {f["id"] for f in atualizacao.situacao()["fontes"]}


# ---------------------------------------------------------------- observada

def test_dia_observado_em_mm_e_o_refeito_se_atualiza(nuvem):
    for k in range(1, 5):
        nuvem.observada(HOJE - timedelta(days=k), 8.0)
    r = chuva.observada()
    assert len(r.novos) == 4 and not r.falhas  # os dias que o servidor não tem não são falha
    b = dict(zip(grades.BACIAS, grades.media_bacias(abrir("observada", ONTEM)["mm"].astype(float))))
    assert b["IGUACU"] == pytest.approx(8, abs=0.01) and np.isnan(b["SAO FRANCISCO"])  # sem dado em mais da metade da bacia
    nuvem.observada(ONTEM, 9.5)
    r = chuva.observada()
    assert r.novos == [f"chuva_observada/{ONTEM}.npz"] and np.nanmax(abrir("observada", ONTEM)["mm"]) == pytest.approx(9.5)


def test_observada_incompleta_nao_troca_a_boa(nuvem):
    nuvem.observada(ONTEM, 8.0)
    chuva.observada()
    url = next(u for u in nuvem.arquivos if f"{ONTEM:%Y%m%d}" in u)
    nuvem.arquivos[url] = nuvem.arquivos[url][:300_000]
    r = chuva.observada()
    assert "incompleta" in r.falhas[0][1] and np.nanmax(abrir("observada", ONTEM)["mm"]) == pytest.approx(8)


# ---------------------------------------------------------------- na atualização

def test_cada_arquivo_e_da_sua_fonte(nuvem):
    nuvem.gefs(HOJE, lambda hora: 1)
    nuvem.ecmwf(HOJE, HORAS, lambda hora, n: hora)
    nuvem.observada(ONTEM, 3)
    for faz in (chuva.gefs, chuva.ecmwf, chuva.observada):
        faz()
    f = {x["id"]: x for x in atualizacao.situacao()["fontes"]}
    assert all(f[k]["novidade"] and f[k]["portal"].startswith("https://") for k in ("gefs", "ecmwf", "cpc")) and not f["noaa"]["novidade"]
