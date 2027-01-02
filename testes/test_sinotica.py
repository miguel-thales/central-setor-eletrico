"""Os sistemas do tempo: cada regra em campos desenhados à mão, em que se sabe o que há e onde."""
import numpy as np
import pytest

from central import sinotica as s
from tempo_falso import LAT, LON, banda, dia, faixa, frente, monte, volta


def achar(**troca) -> dict:
    return s.sistemas(s.preparar(dia(**troca)))


# ---------------------------------------------------------------- ferramentas

def test_dia_sem_nada_nao_tem_sistema():
    r = achar()
    assert {k: v for k, v in r.items() if v} == {}


def test_temperatura_potencial_equivalente_sobe_com_a_umidade():
    """A 20 °C e 850 hPa, o ar saturado chega a 360 K. Quase seco, fica perto da temperatura potencial, 307 K."""
    saturado, meio, seco = s.equivalente(np.full(3, 20.0), np.array([100.0, 50, 1]))
    assert saturado == pytest.approx(360.5, abs=1) and seco == pytest.approx(307.5, abs=1) and seco < meio < saturado


def test_manchas_sao_regioes_continuas_da_maior_para_a_menor():
    m = np.zeros((6, 8), bool)
    m[0, 0] = m[1, 1] = m[2, 2] = m[5, 6] = m[5, 7] = True  # a diagonal também encosta
    assert [sorted(zip(*(x.tolist() for x in q))) for q in s.manchas(m)] == [[(0, 0), (1, 1), (2, 2)], [(5, 6), (5, 7)]]


# ---------------------------------------------------------------- altos níveis

@pytest.mark.parametrize("lon, lat, ms, qual", [(-65, -17, 14, "bolivia"), (-34, -10, -14, "vcan"), (-30, -17, 14, None), (-65, -17, -14, None), (-34, -40, -14, None)])
def test_vortice_em_altitude_tem_sentido_e_lugar(lon, lat, ms, qual):
    """A mesma volta de vento é Alta da Bolívia sobre o continente, VCAN se gira ao contrário perto do Nordeste e nada em outro lugar."""
    u, v = volta(lon, lat, ms)
    r = achar(u250=u + 3, v250=v)
    assert [k for k in ("bolivia", "vcan") if r[k]] == ([qual] if qual else [])
    if qual:
        assert r[qual][:2] == pytest.approx([lon, lat], abs=1.5) and r[qual][2] > s.LIMITES["giro"]


def test_volta_que_a_corrente_de_oeste_desfaz_nao_conta():
    u, v = volta(-65, -17, 14)
    assert achar(u250=u + 3, v250=v)["bolivia"] and not achar(u250=u + 20, v250=v)["bolivia"]  # com 20 m/s de oeste, em nenhum lado o vento volta


def test_jatos_subtropical_e_polar():
    eixo = lambda lat, ms, oeste, leste: ms * np.exp(-(((LAT - lat) / 3) ** 2)) * faixa(LON, oeste, leste)
    r = achar(u250=5 + eixo(-28, 60, -80, -40) + eixo(-48, 70, -70, -25))["jatos"]
    assert sorted(j["nome"] for j in r) == ["polar", "subtropical"]
    sub = next(j for j in r if j["nome"] == "subtropical")
    x, y = np.array(sub["linha"]).T
    assert np.abs(y + 28).max() < 1.5 and x[0] < -74 and x[-1] > -46 and (np.diff(x) > 0).all() and 45 < sub["max"] < 66
    assert achar(u250=5 + eixo(-28, 60, -66, -60))["jatos"] == []  # seis graus: curto demais
    assert achar(u250=5 + eixo(-28, 25, -80, -40))["jatos"] == []  # 30 m/s: fraco demais


def test_cavado_segue_a_baixa_de_500_hpa_para_o_norte():
    """Um desvio alongado de sudeste para noroeste: a baixa no sul e o eixo subindo para o lado do equador."""
    eixo = -50 - 0.5 * (LAT + 45)  # a longitude do eixo em cada latitude
    d = -90 * np.exp(-(((LON - eixo) / 5) ** 2)) * np.exp(-((np.clip(-45 - LAT, 0, None) / 3) ** 2)) * np.exp(-((np.clip(LAT + 45, 0, None) / 12) ** 2))
    r = achar(z500=5700 + 8 * (LAT + 45) + d)
    (x, y, v), = r["baixas500"]
    assert abs(x + 50) <= 2 and abs(y + 45) <= 2 and v < -50
    linha, = r["cavados"]
    assert linha[0][1] < -42 and linha[-1][1] > -36 and linha[-1][0] < linha[0][0]


