"""Coleta nova do ONS: arquivos grandes viram resumo, os diários saem da janela, e a API de carga traz só o que falta."""
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from central import config, series
from central.deposito import Relatorio, Remoto, brutos, con, gravar, ler_parquet, manifesto, podar, salvar_json, sincronizar
from central.fontes import carga, ccee, ons
from central.rede import AcessoBloqueado, FalhaRede, NaoEncontrado, Politica
from test_rede import Resposta, cliente


def parquet(sql: str) -> bytes:
    """O corpo de um arquivo Parquet com o resultado do SELECT."""
    a = config.CACHE / "corpo.parquet"
    gravar(sql, a)
    return a.read_bytes()


def ler(a) -> list[tuple]:
    with con() as c:
        return c.execute(f"select * from {ler_parquet([a])} order by all").fetchall()


# ---------------------------------------------------------------- só o resumo fica em disco

def test_arquivo_grande_deixa_so_o_resumo():
    corpo, alvo = parquet("select * from range(10) t(x)"), config.BRUTO / "x" / "a.parquet"
    r = Remoto("https://exemplo/a", "x/a.parquet", resumo="select sum(x) soma from {origem}")
    c, s = cliente(Resposta(200, corpo, {"ETag": '"1"'}), Resposta(304))
    assert sincronizar(c, [r]).novos == ["x/a.parquet"] and ler(alvo) == [(45,)]
    assert [a.name for a in alvo.parent.iterdir()] == ["a.parquet"]  # o inteiro não fica
    assert sincronizar(c, [r]).iguais == 1 and s.chamadas[1][1]["headers"] == {"If-None-Match": '"1"'}


def test_mudou_o_resumo_o_arquivo_vem_de_novo():
    corpo = parquet("select * from range(10) t(x)")
    antes, depois = (Remoto("https://exemplo/a", "x/a.parquet", recente=False, resumo=f"select {f}(x) v from {{origem}}") for f in ("sum", "max"))
    c, s = cliente(*[Resposta(200, corpo, {"ETag": '"1"'})] * 2)
    sincronizar(c, [antes])
    assert sincronizar(c, [antes]).iguais == 1 and len(s.chamadas) == 1  # histórico já conferido
    assert sincronizar(c, [depois]).novos == ["x/a.parquet"] and s.chamadas[1][1]["headers"] == {}  # sem etag: o portal responderia que nada mudou
    assert ler(config.BRUTO / "x" / "a.parquet") == [(9,)]


@pytest.mark.parametrize("ruim", ["select * from range(0) t(x)", "select 1 outra_coluna"])
def test_arquivo_vazio_ou_de_formato_novo_mantem_o_resumo_anterior(ruim):
    r = Remoto("https://exemplo/a", "x/a.parquet", resumo="select x from {origem}")
    bom, mau = parquet("select 7 x"), parquet(ruim) if "range" not in ruim else None
    if mau is None:  # gravar() não aceita vazio
        a = config.CACHE / "vazio.parquet"
        with con() as c:
            c.execute(f"copy ({ruim}) to '{a.as_posix()}' (format parquet)")
        mau = a.read_bytes()
    c, _ = cliente(Resposta(200, bom), Resposta(200, mau))
    sincronizar(c, [r])
    rel = sincronizar(c, [r])
    assert [f[0] for f in rel.falhas] == ["x/a.parquet"] and ler(config.BRUTO / "x" / "a.parquet") == [(7,)]
    assert len(list((config.BRUTO / "x").iterdir())) == 1


def test_poda_apaga_o_que_saiu_da_janela(bruto):
    for d in ("2026_10_28", "2026_10_29", "2026_12_27"):
        bruto("programa", "select 1 a", d)
    bruto("previsto", "select 1 a", "2026_10_28")
    salvar_json(config.ESTADO / "manifesto.json", {k: {} for k in ("programa/2026_10_28.parquet", "programa/2026_12_27.parquet", "previsto/2026_10_28.parquet")})
    podar("programa", {"2026_10_29", "2026_12_27"})
    assert [a.stem for a in brutos("programa")] == ["2026_10_29", "2026_12_27"] and len(brutos("previsto")) == 1
    assert set(manifesto()) == {"programa/2026_12_27.parquet", "previsto/2026_10_28.parquet"}


# ---------------------------------------------------------------- que arquivos entram

def _catalogo(**nomes):
    salvar_json(config.ESTADO / "catalogo_ons.json", {"obtido": "2026-12-28T00:00:00", "conjuntos": [
        {"id": k, "titulo": "", "descricao": "", "tags": [], "modificado": "", "recursos": [{"id": n, "nome": n, "formato": "PARQUET", "url": f"https://x/{n}.parquet", "modificado": ""} for n in v]} for k, v in nomes.items()]})


