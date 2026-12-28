"""Vento: a conta que o leva à geração eólica, as rodadas em GRIB2 e o arquivo pronto que a versão local pega do site."""
import re
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from central import config, prova, rede, referencias, temperatura, vento
from central.deposito import manifesto
from central.fontes import modelos
from central.fontes import vento as fonte
from chuva_falsa import GRADE, Nuvem

HOJE = date(2026, 12, 28)
DIAS = pd.date_range("2026-12-29", periods=14)


def gravar_conta(**troca) -> None:
    """No lugar da referência: potência de 10 GW, em que cada m/s no Rio Grande do Norte vale 5%, e as outras regiões não contam. Assim 8 m/s dão 4 GW."""
    c, peso = np.zeros((24, 31)), np.zeros((7, 2))
    c[:, 14], peso[0, 0], peso[1:, 1] = .05, 1, 1  # a 15ª entrada é a velocidade no passo anterior, na primeira região
    onde = np.array([[-5.0, 324.0], [-12.0, 318.0]])
    k, subs = np.array([1, 3, 6, 9, 10, 14]), ["SE", "S", "NE", "N"]
    erro = np.outer(1 + np.arange(6) / 2, np.where([n.startswith(("repetir", "semana")) for n in prova.COLUNAS_LIQUIDA], 4000, 1000))
    z = {**{f"{n}_{m}": v for m in vento.MODELOS for n, v in (("celula", onde), ("peso", peso), ("conta", c))}, "potencia": 10000.0, "mistura": np.array([[1, 1, 0], [14, 1, 0]], float),
         "antecedencias": k, "casos": np.array([200, 70, 70, 70, 70, 70]), "periodo": np.array(["2025-02-01", "2026-12-20"]), "colunas_liquida": np.array(prova.COLUNAS_LIQUIDA), "erro_liquida": erro,
         "submercados": np.array(subs), "colunas_pld": np.array(prova.COLUNAS_PLD), "erro_pld": np.tile(20.0 + np.arange(6)[:, None, None], (1, 4, len(prova.COLUNAS_PLD))), "chances": np.tile([100.0, 40, 45], (6, 4, 6, 1)),
         # Nos sábados com deck do DESSEM, ele corta o erro pela metade até o terceiro dia e em um quarto do quarto em diante.
         "antecedencias_deck": np.arange(1, 7), "casos_deck": np.full(6, 45), "periodo_deck": np.array(["2026-01-03", "2026-12-18"]), "origens_deck": pd.date_range("2026-01-03", periods=47, freq="7D").strftime("%Y-%m-%d").to_numpy(str),
         "erro_liquida_sem_deck": np.full((6, len(prova.COLUNAS_LIQUIDA)), 2000.0), "erro_liquida_deck": np.repeat([1000.0, 1500.0], 3)[:, None] * np.ones(len(prova.COLUNAS_LIQUIDA)),
         "erro_pld_sem_deck": np.full((6, 4, len(prova.COLUNAS_PLD)), 40.0), "erro_pld_deck": np.full((6, 4, len(prova.COLUNAS_PLD)), 30.0)}
    np.savez(vento.ARQUIVO, **z | troca)


@pytest.fixture
def conta():
    gravar_conta()


def rodada(ms, passos=range(61)) -> np.ndarray:
    """[passo, região, 2]: `ms` em todas as regiões, um número ou o que ele vale em cada passo."""
    x = np.full((61, 7, 2), np.nan)
    v = np.broadcast_to(np.asarray(ms(np.arange(61)) if callable(ms) else ms, float), 61)[list(passos)]
    x[list(passos), :, 1], x[list(passos), :, 0] = v[:, None], vento.curva(v)[:, None]
    return x


def do_ons(mw, fim="2026-12-28", dias=60) -> pd.DataFrame:
    return pd.DataFrame(float(mw), index=pd.date_range(end=fim, periods=dias), columns=range(24))


# ---------------------------------------------------------------- do vento às entradas

