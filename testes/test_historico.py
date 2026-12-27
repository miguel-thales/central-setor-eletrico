"""ENA estimada pela vazão: a produtibilidade sai dos anos com as duas coisas, e buraco não vira arquivo."""
from types import SimpleNamespace

import duckdb
import pytest

from central import historico
from central.deposito import gravar

# código, subsistema, produtibilidade, MLT e escala da vazão, que cresce com o mês e muda com o ano; todo dia 28 de 2025 é de cheia
USINAS = "(values (1, 'SE ', 5.0, 100.0, 1.0), (2, 'SE ', 2.0, 60.0, 2.0), (3, 'S', 1.0, 50.0, 1.0), (4, 'NE', 3.0, 50.0, 1.0), (314, 'N', 0.0, 0.0, 100.0)) u(cod, sub, k, mlt, f)"
VAZAO = "(10 + month(d)) * case year(d) when 1998 then 1.0 when 1999 then 1.1 when 2024 then 0.5 else if(day(d) = 28, 10.0, 0.8) end"


def _dias(ano):
    return f"(select cast(d as date) d from generate_series(date '{ano}-01-01', date '{ano}-12-31', interval 1 day) t(d))"


def _hidro(ano, onde="true"):
    return f"""select d din_instante, cod cod_usina, sub id_subsistema, cast(f * {VAZAO} as varchar) val_vazaonatural from {_dias(ano)}, {USINAS} where {onde}
               union all select d, 9, 'SE', '500.0' from {_dias(ano)}"""  # vazão que não vira energia na própria usina


def _ena(ano):
    # A usina 9 recebe água desviada: a ENA dela não acompanha a vazão. Belo Monte (288) usa Pimental (314) menos a reserva do mês, até o teto.
    return f"""select cast(d as varchar) ena_data, cod cod_resplanejamento, sub id_subsistema, k * f * {VAZAO} ena_bruta_res_mwmed, mlt mlt_ena from {_dias(ano)}, {USINAS} where cod <> 314
               union all select cast(d as varchar), 9, 'SE', case when day(d) % 2 = 0 then 10.0 else 900.0 end, 40.0 from {_dias(ano)}
               union all select cast(d as varchar), 288, 'N', least(3000.0, 2 * (100 * {VAZAO} - 50 * month(d))), 1000.0 from {_dias(ano)}"""


@pytest.fixture
def ons(monkeypatch):
    """Vazão de 1998, 1999 e dos dois anos com ENA por usina; nada sai para a rede."""
    estado = {"onde": "true"}

    class Falso:
        politica = SimpleNamespace(paralelo=2)

        def __init__(self, fonte):
            assert fonte == "ons"

        def baixar(self, url, destino):
            tipo, ano = url.split("/")
            gravar(_hidro(ano, estado["onde"] if ano == "1999" else "true") if tipo == "hidro" else _ena(ano), destino)

    monkeypatch.setattr(historico, "Cliente", Falso)
    monkeypatch.setattr(historico.catalogo, "conjunto", lambda *a: {"id": "x"})
    monkeypatch.setattr(historico, "_urls", lambda conjunto, padrao: {a: f"hidro/{a}" for a in (1998, 1999, 2024, 2025)} if "hidrologicos" in conjunto else {a: f"ena/{a}" for a in (2024, 2025)})
    monkeypatch.setattr(historico, "DE", 1998)
    monkeypatch.setattr(historico, "ATE", 1999)
    return estado


def test_estimativa_usa_a_produtibilidade_de_hoje(ons, tmp_path):
    alvo = tmp_path / "ena.parquet"
    assert historico.reconstruir(lambda m: None, alvo) == []  # sem ENA publicada, não há com o que comparar
    v = {(d, m): (ena, mlt) for d, m, ena, mlt in duckdb.sql(f"""select dim, strftime(data, '%Y-%m'), avg(mwmed), avg(mlt) from '{alvo.as_posix()}' group by all""").fetchall()}
    assert len(v) == 4 * 24
    # Janeiro de 1998: vazão 11 na usina 1 e 22 na 2 -> 55 + 44 = 99 MWmed, sobre MLT de 160; a usina 9 fica fora do ajuste, mas a MLT dela conta.
    assert v["SE", "1998-01"] == (pytest.approx(99 / 160 * 200, abs=0.1), 200)
    assert v["S", "1999-03"] == (pytest.approx(13 * 1.1, abs=0.1), 50)
    # Norte: 2 × (1.100 − 50) em janeiro e 2 × (2.200 − 600) = 3.200, que bate no teto, em dezembro.
    assert v["N", "1998-01"] == (pytest.approx(2100, abs=1), 1000) and v["N", "1998-12"][0] == pytest.approx(3000, abs=1)


def test_buraco_na_vazao_nao_troca_o_arquivo(ons, tmp_path):
    alvo = tmp_path / "ena.parquet"
    historico.reconstruir(lambda m: None, alvo)
    antes = alvo.read_bytes()
    ons["onde"] = "not (sub = 'S' and d = date '1999-05-10')"
    with pytest.raises(ValueError, match=r"sem estimativa em S \(1 dias\)\. O arquivo anterior foi mantido"):
        historico.reconstruir(lambda m: None, alvo)
    assert alvo.read_bytes() == antes
