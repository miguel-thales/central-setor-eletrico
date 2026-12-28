"""ENA por ano hidrológico: a soma das usinas, os anos comparados nos mesmos dias, os fatos do alto da página e o que vai para o site."""
from datetime import date

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from central import ena, estatico, series, servidor

COLUNAS = "nom_reservatorio, nom_bacia, id_subsistema, ena_data, ena_bruta_res_mwmed, ena_bruta_res_percentualmlt, ena_armazenavel_res_mwmed, ena_armazenavel_res_percentualmlt, mlt_ena"
USINAS = """(values ('FURNAS', 'GRANDE', 'SE', 1.0, date '2000-01-01'), ('MARIMBONDO', 'GRANDE', 'SE', 2.0, date '2000-01-01'), ('JURUMIRIM', 'PARANAPANEMA', 'SE', 1.0, date '2000-01-01'),
                    ('ROSANA', 'PARANAPANEMA', 'S', 1.0, date '2000-01-01'), ('ITÁ', 'URUGUAI', 'S', 4.0, date '2000-01-01'), ('XINGO', 'SAO FRANCISCO', 'NE', 3.0, date '2000-01-01'),
                    ('TUCURUI', 'TOCANTINS', 'N', 5.0, date '2000-01-01'), ('SANTO ANTONIO', 'MADEIRA', 'SE', 2.0, date '2012-03-30'), ('JIRAU', 'MADEIRA', 'SE', 6.0, date '2016-02-01')) u(usina, bacia, s, k, desde)"""


@pytest.fixture
def aguas(bruto):
    """aguas(falta): nove usinas de 2000 a 2026. A MLT sobe todo mês, e todas têm a mesma parte dela: 150% em 26-27, 160% em 09-10 e de 50% a 100% nos outros anos."""
    def montar(falta: str = "false"):
        def dias(ate):
            return f"(select cast(d as date) d, year(d) - (month(d) < 10)::int a, 1 + month(d) / 10 m from generate_series(date '2000-09-01', date '{ate}', interval 1 day) t(d))"
        f = "case a when 2026 then 1.5 when 2009 then 1.6 else .5 + .02 * (a - 2000) end"
        bruto("ena_usina", f"select * from (select usina, bacia, s, d::varchar, 100 * k * m * {f}, 100 * {f}, 90 * k * m * {f}, 90 * {f}, 100 * k * m from {dias('2026-12-26')}, {USINAS} where d >= desde) t({COLUNAS})")
        bruto("ena_sub", f"""select d ena_data, s id_subsistema, sum(100 * k * m * {f}) ena_bruta_regiao_mwmed, any_value(100 * {f}) ena_bruta_regiao_percentualmlt, sum(90 * k * m * {f}) ena_armazenavel_regiao_mwmed,
                                    any_value(90 * {f}) ena_armazenavel_regiao_percentualmlt from {dias('2026-12-27')}, {USINAS} where d >= desde and not ({falta}) group by d, s""")
        assert not {"ena.usina", "ena.subsistema"} & set(series.construir())
    return montar


def dia(d: date) -> int:
    return (d - ena.DESDE).days


# ---------------------------------------------------------------- a série

def test_ena_zero_guarda_a_mlt_e_dia_repetido_vira_media(bruto):
    bruto("ena_usina", f"""select * from (values ('A', 'B', 'SE', '2026-01-01', 0.0, 0.0, 0.0, 0.0, 50.0), ('C', 'B', 'SE', '2026-01-01', 10.0, 20.0, 9.0, 18.0, 50.0),
                           ('C', 'B', 'SE', '2026-01-01', 30.0, 60.0, 9.0, 18.0, 50.0), ('D', 'B', 'SE', '2026-01-01', null, null, null, null, 50.0)) t({COLUNAS})""")
    assert "ena.usina" not in series.construir()
    assert series.ler("ena.usina")[["dim", "mwmed", "mlt", "pct"]].values.tolist() == [["A", 0, 50, 0], ["C", 20, 50, 40]]


def test_ano_hidrologico():
    assert [ena.ano_hidrologico(date(*d)) for d in ((2026, 9, 30), (2026, 10, 1), (2027, 9, 30))] == [2025, 2026, 2026]
    assert (ena.nome_do_ano(2026), ena.nome_do_ano(1999), ena.nome_do_ano(2009)) == ("26-27", "99-00", "09-10")

    def lugar(*d):
        return int(ena._lugar(pd.DatetimeIndex([date(*d)]))[0])
    assert lugar(2027, 3, 1) == lugar(2028, 3, 1) > lugar(2028, 2, 29) > lugar(2027, 2, 28)  # a mesma data cai no mesmo lugar, com ou sem 29/02
    assert lugar(2026, 10, 1) < lugar(2026, 12, 31) < lugar(2027, 1, 1) < lugar(2027, 9, 30)


