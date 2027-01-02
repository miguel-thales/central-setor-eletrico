"""Chuva observada: o MERGE do dia, o MERGE+GFS que a central monta enquanto ele não sai, e quanto GEFS e ECMWF erraram em cada período."""
import base64
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from central import atualizacao, chuva_observada, config, grades, quinzena, series
from central.fontes import chuva, merge
from chuva_falsa import GRADE, Nuvem, grib_merge

pytest.importorskip("eccodes")
HOJE = date(2027, 1, 16)
ONTEM = HOJE - timedelta(days=1)
DIARIA, FINA = (g[2] * g[5] for g in (grades.DIARIA, grades.FINA))
BACIAS = list(grades.BACIAS)


@pytest.fixture
def nuvem(monkeypatch):
    monkeypatch.setattr(merge, "DIAS", 4)
    monkeypatch.setattr(merge, "MONTADOS", 2)
    return Nuvem().ligar(monkeypatch, HOJE)


def horas(dia: date) -> list[datetime]:
    """As 18 horas do MERGE de que o dia precisa, da mais velha para a mais nova: terminam das 13Z da véspera às 6Z."""
    fim = datetime(dia.year, dia.month, dia.day, 6)
    return [fim - timedelta(hours=k) for k in reversed(range(18))]


def para_montar(nuvem, dia: date, mm=1.0, gfs=6.0):
    for h in horas(dia):
        nuvem.merge_hora(h, mm)
    nuvem.gfs(dia, gfs)


def guardar(dia: date, mm, fonte: str = "merge"):
    """Como se a central já tivesse lido: um número, ou um valor por célula de DIARIA."""
    chuva._salvar(fonte, dia, mm=np.broadcast_to(mm, DIARIA).astype(np.float16), fino=np.full(FINA, np.mean(mm), np.float16))


def gefs(rodada: date, mm):
    chuva._salvar("gefs", rodada, mm=np.array([np.broadcast_to(mm(k), DIARIA) for k in range(1, 16)]).astype(np.float16))


def ecmwf(rodada: date, n: int, mm):
    chuva._salvar("ecmwf_somas", rodada, **merge._somas(rodada) | {f"dias{n}": np.broadcast_to(mm, DIARIA).astype(np.float16)})


def bacia(nome: str, dentro: float, fora: float) -> np.ndarray:
    return np.where(grades.pesos_diaria()[BACIAS.index(nome)] > 0, dentro, fora)


def ler_mapa(t: dict, parte: dict, k: int) -> np.ndarray:
    """A conta da tela: a raiz quadrada, com o sinal, vezes a escala do período."""
    b = np.frombuffer(base64.b64decode(parte["b64"]), np.int8).reshape(t["n"], -1)[k].astype(float)
    return np.where(b == -128, np.nan, b * np.abs(b) * parte["escala"][k] ** 2)


# ---------------------------------------------------------------- o MERGE do dia

def test_merge_do_dia_vai_para_as_duas_grades(nuvem):
    v = np.add.outer(np.arange(GRADE[2]), np.arange(GRADE[5])) / 10.0  # do norte para o sul e do oeste para o leste
    nuvem.merge(ONTEM, v)
    r = merge.atualizar()
    d = merge.abrir(ONTEM)
    assert r.novos == [f"chuva_merge/{ONTEM}.npz"] and not r.falhas and not d["montado"] and merge.dias() == [ONTEM]
    assert d["mm"].shape == (DIARIA,) and d["fino"].shape == (FINA,)
    i, j = 40, 50  # as linhas de DIARIA sobem de 36° S, de meio em meio grau como as do arquivo
    assert d["mm"][i * grades.DIARIA[5] + j] == pytest.approx(v[GRADE[2] - 1 - (i + 8), j + 6], abs=0.02)
    assert d["fino"][2 * i * grades.FINA[5] + 2 * j] == pytest.approx(d["mm"][i * grades.DIARIA[5] + j], abs=0.06)


