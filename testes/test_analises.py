"""Análises da mesa sobre dados de conta conhecida: PMO, sobra de energia, GSF, forma do preço, programa do dia e o que está fora do comum."""
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from central import config, forma, gsf, painel, pmo, programa, radar, sobra
from central.deposito import con, gravar, gravar_tabela
from central.series import arquivo, registro

SUBS = "(values ('SE'), ('S'), ('NE'), ('N')) s(q)"


@pytest.fixture
def serie():
    """serie(id, sql): grava uma série pronta, sem passar pelos arquivos brutos. O campo que o SELECT não traz fica vazio."""
    def montar(id, sql):
        with con() as c:
            tem = {l[0] for l in c.execute(f"describe ({sql})").fetchall()}
        return gravar(f"select *{''.join(f', null::double {x}' for x in registro()[id].campos if x not in tem)} from ({sql})", arquivo(id))

    return montar


def horas(de, ate):
    return f"generate_series(timestamp '{de} 00:00', timestamp '{ate} 23:00', interval 1 hour) t(h)"


def dias(de, ate):
    return f"(select cast(d as date) d from generate_series(date '{de}', date '{ate}', interval 1 day) t(d))"


def fatos(r) -> dict[str, str]:
    json.dumps(r, allow_nan=False, default=str)  # vai inteiro para a tela
    return {f["tema"]: f["texto"] for f in r["fatos"]}


# ---------------------------------------------------------------- PMO

UNIFORME = np.linspace(0, 100, 21)[None]


@pytest.mark.parametrize("piso, teto, esperado", [(20, 80, 50), (0, 100, 50), (50, 100, 62.5), (0, 30, 25.5), (100, 200, 100), (-9, 0, 0)])
def test_pld_esperado_de_cenarios_espalhados_por_igual(piso, teto, esperado):
    assert pmo.pld_esperado(UNIFORME, np.array([50.0]), np.array([float(piso)]), np.array([float(teto)]))[0] == pytest.approx(esperado)


def test_pld_esperado_acerta_a_media_dos_cenarios_que_o_ons_nao_publica():
    """Dois mil cenários com metade em zero e cauda longa, como o CMO: só com os percentis, a conta chega perto da média verdadeira."""
    sorte = np.random.default_rng(1)
    for mu in (2, 3.5, 5):
        x = np.where(sorte.random(2000) < .5, 0, sorte.lognormal(mu, 1.2, 2000))
        real = np.clip(x, 57.31, 785.27).mean()
        assert pmo.pld_esperado(np.percentile(x, range(0, 101, 5))[None], np.array([x.mean()]), np.array([57.31]), np.array([785.27]))[0] == pytest.approx(real, rel=.03)


def test_parte_dos_cenarios_ate_um_valor():
    zeros = np.r_[np.zeros(11), np.arange(10, 110, 10)][None]  # metade em zero
    assert pmo.ate(np.vstack([UNIFORME, UNIFORME, UNIFORME, zeros, zeros]), np.array([33.0, -1, 100, 0, 5])).tolist() == pytest.approx([33, 0, 100, 50, 52.5])


@pytest.fixture
def edicao(bruto):
    """edicao(mês, CMO de 2027 em SE/CO, ENA, CMO de 2028): uma edição do PMO. Em S o CMO é zero; nos outros, igual ao de SE/CO. Só vai a 2028 quando se dá o CMO de lá."""
    def montar(e, cmo, ena, depois=None):
        c = f"""case when v = 'CMO' then case when q in ('SIN', 'S') or m < date '2027-01-01' then 0.0 when m < date '2028-01-01' then {cmo}.0 else {depois or 0}.0 end when v = 'ENAA' then {ena}.0
                when v in ('EARPI', 'EARPF') then 50.0 when v = 'GTER' then 20.0 else 40.0 end"""
        bruto("pmo", f"""select '{e}' pmo, cast(m as date) mes, q dim, v variavel, {c} media, {', '.join(f'{c} p{p}' for p in range(0, 101, 5))}
                         from generate_series(date '{e}-01', date '{2027 if depois is None else 2028}-12-01', interval 1 month) t(m), (values ('SE'), ('S'), ('NE'), ('N'), ('SIN')) s(q),
                              (values ('CMO'), ('ENAA'), ('EARPI'), ('EARPF'), ('GTER'), ('GUNS'), ('MERL')) w(v)""", e.replace("-", "_"))

    return montar