def test_programa_guarda_60_dias_e_confere_os_ultimos():
    dias = [date(2026, 12, 28) - timedelta(days=k) for k in range(80)]
    _catalogo(**{"programacao_diaria": [f"PROGRAMACAO_DIARIA_{d:%Y_%m_%d}" for d in dias], "energia-vertida-turbinavel": [f"ENERGIA_VERTIDA_TURBINAVEL_{a}_{m:02}" for a in (2023, 2026) for m in (10, 11, 12)]})
    lista = {r.destino: r for r in ons.remotos(date(2026, 12, 28))[0]}
    prog = [r for d, r in lista.items() if d.startswith("programa/")]
    assert len(prog) == 60 and "programa/2026_10_30.parquet" in lista and "programa/2026_10_29.parquet" not in lista
    assert [r.destino for r in prog if r.recente] == [f"programa/2026_12_{d}.parquet" for d in (28, 27, 26)] and all(r.resumo == ons.PROGRAMA for r in prog)
    assert {d: r.recente for d, r in lista.items() if d.startswith("vertida/")} == {"vertida/2026_12.parquet": True, "vertida/2026_11.parquet": True, "vertida/2026_10.parquet": False}


def test_vazao_por_hora_guarda_dois_meses(bruto, monkeypatch):
    """O arquivo por hora só serve às últimas 24 horas e às curvas de três dias; na virada do mês, o anterior ainda entra."""
    _catalogo(**{"dados_hidrologicos_ho": [f"DADOS_HIDROLOGICOS_HO_{a}_{m:02}" for a, m in ((2025, 12), (2026, 11), (2026, 12), (2027, 1))]})
    lista = {r.destino: r.recente for r in ons.remotos(date(2027, 1, 1))[0]}
    assert lista == {"hidro_hora/2027_01.parquet": True, "hidro_hora/2026_12.parquet": True}
    bruto("hidro_hora", "select 1 a", "2026_11"), bruto("hidro_hora", "select 1 a", "2026_12")
    monkeypatch.setattr(ons.catalogo, "atualizar", lambda fonte, cliente: None)
    monkeypatch.setattr(ons, "sincronizar", lambda cliente, lista, aviso: Relatorio("ons"))
    ons.atualizar()
    assert [a.stem for a in brutos("hidro_hora")] == ["2026_12"]


def test_garantia_fisica_do_ano_nao_se_confere_a_toda_hora():
    salvar_json(config.ESTADO / "catalogo_ccee.json", {"obtido": "2026-12-27T00:00:00", "conjuntos": [
        {"id": "sazonalizacao_mre_gf_fator_ajuste", "titulo": "", "descricao": "", "tags": [], "modificado": "", "recursos": [{"id": "1", "nome": "SAZONALIZACAO_2026", "formato": "CSV", "url": "https://x/1", "modificado": ""}]}]})
    lista, _ = ccee.remotos(date(2026, 12, 27))
    assert [(r.destino, r.recente) for r in lista] == [("sazonalizacao/sazonalizacao_2026.parquet", False)]


# ---------------------------------------------------------------- o que cada resumo guarda

def _resumir(sql: str, origem: str) -> list[dict]:
    a = config.CACHE / "origem.parquet"
    gravar(origem, a)
    with con() as c:
        return c.execute(sql.replace("{origem}", ler_parquet([a]))).df().astype(object).where(lambda t: t.notna(), None).to_dict("records")


def test_resumo_dos_cortes_soma_por_hora_e_por_usina():
    q = _resumir(ons.CORTES, """select * from (values
        (timestamp '2026-12-01 10:00', 'NE ', 'RN', 'A', 'ENE', '100', '40'), (timestamp '2026-12-01 10:30', 'NE', 'RN', 'A', 'ENE', '80', '60'),
        (timestamp '2026-12-01 10:00', 'NE', 'RN', 'B', '', '50', null)) t(din_instante, id_subsistema, id_estado, nom_usina, cod_razaorestricao, val_geracao, val_geracaonaorealizadaapuradafinal)""")
    hora, usina = [l for l in q if l["usina"] is None], {l["usina"]: l for l in q if l["usina"]}
    assert {(l["razao"], l["hora"], l["geracao"], l["corte"]) for l in hora} == {("ENE", 10, 90, 50), (None, 10, 25, 0)}  # meia hora em MW vira MWh pela metade
    assert (usina["A"]["geracao"], usina["A"]["corte"], usina["A"]["hora"], usina["B"]["corte"]) == (90, 50, None, 0) and {l["dim"] for l in q} == {"NE"}