# ---------------------------------------------------------------- os locais

def test_bacia_soma_as_usinas_e_a_de_dois_submercados_tem_partes(aguas):
    aguas()
    r = ena.resumo()
    l = {x["id"]: x for x in r["locais"]}
    assert [*l][:5] == ["sin", "se", "s", "ne", "n"] and len(l) == 5 + 6 + 2 + 9
    assert (l["bacia-paranapanema"]["sub"], l["bacia-paranapanema-se"]["sub"], l["bacia-paranapanema-s"]["toda"]) == (None, "SE", "bacia-paranapanema")
    assert "bacia-grande-se" not in l and l["usina-furnas"]["bacia"] == "bacia-grande" and (l["usina-ita"]["nome"], l["bacia-sao-francisco"]["nome"]) == ("ITÁ", "São Francisco")
    # Em dezembro, cada unidade de peso tem MLT de 220 MWmed e, em 26-27, ENA de 330.
    ultimo = {k: ena.local(k)["v"][-1] for k in ("usina-furnas", "bacia-grande", "bacia-paranapanema", "bacia-paranapanema-s", "se")}
    assert ultimo == {"usina-furnas": 330, "bacia-grande": 990, "bacia-paranapanema": 660, "bacia-paranapanema-s": 330, "se": 12 * 330}
    assert (l["se"]["ate"], l["bacia-grande"]["ate"], l["bacia-grande"]["mlt"], l["bacia-grande"]["antes"]) == ("2026-12-27", "2026-12-26", 660, 990)  # as usinas chegam um dia depois


def test_usina_que_entra_no_meio_da_historia(aguas):
    """Antes de o ONS publicar a ENA dela o dia fica vazio, e a MLT da soma só conta quem tem ENA no dia."""
    aguas()
    r = ena.local("bacia-madeira")
    assert (r["desde"], r["ate"], len(r["v"])) == ("2000-10-01", "2026-12-26", dia(date(2026, 12, 26)) + 1)
    assert r["v"][dia(date(2012, 3, 29))] is None and r["v"][dia(date(2012, 3, 30))] == pytest.approx(260 * .72)
    assert r["mlt"][:3] == [[0, None], [dia(date(2012, 3, 30)), 260], [dia(date(2012, 4, 1)), 280]]
    mlt = dict(map(tuple, r["mlt"]))
    assert mlt[dia(date(2016, 1, 1))] == 220 and mlt[dia(date(2016, 2, 1))] == 960  # Jirau entra em 1º de fevereiro
    assert {x["id"]: x["anos"] for x in ena.resumo()["locais"] if "madeira" in x["id"] or x["id"] in ("sin", "usina-jirau")} == {"sin": 27, "bacia-madeira": 15, "usina-jirau": 11}


def test_mlt_vai_em_trechos():
    assert ena._trechos(pd.Series([np.nan, np.nan, 10, 10.0004, 12, np.nan, 12])) == [[0, None], [2, 10], [4, 12], [5, None], [6, 12]]


# ---------------------------------------------------------------- as contas

def test_temporada_e_razao_das_somas_nos_mesmos_dias():
    t = pd.DataFrame({"mwmed": 50.0, "mlt": 100.0}, index=pd.date_range("2023-10-01", "2026-10-10"))
    t.loc["2026-10-01":"2026-10-05"], t.loc["2026-10-06":] = [10.0, 10.0], [30.0, 90.0]
    t.loc["2025-10-11":"2026-09-30", "mwmed"] = 900          # depois de 10/10, não entra
    t.loc["2024-10-01":"2024-10-02", ["mwmed", "mlt"]] = np.nan  # 8 dias de 10: o ano não se compara
    r = ena._temporada(t)
    assert [*r.index] == [2023, 2025, 2026] and r["mwmed"].tolist() == [50, 50, 20] and r["pct"].tolist() == pytest.approx([50, 50, 40])  # a média dos percentuais daria 67
    assert ena._posicao(r) == {"posicao": 3, "anos": 3}
    assert [ena._pela_ponta(p, 26) for p in (1, 13, 14, 24, 26)] == [(1, "maior"), (13, "maior"), (13, "menor"), (3, "menor"), (1, "menor")] and ena._pela_ponta(14, 27) == (14, "maior")
    t.loc["2026-10-01":, "mlt"] = 0  # usina nova, ainda sem MLT: não ganha posição
    assert [*ena._temporada(t).index] == [2023, 2025]


