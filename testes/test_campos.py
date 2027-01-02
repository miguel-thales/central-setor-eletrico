"""Campos meteorológicos: a coleta no GFS e no ECMWF, a conta de uma rodada, o que vai para os mapas e as frases. As regras que acham os sistemas estão em test_sinotica.py."""
import json
from datetime import date, timedelta

import numpy as np
import pytest

from central import campos, config, grades, mapas, sinotica
from central.deposito import anotar, manifesto
from central.fontes import campos as fonte, chuva
from central.fontes.modelos import ECMWF, GFS, salvar
from chuva_falsa import LARGA, Nuvem
from tempo_falso import LAT, dia, frente

HOJE = date(2027, 1, 16)
ONTEM, AMANHA = HOJE - timedelta(days=1), HOJE + timedelta(days=1)
BACIAS, CLASSES, SEGURAM = list(grades.BACIAS), sinotica.CLASSES, sinotica.SEGURAM


# ---------------------------------------------------------------- a coleta

PASSOS = (0, *range(12, 61, 6))  # dois dias de chuva no lugar de 14, para o teste andar
_LAT, _LON = np.meshgrid(LARGA[0] + LARGA[1] * np.arange(LARGA[2]), LARGA[3] - 360 + LARGA[4] * np.arange(LARGA[5]), indexing="ij")


def tempo(hora: int) -> dict:
    """Campos que mudam de um lugar para o outro e com a hora."""
    return {"u250": _LON / 2 + hora / 10, "t850": 18 + _LAT / 10, "msl": 1013 + _LAT / 5, "w500": _LAT / 4}


@pytest.fixture
def nuvem(monkeypatch):
    pytest.importorskip("eccodes")
    monkeypatch.setattr(fonte, "DIAS", 2)
    monkeypatch.setattr(fonte, "PASSOS", PASSOS)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    return Nuvem().ligar(monkeypatch, HOJE)


def publicar(nuvem: Nuvem, modelo: str, rodada: date, campo=tempo, passos=PASSOS):
    """A chuva cresce 1 mm a cada 6 horas: o GFS dá a de cada janela, e o ECMWF, a que se acumulou."""
    if modelo == "gfs":
        nuvem.gfs_campos(rodada, campo, lambda h: h / 6, passos)
    else:
        nuvem.ecmwf_campos(rodada, campo, lambda h: h / 6 * (h / 6 + 1) / 2, passos)


@pytest.mark.parametrize("modelo", ["gfs", "ecmwf"])
def test_robo_colhe_a_rodada(nuvem, modelo):
    publicar(nuvem, modelo, HOJE)
    r = fonte.atualizar(modelo)
    assert r.novos == [f"campos_{modelo}/{HOJE}.npz"] and not r.falhas and manifesto()[r.novos[0]]["baixado"]
    c, mm = fonte.abrir(modelo, HOJE)
    lat, lon = (sinotica.BRUTA[k] + sinotica.BRUTA[k + 1] * np.arange(sinotica.BRUTA[k + 2]) for k in (0, 3))
    assert c["u250"].shape == (len(PASSOS), len(lat), len(lon))
    for k, hora in enumerate(PASSOS):                                                              # do sul para o norte, em °C e hPa, cada hora na sua posição
        assert np.abs(c["u250"][k] - ((lon - 360) / 2 + hora / 10)).max() < 0.06
    assert np.abs(c["t850"] - (18 + lat[:, None] / 10)).max() < 0.03 and np.abs(c["msl"] - (1013 + lat[:, None] / 5)).max() < 0.03
    assert np.abs(c["w500"] - lat[:, None] / 4).max() < 0.06                                       # de Pa por segundo para hPa por hora, com o mesmo sinal: positivo, o ar desce
    assert np.abs(c["sp"] - 1000).max() < 0.3 and np.abs(c["z500"] - 5880).max() < 0.6
    assert mm.shape == (8, *sinotica.LAT.shape) and np.abs(mm - np.arange(3, 11)[:, None, None]).max() < 0.03  # das 12 às 18 h, 3 mm; das 54 às 60, 10
    antes = len(nuvem.pedidos)
    assert fonte.atualizar(modelo).iguais == 1 and len(nuvem.pedidos) == antes


