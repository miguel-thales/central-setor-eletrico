"""Média de cada modelo para a época: a conta, a interpolação entre meses e o refazer a partir das fontes."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from central import chuva_mensal, config, grades, medias
from chuva_falsa import N, Nuvem, historico


def observado(ano_atual: float = 1.0, normal: float = 6.0) -> chuva_mensal.Mensal:
    """`normal` mm por dia de 1991 a 2020 e `ano_atual` vezes isso depois."""
    meses = pd.period_range("1991-01", "2026-12", freq="M")
    mm = grades.dias(meses) * np.where(meses.year <= 2020, 1, ano_atual) * normal
    return chuva_mensal.Mensal(meses, np.repeat(mm[:, None], N, axis=1), np.full((12, N), normal))


def rodadas(valor, dias=13) -> dict[date, np.ndarray]:
    """Uma rodada no dia 15 de cada mês de 2025: os 13 dias dela caem todos no mesmo mês. valor(mês, dia da rodada) em mm."""
    return {date(2025, m, 15): np.array([np.full(N, valor(m, k)) for k in range(1, dias + 1)]) for m in range(1, 13)}


# ---------------------------------------------------------------- a conta

def test_vies_conhecido_e_recuperado_mesmo_em_ano_seco():
    """Modelo que chove 30% a mais perto e 50% a mais longe, em um ano com 80% da chuva normal: a média sai sem a seca do ano."""
    perto, longe = medias.ACOMPANHA
    v = medias.calcular(observado(0.8), rodadas(lambda m, k: 6 * (1.3 * (1 - 0.2 * perto) if k <= 7 else 1.5 * (1 - 0.2 * longe))))
    np.testing.assert_allclose(v[0], 6 * 1.3, rtol=0.005)
    np.testing.assert_allclose(v[1], 6 * 1.5, rtol=0.005)


def test_onde_nao_ha_observacao_nao_ha_media():
    o = observado()
    o.mm[:, :99] = o.normal[:, :99] = np.nan  # a linha mais ao sul é mar
    v = medias.calcular(o, rodadas(lambda m, k: 6))
    assert np.isnan(v[:, :, :99]).all() and np.isfinite(v[:, :, 99:]).all()


def test_mes_sem_rodada_interrompe_a_conta():
    r = rodadas(lambda m, k: 6)
    del r[date(2025, 7, 15)]
    with pytest.raises(ValueError, match="falta rodada"):
        medias.calcular(observado(), r)
    o = observado()
    o.mm[o.meses == "2025-04"] = np.nan  # o CHIRPS de abril ainda não saiu: a rodada de abril não conta
    with pytest.raises(ValueError, match="falta rodada"):
        medias.calcular(o, rodadas(lambda m, k: 6))


def test_media_do_dia_fica_entre_os_meios_dos_meses():
    v = np.stack([np.repeat(np.arange(1.0, 13)[:, None], N, axis=1), np.repeat(np.arange(101.0, 113)[:, None], N, axis=1)])
    np.savez(medias.ARQUIVO, gefs=v, ecmwf=2 * v)
    m = medias.do_modelo("gefs", date(2026, 4, 14), 15)[:, 0]  # os dias 1 a 15 são de 15/04 a 29/04
    assert m[0] == pytest.approx(4 - 0.5 / 30) and m[6] == pytest.approx(4 + 5.5 / 30)  # o meio de abril é o fim do dia 15
    assert m[7] == pytest.approx(104 + 6.5 / 30)  # do oitavo dia em diante vale a média de longe
    virada = medias.do_modelo("ecmwf", date(2026, 12, 30), 3)[:, 0]
    assert virada[0] == pytest.approx(2 * (12 * (1 - 15 / 31) + 1 * 15 / 31)) and 2 < virada[2] < virada[1] < virada[0] < 24  # dezembro emenda em janeiro


def test_arquivo_novo_vale_na_hora():
    np.savez(medias.ARQUIVO, gefs=np.full((2, 12, N), 5.0), ecmwf=np.full((2, 12, N), 5.0))
    assert medias.do_modelo("gefs", date(2026, 5, 1), 1)[0, 0] == 5
    np.savez(medias.ARQUIVO, gefs=np.full((2, 12, N), 7.0), ecmwf=np.full((2, 12, N), 5.0))
    assert medias.do_modelo("gefs", date(2026, 5, 1), 1)[0, 0] == 7


# ---------------------------------------------------------------- de onde vem

def dia_de_hoje(monkeypatch, dia: date) -> None:
    class Hoje(date):
        @classmethod
        def today(cls):
            return dia

    monkeypatch.setattr(medias, "date", Hoje)


def test_refazer_o_historico(monkeypatch, tmp_path):
    """Só anos fechados, em mm inteiros. A PREC/L passa de um arquivo para o outro."""
    dia_de_hoje(monkeypatch, date(1984, 6, 1))
    nuvem = Nuvem().ligar(monkeypatch, date(1984, 6, 1))
    historico(precl=3)
    for p in pd.period_range("1981-01", "1983-11", freq="M"):  # falta dezembro de 1983
        nuvem.chirps(str(p), 100 + p.month + 0.4)
    assert medias.refazer_historico(tmp_path, lambda _: None) == "1982-12"
    with np.load(chuva_mensal.ARQUIVO) as z:
        assert z["chirps"].shape == (24, N) and np.nanmax(z["chirps"][11]) == np.nanmin(z["chirps"][23]) == 112 and str(z["fim"]) == "1982-12" and (z["precl"] == 3).all()
    nuvem.pedidos.clear()
    nuvem.chirps("1983-12", 7)
    assert medias.refazer_historico(tmp_path, lambda _: None) == "1983-12" and {u[-13:-9] for u in nuvem.pedidos} == {"1983"}  # retoma de onde parou


def test_refazer_baixa_so_o_que_falta(monkeypatch, tmp_path):
    dia_de_hoje(monkeypatch, date(2026, 12, 27))
    historico(lambda mes: 6 * mes.days_in_month)
    nuvem = Nuvem().ligar(monkeypatch, date(2026, 12, 27))
    prontas = rodadas(lambda m, k: 4)
    for pasta, itens in {"gefs": rodadas(lambda m, k: 4, 15), "ecmwf": rodadas(lambda m, k: 4, 14)}.items():
        (tmp_path / pasta).mkdir()
        for nome, v in itens.items():
            np.savez_compressed(tmp_path / pasta / f"{nome}.npz", mm=v.astype(np.float32))
    (tmp_path / "gefs/2025-06-15.npz").unlink()
    (tmp_path / "ecmwf/2025-06-15.npz").unlink()
    nuvem.gefs(date(2025, 6, 15), lambda hora: 2)                                        # 8 mm por dia
    nuvem.ecmwf(date(2025, 6, 15), (12, 180, 348), lambda hora, n: (hora - 12) / 24 * n)  # n mm por dia no cenário n: 20,5 na média dos quatro
    datas = [*prontas, date(2019, 1, 1)]  # a de 2019 o portal não guarda
    assert medias.refazer(tmp_path, lambda _: None, tmp_path / "saida.npz", {"gefs": datas, "ecmwf": datas}) == {"gefs": 12, "ecmwf": 12}
    with np.load(tmp_path / "saida.npz") as z:
        # Junho entra inteiro e os vizinhos pela metade: (x + 4 / 2 + 4 / 2) / 2.
        for m, mm in (("gefs", 8), ("ecmwf", 20.5)):
            assert z[m].shape == (2, 12, N) and z[m][:, 5].mean() == pytest.approx((mm + 4) / 2, rel=0.01) and z[m][:, 0].mean() == pytest.approx(4, rel=0.01)
    nuvem.arquivos.clear()
    nuvem.pedidos.clear()
    assert medias.refazer(tmp_path, lambda _: None, tmp_path / "saida.npz", {"gefs": [*prontas], "ecmwf": [*prontas]})["gefs"] == 12
    assert not nuvem.pedidos  # retoma de onde parou


def test_arquivo_que_acompanha_a_central():
    with np.load(config.RAIZ / "referencias" / "chuva_modelos.npz") as z:
        dentro = grades.pesos_diaria().any(axis=0)
        for m in medias.MODELOS:
            v = z[m].astype(float)
            assert v.shape == (2, 12, N) and np.isfinite(v[:, :, dentro]).all() and 0 <= np.nanmin(v) and np.nanmax(v) < 40
            b = dict(zip(grades.BACIAS, np.moveaxis(grades.media_bacias(v), -1, 0)))
            assert (b["PARANAIBA"][:, 0] > 6).all() and (b["PARANAIBA"][:, 6] < 1).all()  # janeiro molhado e julho seco
            assert (b["JACUI"].min(axis=1) > 2).all()  # no Sul chove o ano todo
