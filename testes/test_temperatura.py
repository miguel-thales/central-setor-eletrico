"""Temperatura: cidades e pesos, a conta do modelo para o termômetro, rodadas em GRIB2, boletins dos aeroportos e o que vai para a tela."""
import json
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from central import ajuste, config, grades, medias, referencias, series, temperatura
from central.deposito import gravar_tabela, manifesto
from central.fontes import modelos, temperatura as fonte
from central.rede import FalhaRede
from chuva_falsa import Nuvem

HOJE = date(2026, 12, 27)  # domingo: a semana em curso acaba em 01/01, e a seguinte vai de 02/01 a 08/01
N, C = grades.DIARIA[2] * grades.DIARIA[5], len(ajuste.cidades())
IDS = [c.id for c in ajuste.cidades()]


class Hoje(date):
    @classmethod
    def today(cls):
        return HOJE


@pytest.fixture
def conta(monkeypatch):
    """Conta neutra: a média é o meio entre a máxima e a mínima do modelo, e a da época é 25, 30 e 20 °C em todo lugar."""
    monkeypatch.setattr(temperatura, "date", Hoje)
    neutra = np.tile([[0, .5, .5, 0, 0], [0, 1, 0, 0, 0], [0, 0, 1, 0, 0]], (C, 1, 1)).astype(float)
    normal = np.zeros((C, 3, 5))
    normal[:, :, 0] = [25, 30, 20]
    onde = lambda passo: np.array([(-36 + passo * round((c.lat + 36) / passo), 278 + passo * round((c.lon % 360 - 278) / passo)) for c in ajuste.cidades()])
    mapa = np.zeros((2, 5, N))
    mapa[0, 0], mapa[1, 0] = 30, 20
    # as entradas são máxima, mínima, constante, cosseno e seno
    neutra = np.tile([[.5, .5, 0, 0, 0], [1, 0, 0, 0, 0], [0, 1, 0, 0, 0]], (C, 1, 1)).astype(float)
    np.savez(ajuste.ARQUIVO, cidades=np.array(IDS), normal=normal, conta_gefs=neutra, conta_ecmwf=neutra, celula_gefs=onde(.5), celula_ecmwf=onde(.25), mapa_gefs=mapa, mapa_ecmwf=mapa, erro=np.tile([.5, .8, 1.2, 1.4], (5, 1)))
    np.savez(medias.ARQUIVO, **{m: np.ones((2, 12, N), np.float16) for m in medias.MODELOS})


def rodada_gefs(r, media):
    """media(dia da rodada): °C em todo lugar, com 5 para cima e 5 para baixo."""
    v = np.array([np.broadcast_to(media(k), N) for k in range(15)], np.float32)
    modelos.salvar(fonte.pasta("gefs"), r, max=v + 5, min=v - 5)


def rodada_ecmwf(r, media, quais=None):
    """media(dia, cenário)."""
    v = np.array([[media(k, c) for c in range(50)] for k in range(15)], np.float32)  # [dia, cenário]
    c = np.stack([np.repeat((v + s)[..., None], C, axis=2) for s in (5, -5)], axis=1)
    g = np.repeat(v.mean(axis=1)[:, None], N, axis=1)
    modelos.salvar(fonte.pasta("ecmwf"), r, max=g + 5, min=g - 5, cidades=c, quais=ajuste.assinatura("ecmwf") if quais is None else quais)


def boletins(dias, valor, estacoes=None, horas=range(24)):
    """valor(estação, hora local) em cada hora dos dias dados."""
    l = [(e, pd.Timestamp(d) + pd.Timedelta(hours=h + 3), float(valor(e, h))) for e in estacoes or sorted({c.estacao for c in ajuste.cidades() if c.estacao}) for d in dias for h in horas]
    fonte._arquivo_horas().parent.mkdir(parents=True, exist_ok=True)
    gravar_tabela(pd.DataFrame(l, columns=["estacao", "hora", "t"]), fonte._arquivo_horas(), dias=False)


# ---------------------------------------------------------------- cidades e pesos