# ---------------------------------------------------------------- frentes

@pytest.mark.parametrize("v, giro, tipo", [(5, 1, "fria"), (0, 1, "parada"), (-5, 1, None), (5, -1, None)])
def test_frente_pelo_vento_que_a_cruza(v, giro, tipo):
    """Avança o ar frio: fria. Ninguém avança: estacionária. Avança o quente, ou o vento gira ao contrário do ciclone: a central não traça."""
    r = achar(**frente(v, giro))["frentes"]
    assert [f["tipo"] for f in r] == ([tipo] if tipo else [])
    if tipo:
        x, y = np.array(r[0]["linha"]).T
        assert x[0] < -50 and x[-1] > -30 and (np.diff(x) > 0).all()          # com o ar quente à esquerda de quem anda nela
        assert np.abs(y + 29.5).max() < 2 and y.mean() > -30                  # na borda do ar quente


def test_frente_do_verao_aparece_pela_umidade():
    """No Sudeste os dois lados têm quase a mesma temperatura, e o que muda é a umidade."""
    igual = frente(quente=0, lat=-24) | {"t850": 18}
    assert achar(**igual)["frentes"] == []
    (f,) = achar(**igual | {"rh850": 60 + 30 * np.tanh((LAT + 24) / 1.5) * faixa(LON, -58, -20)})["frentes"]
    assert f["tipo"] == "fria" and np.mean([y for _, y in f["linha"]]) == pytest.approx(-23.5, abs=1.5)


def test_onde_o_contraste_e_do_relevo_ou_permanente_nao_ha_frente():
    assert achar(**frente(oeste=-94, leste=-74))["frentes"] == []                                       # a costa do Chile, ao norte de 38°S
    assert len(achar(**frente(lat=-47, oeste=-94, leste=-79))["frentes"]) == 1                          # mais ao sul, no mesmo mar, há
    alto = frente(oeste=-76, leste=-63, lat=-25) | {"sp": np.where((LON > -78) & (LON < -62), 700, 1000)}
    assert achar(**alto)["frentes"] == []                                                               # em cima dos Andes
    assert achar(**frente(v=-5, quente=-14, leste=-5))["frentes"] == []                                 # ar quente e úmido do lado do polo: a borda seca de uma faixa de umidade
    assert achar(**frente(oeste=-45, leste=-40))["frentes"] == []                                       # curta


# ---------------------------------------------------------------- baixas e baixos níveis

@pytest.mark.parametrize("lon, lat, gira, nome", [(-40, -32, 0, "ciclone"), (-62, -27, 0, "termica"), (-62, -27, -10, "ciclone"), (-65, -43, 0, "sotavento"), (-65, -43, -10, "ciclone")])
def test_baixa_rasa_do_chaco_e_dos_andes_so_e_ciclone_se_o_vento_fecha_a_volta(lon, lat, gira, nome):
    u, v = volta(lon, lat, gira, 3.5)
    (b,) = achar(msl=1013 - monte(lon, lat, 14), u850=u, v850=v)["baixas"]
    assert b["nome"] == nome and (b["lon"], b["lat"]) == pytest.approx((lon, lat), abs=1) and 999 <= b["hpa"] <= 1004


def test_centros_de_pressao_tem_limite():
    assert achar(msl=1013 - monte(-40, -32, 4))["baixas"] == []  # 1009 hPa
    (x, y, hpa), = achar(msl=1013 + monte(-20 - 10, -32, 14, 7))["altas"]
    assert (x, y) == pytest.approx((-30, -32), abs=1) and 1024 <= hpa <= 1027