@pytest.fixture
def edicoes(edicao, serie):
    """Três edições, de outubro a dezembro de 2026. O CMO de 2027 em SE/CO cai de 200 para 100."""
    for e in (("2026-10", 200, 100), ("2026-11", 200, 100), ("2026-12", 100, 110)):
        edicao(*e)
    serie("pld.diario", f"select d as data, q dim, 60.0 medio, 60.0 minimo, 60.0 maximo from {dias('2026-10-01', '2026-12-20')}, {SUBS}")


def test_pmo_compara_as_edicoes(edicoes):
    r = pmo.resumo()
    f = fatos(r)
    assert f["PLD esperado de 2027"] == ("Na simulação do PMO de dezembro de 2026, o PLD esperado de 2027 em SE/CO é R$ 100/MWh, com o piso em R$ 46,32; na edição anterior era R$ 200. "
                                         "Os outros submercados: S (R$ 46).")
    assert f["O que mudou desde novembro"] == "PLD esperado de 2027 −100 R$/MWh desde a edição anterior. Nas premissas de 2027: ENA de maio a novembro +10,0% e ENA de janeiro a abril +10,0%."
    assert f["Chance de piso"] == "De dezembro de 2026, em todos os meses, ao menos 90% dos cenários têm CMO médio até o piso em SE/CO."
    assert f["Mês mais caro"] == "Até o fim de 2027, o maior PLD esperado em SE/CO é o de janeiro de 2027, R$ 100. Um em cada dez cenários passa de R$ 100 de CMO nesse mês; metade fica até R$ 100."
    assert r["quadro"]["S"]["pld"][:2] == [57.3, 46.3] and r["quadro"]["SE"]["no_piso"][:2] == [100, 0] and r["quadro"]["SE"]["anterior"][1] == 200
    assert [a["2027"] for a in r["anos"]["SE"]] == [200, 200, 100] and r["resto"] == 2026 and r["repetidos"] == []
    m = r["matriz"]
    k = m["meses"].index("2027-01")
    assert [l[k] for l in m["valores"]["SE"]] == [200, 200, 100] and m["valores"]["SE"][2][m["meses"].index("2026-11")] is None and m["corrente"] == "2026-12"
    assert r["erro"] == []  # outubro e novembro já fecharam, mas dois casos não medem erro
    assert pmo.destaque() == {"tema": "Projeção do PMO", "texto": f["PLD esperado de 2027"]}


def test_pmo_de_janeiro_fala_do_ano_que_comeca(edicao):
    """A edição de janeiro cobre o próprio ano inteiro: é dele que a mesa quer saber, e não do seguinte."""
    edicao("2026-12", 200, 100, 300)
    edicao("2027-01", 100, 110, 300)
    r = pmo.resumo()
    f = fatos(r)
    assert r["seguinte"] == 2027 and r["resto"] is None and [a["2027"] for a in r["anos"]["SE"]] == [200, 100]
    assert pmo.destaque()["texto"] == f["PLD esperado de 2027"] == ("Na simulação do PMO de janeiro de 2027, o PLD esperado de 2027 em SE/CO é R$ 100/MWh, com o piso em R$ 46,32; "
                                                                    "na edição anterior era R$ 200. Os outros submercados: S (R$ 46).")
    assert f["O que mudou desde dezembro"].startswith("PLD esperado de 2027 −100 R$/MWh desde a edição anterior. Nas premissas de 2027: ENA de ")
    assert f["Mês mais caro"].startswith("Até o fim de 2027, ") and all(p["valores"]["2027-01"] is not None for p in r["premissas"])


def test_pmo_no_meio_do_ano_junta_o_que_falta_dele_e_o_seguinte(edicao):
    edicao("2027-02", 120, 100, 300)
    edicao("2027-03", 100, 100, 300)
    r = pmo.resumo()
    f = fatos(r)
    assert (r["seguinte"], r["resto"]) == (2028, 2027)
    assert f["PLD esperado"] == ("Na simulação do PMO de março de 2027, o PLD esperado em SE/CO é R$ 100/MWh de março a dezembro e R$ 300/MWh em 2028, com o piso em R$ 46,32; "
                                 "na edição anterior eram R$ 120 e R$ 300. Os outros submercados: S (R$ 46 e R$ 46).")
    assert "O que mudou desde fevereiro" not in f  # o de 2028 ficou igual