def test_rodada_guardada_antes_de_um_campo_novo_se_baixa_de_novo(nuvem):
    publicar(nuvem, "gfs", HOJE)
    fonte.atualizar("gfs")
    with np.load(fonte.pasta("gfs") / f"{HOJE}.npz") as z:
        velho = {"campos": z["campos"][:-1], "chuva": z["chuva"]}
    salvar(fonte.pasta("gfs"), HOJE, **velho)
    assert not fonte.completa("gfs", HOJE) and fonte.atualizar("gfs").novos == [f"campos_gfs/{HOJE}.npz"] and fonte.completa("gfs", HOJE)


@pytest.mark.parametrize("modelo", ["gfs", "ecmwf"])
def test_rodada_incompleta_espera_e_fica_a_da_vespera(nuvem, modelo, monkeypatch):
    publicar(nuvem, modelo, ONTEM)
    publicar(nuvem, modelo, HOJE, passos=PASSOS[:-1])
    assert fonte.atualizar(modelo).falhas == [] and fonte.guardadas(modelo) == [ONTEM]
    inicio = f"{GFS}/gfs.{HOJE:%Y%m%d}" if modelo == "gfs" else f"{ECMWF[0]}/{HOJE:%Y%m%d}"
    assert len([u for u in nuvem.pedidos if u.startswith(inicio)]) == 1  # pede primeiro o último horário: se falta, não baixa os outros à toa
    publicar(nuvem, modelo, HOJE)
    fonte.atualizar(modelo)
    assert fonte.guardadas(modelo) == [ONTEM, HOJE]
    publicar(nuvem, modelo, AMANHA)
    monkeypatch.setattr(chuva, "_hoje", lambda: AMANHA)
    fonte.atualizar(modelo)
    assert fonte.guardadas(modelo) == [HOJE, AMANHA]  # ficam duas


@pytest.mark.parametrize("modelo, falta", [("gfs", "RH em 850 mb"), ("ecmwf", "850r")])
def test_campo_que_falta_ou_sem_sentido_nao_entra(nuvem, modelo, falta):
    publicar(nuvem, modelo, HOJE, lambda h: {"rh850": None} if h == 24 else {})
    (_, erro), = fonte.atualizar(modelo).falhas
    assert falta in erro and "no passo 24" in erro and fonte.guardadas(modelo) == []
    publicar(nuvem, modelo, HOJE, lambda h: {"z500": 588} if h == 24 else {})  # em dezenas de metros
    (_, erro), = fonte.atualizar(modelo).falhas
    assert erro == f"z500 do {modelo.upper()} não faz sentido no passo 24" and fonte.guardadas(modelo) == []


def test_fora_do_robo_os_campos_vem_prontos_do_site(nuvem, monkeypatch):
    publicar(nuvem, "ecmwf", HOJE)
    fonte.atualizar("ecmwf")
    arquivo = fonte.pasta("ecmwf") / f"{HOJE}.npz"
    pronto, (campos_, mm) = arquivo.read_bytes(), fonte.abrir("ecmwf", HOJE)
    arquivo.unlink()
    monkeypatch.delenv("GITHUB_ACTIONS")
    url = f"{config.CFG['previsao']['site']}/dados/pronto/campos_ecmwf/{HOJE}.npz"
    nuvem.arquivos, nuvem.pedidos = {url: pronto}, []
    assert fonte.atualizar("ecmwf").novos == [f"campos_ecmwf/{HOJE}.npz"] and nuvem.pedidos == [url]
    de_novo = fonte.abrir("ecmwf", HOJE)
    assert all((de_novo[0][n] == campos_[n]).all() for n in campos_) and (de_novo[1] == mm).all()
    arquivo.unlink()
    monkeypatch.setattr(fonte, "PASSOS", PASSOS[:-1])  # o código daqui espera outros horários
    (_, erro), = fonte.atualizar("ecmwf").falhas
    assert "atualize o código da versão local" in erro and fonte.guardadas("ecmwf") == []