def test_jato_de_baixos_niveis_a_leste_dos_andes():
    v = lambda ms: -ms * np.exp(-(((LON + 60) / 3) ** 2)) * faixa(LAT, -32, -14)
    j = achar(v850=v(20))["jbn"]
    assert j["linha"][0][1] > j["linha"][-1][1] and np.abs(np.array(j["linha"])[:, 0] + 60).max() < 1.5 and 17 < j["max"] < 20.5
    assert achar(v850=v(9))["jbn"] is None and achar(v850=-v(20))["jbn"] is None          # fraco; e de sul
    assert achar(v850=v(20), sp=np.where(LON < -50, 800, 1000))["jbn"] is None            # o chão passa de 850 hPa ali


# ---------------------------------------------------------------- corredor de umidade e ZCAS

UMIDO = np.full(s.LAT.shape, 82.0)


def test_corredor_vai_do_interior_ao_atlantico():
    eixo = s.corredor(banda(), UMIDO)
    assert eixo[0][0] <= -60 and eixo[-1][0] >= -32 and s.no_meridiano(eixo) == pytest.approx(-19.5, abs=.7)


@pytest.mark.parametrize("mm, umidade", [
    (banda(mm=4), UMIDO), (banda(), UMIDO - 20),                     # pouca chuva; ar seco
    (banda(ate=(-42, -21)), UMIDO), (banda(de=(-50, -17)), UMIDO),   # não chega ao mar; não vem do interior
    (banda((-66, -15), (-28, -15)), UMIDO),                          # de oeste para leste, sem descer
    (banda((-66, -24), (-28, -34)), UMIDO),                          # passa pelo Sul: é a chuva de uma frente
])
def test_o_que_nao_e_corredor(mm, umidade):
    assert s.corredor(mm, umidade) is None


def em(lat: float) -> list:
    return [[-60.0, lat + 3], [-30.0, lat - 3]]


@pytest.mark.parametrize("dias, episodios", [
    ([em(-20)] * 3, []), ([em(-20)] * 4, [(0, 3)]), ([None, *[em(-20)] * 5, None], [(1, 5)]),
    ([em(-20), em(-20), None, em(-21), em(-22)], [(0, 4)]),                          # um dia de falha não interrompe
    ([em(-20), em(-20), None, None, *[em(-20)] * 4], [(4, 7)]),                      # dois, sim
    ([*[em(-12)] * 4, *[em(-22)] * 4], [(0, 3), (4, 7)]),                            # foi para outro lugar: é outro
    ([em(-10), em(-14), em(-18), em(-22)], [(0, 3)]), ([em(-20), None] * 2, []),     # desce aos poucos; falha um dia sim, outro não
])
def test_zcas_pede_quatro_dias_no_mesmo_lugar(dias, episodios):
    assert s.episodios(dias) == episodios


# ---------------------------------------------------------------- o que segura a chuva

@pytest.mark.parametrize("tem, fica", [
    ("1111", "1111"), ("1110", "0000"), ("0111110", "0111110"),  # a sequência conta desde o primeiro dia
    ("11011", "00000"), ("1111011", "1111000"),                  # um dia de falha interrompe
])
def test_dorsal_so_para_com_quatro_dias_seguidos_no_mesmo_ponto(tem, fica):
    dias = np.zeros((len(tem), *s.LAT.shape), bool)
    dias[:, 50, 80] = [x == "1" for x in tem]
    r = s.paradas(dias)
    assert "".join("1" if x else "0" for x in r[:, 50, 80]) == fica and r.sum() == fica.count("1")


def crista(lat: float = -25, raio: float = 10, m: float = 80) -> np.ndarray:
    return 5880 + monte(-48, lat, m, raio)


def test_bloqueio_e_a_dorsal_grande_e_parada():
    v = s.preparar(dia(z500=crista()))["desvio500"]
    acima = v >= s._DORSAL
    fica, passa = s.dorsal(v, acima), s.dorsal(v, acima & False)
    assert fica["parada"] and not passa["parada"] and fica["linha"] and passa["linha"] is None  # o contorno é só do bloqueio
    assert (fica["lon"], fica["lat"]) == pytest.approx((-48, -23.5), abs=1) and fica["m"] == passa["m"] == pytest.approx(62, abs=5)
    x, y = np.array(fica["linha"]).T
    assert x.min() < -54 and x.max() > -42 and y.min() < -29 and y.max() > -17 and abs(x[0] - x[-1]) < 8  # dá a volta nela
    for outra in (crista(raio=3), crista(lat=-52, raio=8, m=400)):  # pequena demais; ao sul do Brasil
        v = s.preparar(dia(z500=outra))["desvio500"]
        assert (v >= s._DORSAL).any() and s.dorsal(v, v >= s._DORSAL) is None