def test_serie_do_pmo_se_grava_uma_vez(edicoes):
    avisos = []
    assert pmo.derivar(avisos.append) == {} and pmo.derivar(avisos.append) == {} and avisos == ["PLD esperado de cada PMO"]
    from central import series
    assert "pmo.pld" not in series.construir()
    s = series.ler("pmo.pld", "SE")
    assert [str(d.date()) for d in s.index] == ["2026-10-01", "2026-11-01", "2026-12-01"] and s["seguinte"].tolist() == [200, 200, 100] and s["corrente"].tolist() == pytest.approx([57.31] * 3)


def test_pmo_sem_dados():
    assert pmo.derivar() == {} and pmo.destaque() is None


# ---------------------------------------------------------------- sobra de energia

def _sobra(bruto, ate="2026-12-25", vertida_ate=None):
    """Um ano atrás a sobra era de 3 GW; agora são 6 GW de água e, das 8h às 17h, 12 GW de solar. A eólica perde 1 GW em toda hora."""
    d = lambda a, b: f"(select dia, hora from {dias(a, b).replace(' d from', ' dia from')}, range(24) r(hora))"
    novo = lambda x, y: f"case when dia >= date '2026-12-01' then {x} else {y} end"
    bruto("vertida", f"""select dia, hora, 'SE' dim, null::varchar usina, 1000.0 geracao, 0.0 vertida, {novo(6000.0, 2000.0)} turbinavel from {d('2025-12-01', vertida_ate or ate)}
                         union all select dia, null, 'SE', 'JUPIA', 1000.0, 0.0, 24 * 6000.0 from {dias('2026-11-01', vertida_ate or ate).replace(' d from', ' dia from')}""", "2026_12")
    for f, uf, corte, usina in (("eolica", "RN", "1000.0", 24000), ("solar", "MG", f"case when hora between 8 and 17 then {novo(12000.0, 0.0)} else 0 end", 120000)):
        bruto(f"cortes_{f}", f"""select dia, hora, 'NE' dim, '{uf}' uf, 'ENE' razao, null::varchar usina, 9000.0 geracao, {corte} corte from {d('2025-12-01', ate)}
                                 union all select dia, null, 'NE', '{uf}', null, 'CONJ. {f.upper()}', 24 * 9000.0, {usina}.0 from {dias('2026-11-01', ate).replace(' d from', ' dia from')}""", "2026_12")


def test_sobra_soma_agua_e_corte(bruto, serie):
    _sobra(bruto)
    # O PLD fica no piso sempre que a sobra passa de 15 GW.
    serie("pld.horario", f"select h as data, 'SE' dim, case when hour(h) between 8 and 17 and h >= timestamp '2026-12-01' then 57.31 else 200.0 end pld from {horas('2025-12-01', '2026-12-25')}")
    r = sobra.resumo()
    f = fatos(r)
    assert f["Sobra do mês"] == "Em dezembro de 2026, até o dia 25, o sistema deixou de gerar 12,0 GW médios: 6,0 GW de água vertida com máquina disponível e 6,0 GW de corte em eólicas e solares. Um ano antes eram 3,0 GW."
    assert f["Quanto se cortou"] == "No mesmo mês, o ONS cortou 10,0% do que as eólicas podiam gerar e 35,7% das solares, contra 10,0% e 0,0% um ano antes."
    assert f["Hora e preço"] == ("No mesmo período a sobra chega a 16,3 GW às 8h, na média dos dias, e cai a 6,3 GW às 0h. "
                                 "Nos últimos 12 meses, com 15 GW ou mais de sobra o PLD de SE/CO ficou no piso em 100% das horas; com 3 a 6 GW, em 0%.")
    assert r["preco"][-1] == {"faixa": "15 GW ou mais", "horas": 250, "no_piso": 100, "mediana": 57} and [p["faixa"] for p in r["preco"]] == ["3 a 6 GW", "6 a 10 GW", "15 GW ou mais"]
    assert r["janela"] == {"de": "2026-11-26", "ate": "2026-12-25", "dias": 30} and r["mensal"]["vertida"][-1] == 6000 and r["razoes"]["valores"]["solar"]["ENE"][-1] == 5000
    assert [(e["fonte"], e["uf"], e["corte"]) for e in r["estados"]] == [("solar", "MG", 5000), ("eolica", "RN", 1000)] and r["vertedouros"][0]["usina"] == "JUPIA"
    assert sobra.destaque()["texto"] == f["Sobra do mês"]