def test_ecmwf_desligado_nao_baixa(nuvem, monkeypatch):
    monkeypatch.setitem(config.CFG["previsao"], "ecmwf", False)
    r = fonte.atualizar("ecmwf")
    assert (r.novos, r.iguais, r.falhas, nuvem.pedidos) == ([], 0, [], [])


# ---------------------------------------------------------------- a conta de uma rodada

@pytest.fixture
def curta(monkeypatch):
    """Quatro dias e dois períodos."""
    for modulo in (sinotica, campos):
        monkeypatch.setattr(modulo, "DIAS", 4)
        monkeypatch.setattr(modulo, "PASSOS", (0, *range(12, 109, 6)))
        monkeypatch.setattr(modulo, "PERIODOS", ((1, 2), (3, 4)))


def guardar(modelo: str, rodada: date, campo=lambda hora: {}, mm=lambda k: 0.0):
    """Como se a central já tivesse baixado. campo(hora): o que muda de um instante calmo. mm(k): a chuva de cada 6 horas, a contar de 0."""
    horas = [dia(**campo(h)) for h in campos.PASSOS]
    inteiro = lambda v, passo: np.rint(np.asarray(v) / passo).astype(np.int16)
    salvar(fonte.pasta(modelo), rodada, campos=np.stack([inteiro([h[n] for h in horas], fonte._PASSO[n]) for n in sinotica.NOMES]),
           chuva=inteiro([np.broadcast_to(mm(k), sinotica.LAT.shape) for k in range(4 * campos.DIAS)], fonte._PASSO_CHUVA))


def ler(t: dict, grade: tuple) -> np.ndarray:
    """O que a tela faz com as letras: [quadro, latitude, longitude]."""
    posicao = {c: k for k, c in enumerate(campos._LETRAS)}
    d = np.array([posicao[c] for c in t["letras"]]).reshape(len(t["base"]), grade[2], grade[5]) - campos._MEIO
    d[:, 0, 0] = t["base"]
    d[:, :, 0] = d[:, :, 0].cumsum(axis=1)
    return d.cumsum(axis=2) * t["q"]