@pytest.mark.parametrize("alta, ate", [(LON >= -43, -43), ((LON > -60) & (LON < -50), None), ((LON >= -36) | (LON < -46), -36)])  # a do continente, que não vem do mar, não conta
def test_alta_subtropical_entra_ate_onde_a_isobara_chega(alta, ate):
    r = s.isobara(s.preparar(dia(msl=np.where(alta, 1020, 1010)))["msl"])
    assert r is ate or r == pytest.approx(ate, abs=1)


def test_lado_de_uma_linha():
    deitada, inclinada = s._a_direita([[x, -30] for x in range(-60, -39)]), s._a_direita([[x, -20 - 0.75 * (x + 60)] for x in range(-60, -39)])
    assert [round(float(deitada[s._celula(-50, y)]), 1) for y in (-36, -30, -25)] == [6, 0, -5]
    assert inclinada[s._celula(-56, -34)] > 5 and inclinada[s._celula(-44, -20)] < -5


def test_o_que_segura_a_chuva_tem_lugar():
    calmo = {"desvio500": np.zeros(s.LAT.shape), "msl": np.full(s.LAT.shape, 1010.0), "serra": s.LON < -65}
    linha = lambda lat: [[x, lat] for x in range(-66, -29)]

    def por_cima(lon, lat, campos={}, parada=False, **tem):
        r = s.segura(calmo | campos, {"vcan": None, "corredor": None, "frentes": [], "dorsal": None} | tem, np.full(s.LAT.shape, parada))
        return [n for n, m in zip(s.SEGURAM, r) if m[s._celula(lon, lat)]]

    assert por_cima(-45, -20) == []
    assert [por_cima(-36, y, vcan=[-36, -12, 9]) for y in (-12, -18, -20)] == [["vcan"], ["vcan"], []]                                             # seco no centro, chuva na borda
    assert [por_cima(-45, y, corredor=linha(-15)) for y in (-5, -19, -25, -32)] == [[], [], ["corredor"], []]                                     # só ao sul dele, e não colado
    duas = [{"linha": linha(-25)}, {"linha": linha(-42)}]
    assert [por_cima(-45, y, frentes=duas) for y in (-20, -27, -32, -39, -48)] == [[], [], ["frente"], [], ["frente"]]                            # com duas, o lado é o da mais próxima
    alto = {"desvio500": np.full(s.LAT.shape, 30.0)}
    assert por_cima(-45, -25, alto) == ["dorsal"] and por_cima(-45, -35, alto) == []                                                              # mais para o sul, a altura varia mais
    assert por_cima(-45, -25, alto, parada=True, dorsal={"parada": False}) == ["dorsal"] and por_cima(-45, -25, alto, parada=True, dorsal={"parada": True}) == ["bloqueio", "dorsal"]
    assert por_cima(-45, -25, {"msl": calmo["msl"] + 8}) == ["alta"] and por_cima(-68, -25, {"msl": calmo["msl"] + 8}) == []                      # nos Andes, a pressão ao nível do mar é só conta


# ---------------------------------------------------------------- de quem é a chuva

def de_quem(lon: float, lat: float, abre: float = 1e-4, **sistemas) -> str:
    c, r = {"divergencia": np.full(s.LAT.shape, abre)}, {"jatos": [], "bolivia": None, "vcan": None, "baixas": [], "frentes": []} | sistemas
    return s.CLASSES[s.influencia(c, r)[s._celula(lon, lat)]]