def test_merge_refeito_se_atualiza_e_o_velho_nao_se_pede_de_novo(nuvem):
    for k in range(1, 5):
        nuvem.merge(HOJE - timedelta(days=k), 8.0)
    merge.atualizar()
    nuvem.merge(ONTEM, 9.5)
    nuvem.pedidos.clear()
    r = merge.atualizar()
    assert r.novos == [f"chuva_merge/{ONTEM}.npz"] and merge.abrir(ONTEM)["mm"].max() == pytest.approx(9.5, abs=0.01)
    dos_dias = {u[-14:-6] for u in nuvem.pedidos if "/DAILY/" in u}
    assert dos_dias == {f"{HOJE - timedelta(days=k):%Y%m%d}" for k in range(merge.REVER + 1)}  # hoje, que ainda não saiu, e os três últimos


@pytest.mark.parametrize("dado, motivo", [(lambda: grib_merge(5, datetime(2027, 1, 14, 12)), "rdp de 2027011412"), (lambda: grib_merge(2000, datetime(2027, 1, 15, 12)), "não faz sentido"), (lambda: b"<html>", "GRIB2")])
def test_arquivo_trocado_ou_estranho_nao_entra(nuvem, dado, motivo):
    nuvem.arquivos[merge.DO_DIA.format(ONTEM)] = dado()
    r = merge.atualizar()
    assert len(r.falhas) == 1 and motivo in r.falhas[0][1] and not merge.dias()


# ---------------------------------------------------------------- o MERGE+GFS

def test_enquanto_o_do_dia_nao_sai_vale_o_montado(nuvem):
    para_montar(nuvem, HOJE, 0.5, 6.0)
    nuvem.merge_hora(horas(HOJE)[0] - timedelta(hours=1), 50)  # a hora das 12Z é do dia anterior
    nuvem.merge_hora(horas(HOJE)[-1] + timedelta(hours=1), 50)  # e a das 7Z já é do GFS
    r = merge.atualizar()
    d = merge.abrir(HOJE)
    assert r.novos == [f"chuva_montada/{HOJE}.npz"] and not r.falhas and d["montado"]
    assert d["mm"] == pytest.approx(18 * 0.5 + 6, abs=0.02) and d["fino"] == pytest.approx(15, abs=0.02)
    nuvem.merge(HOJE, 21.0)
    nuvem.pedidos.clear()
    assert merge.atualizar().novos == [f"chuva_merge/{HOJE}.npz"]
    assert not merge.abrir(HOJE)["montado"] and merge.abrir(HOJE)["mm"].max() == pytest.approx(21, abs=0.02)
    assert chuva.guardadas("montada") == [HOJE] and not any("/HOURLY/" in u for u in nuvem.pedidos if f"{HOJE:%Y%m%d}" in u)  # o montado fica, para medir a diferença


@pytest.mark.parametrize("falta", ["última hora", "hora do meio", "GFS"])
def test_sem_uma_das_partes_nao_monta_nem_acusa_falha(nuvem, falta):
    para_montar(nuvem, ONTEM)
    url = {"última hora": merge.DA_HORA.format(horas(ONTEM)[-1]), "hora do meio": merge.DA_HORA.format(horas(ONTEM)[7]), "GFS": next(u for u in nuvem.arquivos if "gfs." in u and not u.endswith(".idx"))}[falta]
    del nuvem.arquivos[url]
    r = merge.atualizar()
    assert not r.novos and not r.falhas and not merge.dias()
    assert falta != "última hora" or sum(f"{ONTEM:%Y%m%d}" in u for u in nuvem.pedidos if "/HOURLY/" in u or "gfs." in u) == 1  # o dia que ainda não dá para montar custa um pedido


def test_montados_velhos_saem_do_disco(nuvem):
    for k in range(1, 31):
        guardar(HOJE - timedelta(days=k), 1, "montada")
    merge.atualizar()
    assert len(chuva.guardadas("montada")) == merge.MANTER and chuva.guardadas("montada")[-1] == ONTEM


# ---------------------------------------------------------------- o que o ECMWF previa