def test_conta_de_uma_rodada_ate_a_tela(curta):
    """2 mm a cada 6 horas em todo lugar e uma frente parada sobre o Paraná: as bacias somam o que choveu, e é da frente a parte que ela alcança. O ar desce ao sul de 10°S e sobe ao norte."""
    guardar("gfs", HOJE, lambda h: frente(lat=-25) | {"w500": np.where(LAT < -10, 1.5, -20)}, lambda k: 2.0)
    guardar("ecmwf", HOJE, mm=lambda k: k / 4)
    anotar({f"campos_gfs/{HOJE}.npz": {"baixado": "2027-01-16T05:40:00"}})
    assert campos.derivar() == {}
    r = campos.resumo()
    assert list(r["modelos"]) == ["gfs", "ecmwf"] and r["modelos"]["gfs"]["ref"] == {"nome": "GFS", "rodada": "2027-01-16T00:00Z", "lido": "2027-01-16T05:40:00"}
    assert [f["tema"] for f in r["fatos"]] == ["Corredor de umidade", "Frentes", "O que traz a chuva", "O que segura a chuva", "GFS e ECMWF"] and len(json.dumps(r, allow_nan=False)) > 1000

    g = r["modelos"]["gfs"]
    bacias = np.array(g["bacias"])  # [quadro, classe, bacia], a partir do dia 1
    assert bacias.sum(axis=1) == pytest.approx(np.repeat([8, 16], [4, 2])[:, None] * np.ones(13), abs=0.03)
    de = lambda classe, bacia: bacias[0, CLASSES.index(classe), BACIAS.index(bacia)]
    assert de("frente", "PARANAPANEMA") == pytest.approx(8) and de("frente", "MADEIRA") == 0 and de("outros", "MADEIRA") == pytest.approx(8)
    partes = np.array(g["partes"])
    assert partes.sum(axis=1) == pytest.approx(100, abs=0.3) and (partes[:, CLASSES.index("frente")] > 5).all() and g["numeros"] == [[8.0] * 13] * 4 + [[16.0] * 13] * 2
    assert len(g["calendario"]) == 5 and all(d["frente"][1] == "fria" and abs(d["frente"][0] - 24.5) <= 1 for d in g["calendario"])
    assert len(g["sistemas"]) == 5 + 2 and len(g["sistemas"][1]["frentes"]) == 1 and g["sistemas"][5]["frentes"] == []  # na média de dias não se traça frente
    onde = lambda bacia: [d[BACIAS.index(bacia)] for d in g["seco"]]
    assert onde("JACUI") == [str(SEGURAM.index("frente"))] * 4 and onde("PARANAPANEMA") == [""] * 4 and onde("XINGU") == [None] * 4  # no ar frio atrás da frente; perto demais dela; onde o ar sobe
    assert np.array(g["vertical"]).shape == (6, 13) and [d[BACIAS.index("JACUI")] for d in g["vertical"]] == [1.5] * 6 and g["bloqueios"] == []
    assert {x for d in r["modelos"]["ecmwf"]["seco"] for x in d} == {None}  # parado não é descendo
    assert np.array(r["modelos"]["ecmwf"]["bacias"]).sum(axis=1)[:, 0] == pytest.approx([1.5, 5.5, 9.5, 13.5, 7, 23], abs=0.05)  # e cada dia leva as suas quatro janelas

    alturas = campos.mapa("500")
    assert alturas["grade"] == campos.GRADE_CAMPOS == (-56, 1.0, 69, -98, 1.0, 79) and ler(alturas["modelos"]["gfs"]["z500"], alturas["grade"]) == pytest.approx(5880, abs=1)
    vento = campos.mapa("850")["modelos"]["gfs"]
    bruto = frente(lat=-25)["u850"][(LAT[:, 0] >= -56) & (LAT[:, 0] <= 12)][:, 6:85]  # a mesma janela, antes de suavizar
    assert np.abs(ler(vento["u850"], campos.GRADE_CAMPOS)[1] - bruto).max() < 3.5
    sobe = campos.mapa("vertical")
    raiz = ler(sobe["modelos"]["gfs"]["vertical"], sobe["grade"])  # a partir do dia 1, em raiz quadrada com sinal: o que passa de 15 hPa/h conta como 15
    assert raiz.shape == (6, 69, 79) and raiz[:, 0] * np.abs(raiz[:, 0]) == pytest.approx(1.5, abs=0.3) and raiz[:, -1] * np.abs(raiz[:, -1]) == pytest.approx(-15, abs=0.8)
    assert sobe["chao"]["grade"] == campos.GRADE_CHUVA and ler(sobe["chao"], campos.GRADE_CHUVA) == pytest.approx(1000, abs=2)
    chuva_ = campos.mapa("chuva")
    assert chuva_["grade"] == campos.GRADE_CHUVA == (-56, 0.5, 137, -98, 0.5, 157)
    assert ler(chuva_["modelos"]["gfs"]["mm"], chuva_["grade"]) ** 2 == pytest.approx(np.repeat([8, 16], [4, 2])[:, None, None] * np.ones((137, 157)), abs=0.5)
    classe = np.array([campos._LETRAS.index(c) for c in chuva_["modelos"]["gfs"]["classe"]]).reshape(6, 137, 157)
    i, j = int((-25 + 56) / 0.5), int((-50 + 98) / 0.5)
    assert classe[0, i, j] == CLASSES.index("frente") and classe[0, -1, j] == CLASSES.index("outros")