def test_a_chuva_vai_para_o_primeiro_sistema_que_a_alcanca():
    tudo = {"frentes": [{"linha": [[x, -30] for x in range(-60, -39)]}], "baixas": [{"nome": "ciclone", "lon": -45, "lat": -33}, {"nome": "termica", "lon": -62, "lat": -24}],
            "bolivia": [-60, -18, 9], "vcan": [-36, -12, 9], "jatos": [{"linha": [[-70, -38], [-30, -38]]}]}
    assert [de_quem(x, y, **tudo) for x, y in ((-50, -27), (-45, -25), (-62, -24), (-36, -5), (-70, -38), (-80, 5))] == ["frente", "ciclone", "bolivia", "vcan", "jato", "outros"]
    fecha = {k: tudo[k] for k in ("bolivia", "jatos")}
    assert de_quem(-62, -24, **fecha) == "bolivia" and de_quem(-62, -24, -1e-5, **fecha) == "outros"  # onde o ar de cima não se abre, ele não puxa o de baixo
    assert de_quem(-62, -24, baixas=tudo["baixas"]) == "outros"                                        # a baixa do Chaco não conta como ciclone


@pytest.fixture
def curta(monkeypatch):
    """A mesma análise em quatro dias, para o teste andar."""
    monkeypatch.setattr(s, "DIAS", 4)
    monkeypatch.setattr(s, "PASSOS", (0, *range(12, 109, 6)))
    monkeypatch.setattr(s, "PERIODOS", ((1, 4),))


def test_rodada_com_corredor_por_quatro_dias(curta):
    mm = np.stack([banda() / 4] * 16)
    r = s.analisar(lambda h: dia(rh850=82), mm)
    assert r["zcas"] == [(1, 4)] and [bool(x["corredor"]) for _, x in r["dias"]] == [False, *[True] * 4] and len(r["medias"]) == 1 and r["medias"][0][1]["corredor"]
    assert r["por_classe"].sum(axis=1) == pytest.approx(mm.reshape(4, 4, *s.LAT.shape).sum(axis=1), abs=1e-4)  # nenhuma chuva some nem aparece na divisão
    quem = r["por_classe"].sum(axis=0)
    assert quem[(s.CLASSES.index("corredor"), *s._celula(-45, -19.5))] == pytest.approx(4 * banda()[s._celula(-45, -19.5)], rel=1e-4)
    assert quem[(s.CLASSES.index("outros"), *s._celula(-45, -19.5))] == 0


def test_cada_seis_horas_de_chuva_e_metade_de_quem_manda_em_cada_ponta(curta):
    """A frente está ali às 48, 54 e 60 h. Do segundo dia, das 36 às 60 h, é dela meia janela e mais duas inteiras; do terceiro, meia."""
    mm = np.full((16, *s.LAT.shape), 2.0)
    r = s.analisar(lambda h: dia(**frente()) if h in (48, 54, 60) else dia(), mm)
    da_frente = r["por_classe"][(slice(None), s.CLASSES.index("frente"), *s._celula(-45, -29.5))]
    assert da_frente.tolist() == pytest.approx([0, 5, 1, 0]) and r["por_classe"].sum(axis=1) == pytest.approx(8)
    assert [len(x["frentes"]) for _, x in r["dias"]] == [0, 0, 1, 0, 0] and r["medias"][0][1]["frentes"] == []  # o estado do dia é o das 00Z, no meio dele


def test_rodada_com_bloqueio_e_o_ar_que_desce(curta):
    """O movimento vertical é a média das mesmas horas da chuva, com meio peso nas pontas: se ele vale a hora, o do dia 2 é 48."""
    seco = np.zeros((16, *s.LAT.shape))
    r = s.analisar(lambda h: dia(z500=crista(), w500=h), seco)
    assert r["bloqueios"] == [(0, 4)] and all(x["dorsal"]["parada"] for _, x in (*r["dias"], *r["medias"]))
    assert [float(np.round(c["vertical"].mean(), 3)) for c, _ in (*r["dias"][1:], *r["medias"])] == [24, 48, 72, 96, 60] and "vertical" not in r["dias"][0][0]
    assert r["por_cima"].shape == (4, len(s.SEGURAM), *s.LAT.shape) and r["por_cima"][(slice(None), s.SEGURAM.index("bloqueio"), *s._celula(-48, -25))].all()
    r = s.analisar(lambda h: dia(z500=crista()) if h <= 48 else dia(), seco)  # três dias: só passou
    assert r["bloqueios"] == [] and [bool(x["dorsal"]) for _, x in r["dias"]] == [True, True, True, False, False] and not r["dias"][1][1]["dorsal"]["parada"]