def test_cidades_cobrem_as_24_areas_e_as_20_mais_populosas():
    todas = ajuste.cidades()
    areas = {c.area for c in todas if c.area}
    assert len(areas) == 24 and len({c.id for c in todas}) == len(todas)
    for a in areas:
        assert sum(c.peso_area for c in todas if c.area == a) == pytest.approx(1)
        assert len({c.carga_area for c in todas if c.area == a}) == 1
    populosas = sorted((c for c in todas if c.posicao), key=lambda c: c.posicao)
    assert [c.posicao for c in populosas] == list(range(1, 21)) and [c.populacao for c in populosas] == sorted((c.populacao for c in populosas), reverse=True)
    assert (populosas[0].nome, populosas[2].nome) == ("São Paulo", "Brasília")
    assert all(c.estacao or c.id == "barreiras" for c in todas) and all(-36 <= c.lat <= 8 and -82 <= c.lon <= -33 for c in todas)


def test_peso_da_cidade_e_o_da_area_pela_carga_dela():
    se = ajuste.pesos("SE")
    assert sum(se.values()) == pytest.approx(1) and next(iter(se)) == "presidente-prudente"
    assert se["presidente-prudente"] / se["campinas"] == pytest.approx(2) and se["campinas"] / se["guarulhos"] == pytest.approx(3)  # 60, 30 e 10%
    assert "sao-paulo" not in se and "maceio" not in ajuste.pesos("NE")  # populosas, mas fora do método
    assert sum(ajuste.pesos("SIN").values()) == pytest.approx(1) and {s: len(ajuste.pesos(s)) for s in ("S", "NE", "N")} == {"S": 3, "NE": 6, "N": 5}
    uso = ajuste.pesos(ajuste.EM_USO)
    assert list(uso) == ["vitoria", "rio-de-janeiro", "ribeirao-preto", "goiania", "presidente-prudente", "belo-horizonte"] and uso["vitoria"] == pytest.approx(.244, abs=.001)


def test_conta_que_acompanha_a_central(monkeypatch):
    monkeypatch.setattr(ajuste, "ARQUIVO", config.RAIZ / "referencias" / "temperatura_modelos.npz")
    z = ajuste.abrir()  # sobe erro se cidades.csv mudar sem a conta
    dias = pd.date_range("2026-01-15", periods=12, freq="MS")
    normal = ajuste.normal(dias)
    assert normal.shape == (3, 12, C) and (normal[1] > normal[0]).all() and (normal[0] > normal[2]).all() and 5 < normal.min() and normal.max() < 39
    assert normal[0, 6, IDS.index("curitiba")] < 15 < 24 < normal[0, 0, IDS.index("rio-de-janeiro")]
    assert (np.diff(z["erro"][:, :3], axis=1) > 0).all() and (z["erro"][:, 2] < z["erro"][:, 3]).all()  # piora com a antecedência e ainda ganha da média da época
    for m in ajuste.MODELOS:
        lat, lon = ajuste.celulas(m)
        assert max(abs(lat - [c.lat for c in ajuste.cidades()]).max(), abs(lon - [c.lon % 360 for c in ajuste.cidades()]).max()) < 1
        mapa = ajuste.normal_do_mapa(m, dias)
        assert mapa.shape == (2, 12, N) and (mapa[0] > mapa[1]).all()


def test_lista_de_cidades_diferente_da_conta_avisa(conta):
    z = dict(np.load(ajuste.ARQUIVO))
    np.savez(ajuste.ARQUIVO, **z | {"cidades": z["cidades"][::-1]})
    ajuste._abrir.cache_clear()
    with pytest.raises(ValueError, match="cidades.csv mudou"):
        ajuste.abrir()


# ---------------------------------------------------------------- a conta