def test_so_um_modelo_tambem_serve(curta):
    guardar("ecmwf", ONTEM)
    campos.derivar()
    r = campos.resumo()
    assert list(r["modelos"]) == ["ecmwf"] and [f["tema"] for f in r["fatos"]] == ["Corredor de umidade", "Frentes", "O que traz a chuva", "O que segura a chuva"]
    assert all(list(campos.mapa(g)["modelos"]) == ["ecmwf"] for g in (*campos.GRUPOS, "chuva"))


def test_cada_rodada_se_calcula_uma_vez(curta, monkeypatch):
    feitas = []

    def conta(modelo, rodada):
        if quebra:
            raise ValueError("faltou um campo")
        feitas.append((modelo, rodada))
        return {"resumo": np.array("{}")}

    quebra = False
    monkeypatch.setattr(campos, "_calcular", conta)
    guardar("gfs", ONTEM)
    assert campos.derivar() == campos.derivar() == {} and feitas == [("gfs", ONTEM)]
    guardar("gfs", HOJE)
    campos.derivar()
    assert feitas[1:] == [("gfs", HOJE)]
    monkeypatch.setattr(campos, "_marca", lambda rodada: "a regra mudou")
    campos.derivar()
    assert feitas[2:] == [("gfs", HOJE)]
    quebra = True
    guardar("ecmwf", HOJE)
    assert campos.derivar() == {"campos_ecmwf": "ValueError: faltou um campo"}  # o erro não derruba o resto, e a conta se tenta de novo
    quebra = False
    assert campos.derivar() == {} and feitas[3:] == [("ecmwf", HOJE)]


def test_area_das_bacias():
    """Itaipu drena 820 mil km²: as quatro de cima e o resto do Paraná somam isso, sem repetir nenhuma."""
    km2 = dict(zip(BACIAS, campos._areas() * 111.2**2))
    assert km2["PARANAIBA"] == pytest.approx(223e3, rel=0.05) and sum(km2[b] for b in grades.A_MONTANTE["PARANA"]) == pytest.approx(820e3, rel=0.05)


def test_calendario_diz_so_o_que_toca_o_brasil():
    c = {"vento250": np.full(sinotica.LAT.shape, 50.0)}
    tem = {"frentes": [{"tipo": "fria", "linha": [[-70, -20], [-50, -25.4], [-45, -28]]}, {"tipo": "parada", "linha": [[-40, -40]]}],  # o primeiro ponto está a oeste demais, e a segunda, ao sul
           "baixas": [{"nome": "ciclone", "lon": -45, "lat": -35, "hpa": 998}, {"nome": "ciclone", "lon": -20, "lat": -35, "hpa": 990}, {"nome": "termica", "lon": -62, "lat": -27, "hpa": 985}],
           "corredor": [[-60, -13], [-30, -25]], "bolivia": [-65.5, -17, 9], "vcan": [-36, -10, 8], "jbn": {"max": 15}, "jatos": [{"linha": [[-60, -33], [-40, -45]]}],
           "dorsal": {"lon": -50, "lat": -24.6, "parada": True}, "isobara": -43.5}
    assert campos._no_calendario(c, tem, True) == {"frente": [25, "fria"], "ciclone": 998, "corredor": [19, True], "bolivia": 66, "vcan": 36, "jato": 180, "jbn": 54,
                                                "bloqueio": [25, True], "subtropical": 44}
    nada = {"frentes": [], "baixas": [], "corredor": None, "bolivia": None, "vcan": None, "jbn": None, "jatos": [{"linha": [[-60, -45], [-40, -48]]}], "dorsal": None, "isobara": -38}  # a alta ainda no mar
    assert set(campos._no_calendario(c, nada, False).values()) == {None}