def test_resumo_da_agua_vertida():
    q = _resumir(ons.VERTIDA, """select * from (values (timestamp '2026-12-01 10:00', 'N', 'TUCURUI', 100.0, 30.0, 20.0), (timestamp '2026-12-01 10:00', 'N', 'OUTRA', 10.0, 5.0, null))
                                 t(din_instante, id_subsistema, nom_reservatorio, val_geracao, val_energiavertida, val_energiavertidaturbinavel)""")
    assert [(l["geracao"], l["vertida"], l["turbinavel"]) for l in q if l["usina"] is None] == [(110, 35, 20)]
    assert {(l["usina"], l["turbinavel"]) for l in q if l["usina"]} == {("TUCURUI", 20), ("OUTRA", 0)}


def test_motivos_do_programa_nao_somam_mais_do_que_a_usina_gera():
    """No arquivo do ONS os motivos se sobrepõem: 100 MW de inflexibilidade e 100 de mérito em uma usina que gera 150."""
    q = _resumir(ons.PROGRAMA, """select '2026-12-28' din_programacaodia, 1 num_patamar, 'SE' id_subsistema, * from (values
        ('TÉRMICA', 'UTE A', 150.0, 100.0, 0.0, 0.0, 0.0, 0.0, 100.0), ('TÉRMICA', 'UTE B', 80.0, 0.0, 30.0, 0.0, 0.0, 0.0, 200.0), ('TÉRMICA', 'UTE C', 40.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), ('SOLAR', 'UFV D', 70.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
        t(tip_geracao, nom_usina, val_geracaoprogramada, val_inflexibilidade, val_razaoeletrica, val_uc, val_geracaoenergetica, val_exportacao, val_ordemmerito)""")
    fonte = {l["fonte"]: l for l in q if l["usina"] is None}
    assert (fonte["termica"]["programado"], fonte["termica"]["inflexibilidade"], fonte["termica"]["eletrica"], fonte["termica"]["merito"]) == (270, 100, 30, 100) and fonte["solar"]["programado"] == 70
    assert {l["usina"]: l["merito"] for l in q if l["usina"]} == {"UTE A": 50, "UTE B": 50, "UTE C": 0}  # só as térmicas têm linha por usina


def test_fonte_do_corte_previsto_sai_da_geracao_de_madrugada():
    q = _resumir(ons.PREVISTO, """select '20261228' dat_programacao, p num_patamar, cod cod_usinapdp, v val_previsao, g val_programado from (values
        (2, 'EOL', 100.0, 90.0), (24, 'EOL', 50.0, 60.0), (2, 'SOL', 0.0, 0.0), (24, 'SOL', 200.0, 150.0)) t(p, cod, v, g)""")
    assert {(l["patamar"], l["fonte"], l["previsto"], l["corte"]) for l in q} == {(2, "eolica", 100, 10), (24, "eolica", 50, 0), (2, "solar", 0, 0), (24, "solar", 200, 50)}


def test_resumo_do_pmo_poe_os_cenarios_em_colunas():
    nomes = ["mean", "min", *(f"p{k}" for k in range(5, 100, 5) if k != 50), "median", "max"]
    q = _resumir(ons.PMO, f"""select '2026-12' cod_pmo, date '2027-01-01' dat_inicio, e cod_elemento, 'CMO' cod_variavel, n nom_cenario, i val_variavel, 'SBM' tip_agregacao, p nom_patamar
                              from (select unnest({nomes}) n, unnest(range({len(nomes)})) i), (values ('1'), ('99'), ('7')) a(e), (values ('0_Média'), ('1_Pesada')) b(p)""")
    assert sorted(l["dim"] for l in q) == ["SE", "SIN"] and [q[0][k] for k in ("media", "p0", "p5", "p50", "p100")] == [0, 1, 2, 20, 21]


# ---------------------------------------------------------------- API de carga

HOJE, AGORA = date(2026, 12, 28), datetime(2026, 12, 28, 9, 30)  # a API já tem as meias horas que acabaram até 9h30