def test_robo_calcula_so_dois_passos_por_periodo(nuvem, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    guardar(ONTEM, 5)
    nuvem.ecmwf(ONTEM - timedelta(days=1), (12, 36), lambda hora, n: hora * n / 50)
    nuvem.ecmwf(ONTEM - timedelta(days=3), (12, 84), lambda hora, n: hora / 12)
    r = merge.ecmwf()
    assert r.novos == [f"chuva_ecmwf_somas/{ONTEM - timedelta(days=n)}.npz" for n in (1, 3)] and not r.falhas
    assert merge.soma_ecmwf(ONTEM - timedelta(days=1), 1) == pytest.approx(24 * 25.5 / 50, abs=0.02)  # a média dos 50 cenários, das 12Z às 12Z
    assert merge.soma_ecmwf(ONTEM - timedelta(days=3), 3) == pytest.approx(6, abs=0.02)
    assert merge.soma_ecmwf(ONTEM - timedelta(days=7), 7) is None and not any("-12h-" in u for u in nuvem.pedidos if f"{ONTEM - timedelta(days=7):%Y%m%d}" in u)  # sem o último passo, nem pede o primeiro
    nuvem.pedidos.clear()
    assert merge.ecmwf().iguais == 4 and not any(f"{ONTEM - timedelta(days=n):%Y%m%d}" in u for u in nuvem.pedidos for n in (1, 3))


def test_soma_aproveita_a_rodada_que_ja_esta_guardada(nuvem, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    guardar(ONTEM, 5)
    r = ONTEM - timedelta(days=14)
    dias = [0, *chuva.fins_de_semana_operativa(r)]
    chuva._salvar("ecmwf", r, dias=np.array(dias), cenarios=np.zeros((len(dias) - 1, 50, 13)), media=np.array([np.full(DIARIA, 10.0 * k) for k in range(1, len(dias))], np.float16))
    merge.ecmwf()
    assert merge.soma_ecmwf(r, 14) == pytest.approx(10 * sum(range(1, len(dias)))) and not any(f"{r:%Y%m%d}" in u for u in nuvem.pedidos)


def test_fora_do_robo_a_soma_vem_pronta_do_site(nuvem, monkeypatch):
    site = config.CFG["previsao"]["site"]
    guardar(ONTEM, 5)
    for n, k in ((1, 1), (7, 7)):
        r = ONTEM - timedelta(days=k)
        ecmwf(r, n, 30.0 + n)
        arquivo = chuva.pasta("ecmwf_somas") / f"{r}.npz"
        nuvem.arquivos[f"{site}/dados/pronto/chuva_ecmwf/{r}.npz"] = arquivo.read_bytes()
        arquivo.unlink()
    r = merge.ecmwf()
    assert len(r.novos) == 2 and not r.falhas and merge.soma_ecmwf(ONTEM - timedelta(days=7), 7) == pytest.approx(37)
    assert not any("ecmwf-open-data" in u for u in nuvem.pedidos)  # nunca os 54 MB de cada período
    monkeypatch.setitem(config.CFG["previsao"], "ecmwf", False)
    nuvem.pedidos.clear()
    assert not merge.ecmwf().novos and not nuvem.pedidos


def test_site_que_ainda_nao_tem_o_periodo_nao_e_falha(nuvem):
    site, r = config.CFG["previsao"]["site"], ONTEM - timedelta(days=1)
    guardar(ONTEM, 5)
    ecmwf(r, 3, 1.0)  # a rodada está lá, mas com a soma de outro período
    arquivo = chuva.pasta("ecmwf_somas") / f"{r}.npz"
    nuvem.arquivos[f"{site}/dados/pronto/chuva_ecmwf/{r}.npz"] = arquivo.read_bytes()
    arquivo.unlink()
    rel = merge.ecmwf()
    assert not rel.novos and not rel.falhas and rel.iguais == 4


# ---------------------------------------------------------------- os períodos e o erro

def quatorze_dias(mm=lambda k: 2.0, tira=()):
    """Os 14 dias que acabam ontem: k = 1 é o primeiro deles, k = 14 é ontem."""
    for k in range(1, 15):
        if k not in tira:
            guardar(ONTEM - timedelta(days=14 - k), mm(k))


def test_cada_periodo_contra_a_rodada_de_antes_dele():
    quatorze_dias(lambda k: float(k))
    for n in merge.PERIODOS:
        gefs(ONTEM - timedelta(days=n), lambda k: 10.0 * n + k)  # o número diz de que rodada ele veio
        ecmwf(ONTEM - timedelta(days=n), n, 100.0 + n)
    r = chuva_observada.resumo()
    assert r["ate"] == str(ONTEM) and not r["montados"] and r["ref"]["nome"] == "MERGE, INPE" and r["ref"]["ate"] == f"{ONTEM}T09:00"
    assert [(p["dias"], p["inicio"], p["fim"]) for p in r["periodos"]] == [(n, str(ONTEM - timedelta(days=n)), str(ONTEM)) for n in (1, 3, 7, 14)]
    for p in r["periodos"]:
        n = p["dias"]
        assert p["observado"]["IGUACU"] == pytest.approx(sum(range(15 - n, 15))) and p["modelos"]["gefs"]["rodada"] == p["modelos"]["ecmwf"]["rodada"] == p["inicio"]
        assert p["modelos"]["gefs"]["mm"]["IGUACU"] == pytest.approx(sum(10 * n + k for k in range(1, n + 1)), rel=0.002) and p["modelos"]["ecmwf"]["mm"]["IGUACU"] == pytest.approx(100 + n)
    assert r["diario"]["dias"][0] == str(ONTEM - timedelta(days=13)) and r["diario"]["mm"]["XINGU"] == [float(k) for k in range(1, 15)]


def test_dia_que_falta_tira_so_os_periodos_que_passam_por_ele():
    quatorze_dias(tira=(9,))  # cinco dias antes de ontem
    r = chuva_observada.resumo()
    assert [p["observado"] is not None for p in r["periodos"]] == [True, True, False, False] and r["periodos"][2]["falta"] == [str(ONTEM - timedelta(days=5))]
    assert r["diario"]["mm"]["GRANDE"][8] is None and all(f["tema"] != "Últimos 7 dias" for f in r["fatos"])
    t = chuva_observada.mapa()
    assert np.isnan(ler_mapa(t["desenho"], t["desenho"], 3)).all() and ler_mapa(t["desenho"], t["desenho"], 1) == pytest.approx(6, abs=0.05)
    assert t["numeros"]["observado"][1]["XINGU"] == pytest.approx(6) and t["numeros"]["observado"][2:] == [None, None]


def test_sem_dado_a_rota_explica():
    with pytest.raises(FileNotFoundError, match="MERGE"):
        chuva_observada.resumo()


def test_frases_dizem_onde_choveu_e_onde_os_dois_erraram_juntos():
    quatorze_dias(lambda k: bacia("JACUI", 12.0, 0.2))  # as células da divisa molham também o Uruguai: sobram 11 bacias secas
    gefs(ONTEM - timedelta(days=7), lambda k: bacia("JACUI", 5.0, 0.2))  # 35 mm em 7 dias, contra 84
    ecmwf(ONTEM - timedelta(days=7), 7, bacia("JACUI", 50.0, 30.0))
    gefs(ONTEM - timedelta(days=1), lambda k: np.full(DIARIA, 12.0))
    f = {x["tema"]: x["texto"] for x in chuva_observada.resumo()["fatos"]}
    assert f["Últimas 24 horas"] == "Choveu mais em Jacuí (12 mm). Menos de 1 mm em 11 das 13 bacias."
    assert f["Últimos 7 dias"] == "Choveu mais em Jacuí (84 mm). Menos de 1 mm por dia em 11 das 13 bacias."
    assert f["Previsão para os últimos 7 dias"] == "GEFS e ECMWF previram menos chuva do que caiu em Jacuí (−49 e −34 mm)."  # o excesso é só do ECMWF: não entra
    assert f["Previsão para as últimas 24 horas"].startswith("O GEFS previu mais chuva do que caiu em ") and "(+12 mm)" in f["Previsão para as últimas 24 horas"]


def test_modelos_certos_e_sem_chuva_tambem_viram_frase():
    quatorze_dias(lambda k: 0.2)
    for n in (1, 7):
        gefs(ONTEM - timedelta(days=n), lambda k: 0.2)
        ecmwf(ONTEM - timedelta(days=n), n, 0.2 * n)
    f = {x["tema"]: x["texto"] for x in chuva_observada.resumo()["fatos"]}
    assert f["Últimas 24 horas"] == "Nenhuma bacia chegou a 5 mm. Menos de 1 mm em 13 das 13 bacias." and f["Previsão para os últimos 7 dias"] == "GEFS e ECMWF não erraram juntos por 20 mm ou mais em nenhuma bacia."


def test_ultimo_dia_montado_e_quanto_ele_costuma_somar():
    quatorze_dias(lambda k: 10.0, tira=(14,))
    for k in range(7):
        guardar(ONTEM - timedelta(days=k), 8.0, "montada")
    r = chuva_observada.resumo()
    assert r["montados"] == [str(ONTEM)] and r["ref"]["nome"] == "MERGE+GFS, INPE e NOAA" and r["periodos"][0]["observado"]["TIETE"] == pytest.approx(8)
    assert r["montagem"] == {"dias": 6, "pct": 80}  # só os dias que têm os dois
    for k in range(3):
        (chuva.pasta("montada") / f"{ONTEM - timedelta(days=1 + k)}.npz").unlink()
    chuva_observada._campos.cache_clear()
    assert chuva_observada.resumo()["montagem"] is None  # três dias não dizem nada


def test_mapa_traz_o_observado_e_o_erro_de_cada_modelo():
    quatorze_dias(lambda k: bacia("XINGU", 20.0, 1.0))
    gefs(ONTEM - timedelta(days=3), lambda k: np.full(DIARIA, 2.0))
    t = chuva_observada.mapa()
    celulas, x = np.array(t["grade"]["celulas"]), bacia("XINGU", 20.0, 1.0)
    assert list(t["modelos"]) == ["gefs"] and t["grade"]["n"] == t["desenho"]["n"] == 4 and set(celulas) == set(grades.terra(grades.DIARIA))
    np.testing.assert_allclose(ler_mapa(t["grade"], t["observado"], 1), 3 * x[celulas], atol=0.3)
    np.testing.assert_allclose(ler_mapa(t["grade"], t["modelos"]["gefs"], 1), 6 - 3 * x[celulas], atol=0.3)
    assert np.isnan(ler_mapa(t["grade"], t["modelos"]["gefs"], 0)).all()  # sem a rodada do período, fica sem cor


def test_numero_do_mapa_e_o_da_area_em_que_ele_esta():
    quatorze_dias(lambda k: np.where(grades.pesos_contorno()[BACIAS.index("PARANA")] > 0, 30.0, 5.0))  # chove forte só entre as quatro bacias de cima e Itaipu
    gefs(ONTEM - timedelta(days=3), lambda k: np.full(DIARIA, 10.0))
    n, r = chuva_observada.mapa()["numeros"], chuva_observada.resumo()["periodos"]
    assert list(n) == ["observado", "gefs"] and [x["PARANA"] for x in n["observado"]] == pytest.approx([30, 90, 210, 420])
    assert 10 < r[0]["observado"]["PARANA"] < 18  # nas tabelas, a bacia até Itaipu conta também as de cima
    assert all(n["observado"][k][b] == p["observado"][b] for k, p in enumerate(r) for b in BACIAS if b != "PARANA")
    assert n["gefs"][1] == pytest.approx(dict.fromkeys(BACIAS, 30)) and n["gefs"][0] is None  # sem a rodada do período, sem número


# ---------------------------------------------------------------- no resto da central

def test_serie_traz_so_o_merge_publicado():
    quatorze_dias(lambda k: 3.0, tira=(14,))
    guardar(ONTEM, 1.0, "montada")
    assert quinzena.derivar() == {} and "chuva.merge" not in series.construir()
    v = series.ler("chuva.merge", "IGUACU")
    assert v["mm"].tolist() == pytest.approx([3] * 13) and v.index[-1].date() == ONTEM - timedelta(days=1)


def test_entra_na_atualizacao_e_em_fontes(nuvem):
    nuvem.merge(ONTEM, 4.0)
    merge.atualizar()
    f = {x["id"]: x for x in atualizacao.situacao()["fontes"]}["merge"]
    assert f["novidade"] and f["portal"].startswith("https://ftp.cptec.inpe.br") and any("merge" in e for e in atualizacao.ETAPAS)