def test_sobra_no_comeco_do_mes_espera_as_tres_parcelas(bruto):
    """Em 1º e 2 de janeiro só o corte já saiu: o texto fica em dezembro, com o mês inteiro."""
    _sobra(bruto, ate="2027-01-02", vertida_ate="2026-12-31")
    f = fatos(sobra.resumo())
    assert f["Sobra do mês"].startswith("Em dezembro de 2026 o sistema deixou de gerar 12,0 GW médios") and "10,0% do que as eólicas" in f["Quanto se cortou"]


def test_sobra_precisa_das_tres_fontes(bruto):
    bruto("vertida", "select 1 a")
    assert sobra.destaque() is None


# ---------------------------------------------------------------- GSF

@pytest.fixture
def mre(serie, monkeypatch):
    oficial = config.EXTERNOS / "gsf_oficial.csv"
    oficial.write_text("mes;gsf;fonte\n2026-10;81,00;CCEE\n2026-11;79,00;CCEE\n", "utf-8")
    monkeypatch.setattr(gsf, "OFICIAL", oficial)

    def montar(ate="2026-12-24", garantia_ate="2026-12-01"):
        """80% da garantia física em 2026 e 70% em 2025; o PLD de SE/CO é 100 e, nas horas em que a hidráulica gera o dobro, 200."""
        g = "case when year(d) = 2025 then 42000.0 else 48000.0 end"
        serie("balanco.diario", f"select d as data, 'SIN' dim, {g} hidraulica from {dias('2025-01-01', ate)}")
        serie("gsf.mensal", f"""select cast(m as date) as data, 'MRE' dim, case when year(m) = 2025 then 70.0 else 80.0 end gsf, case when year(m) = 2025 then 42000.0 else 48000.0 end geracao, 60000.0 garantia
                                from generate_series(date '2025-01-01', date '{garantia_ate}', interval 1 month) t(m)""")
        serie("balanco.horario", f"select h as data, 'SIN' dim, case when hour(h) >= 12 then 60000.0 else 30000.0 end hidraulica from {horas('2026-01-01', ate)}")
        serie("pld.horario", f"select h as data, 'SE' dim, case when hour(h) >= 12 then 200.0 else 100.0 end pld from {horas('2026-01-01', ate)}")

    return montar


def test_gsf_do_mes_do_ano_e_quanto_custa(mre):
    mre()
    r = gsf.resumo()
    f = fatos(r)
    assert f["GSF do mês"] == "Em dezembro de 2026, até o dia 24, as hidrelétricas geraram 80,0% da garantia física do MRE, contra 70,0% em dezembro de 2025."
    assert f["No ano"] == "De janeiro a dezembro, o GSF de 2026 está em 80,0%; o de 2025 fechou em 70,0%."
    # O PLD pesa pela geração da hora: (100 + 2 x 200) / 3 = 166,67. Falta 20% da garantia física: R$ 33 por MWh vendido.
    assert r["meses"][-1]["pld"] == 166.67 and r["meses"][-1]["custo"] == 33.3 and "cerca de R$ 33 por MWh" in f["Quanto isso custa"]
    assert r["conferencia"] == {"n": 2, "medio": 1, "maior": 1, "de": "2026-10", "ate": "2026-11"} and "errou 1,0 ponto em média e 1,0 no pior mês" in f["Confiança"]
    assert (len(r["corrente"]["dias"]), r["corrente"]["acumulado"][-1], r["corrente"]["ano_anterior"]) == (24, 80, 70)
    assert gsf.destaque()["texto"].endswith("contra 70,0% em dezembro de 2025; no ano, 80,0%.")


def test_gsf_em_janeiro_espera_a_garantia_fisica_do_ano(mre):
    """A CCEE publica a sazonalização em fevereiro: até lá a página fica com o último mês que tem os dois lados."""
    mre(ate="2027-01-20")
    r = gsf.resumo()
    assert r["corrente"] == {} and r["ate"] == "2027-01-20" and fatos(r)["GSF do mês"].startswith("Em dezembro de 2026 as hidrelétricas geraram 80,0%")