class Api:
    """A carga de cada área é constante; o dia de amanhã ainda não foi programado."""
    politica = Politica(2, 0, 1, 1)

    def __init__(self, valor=lambda area: {"SECO": 50000, "S": 15000, "NE": 14000, "N": 8000}[area], agora=AGORA, erro=None):
        self.pedidos, self.valor, self.agora, self.erro = [], valor, agora, erro

    def json(self, url, dat_inicio, dat_fim, cod_areacarga):
        self.pedidos.append((url.rsplit("carga", 1)[1], cod_areacarga, dat_inicio, dat_fim))
        if self.erro:
            raise self.erro
        verificada = url.endswith("verificada")
        fins = [t for t in pd.date_range(dat_inicio, pd.Timestamp(dat_fim) + pd.Timedelta(days=1), freq="30min")[1:] if verificada or t.date() <= self.agora.date() or t == pd.Timestamp(self.agora.date()) + pd.Timedelta(days=1)]
        if not fins:
            raise NaoEncontrado("404")
        campo = carga.CAMPOS["verificada" if verificada else "programada"]
        return [{"din_referenciautc": f"{t + pd.Timedelta(hours=3):%Y-%m-%dT%H:%M:%SZ}", campo: 0 if verificada and t > self.agora else self.valor(cod_areacarga)} for t in fins]


@pytest.fixture
def api(monkeypatch):
    def usar(**k):
        a = Api(**k)
        monkeypatch.setattr(carga, "Cliente", lambda fonte: a)
        return a

    return usar


def test_api_de_carga_guarda_so_o_que_ja_chegou(api):
    a = api()
    rel = carga.atualizar(hoje=HOJE)
    assert rel.falhas == [] and rel.novos == ["carga_api/programada.parquet", "carga_api/verificada.parquet"] and set(manifesto()) == set(rel.novos)
    v, p = carga.meia_hora("verificada"), carga.meia_hora("programada")
    assert (str(v["data"].min()), str(v["data"].max())) == ("2026-09-30 00:00:00", "2026-12-28 09:00:00")  # começo da meia hora, em Brasília; zero é o que falta
    assert str(p["data"].max()) == "2026-12-28 23:30:00" and p.groupby("dim")["mw"].mean().to_dict() == {"SE": 50000, "S": 15000, "NE": 14000, "N": 8000}
    dias = [(date.fromisoformat(f) - date.fromisoformat(i)).days + 1 for _, _, i, f in a.pedidos]
    assert max(dias) == carga.POR_CHAMADA and sum(dias) == 2 * 4 * 91  # a API responde até três meses por vez


def test_api_de_carga_pede_so_os_ultimos_dias(api):
    api()
    carga.atualizar(hoje=HOJE)
    a = api()
    assert carga.atualizar(hoje=HOJE).iguais == 2 and {(q, i) for q, _, i, _ in a.pedidos} == {("programada", "2026-12-25"), ("verificada", "2026-12-25")} and len(a.pedidos) == 8
    api(valor=lambda area: 9000, agora=AGORA + timedelta(days=1))  # o ONS corrige os últimos dias, e a janela anda
    assert len(carga.atualizar(hoje=HOJE + timedelta(days=1)).novos) == 2
    v, p = (carga.meia_hora(q).query("dim == 'SE'").set_index("data")["mw"] for q in ("verificada", "programada"))
    assert (str(v.index[0]), v["2026-12-24"].iloc[0], v["2026-12-25"].iloc[0]) == ("2026-10-01 00:00:00", 50000, 9000)
    assert str(p.index[0]) == "2026-09-30 00:00:00"  # a programada só cresce


@pytest.mark.parametrize("fim_da_historia, desde", [("2026-12-27", "2026-09-30"), ("2026-07-10", "2026-07-07")])
def test_programada_traz_tres_meses_e_continua_a_historia(api, fim_da_historia, desde):
    """A hora a hora dos três meses serve à carga líquida; a história, por dia, não pode ficar com um buraco até ela."""
    gravar(f"select cast(d as date) dia, 'SE' dim, 1.0 mwmed from generate_series(date '2026-06-01', date '{fim_da_historia}', interval 1 day) t(d)", carga.HISTORIA)
    a = api()
    carga.atualizar(hoje=HOJE)
    assert min(i for q, _, i, _ in a.pedidos if q == "programada") == desde and min(i for q, _, i, _ in a.pedidos if q == "verificada") == "2026-09-30"


def test_arquivo_curto_se_completa(api):
    """Até dezembro de 2026 a central guardava da programada só o que vinha depois da história."""
    _carga_api(lambda chave, sql, nome: gravar(sql, carga.guardada(nome)), "programada", "2026-12-24 00:00", "2026-12-28 23:30")
    a = api()
    carga.atualizar(hoje=HOJE)
    assert str(carga.meia_hora("programada")["data"].min()) == "2026-09-30 00:00:00"
    a.pedidos.clear()
    carga.atualizar(hoje=HOJE)
    assert {i for q, _, i, _ in a.pedidos if q == "programada"} == {"2026-12-25"}  # da segunda vez, só os últimos dias