# ---------------------------------------------------------------- os mapas em letras

def test_letras_guardam_o_campo_e_passam_pelo_json():
    assert len(campos._LETRAS) == 93 == len(json.dumps(campos._LETRAS)) - 2
    x, y = np.meshgrid(np.arange(40), np.arange(30))
    liso = np.stack([20 * np.sin(x / 9) + 15 * np.cos(y / 7), x - 300.0 + y])
    t = campos._em_letras(liso, 0.5)
    assert t["q"] == 0.5 and np.abs(ler(t, (0, 1, 30, 0, 1, 40)) - liso).max() <= 0.25 + 1e-9
    degrau = np.where(x < 20, 0.0, 100.0)[None]  # 100 em uma célula não cabe em 46 passos de 0,5
    t = campos._em_letras(degrau, 0.5)
    assert 100 / 46 <= t["q"] < 100 / 46 * 1.3 and np.abs(ler(t, (0, 1, 30, 0, 1, 40)) - degrau).max() <= t["q"] / 2


def test_contorno_da_america_cobre_a_janela_dos_mapas():
    """Da Terra do Fogo à costa do Caribe, e do Pacífico ao Cabo Branco."""
    for linhas in mapas.america().values():
        pontos = np.array([p for l in linhas for p in zip(l[::2], l[1::2])])
        assert pontos[:, 1].min() < -50 and pontos[:, 1].max() > 10 and -115 < pontos[:, 0].min() < -75 and len(pontos) > 300
    costa = np.array([p for l in mapas.america()["costa"] for p in zip(l[::2], l[1::2])])
    assert np.hypot(costa[:, 0] + 34.8, costa[:, 1] + 7.1).min() < 0.5


# ---------------------------------------------------------------- as frases

def modelo(rodada: date = HOJE, zcas=(), corredor=(), frentes=None, partes=None, numeros=None, bacias=None, bloqueios=(), seco=None) -> dict:
    """Um modelo como resumo() passa às frases. corredor: os dias em que ele aparece; frentes: {dia: latitude sul}."""
    return {"rodada": rodada.isoformat(), "dia": lambda d: f"{rodada + timedelta(days=d):%d/%m}", "zcas": zcas, "partes": partes, "numeros": numeros, "bacias": bacias, "bloqueios": bloqueios, "seco": seco,
            "calendario": [{"corredor": [20, False] if d in corredor else None, "frente": [frentes[d], "fria"] if d in (frentes or {}) else None} for d in range(15)]}


@pytest.mark.parametrize("quem, texto", [
    ({"GFS": modelo(zcas=[(6, 12)]), "ECMWF": modelo(zcas=[(4, 14)])}, "O corredor fica no mesmo lugar por 4 dias ou mais, o padrão da ZCAS, de 22/01 a 28/01 no GFS e de 20/01 até o fim da rodada no ECMWF."),
    ({"GFS": modelo(zcas=[(1, 4), (8, 11)]), "ECMWF": modelo(corredor=[3, 4])},
     "O corredor fica no mesmo lugar por 4 dias ou mais, o padrão da ZCAS, de 17/01 a 20/01 e de 24/01 a 27/01 no GFS. No ECMWF, ele aparece em 2 dias, sem persistir."),
    ({"GFS": modelo(corredor=[9]), "ECMWF": modelo()}, "Nenhum dos dois modelos mantém o corredor no mesmo lugar por 4 dias, o que a ZCAS pede. No GFS, ele aparece em 1 dia, sem persistir. No ECMWF, ele não aparece."),
    ({"GFS": modelo()}, "O modelo não mantém o corredor no mesmo lugar por 4 dias, o que a ZCAS pede. No GFS, ele não aparece."),
])
def test_frase_do_corredor(quem, texto):
    assert campos._fato_corredor(quem)["texto"] == texto