def test_garantia_contabilizada_vale_mais_do_que_a_sazonalizada(bruto):
    from central import series
    hora = horas("2026-10-01", "2026-12-04")
    bruto("balanco", f"select h din_instante, 'SIN' id_subsistema, 40000.0 val_gerhidraulica, 1.0 val_gertermica, 1.0 val_gereolica, 1.0 val_gersolar, 40003.0 val_carga, 0.0 val_intercambio from {hora}")
    bruto("sazonalizacao", "select * from (values ('202610', '40000,0'), ('202611', '50000,0'), ('202612', '50000,0')) t(MES_REFERENCIA, GARANTIA_FISICA_SAZONALIZADA)")
    bruto("mre_mensal", "select '202610' MES_REFERENCIA, '80000.0' GARANTIA_FISICA_SAZONALIZADA_MRE")
    assert series.construir().get("gsf.mensal") is None
    s = series.ler("gsf.mensal", "MRE")
    assert s["gsf"].tolist() == [50, 80] and s["garantia"].tolist() == [80000, 50000]  # dezembro ainda tem só quatro dias


# ---------------------------------------------------------------- forma do preço e carga líquida

@pytest.fixture
def precos(serie):
    """Solar só das 9h às 15h, quando o PLD está no piso; às 19h ele vai a R$ 500. Em março, o Sul fica R$ 100 acima em metade do dia."""
    ano = "case when year(h) = 2025 then 0.5 else 1 end"
    serie("pld.horario", f"""select h as data, q dim, (case when hour(h) between 9 and 15 then case when year(h) = 2025 then 58.60 else 57.31 end when hour(h) = 19 then 500.0 else 200.0 end)
                                   + case when q = 'S' and month(h) = 3 and hour(h) < 12 then 100.0 else 0 end pld from {horas('2025-01-01', '2026-12-25')}, {SUBS}""")
    serie("balanco.horario", f"""select h as data, q dim, 100000.0 carga, case when hour(h) between 9 and 15 then 60000.0 * {ano} else 0 end solar, 10000.0 eolica, 50000.0 hidraulica, 50.0 termica
                                 from {horas('2025-01-01', '2026-12-25')}, (values ('SIN'), ('SE'), ('S'), ('NE'), ('N')) s(q)""")


def test_forma_do_preco(precos):
    r = forma.resumo()
    f = fatos(r)
    assert f["Dentro do dia"].startswith("Em dezembro de 2026, até o dia 25, a hora mais cara em SE/CO foi a das 19h, com R$ 500 na média; em 7 das 24 horas a média não passou de R$ 57.")
    # Preço médio simples: (7 x 57,31 + 500 + 16 x 200) / 24 = 170,9. A solar só vê o piso: 34%.
    assert r["captura"]["SE"]["ano"]["solar"][-1] == 34 and r["captura"]["SE"]["ano"]["eolica"][-1] == 100 and "termica" not in r["captura"]["SE"]["ano"]  # 50 MW não dizem nada
    d = r["dia"]["SE"]
    assert (d["barato"][-1], d["caro"][-1], d["no_piso"][-1]) == (57, 275, 29)
    assert f["Entre submercados"].startswith("Nos últimos três meses eles andaram juntos em todas as horas. A maior diferença média dos últimos 12 meses foi a do S em março de 2026: +50 R$/MWh")
    # Nos últimos 365 dias, os cinco últimos dias de 2025 ainda tinham metade da solar.
    assert [(p["faixa"], p["no_piso"]) for p in r["participacao"]] == [("Menos de 15%", 0), ("40% a 45%", 100), ("55% ou mais", 100)]
    assert f["O que leva ao piso"] == ("Nos últimos 12 meses, quando eólica e solar atendiam 55% ou mais da carga do SIN, o PLD de SE/CO ficou no piso em 100% das horas; de 40% a 45%, em 100%; com menos de 15%, em 0%.")
    assert r["mapa"]["meses"][-1] == "2026-12" and len(r["mapa"]["valores"]["S"]) == 24 and forma.destaque()["tema"] == "Preço por hora"


def test_forma_do_preco_nos_primeiros_dias_do_ano(precos, serie):
    """Em 2 de janeiro o PLD já é do ano novo, todo no piso, e a geração publicada ainda para em dezembro."""
    pld = str(arquivo("pld.horario")).replace("\\", "/")
    serie("pld.horario", f"select data, dim, pld from (from read_parquet('{pld}')) union all select h, q, 46.32 from {horas('2027-01-01', '2027-01-02')}, {SUBS}")
    r = forma.resumo()
    f = fatos(r)
    assert f["Dentro do dia"] == ("Em janeiro de 2027, até o dia 2, o PLD de SE/CO ficou no piso em todas as horas, R$ 46/MWh. "
                                  "Em 12 meses, a maior diferença entre as 4 horas mais caras e as 4 mais baratas do dia foi de R$ 218, em janeiro de 2026.")
    assert r["ano"] == "2026" and f["Quanto cada fonte recebe"].startswith("Preço médio que a geração encontrou em 2026, em relação ao preço médio do ano: a solar em SE/CO, 34% (34% em 2025)")
    assert r["captura"]["SE"]["ano"]["solar"][-2:] == [34, None] and set(r["captura"]["SE"]["mes"]) == {"simples", "solar", "eolica", "hidraulica", "carga"}