def test_calculo_recupera_o_vies_e_acha_a_celula():
    """O modelo erra 3 °C na máxima de toda cidade, e só uma célula vizinha acompanha a estação."""
    rng, datas, antes = np.random.default_rng(1), pd.date_range("2021-01-02", "2024-12-20", freq="9D"), [0, 1, 6, 12]
    dias = pd.date_range("2021-01-01", "2025-01-10")
    real = {c.id: (28 + 4 * np.cos(2 * np.pi * dias.day_of_year / 365.25) + rng.normal(0, 2, len(dias)), 18 + rng.normal(0, 1.5, len(dias))) for c in ajuste.cidades()}
    por_estacao = {}
    for c in ajuste.cidades():
        por_estacao.setdefault(c.estacao or c.id, c.id)
    linhas = [pd.DataFrame({"estacao": e, "dia": dias, "max": real[i][0], "min": real[i][1], "media": .5 * real[i][0] + .5 * real[i][1]}) for e, i in por_estacao.items()]
    rodadas = {}
    for m, grade in (("gefs", grades.DIARIA), ("ecmwf", ajuste.FINA)):
        t = rng.normal(25, 3, (len(datas), 4, 2, grade[2] * grade[5])).astype(np.float32)
        for c in ajuste.cidades():
            i, j = round((c.lat - grade[0]) / grade[1]) + 1, round((c.lon % 360 - grade[3]) / grade[4])
            for a, k in enumerate(antes):
                onde = dias.get_indexer(datas + pd.Timedelta(days=k))
                mx, mn = real[por_estacao[c.estacao or c.id]]
                t[:, a, 0, i * grade[5] + j], t[:, a, 1, i * grade[5] + j] = mx[onde] - 3, mn[onde]
        rodadas[m] = datas, antes, t
    z = ajuste.calcular(rodadas, pd.concat(linhas))
    k = IDS.index("cuiaba")
    assert z["celula_gefs"][k].tolist() == [-15.0, 304.0]  # uma linha ao norte da célula do aeroporto
    np.testing.assert_allclose(z["conta_gefs"][k, 1], [1, 0, 3, 0, 0], atol=.05)                 # máxima: a do modelo mais 3
    np.testing.assert_allclose(z["conta_ecmwf"][k, 0], [.5, .5, 1.5, 0, 0], atol=.05)
    assert z["erro"][:, 0].max() < .05 and z["erro"][:, 3].min() > .2  # a média da época não acompanha o sorteio de cada dia


def test_media_nunca_sai_da_faixa_entre_minima_e_maxima(conta):
    z = dict(np.load(ajuste.ARQUIVO))
    z["conta_gefs"][:, 0] = [0, 0, 60, 0, 0]
    np.savez(ajuste.ARQUIVO, **z)
    ajuste._abrir.cache_clear()
    y = ajuste.nas_cidades("gefs", np.full((2, C), 30.0), np.full((2, C), 20.0), pd.date_range("2026-01-01", periods=2))
    assert (y[1] >= y[0]).all() and (y[2] <= y[0]).all()


# ---------------------------------------------------------------- as rodadas, em GRIB2

@pytest.fixture
def nuvem(monkeypatch):
    pytest.importorskip("eccodes")
    monkeypatch.setattr(fonte, "DIAS", 7)  # alcança as janelas de 3 e de 6 horas do ECMWF
    return Nuvem().ligar(monkeypatch, HOJE)


def test_gefs_maxima_da_tarde_e_minima_da_madrugada(nuvem):
    nuvem.gefs_temperatura(HOJE, lambda hora: {18: 33, 0: 34}.get(hora % 24, 50), lambda hora: {6: 19, 12: 18}.get(hora % 24, -20), dias=7)
    r = fonte.gefs()
    z = temperatura._npz("gefs", HOJE)
    assert r.novos == ["temperatura_gefs/2026-12-27.npz"] and not r.falhas and z["max"].shape == (7, N)
    np.testing.assert_allclose([z["max"].min(), z["max"].max(), z["min"].min(), z["min"].max()], [34, 34, 18, 18], atol=.05)  # as janelas da noite não entram
    pedidos = len(nuvem.pedidos)
    fonte.gefs()
    assert not any(f"gefs.{HOJE:%Y%m%d}" in p for p in nuvem.pedidos[pedidos:])