def test_curva_do_aerogerador():
    c = vento.curva(np.array([0, 4, 8, 12, 25.0]))
    assert c[0] == 0 and c[1] < .1 and c[2] == pytest.approx(.5, abs=.01) and c[3] > .9 and c[4] < 1 and (np.diff(c) > 0).all()


def test_cada_celula_pesa_pela_potencia_e_a_curva_vem_antes_da_media(conta):
    peso = np.array([[.25, .75]])
    (c, v), = vento.nas_regioes("ecmwf", np.array([3.0, 0]), np.array([4.0, 12]), peso)
    assert v == pytest.approx(.25 * 5 + .75 * 12) and c == pytest.approx(.25 * vento.curva(5) + .75 * vento.curva(12))
    (g, _), = vento.nas_regioes("gefs", np.array([3.0, 0]), np.array([4.0, 12]), peso)
    assert g == pytest.approx(.25 * vento.curva(5 * 1.35) + .75 * vento.curva(12 * 1.35))  # o do GEFS sobe de 10 m para a altura do rotor


def test_cada_hora_de_brasilia_usa_os_passos_em_volta_dela():
    x = np.zeros((1, 61, 7, 2))
    x[0, :, :, 1] = np.arange(61)[:, None]
    e = vento.entradas(x, [pd.Timestamp("2026-12-29")], 1)
    assert e.shape == (1, 24, 31)
    antes, depois = e[0, :, 14], e[0, :, 21]  # velocidade na primeira região: os passos 4 a 8 são as 24 a 48 horas da rodada
    assert antes.tolist() == [4] * 3 + [5] * 6 + [6] * 6 + [7] * 6 + [8] * 3 and depois.tolist() == [5] * 3 + [6] * 6 + [7] * 6 + [8] * 9


def test_conta_da_parte_da_potencia_sem_passar_dos_limites(conta):
    assert vento.geracao("gefs", rodada(8)[None], DIAS[:1], 1) == pytest.approx(np.full((1, 24), 4000))
    assert vento.geracao("gefs", rodada(30)[None], DIAS[:1], 1).max() == 10000
    assert np.isnan(vento.geracao("gefs", rodada(8, range(4, 9))[None], DIAS[:1], 2)[0, 12])  # a rodada velha só traz o dia seguinte a ela


def test_ajuste_recupera_a_conta():
    sorte = np.random.default_rng(3)
    e = np.concatenate([sorte.uniform(0, 1, (400, 1, 6)) * np.ones((1, 24, 1)), np.ones((400, 24, 1))], axis=2)
    certo = np.array([.3, 0, .2, 0, 0, .1, .05])
    c = vento.ajustar(e, e @ certo + sorte.normal(0, .01, (400, 24)))
    assert c.shape == (24, 7) and np.abs(c - certo).max() < .02
    e[:5], y = np.nan, e @ certo
    assert np.isfinite(vento.ajustar(e, y)).all()  # caso sem vento ou sem geração fica fora


# ---------------------------------------------------------------- a previsão

def test_nivel_acerta_pelo_que_a_conta_errou(conta):
    """A conta dá 4 GW e o ONS vem informando 4,6: com 10 dias conferidos o acerto vale dois terços da diferença."""
    r = {HOJE - timedelta(days=k): rodada(8) for k in range(1, 11)} | {HOJE: rodada(10)}
    v, cada = vento.previsto(do_ons(4600), {"gefs": r}, DIAS)
    assert (cada["gefs"]["conferidos"], cada["gefs"]["rodada"]) == (10, HOJE) and cada["gefs"]["nivel"] == pytest.approx(400)
    assert v.shape == (14, 24) and v.to_numpy() == pytest.approx(5400)  # 10 m/s dão 5 GW, mais os 400 MW