def test_carga_liquida_e_a_rampa(precos):
    r = forma.liquida("SIN")
    f = fatos(r)
    assert list(r["perfis"]) == ["2025", "2026"] and r["perfis"]["2026"][12] == 30000 and r["perfis"]["2026"][19] == 90000 and r["perfis"]["2025"][12] == 60000
    assert (r["minimo"][-1], r["maximo"][-1], r["rampa"][-1], r["rampa_maxima"][-1], r["parte"][-1]) == (30000, 90000, 60000, 60000, 27.5) and 9 <= r["hora_do_minimo"] <= 15
    assert f["Carga líquida"].endswith("variou em média 60,0 GW dentro do dia, de 30,0 a 90,0 GW, com o mínimo às 9h. Um ano antes a variação era de 30,0 GW.")
    with pytest.raises(FileNotFoundError):
        arquivo("balanco.horario").unlink()
        forma.liquida("SIN")


# ---------------------------------------------------------------- programa do dia

@pytest.mark.parametrize("no_arquivo, esperado", [("UTE UT.IBIRITE P0", "Ibirité"), ("U.JLACERDA C", "J. Lacerda C"), ("UTE C.S.TUBARAO", "Siderúrgica de Tubarão"), ("UTE  PORTO DO ACU II", "Porto do Açu II"),
                                                  ("CONJUNTO TERMELETRICO X", "Conj. X"), ("UTE", "Ute")])
def test_nome_de_usina(no_arquivo, esperado):
    assert programa.nome_de_usina(no_arquivo) == esperado


@pytest.fixture
def programado(bruto):
    """Oito dias. Em 28/12 a hidráulica sobe 10 GW, a UTE A entra por mérito e a UTE B, que o ONS não despacha, segue igual."""
    motivos = lambda merito: ", ".join(f"{merito if m == 'merito' else 0}.0 {m}" for m in ("inflexibilidade", "eletrica", "unit", "energetica", "exportacao", "merito"))
    for d in range(21, 29):
        novo = d == 28
        bruto("programa", f"""select date '2026-12-{d}' dia, p patamar, 'SE' dim, f fonte, null::varchar usina, mw programado, {motivos(0)} from range(1, 49) t(p),
                                (values ('hidraulica', {50000 if novo else 40000}.0), ('solar', 10000.0), ('eolica', 10000.0), ('termica', {1500 if novo else 1000}.0)) s(f, mw)
                              union all select date '2026-12-{d}', null, 'SE', 'termica', 'UTE B', 48 * 1000.0, {motivos(0)}
                              {f"union all select date '2026-12-28', null, 'SE', 'termica', 'UTE A', 48 * 500.0, {motivos(48 * 500)}" if novo else ''}""", f"2026_12_{d}")
        bruto("previsto", f"""select date '2026-12-{d}' dia, p patamar, f fonte, 10000.0 previsto, 10000.0 - c programado, c corte from range(1, 49) t(p), (values ('eolica', 0.0), ('solar', {5000 if d == 27 else 200}.0)) s(f, c)""", f"2026_12_{d}")


def test_programa_do_dia(programado):
    r = programa.resumo()
    f = fatos(r)
    assert f["Programa do dia"] == ("Para segunda-feira, 28/12, o ONS programou 71,5 GW médios no SIN: hidráulica 70%, solar 14%, eólica 14% e térmica 2%. "
                                    "São 10,5 GW a mais que na véspera e 10,5 GW a mais que no mesmo dia da semana anterior.")
    assert f["Térmicas"] == "São 1,5 GW de térmicas: 1,0 GW de biomassa e outras que o ONS não despacha e 0,5 GW por ordem de mérito. Contra uma semana antes, em MWmed, sobem A (+500)."
    assert f["Corte já programado"] == "O programa de 28/12 já tira 200 MWmed do que eólicas e solares podiam gerar, 1,0% do previsto. O maior corte em 30 dias foi o de 27/12, domingo: 5.000 MWmed, 25,0%."
    assert [(t["usina"], t["dia"], t["vespera"], t["motivo"]) for t in r["termicas"]] == [("B", 1000, 1000, "outras"), ("A", 500, 0, "merito")] and r["carga"] is None and r["medido"] == {}
    assert r["curva"]["SIN"]["hidraulica"] == [50000] * 48 and r["curva_semana"]["SIN"] == [61000] * 48 and r["corte_do_dia"]["solar"] == [200] * 48
    # Na Mesa, o corte de hoje entra sem a lembrança do maior de 30 dias.
    assert programa.destaque()["texto"] == f["Programa do dia"] + " O programa de 28/12 já tira 200 MWmed do que eólicas e solares podiam gerar, 1,0% do previsto."