def test_fatos_do_alto_da_pagina(aguas):
    aguas()
    r = ena.resumo()
    f = {x["tema"]: x["texto"] for x in r["fatos"]}
    assert f["Agora"] == "Em 27/12, o SIN teve 8.250 MWmed, 150% da MLT. Sudeste/Centro-Oeste com 150%, Sul com 150%, Nordeste com 150% e Norte com 150%."
    assert f["Temporada 26-27"] == "De 01/10 a 27/12, o SIN teve 150,0% da MLT, a 2ª maior em 27 anos hidrológicos; a maior é a de 09-10, com 160,0%. Por submercado, contando da maior: SE/CO 2ª, S 2ª, NE 2ª e N 2ª."
    assert "100,0% da MLT" in f["Contra 25-26"] and f["Contra 25-26"].endswith(", +50%.")
    assert r["dias"]["datas"] == [f"2026-12-{d}" for d in range(19, 28)] and r["dias"]["SIN"] == {"mwmed": [8250] * 9, "mlt": [5500] * 9}


@pytest.mark.parametrize("depois, esperado", [
    ([40, 90, 130, 100], "caiu 40 MWmed, 10%: SE/CO +20 e S −60. As bacias que mais mudaram: Iguaçu (−60), Tietê (+30) e Grande (−10)."),
    ([190, 11, 100, 100], "quase não mudou (+1 MWmed): SE/CO −89 e S +90. As bacias que mais mudaram: Iguaçu (+90), Grande (−89) e Tietê (0)."),  # um sobe, o outro desce
    ([100, 100, 150, None], "subiu 50 MWmed, 17%: SE/CO +50 e S 0. As bacias que mais mudaram: Tietê (+50), Grande (0) e Iguaçu (0)."),            # D não tem o último dia: não é queda
])
def test_o_que_mudou_na_semana(depois, esperado):
    v = pd.DataFrame(100.0, index=pd.date_range("2026-12-19", "2026-12-26"), columns=["A", "B", "C", "D"])
    v.loc["2026-12-26"] = depois
    cadastro = pd.DataFrame({"bacia": ["IGUACU", "GRANDE", "TIETE", "TIETE"], "sub": ["S", "SE", "SE", "SE"]}, index=["A", "B", "C", "D"])
    assert ena._semana(v, cadastro) == "De 19/12 a 26/12, a ENA do SIN " + esperado and ena._semana(v.iloc[1:], cadastro) is None


@pytest.mark.parametrize("falta, esperado", [("false", {}), ("usina = 'FURNAS' and d = date '2026-12-27'", {"SIN": 4.0, "SE": 8.3})])
def test_ultimo_dia_sem_todas_as_usinas(aguas, falta, esperado):
    """O ONS às vezes solta o dia antes de receber todas as usinas: a ENA cai sem a água ter caído, e a tela avisa."""
    aguas(falta)
    r = ena.resumo()
    assert r["incompleto"] == esperado and (next(l for l in r["locais"] if l["id"] == "se")["antes"] is None) is bool(esperado)


def test_mlt_revista_nao_e_dia_incompleto():
    """Se o ONS baixar a MLT de um ano para o outro, o aviso só pode errar no dia 1º: dali em diante o próprio mês serve de régua."""
    mlt = pd.Series(100.0, index=pd.date_range("2026-01-01", "2027-01-05"))
    mlt["2027-01-01":] = 95
    assert ena._faltando(mlt.to_frame("mlt")) == 0 and ena._faltando(mlt[:"2027-01-01"].to_frame("mlt")) == pytest.approx(5)
    mlt["2027-01-05"] = 90
    assert ena._faltando(mlt.to_frame("mlt")) == pytest.approx(100 * 5 / 95)


def test_a_primeira_semana_ainda_nao_e_temporada():
    d = pd.date_range("2000-10-01", "2026-10-07")
    s = {k: pd.DataFrame({"mwmed": 50.0, "mlt": 100.0}, index=d) for k in ena.TODOS}
    assert ena._na_temporada({k: x[:"2026-10-06"] for k, x in s.items()}) == [] and len(ena._na_temporada(s)) == 2


# ---------------------------------------------------------------- servidor e site

def test_cada_local_vai_para_o_servidor_e_para_o_site(aguas):
    aguas()
    rotas = estatico.rotas_ena()
    assert len(rotas) == 22 and rotas["ena-local/usina-furnas"]()["nome"] == "FURNAS" and "ena.usina" in estatico.FORA
    web = TestClient(servidor.app)
    assert web.get("/dados/ena.json").json() == ena.resumo() and web.get("/dados/ena-local/bacia-grande.json").json() == ena.local("bacia-grande")
    assert web.get("/dados/ena-local/marte.json").status_code == 404


def test_conta_que_falha_nao_impede_o_site_de_sair(monkeypatch):
    assert estatico.rotas_ena() == {}  # sem dados

    def quebra():
        raise ZeroDivisionError
    monkeypatch.setattr(ena, "resumo", quebra)
    assert estatico.rotas_ena() == {}