def test_mistura_com_o_que_o_ons_informou():
    gravar_conta(mistura=np.array([[1, .5, .5], [14, .5, 0]]))
    s = do_ons(2000)
    s.iloc[-1] = 3000  # a média de quatro semanas fica em 2.036
    v, _ = vento.previsto(s, {"gefs": {HOJE: rodada(8)}}, DIAS)
    media = (27 * 2000 + 3000) / 28
    assert v.iloc[0].tolist() == pytest.approx([.5 * 4000 + .5 * 3000] * 24) and v.iloc[-1].tolist() == pytest.approx([.5 * 4000 + .5 * media] * 24)
    assert vento.mistura(1) == (.5, .5, 0) and sum(vento.mistura(7)) == pytest.approx(1)


def test_media_dos_dois_modelos_ou_do_que_houver(conta):
    dois = {"gefs": {HOJE: rodada(8)}, "ecmwf": {HOJE: rodada(12)}}
    assert vento.previsto(do_ons(4000), dois, DIAS)[0].to_numpy() == pytest.approx(5000)
    curta = {"gefs": {HOJE: rodada(8)}, "ecmwf": {HOJE: rodada(12, range(41))}}  # o ECMWF parou no décimo dia
    v = vento.previsto(do_ons(4000), curta, DIAS)[0].mean(axis=1)
    assert v.iloc[0] == pytest.approx(5000) and v.iloc[-1] == pytest.approx(4000)
    assert vento.previsto(do_ons(4000), {"gefs": {}, "ecmwf": dois["ecmwf"]}, DIAS)[0].to_numpy() == pytest.approx(6000)
    for sem in ({}, {"gefs": {}}):
        with pytest.raises(FileNotFoundError, match="Ainda sem dados do vento"):
            vento.previsto(do_ons(4000), sem, DIAS)
    with pytest.raises(FileNotFoundError, match="Ainda sem dados da geração"):
        vento.previsto(do_ons(4000).iloc[:0], dois, DIAS)


def test_dia_que_ja_passou_usa_a_rodada_que_o_cobre(conta):
    """Com o programa do ONS parado há três dias, a rodada de hoje não diz nada de anteontem."""
    r = {HOJE - timedelta(days=2): rodada(10, range(4, 9)), HOJE - timedelta(days=1): rodada(9), HOJE: rodada(8)}
    v = vento.previsto(do_ons(4000, "2026-12-25"), {"gefs": r}, pd.date_range("2026-12-26", "2026-12-30"))[0].mean(axis=1)
    assert np.isnan(v.iloc[0]) and v.iloc[1:].tolist() == pytest.approx([4500, 4000, 4000, 4000])  # de 26/12 nenhuma rodada guardou o vento; a de 27 é mais nova que a de 26


# ---------------------------------------------------------------- as rodadas, em GRIB2

@pytest.fixture
def nuvem(monkeypatch, conta):
    pytest.importorskip("eccodes")
    return Nuvem().ligar(monkeypatch, HOJE)


def mapa(rn, resto):
    """Um valor no norte da grade, onde está a célula do Rio Grande do Norte, e outro no sul."""
    lat = GRADE[0] + GRADE[1] * np.arange(GRADE[2])
    return np.where(lat[:, None] > -8, rn, resto) * np.ones((1, GRADE[5]))


@pytest.mark.parametrize("modelo", vento.MODELOS)
def test_no_robo_a_rodada_nova_vem_inteira_e_das_velhas_so_o_dia_seguinte(nuvem, monkeypatch, modelo):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    ventar = getattr(nuvem, f"{modelo}_vento")
    ventar(HOJE, lambda h: mapa(3 + h / 360, 6), lambda h: mapa(4, 8))
    ventar(HOJE - timedelta(days=3), lambda h: 3, lambda h: 4)
    r = fonte.atualizar(modelo)
    assert r.novos == [f"vento_{modelo}/rodadas.npz"] and not r.falhas and manifesto()[f"vento_{modelo}/rodadas.npz"]["baixado"]
    t = fonte.rodadas(modelo)
    assert list(t) == [HOJE - timedelta(days=3), HOJE] and fonte.guardadas(modelo) == list(t)
    x = t[HOJE]
    assert x.shape == (61, 7, 2) and x[0, 0, 1] == pytest.approx(5, abs=.01) and x[60, 0, 1] == pytest.approx(np.hypot(4, 4), abs=.01) and x[30, 1, 1] == pytest.approx(10, abs=.01)
    velha = np.isfinite(t[HOJE - timedelta(days=3)]).all(axis=(1, 2))
    assert np.flatnonzero(velha).tolist() == [4, 5, 6, 7, 8]
    pedidos = len(nuvem.pedidos)
    assert not fonte.atualizar(modelo).novos and not any(f"{HOJE:%Y%m%d}" in p for p in nuvem.pedidos[pedidos:])  # o que já tem não se baixa de novo