@pytest.mark.parametrize("acima, na_mesa", [(1.0, False), (6.0, True)])
def test_carga_longe_do_programa_vai_para_a_mesa(programado, bruto, acima, na_mesa):
    from central import series
    for qual, ate, k in (("programada", "2026-12-28 23:30", 1), ("verificada", "2026-12-28 09:00", 1 + acima / 100)):
        bruto("carga_api", f"select cast(h as timestamp) as data, q dim, 10000.0 * case when q = 'N' then 1 else {k} end mw from generate_series(timestamp '2026-12-20 00:00', timestamp '{ate}', interval 30 minute) t(h), {SUBS}", qual)
    series.construir()
    q = programa.resumo()["carga"]
    assert (q["dias"][0], q["dias"][-1], q["ate"], q["inicio"]) == ("2026-12-20", "2026-12-27", "2026-12-28T09:00", "2026-12-26") and q["desvio"]["SE"][-1] == acima and q["desvio"]["SIN"][-1] == pytest.approx(.75 * acima, abs=.06)
    assert q["curva"]["SIN"]["programada"] == [40000] * 144 and q["curva"]["SIN"]["verificada"][-30:] == [q["curva"]["SIN"]["verificada"][0]] + [None] * 29
    texto = programa.destaque()["texto"]
    assert ("Em 27/12, a carga do SIN ficou 4,5% acima da programada: +6,0% em SE/CO, +6,0% em S e +6,0% em NE." in texto) is na_mesa


# ---------------------------------------------------------------- fora do comum e recordes

def _anos(valores: dict[int, float], fim="2026-12-26") -> pd.Series:
    """O mesmo valor em todo dia de cada ano."""
    d = pd.date_range(f"{min(valores)}-01-01", fim)
    return pd.Series([valores[a] for a in d.year], index=d, dtype=float)


def test_posicao_na_data_conta_so_as_pontas():
    base = {a: 100.0 + a - 2000 for a in range(2000, 2026)}
    p = radar.posicao(_anos(base | {2026: 500}), 7)
    assert (p["lado"], p["posicao"], p["anos"], p["valor"], p["dias"], p["data"], p["desde"]) == ("alto", 1, 27, 500, radar.MEMORIA, "2026-12-26", 2000)
    assert radar.posicao(_anos(base | {2026: 101.5}), 7)["posicao"] == 3 and radar.posicao(_anos(base | {2026: 101.5}), 7)["lado"] == "baixo"
    assert radar.posicao(_anos(base | {2026: 112}), 7) is None  # no meio
    assert radar.posicao(_anos({a: v for a, v in (base | {2026: 500}).items() if a > 2013}), 7) is None  # menos de 15 anos não dizem nada
    assert radar.posicao(_anos(dict.fromkeys(range(2000, 2027), 5.0)), 7) is None  # tudo igual
    s = _anos(base | {2026: 112})
    s["2026-12-17":] = 900
    assert radar.posicao(s, 1)["dias"] == 10  # entrou nos 10% mais altos em 17/12


def test_posicao_em_29_de_fevereiro():
    assert radar.posicao(_anos({a: 1.0 * (a - 1999) for a in range(2000, 2029)}, "2028-02-29"), 1)["posicao"] == 1


@pytest.fixture
def agua(serie):
    """27 anos: a ENA do Sul nunca foi tão alta, a do Norte é a segunda menor, e o Paraná puxa a conta das bacias."""
    v = lambda q: f"case when {q} = 'S' then case year(d) when 2026 then 300.0 else 100.0 + year(d) - 2000 end when {q} = 'N' then case year(d) when 2026 then 40.5 when 2000 then 40.0 else 50.0 + year(d) - 2000 end else 100.0 + 10 * sin(year(d)) end"
    d = dias("2000-01-01", "2026-12-26")
    serie("ena.longa", f"select d as data, q dim, 1.0 mwmed, 1.0 mlt, {v('q')} pct from {d}, (values ('SIN'), ('SE'), ('S'), ('NE'), ('N')) s(q)")
    serie("ena.bacia", f"select d as data, q dim, 1.0 mwmed, m mlt, {v('v')} pct from {d}, (values ('PARANA', 5000.0, 'S'), ('ITABAPOANA', 50.0, 'S'), ('TOCANTINS', 9000.0, 'N')) s(q, m, v)")