@pytest.mark.parametrize("quem, texto", [
    ({"GFS": modelo(frentes={0: 15, 5: 31, 9: 25, 12: 25}), "ECMWF": modelo(frentes={11: 22})},  # a do dia 0 já passou; entre duas iguais, vale a primeira
     "A frente que mais avança chega a 25°S, na altura do Paraná, em 25/01 no GFS, e a 22°S, na altura do Rio de Janeiro, em 27/01 no ECMWF."),
    ({"GFS": modelo(frentes={4: 30}), "ECMWF": modelo(frentes={4: 35})}, "A frente que mais avança chega a 30°S, na altura do Rio Grande do Sul, em 20/01 no GFS. No ECMWF, nenhuma chega ao Brasil."),
    ({"GFS": modelo(), "ECMWF": modelo(frentes={4: 36})}, "Nos dois modelos, nenhuma frente chega ao Brasil em 14 dias."),
    ({"ECMWF": modelo()}, "Nenhuma frente chega ao Brasil em 14 dias."),
])
def test_frase_das_frentes(quem, texto):
    assert campos._fato_frentes(quem)["texto"] == texto


def parte(**pct) -> list[float]:
    return [pct.get(c, 0) for c in CLASSES]


def test_frase_da_origem_pesa_cada_dia_pela_chuva_dele():
    seco, chove = [0.0] * 13, [10.0] * 13
    gfs = modelo(partes=[parte(frente=100)] * 7 + [parte(corredor=50, frente=20, outros=30)] * 7, numeros=[seco] * 7 + [chove] * 7)  # nos dias sem chuva, a parte de cada um não conta
    ec = modelo(partes=[parte(corredor=40, bolivia=25, outros=35)] * 14, numeros=[chove] * 14)
    assert campos._fato_origem({"GFS": gfs, "ECMWF": ec})["texto"] == ("Na área das 13 bacias, o corredor de umidade traz 50% da chuva de 14 dias no GFS e 40% no ECMWF; "
                                                                      "a Alta da Bolívia, 0% e 25%. Convecção local e outros, 30% e 35%.")
    frente_ = modelo(partes=[parte(frente=60, ciclone=10, outros=30)] * 14, numeros=[chove] * 14)
    assert campos._fato_origem({"GFS": frente_})["texto"] == "Na área das 13 bacias, as frentes trazem 60% da chuva de 14 dias no GFS; os ciclones, 10%. Convecção local e outros, 30%."


def seca(**dias) -> list:
    """[dia][bacia] do que está por cima onde o ar desce: bacia=(quantos dias, o que), e "" se não há nada claro."""
    v = [[None] * 13 for _ in range(14)]
    for b, (n, *quem) in dias.items():
        for d in range(n):
            v[d][BACIAS.index(b)] = "".join(str(SEGURAM.index(q)) for q in quem)
    return v