def test_rodada_que_ainda_esta_saindo_espera(nuvem, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    nuvem.gefs_vento(HOJE, lambda h: 3, lambda h: 4, passos=range(60))  # falta o último passo
    r = fonte.atualizar("gefs")
    assert not r.novos and not r.falhas and fonte.rodadas("gefs") == {}
    assert sum(f"gefs.{HOJE:%Y%m%d}" in p for p in nuvem.pedidos) == 1  # pergunta primeiro pelo último e nem baixa o resto


def test_rodada_antiga_do_ecmwf_serve_para_refazer_a_prova(nuvem, monkeypatch, tmp_path):
    """Até fevereiro de 2026 o arquivo trazia o vento a 100 m como u e v. Sem isto a prova perderia mais de um ano de rodadas."""
    monkeypatch.setitem(prova.GRADE, "ecmwf", GRADE)
    velha, cliente = HOJE - timedelta(days=325), rede.Cliente("ecmwf_nuvem")
    nuvem.ecmwf_vento(velha, lambda h: 3, lambda h: 4, passos=range(4, 9), tabela=34)
    campos = fonte.componentes(cliente, "ecmwf", velha, 24)
    assert [(c.nome, c.nivel) for c in campos] == [("u", 100), ("v", 100)] and campos[0].v[0, 0] == pytest.approx(3, abs=.01)
    assert prova._baixar_rodada(cliente, "ecmwf", velha, tmp_path) == ""
    with np.load(tmp_path / f"{velha}.npz") as z:
        assert z["vento_1"].shape == (5, 2, GRADE[2] * GRADE[5]) and z["vento_1"][0, 1, 0] == pytest.approx(4, abs=.01)


def test_prova_diz_por_que_a_rodada_nao_veio(nuvem, monkeypatch, tmp_path):
    monkeypatch.setitem(prova.GRADE, "ecmwf", GRADE)
    cliente = rede.Cliente("ecmwf_nuvem")
    assert "404" in prova._baixar_rodada(cliente, "ecmwf", HOJE, tmp_path)
    nuvem.ecmwf_vento(HOJE, lambda h: 3, lambda h: 4, passos=range(4, 9))
    monkeypatch.setattr(modelos.grib, "abrir", lambda b, abrir=modelos.grib.abrir: replace(abrir(b), nome="u", nivel=850))
    assert "850u" in prova._baixar_rodada(cliente, "ecmwf", HOJE, tmp_path) and not list(tmp_path.glob("*.npz"))  # vento de outra altura não passa por vento a 100 m


def test_vento_sem_sentido_nao_entra(nuvem, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    nuvem.gefs_vento(HOJE, lambda h: 60, lambda h: 0)
    r = fonte.atualizar("gefs")
    assert not r.novos and "não faz sentido" in r.falhas[0][1]


def test_ecmwf_desligado_no_config(nuvem, monkeypatch):
    monkeypatch.setitem(config.CFG, "previsao", config.CFG["previsao"] | {"ecmwf": False})
    r = fonte.atualizar("ecmwf")
    assert not r.novos and not r.falhas and nuvem.pedidos == []


def test_fora_do_robo_vem_pronto_do_site(nuvem):
    """A versão local não baixa os campos: pega o arquivo que o robô publicou, se ele foi feito com os mesmos parques."""
    url = f"{config.CFG['previsao']['site']}/dados/pronto/vento_gefs.npz"
    fonte._gravar("gefs", {HOJE: rodada(8), HOJE - timedelta(days=1): rodada(7, range(4, 9))})
    nuvem.arquivos[url] = fonte.arquivo("gefs").read_bytes()
    fonte.arquivo("gefs").unlink()
    r = fonte.atualizar("gefs")
    assert r.novos == ["vento_gefs/rodadas.npz"] and fonte.guardadas("gefs") == [HOJE - timedelta(days=1), HOJE] and nuvem.pedidos == [url]
    assert not fonte.atualizar("gefs").novos
    gravar_conta(peso_gefs=np.full((7, 2), .5))
    assert fonte.rodadas("gefs") == {}  # o que estava guardado também era dos parques antigos
    r = fonte.atualizar("gefs")
    assert not r.novos and "atualize o código" in r.falhas[0][1]


def test_so_as_ultimas_rodadas_ficam(conta):
    fonte._gravar("gefs", {HOJE - timedelta(days=k): rodada(8, range(4, 9)) for k in range(60)})
    assert len(fonte.guardadas("gefs")) == fonte.MANTER and fonte.guardadas("gefs")[-1] == HOJE


def test_carimbo_do_vento_so_se_distingue_quando_a_rodada_e_outra(conta, monkeypatch):
    monkeypatch.setattr(temperatura.fonte, "guardadas", lambda m: [HOJE])
    fonte._gravar("gefs", {HOJE: rodada(8)})
    r = referencias.referencias()
    assert r["vento.gefs"]["nome"] == "GEFS" == r["temperatura.gefs"]["nome"] and r["vento.gefs"]["rodada"] == "2026-12-28T00:00Z" and "vento.ecmwf" not in r
    fonte._gravar("gefs", {HOJE - timedelta(days=1): rodada(8)})
    r = referencias.referencias()
    assert (r["vento.gefs"]["nome"], r["temperatura.gefs"]["nome"]) == ("GEFS, vento", "GEFS, temperatura")


# ---------------------------------------------------------------- a referência de verdade

def test_referencia_que_acompanha_a_central():
    """O arquivo do repositório tem de servir à conta: nenhuma outra prova o abre."""
    with np.load(config.RAIZ / "referencias" / "carga_liquida.npz") as z:
        z = {k: z[k] for k in z.files}
    for m, passo in (("gefs", .5), ("ecmwf", .25)):
        assert z[f"conta_{m}"].shape == (24, 31) and np.isfinite(z[f"conta_{m}"]).all() and z[f"peso_{m}"].shape == (7, len(z[f"celula_{m}"])) and z[f"peso_{m}"].sum(axis=1) == pytest.approx(1)
        lat, lon = z[f"celula_{m}"].T
        assert ((lat % passo) == 0).all() and ((lon % passo) == 0).all() and -34 < lat.min() < lat.max() < 0 and 302 < lon.min() < lon.max() < 326
    assert 30000 < float(z["potencia"]) < 60000 and z["mistura"][0, 0] == 1 and z["mistura"][-1, 0] == vento.DIAS and (z["mistura"][:, 1:].sum(axis=1) <= 1).all()
    assert z["colunas_liquida"].tolist() == list(prova.COLUNAS_LIQUIDA) and z["colunas_pld"].tolist() == list(prova.COLUNAS_PLD) and z["submercados"].tolist() == ["SE", "S", "NE", "N"]
    n = len(z["antecedencias"])
    assert z["antecedencias"].tolist() == [1, 3, 6, 9, 10, 14] and len(z["casos"]) == n and all(re.fullmatch(r"\d{4}-\d\d-\d\d", str(d)) for d in z["periodo"])
    assert z["erro_liquida"].shape == (n, len(prova.COLUNAS_LIQUIDA)) and z["erro_pld"].shape == (n, 4, len(prova.COLUNAS_PLD)) and z["chances"].shape == (n, 4, len(prova.CHANCES) - 1, 3)
    dia, repetir = (z["erro_liquida"][:, z["colunas_liquida"].tolist().index(c)] for c in ("dia", "repetir_dia"))
    assert (dia < repetir).all() and np.isfinite(z["erro_pld"]).all()