def test_radar_diz_o_que_nunca_foi_tao_alto(agua):
    r = radar.resumo()
    assert [(i["local"], i["lado"], i["posicao"]) for i in r["itens"]] == [("S", "alto", 1), ("N", "baixo", 2), ("Bacia do Paraná", "alto", 1), ("Bacia do Tocantins", "baixo", 2)]  # a bacia pequena fica fora
    assert fatos(r) == {"Afluência": "Em 27 anos, a ENA de sete dias é a maior para a data em S e a 2ª menor para a data em N. Na bacia do Paraná, é a maior desde 2000."}


def test_bacia_que_parou_de_publicar_sai_do_radar(agua, serie):
    a = arquivo("ena.bacia").as_posix()
    with con() as c:
        t = c.execute(f"select * from read_parquet('{a}') where dim <> 'PARANA' or data <= date '2026-12-01'").df()
    gravar_tabela(t, arquivo("ena.bacia"))
    assert [i["dim"] for i in radar.resumo()["itens"] if i["serie"] == "ena.bacia"] == ["TOCANTINS"]


def test_recorde_so_dos_ultimos_dias_e_com_o_anterior(serie):
    pico = lambda quando, v: f"case when d = date '{quando}' then {v} else 80000.0 end"
    serie("carga.diaria", f"select d as data, 'SIN' dim, {pico('2026-12-23', 100596.0)} + case when d = date '2023-01-01' then 90000 else 0 end + case when d = date '2026-02-10' then 15000 else 0 end mwmed from {dias('2023-01-01', '2026-12-24')}")
    serie("temperatura.medida", f"select d as data, 'SIN' dim, case when d = date '2026-11-20' then 31.0 else 25.0 end media, 1.0 max, 1.0 min from {dias('2024-01-01', '2026-12-24')}")
    r = radar.recordes()
    # O de janeiro de 2023 é de antes de a geração distribuída entrar na carga; o da temperatura tem mais de 30 dias.
    assert [(x["nome"], x["valor"], str(x["quando"])[:10], x["antes"], str(x["quando_antes"])[:10]) for x in r] == [("Carga do dia", 100596, "2026-12-23", 95000, "2026-02-10")]
    f = fatos(radar.resumo())
    assert f == {"Recordes do SIN em 30 dias": "Carga do dia, 100.596 MWmed em 23/12."}


def test_chuva_de_tres_meses_no_radar(serie):
    v = "case when q = 'IGUACU' and year(m) = 2026 then 500.0 when q = 'XINGU' and year(m) = 2026 then 100.5 else 100.0 + year(m) - 1990 end"
    serie("chuva.bacia", f"select cast(m as date) as data, q dim, {v} mm, 1.0 media from generate_series(date '1990-01-01', date '2026-11-01', interval 1 month) t(m), (values ('IGUACU'), ('XINGU')) s(q)")
    r = radar.resumo()
    assert fatos(r) == {"Chuva": "De setembro a novembro, a chuva foi a maior desde 1990 na bacia do Iguaçu. Ficou entre as 10% mais baixas na bacia do Xingu."} and {i["medida"] for i in r["itens"]} == {"Chuva em três meses"}


# ---------------------------------------------------------------- na Mesa

def test_conta_que_falha_nao_derruba_a_mesa(edicoes, monkeypatch, capsys):
    monkeypatch.setattr(pmo, "resumo", lambda: 1 / 0)
    assert painel._se_der(pmo.destaque) is None and "ZeroDivisionError" in capsys.readouterr().err


def test_todo_tema_da_mesa_tem_grupo():
    temas = [t for g in painel.GRUPOS.values() for t in g]
    assert len(temas) == len(set(temas)) == 17


def test_resultado_guardado_se_refaz_com_dado_novo(edicoes, bruto):
    a = pmo.resumo()
    assert pmo.resumo() is a
    gravar("select 1 x", arquivo("qualquer"))  # qualquer série nova muda a versão dos dados
    assert pmo.resumo() is not a