def test_rodada_do_gefs_pela_metade_nao_entra(nuvem):
    nuvem.gefs_temperatura(HOJE, lambda hora: 30, lambda hora: 20, dias=6)
    r = fonte.gefs()
    assert not r.novos and not r.falhas and fonte.guardadas("gefs") == []


def test_ecmwf_no_robo_faz_o_extremo_de_cada_cenario_antes_da_media(nuvem, conta, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    janelas = [(h, v) for k in range(7) for h, v, _ in fonte.janelas_ecmwf(k)]
    # metade dos cenários tem a máxima na primeira janela, metade na segunda: a média das janelas daria 32
    maxima = lambda hora, c: 34 if (hora % 24 == 18) == (c % 2 == 0) else 30
    nuvem.ecmwf_temperatura(HOJE, janelas, lambda hora, v, c: maxima(hora, c) if v.startswith("mx") else 20 + c / 50)
    r = fonte.ecmwf()
    z = temperatura._npz("ecmwf", HOJE)
    assert r.novos == ["temperatura_ecmwf/2026-12-27.npz"] and not r.falhas
    np.testing.assert_allclose([z["max"].min(), z["max"].max()], 34, atol=.05)
    assert z["cidades"].shape == (7, 2, 50, C) and z["quais"].tolist() == ajuste.assinatura("ecmwf").tolist()
    np.testing.assert_allclose(z["cidades"][3, 1, :, 0].astype(float), 20 + np.arange(1, 51) / 50, atol=.05)


def test_ecmwf_fora_do_robo_vem_pronto_do_site(nuvem, conta, monkeypatch):
    monkeypatch.setattr(fonte, "DIAS", 15)
    site = config.CFG["previsao"]["site"]
    for r, quais in ((HOJE, None), (HOJE - timedelta(days=1), np.array([f"outra {i}" for i in range(C)]))):
        rodada_ecmwf(r, lambda k, c: 25, quais)
        arquivo = fonte.pasta("ecmwf") / f"{r}.npz"
        nuvem.arquivos[f"{site}/dados/pronto/temperatura_ecmwf/{r}.npz"] = arquivo.read_bytes()
        arquivo.unlink()
    r = fonte.ecmwf()
    assert r.novos == ["temperatura_ecmwf/2026-12-27.npz"] and len(r.falhas) == 1 and "atualize o código" in r.falhas[0][1]
    assert fonte.guardadas("ecmwf") == [HOJE] and not any("ecmwf-open-data" in p for p in nuvem.pedidos)  # nunca os 800 MB


def test_rodada_guardada_com_outra_celula_sai(nuvem, conta):
    rodada_ecmwf(HOJE, lambda k, c: 25, np.array(["antiga"] * C))
    fonte.ecmwf()
    assert fonte.guardadas("ecmwf") == []


def test_rodadas_velhas_saem_do_disco(nuvem):
    for k in range(3, 20):
        rodada_gefs(HOJE - timedelta(days=k), lambda _: 25)
    fonte.gefs()
    assert fonte.guardadas("gefs") == [HOJE - timedelta(days=k) for k in range(12, 2, -1)] and len(fonte.guardadas("gefs")) == fonte.MANTER


def test_temperatura_sem_sentido_nao_entra(nuvem):
    nuvem.gefs_temperatura(HOJE, lambda hora: 20, lambda hora: 30, dias=7)  # mínima acima da máxima
    r = fonte.gefs()
    assert not r.novos and "não faz sentido" in r.falhas[0][1]


# ---------------------------------------------------------------- boletins dos aeroportos

class Boletins:
    def __init__(self, valor=lambda e, h: 25):
        self.pedidos, self.valor, self.agora = [], valor, datetime(2026, 12, 28, 1, 20)  # 22h20 de 27/12 em Brasília

    def __call__(self, _, url, params=None, **k):
        self.pedidos.append((params["ids"].split(","), params["hours"]))
        l = []
        for e in params["ids"].split(","):
            for q in range(params["hours"]):
                h = self.agora.replace(minute=0) - timedelta(hours=q)
                l.append({"icaoId": e, "reportTime": f"{h:%Y-%m-%dT%H:%M}:00.000Z", "temp": self.valor(e, (h - timedelta(hours=3)).hour), "metarType": "METAR"})
        l += [{"icaoId": "SBGL", "reportTime": f"{self.agora:%Y-%m-%dT%H}:10:00.000Z", "temp": 99, "metarType": "SPECI"}, {"icaoId": "SBGL", "reportTime": "2026-12-28T00:00:00.000Z", "temp": None, "metarType": "METAR"}]
        return type("R", (), {"status_code": 200, "json": lambda _: l})()

    def ligar(self, monkeypatch):
        agora = self
        monkeypatch.setattr(fonte.Cliente, "pedir", self)
        monkeypatch.setattr(fonte, "Cliente", type("Cliente", (), {"__init__": lambda s, f: None, "pedir": lambda s, url, **k: agora(s, url, **k)}))
        monkeypatch.setattr(fonte, "datetime", type("D", (datetime,), {"now": classmethod(lambda c, tz=None: agora.agora.replace(tzinfo=tz))}))
        return self


def test_confere_a_rodada_guardada_em_meia_precisao():
    """O arquivo pronto vem em float16, que só vai até 65.504: a soma das 8.811 células de um dia passa disso, e a média viraria infinito."""
    t = np.full((fonte.DIAS, 2, 8811), 31, np.float16)
    t[:, 1] = 19
    with np.errstate(over="raise"):
        fonte._conferir(t)
    for ruim in (t + np.float16(30), t[:, ::-1]):  # quente demais; máxima e mínima trocadas
        with pytest.raises(ValueError, match="não faz sentido"):
            fonte._conferir(ruim)


def test_primeira_vez_busca_duas_semanas_e_depois_so_o_que_falta(monkeypatch):
    b = Boletins().ligar(monkeypatch)
    r = fonte.observada()
    estacoes = {c.estacao for c in ajuste.cidades() if c.estacao}
    assert r.novos and {e for l, _ in b.pedidos for e in l} == estacoes and all(len(l) * h * 1.15 <= fonte.POR_PEDIDO for l, h in b.pedidos)
    assert manifesto()["metar/horas.parquet"]["baixado"] and len(fonte.horas()) == len(estacoes) * fonte.ALCANCE and fonte.horas()["t"].max() == 25  # sem os boletins especiais nem os sem temperatura
    b.pedidos.clear()
    b.agora += timedelta(hours=2)
    assert fonte.observada().novos and {h for _, h in b.pedidos} == {24}
    b.pedidos.clear()
    assert not fonte.observada().novos  # nada mudou


def test_queda_do_servico_nao_apaga_o_que_ja_tinha(monkeypatch):
    Boletins().ligar(monkeypatch)
    fonte.observada()
    n = len(fonte.horas())
    monkeypatch.setattr(fonte, "_boletins", lambda *a: (_ for _ in ()).throw(FalhaRede("METAR: HTTP 503")))
    r = fonte.observada()
    assert r.falhas and not r.novos and len(fonte.horas()) == n


def test_dia_vale_inteiro_e_em_brasilia(conta):
    boletins(["2026-12-25", "2026-12-26"], lambda e, h: 20 + h / 2)
    h = fonte.horas()
    gravar_tabela(h[~((h["estacao"] == "SBCT") & (h["hora"] >= "2026-12-26 03:00") & (h["hora"] < "2026-12-26 08:00"))], fonte._arquivo_horas(), dias=False)  # Curitiba sem cinco horas
    m = temperatura.medida()
    assert [str(d.date()) for d in m["max"].index] == ["2026-12-25", "2026-12-26"] and m["max"].loc["2026-12-25", "rio-de-janeiro"] == 31.5 and m["min"].loc["2026-12-25", "SE"] == pytest.approx(20)
    assert np.isnan(m["media"].loc["2026-12-26", "curitiba"]) and np.isnan(m["media"].loc["2026-12-26", "S"])  # um terço do Sul: sem ele não há média
    assert not np.isnan(m["media"].loc["2026-12-26", "SIN"])


def test_subsistema_e_a_media_com_os_pesos(conta):
    boletins(["2026-12-26"], lambda e, h: 30 if e in ("SBDN", "SBKP", "SBGR") else 20)
    m = temperatura.medida()["media"].loc["2026-12-26"]
    sp = sum(v for k, v in ajuste.pesos("SE").items() if k in ("presidente-prudente", "campinas", "guarulhos"))
    assert m["SE"] == pytest.approx(20 + 10 * sp) and m["USO"] == pytest.approx(20 + 10 * ajuste.pesos("USO")["presidente-prudente"]) and m["S"] == pytest.approx(20)


def test_mes_fechado_vai_para_o_repositorio(conta):
    boletins(pd.date_range("2026-12-14", "2027-01-02"), lambda e, h: 25.04, ["SBGL", "SBCT"])
    assert temperatura.arquivar(date(2027, 1, 1)) == []  # ainda chega boletim de 31/12
    assert temperatura.arquivar(date(2027, 1, 3)) == ["temperatura de 2026-12"] and temperatura.arquivar(date(2027, 1, 4)) == []
    texto = (temperatura.MENSAL / "2026-12.csv").read_text("utf-8")
    assert texto.startswith("dia;estacao;media;max;min\n2026-12-14;SBCT;25.0;") and texto.count("\n") == 1 + 2 * 18 and "2027" not in texto
    fonte._arquivo_horas().unlink()
    m = temperatura.medida()["media"]
    assert m["rio-de-janeiro"].count() == 18 and str(m.index[-1].date()) == "2026-12-31"  # sem os boletins, vale o que o repositório guardou


# ---------------------------------------------------------------- em palavras e na tela

def test_sinal_so_quando_os_dois_modelos_concordam(conta):
    rodada_gefs(HOJE, lambda k: 28 if k >= 6 else 25)
    rodada_ecmwf(HOJE, lambda k, c: 27)
    r = temperatura.resumo()
    f = {x["tema"]: x["texto"] for x in r["fatos"]}
    assert f["02/01 a 08/01"] == ("Na semana operativa de 02/01 a 08/01, GEFS e ECMWF preveem temperatura acima da média em SE/CO (+3,0 e +2,0 °C), S (+3,0 e +2,0 °C), "
                                  "NE (+3,0 e +2,0 °C) e N (+3,0 e +2,0 °C).")
    assert f["27/12 a 01/01"].endswith("temperatura perto da média nos quatro subsistemas.")  # só o ECMWF aponta calor
    assert "09/01 a 10/01" not in f and "O que mudou" not in f and r["principal"] == 1
    assert r["semanas"][1]["desvio"] == {"gefs": dict.fromkeys((*ajuste.SUBS, "USO"), 3.0), "ecmwf": dict.fromkeys((*ajuste.SUBS, "USO"), 2.0)}  # a tabela mostra estes, os mesmos do texto
    assert temperatura.destaque() == {"tema": "Temperatura", "texto": f["02/01 a 08/01"]}


def test_o_que_mudou_compara_a_mesma_semana(conta):
    rodada_gefs(HOJE - timedelta(days=1), lambda k: 24)
    rodada_gefs(HOJE, lambda k: 26)
    r = temperatura.resumo()
    assert r["fatos"][-1]["texto"] == "Para 02/01 a 08/01. GEFS, desde a rodada de 26/12: SE/CO +2,0 °C, S +2,0 °C, NE +2,0 °C e N +2,0 °C."
    assert r["fatos"][1]["texto"].startswith("Na semana operativa de 02/01 a 08/01, o GEFS prevê temperatura acima da média")
    assert r["antes"]["gefs"]["SE"]["media"][8] == 24 and r["previsto"]["gefs"]["SE"]["media"][8] == 26


def test_modelo_atrasado_mais_de_um_dia_nao_se_compara(conta):
    rodada_gefs(HOJE, lambda k: 25)
    rodada_ecmwf(HOJE - timedelta(days=2), lambda k, c: 25)
    assert list(temperatura.resumo()["rodadas"]) == ["gefs"]
    rodada_ecmwf(HOJE - timedelta(days=1), lambda k, c: 25)
    r = temperatura.resumo()
    assert r["rodadas"]["ecmwf"][0] == "2026-12-26" and r["previsto"]["ecmwf"]["SE"]["media"][-1] is None  # a da véspera acaba um dia antes


def test_previsao_velha_sai_da_mesa(conta):
    rodada_gefs(HOJE - timedelta(days=5), lambda k: 30)
    assert temperatura.destaque() is None and temperatura.resumo()["fatos"]
    boletins(["2026-12-25", "2026-12-26"], lambda e, h: 27)
    p = temperatura.do_painel()
    assert (p["data"], p["media"], p["normal"]) == ("2026-12-26", 27, 25) and "semana" not in p


def test_pagina_emenda_medido_e_previsto_com_a_faixa_dos_cenarios(conta):
    boletins(pd.date_range("2026-12-18", "2026-12-26"), lambda e, h: 24)
    rodada_gefs(HOJE, lambda k: 26)
    rodada_ecmwf(HOJE, lambda k, c: 20 + c / 5)
    r = temperatura.resumo()
    assert (r["dias"][0], r["dias"][-1], len(r["dias"]), r["medido_ate"]) == ("2026-12-20", "2027-01-10", 22, "2026-12-26")
    assert r["medido"]["SE"]["media"][6] == 24 and r["medido"]["SE"]["media"][7] is None and r["previsto"]["gefs"]["SE"]["media"][6] is None
    e = r["previsto"]["ecmwf"]["SE"]
    assert (e["media"][7], e["p10"][7], e["p90"][7], e["max"][7]) == (24.9, 21.0, 28.8, 29.9) and "p10" not in r["previsto"]["gefs"]["SE"]
    assert {l["id"] for l in r["locais"]} == set(IDS) and r["normal"]["SE"]["media"] == [25] * 22 and r["erro"]["SE"] == [.5, .8, 1.2, 1.4]
    json.dumps(r, allow_nan=False)


def test_mapa_devolve_os_graus_e_o_desvio(conta):
    rodada_gefs(HOJE, lambda k: 25 + k)
    m = temperatura.mapa()["modelos"]["gefs"]
    ler = lambda nome: np.frombuffer(__import__("base64").b64decode(m[nome]), np.int8).reshape(15, -1)
    base, q = temperatura.mapa()["escala"]["max"]
    assert m["rodada"] == "2026-12-27" and (base + q * ler("max")[:, 0]).tolist() == pytest.approx([30 + k for k in range(15)], abs=q / 2)
    assert (.1 * ler("dif")[:, 0]).tolist() == pytest.approx(list(range(13)) + [12.7, 12.7], abs=.051)  # acima de 12,7 °C a escala satura


def test_sem_previsao_a_pagina_avisa():
    with pytest.raises(FileNotFoundError, match="Atualize a central"):
        temperatura.resumo()
    with pytest.raises(FileNotFoundError):
        temperatura.meses()
    assert temperatura.destaque() is None and temperatura.do_painel() is None and temperatura.derivar() == {}


def test_series_e_referencias(conta):
    boletins(["2026-12-25", "2026-12-26"], lambda e, h: 24)
    rodada_gefs(HOJE, lambda k: 26)
    assert temperatura.derivar() == {} and not {"temperatura.medida", "temperatura.prevista"} & set(series.construir())
    assert series.ler("temperatura.medida", "SE")["media"].tolist() == pytest.approx([24, 24]) and series.ler("temperatura.prevista", "Curitiba (PR)")["gefs_max"].tolist() == pytest.approx([31] * 15)
    assert np.isnan(series.ler("temperatura.prevista", "SE")["ecmwf_media"]).all() and len(series.ler("temperatura.medida", "SE/CO, pesos em uso")) == 2
    r = referencias.referencias()
    assert r["temperatura.gefs"]["rodada"] == "2026-12-27T00:00Z" and r["temperatura.gefs"]["lido"] and "temperatura.ecmwf" not in r
    assert r["temperatura.aeroportos"]["ate"] == "2026-12-26" and r["temperatura.medida"]["ate"].startswith("2026-12-26")