@pytest.mark.parametrize("quem, texto", [
    ({"GFS": modelo(seco=seca(JACUI=(9, "corredor"), IGUACU=(7, "corredor", "alta"), URUGUAI=(6, "frente"), TIETE=(4,))), "ECMWF": modelo(seco=seca(JACUI=(8, "corredor"), IGUACU=(7, "corredor"), URUGUAI=(8,), TIETE=(4,)))},
     "Nenhum dos dois modelos traz bloqueio. O ar desce por mais tempo em Jacuí (9 no GFS e 8 no ECMWF, em 14 dias), Iguaçu (7 e 7) e Uruguai (6 e 8). Na maior parte desses dias, elas estão ao sul do corredor de umidade."),
    ({"GFS": modelo(bloqueios=[(3, 9)], seco=seca(GRANDE=(9, "bloqueio"))), "ECMWF": modelo(bloqueios=[(1, 4), (9, 14)], seco=seca(GRANDE=(6, "bloqueio", "alta")))},
     "Há bloqueio de 19/01 a 25/01 no GFS e de 17/01 a 20/01 e de 25/01 até o fim da rodada no ECMWF. O ar desce por mais tempo em Grande (9 no GFS e 6 no ECMWF, em 14 dias). Na maior parte desses dias, ela está debaixo do bloqueio."),
    ({"GFS": modelo(seco=seca(XINGU=(9,), MADEIRA=(5, "dorsal"))), "ECMWF": modelo(seco=seca(XINGU=(3,), MADEIRA=(4, "dorsal")))},  # nove dias nos dois não dão cinco em cada
     "Nenhum dos dois modelos traz bloqueio. O ar desce por mais tempo em Xingu (9 no GFS e 3 no ECMWF, em 14 dias). Na maior parte desses dias, não há um sistema claro por cima."),
    ({"GFS": modelo(seco=seca(TIETE=(6, "frente"), GRANDE=(6, "vcan"), PARANAIBA=(6,)))},  # cada uma com o seu motivo: a frase não escolhe nenhum
     "O modelo não traz bloqueio. O ar desce por mais tempo em Paranaíba (6 no GFS, em 14 dias), Grande (6) e Tietê (6)."),
    ({"GFS": modelo(seco=seca(TIETE=(4,))), "ECMWF": modelo(seco=seca())}, "Nenhum dos dois modelos traz bloqueio. Em nenhuma bacia o ar desce em 5 dias ou mais, na média dos dois modelos."),
    ({"ECMWF": modelo(seco=seca())}, "O modelo não traz bloqueio. Em nenhuma bacia o ar desce em 5 dias ou mais."),
])
def test_frase_do_que_segura_a_chuva(quem, texto):
    assert campos._fato_seca(quem)["texto"] == texto


def por_bacia(**mm) -> list:
    """[quadro, classe, bacia], com a chuva dos 14 dias toda no primeiro: bacia={classe: mm}. As com espaço no nome levam _."""
    v = np.zeros((14, len(CLASSES), 13))
    for b, de in mm.items():
        for classe, x in de.items():
            v[0, CLASSES.index(classe), BACIAS.index(b.replace("_", " "))] = x
    return v.tolist()


def test_frase_da_diferenca_entre_os_modelos():
    frase = lambda a, b, **k: campos._fato_diferenca({"GFS": modelo(bacias=por_bacia(**a)), "ECMWF": modelo(bacias=por_bacia(**b), **k)})
    molhado = {"corredor": 150, "outros": 20}
    assert frase({"PARANAIBA": {"corredor": 60, "outros": 15}, "MADEIRA": {"outros": 50}}, {"PARANAIBA": molhado, "MADEIRA": {"outros": 79}})["texto"] == (
        "Em 14 dias, o ECMWF prevê mais chuva que o GFS em Paranaíba (170 e 75 mm). Quase tudo vem do corredor de umidade.")          # em Madeira, 29 mm não bastam
    assert frase({"IGUACU": {"frente": 120}}, {"IGUACU": {"outros": 20, "ciclone": 10}, "SAO_FRANCISCO": {"bolivia": 60}})["texto"] == (
        "Em 14 dias, o ECMWF prevê mais chuva que o GFS em São Francisco (60 e 0 mm); o GFS prevê mais chuva que o ECMWF em Iguaçu (120 e 30 mm).")  # com diferença dos dois lados, não há um motivo só
    assert frase({"IGUACU": {"frente": 60, "ciclone": 40}}, {})["texto"] == "Em 14 dias, o GFS prevê mais chuva que o ECMWF em Iguaçu (100 e 0 mm). A maior parte vem das frentes."
    assert frase({}, {"XINGU": {"outros": 29}})["texto"] == "Em 14 dias, os dois modelos diferem por menos de 30 mm em todas as bacias."
    assert frase({}, {"XINGU": {"outros": 90}}, rodada=ONTEM) is None and campos._fato_diferenca({"GFS": modelo(bacias=por_bacia())}) is None  # só se comparam rodadas do mesmo dia