@pytest.mark.parametrize("como, onde", [({"valor": lambda area: 5}, "falhas"), ({"valor": lambda area: "x"}, "falhas"), ({"erro": FalhaRede("fora do ar")}, "falhas"), ({"erro": AcessoBloqueado("bloqueada")}, "bloqueio")])
def test_api_de_carga_com_problema_mantem_o_que_havia(api, como, onde):
    api()
    carga.atualizar(hoje=HOJE)
    antes = carga.guardada("verificada").read_bytes()
    api(**como)
    rel = carga.atualizar(hoje=HOJE)
    assert getattr(rel, onde) and not rel.novos and carga.guardada("verificada").read_bytes() == antes


# ---------------------------------------------------------------- as séries que saem daí

def _carga_api(bruto, qual, de, ate, subs=("SE", "S", "NE", "N"), mw=100):
    bruto("carga_api", f"select cast(h as timestamp) as data, q dim, {mw}.0 mw from generate_series(timestamp '{de}', timestamp '{ate}', interval 30 minute) t(h), (select unnest({list(subs)}) q)", qual)


def test_carga_programada_so_com_dia_inteiro_e_os_quatro(bruto):
    _carga_api(bruto, "programada", "2026-12-26 00:00", "2026-12-28 23:30")
    _carga_api(bruto, "verificada", "2026-12-26 00:00", "2026-12-28 09:00", mw=110)
    bruto("carga_api", "select * from read_parquet('" + carga.guardada("verificada").as_posix() + "') where not (dim = 'N' and cast(data as date) = date '2026-12-27')", "verificada")
    gravar("select * from (values (date '2026-12-25', 'SE', 7.0), (date '2026-12-26', 'SE', 7.0)) t(dia, dim, mwmed)", carga.HISTORIA)
    assert "carga.programada" not in series.construir()
    s, se = series.ler("carga.programada", "SIN"), series.ler("carga.programada", "SE")
    assert s["programada"].dropna().tolist() == [400, 400, 400] and s["verificada"].dropna().to_dict() == {pd.Timestamp("2026-12-26"): 440}  # 27/12 sem o Norte; 28/12 ainda corre
    assert se["programada"].tolist() == [7, 100, 100, 100]  # a API vale mais do que a história


def test_corte_e_agua_vertida_em_mwmed(bruto):
    for f, corte in (("eolica", 20), ("solar", 60)):
        bruto(f"cortes_{f}", f"select date '2026-12-01' dia, h hora, 'NE' dim, 'RN' uf, 'ENE' razao, null::varchar usina, 80.0 geracao, {corte}.0 corte from range(24) t(h) union all select date '2026-12-01', null, 'NE', 'RN', null, 'A', 9.0, 9.0")
    bruto("vertida", "select date '2026-12-01' dia, h hora, q dim, null::varchar usina, 1.0 geracao, 30.0 vertida, 10.0 turbinavel from range(24) t(h), (values ('N'), ('SE')) s(q)")
    assert not {"sobra.cortes", "sobra.vertida"} & set(series.construir())
    c, v = series.ler("sobra.cortes", "SIN").iloc[0], series.ler("sobra.vertida", "SIN").iloc[0]
    assert (c["eolica"], c["eolica_pct"], c["solar"], round(c["solar_pct"], 1)) == (20, 20, 60, 42.9) and (v["turbinavel"], v["total"]) == (20, 60)


def test_programa_por_fonte_e_motivo(bruto):
    motivos = ", ".join(f"{100 if m == 'inflexibilidade' else 0}.0 {m}" for m in ons.MOTIVOS)
    bruto("programa", f"""select date '2026-12-28' dia, p patamar, q dim, f fonte, null::varchar usina, 100.0 programado, {motivos} from range(1, 49) t(p), (values ('SE'), ('N')) s(q), (values ('termica'), ('solar')) g(f)
                          union all by name select date '2026-12-28' dia, null patamar, 'SE' dim, 'termica' fonte, 'UTE A' usina, 4800.0 programado""", "2026_12_28")
    assert "programa.diario" not in series.construir()
    s = series.ler("programa.diario", "SIN").iloc[0]
    assert (s["termica"], s["solar"], s["inflexibilidade"], s["merito"]) == (200, 200, 400, 0) and pd.isna(s["eolica"])
