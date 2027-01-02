"""Os sistemas do tempo na América do Sul, achados por regra nos campos de um modelo: jatos, Alta da Bolívia, VCAN, cavados, frentes, ciclones,
jato de baixos níveis e corredor de umidade. E de qual deles vem a chuva em cada ponto.

Também o que segura a chuva: onde o ar desce, e o que está por cima dele, do bloqueio à alta subtropical.

Os campos chegam em células de 1° (BRUTA), são suavizados para a escala desses sistemas e passam para 0,5° (GRADE), onde se fazem as contas.
Tudo é [latitude, longitude], do sul para o norte e do oeste para o leste, com vento em m/s e longitude negativa. Só usa numpy.

São regras automáticas: servem de apoio e não substituem a análise de um meteorologista. Os limites de cada uma estão em LIMITES, e a página os mostra.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

BRUTA = (-60.0, 1.0, 77, 256.0, 1.0, 93)      # lat0, dlat, nlat, lon0, dlon, nlon, como em grades.py: a folga em volta serve às derivadas
GRADE = (-58.0, 0.5, 145, 258.0, 0.5, 173)
JANELA = (-56, 12, -98, -20)                  # sul, norte, oeste, leste: o que a página mostra
NOMES = ("u250", "v250", "z500", "u850", "v850", "t850", "rh850", "msl", "sp", "w500")  # m/s, m, °C, %, hPa e, no fim, hPa por hora: positivo, o ar desce
DIAS = 14                                     # dias de chuva, das 12Z às 12Z, que cabem inteiros na rodada
PASSOS = (0, *range(12, 24 * DIAS + 13, 6))   # as horas da rodada em que se olha o estado do tempo: o começo, e as bordas de cada 6 horas de chuva
PERIODOS = ((1, 5), (6, 10), (11, 14))        # primeiro e último dia de cada média
# De onde a chuva pode vir, na ordem em que se pergunta: vale o primeiro que alcança o ponto. E até quantos graus cada um alcança.
CLASSES = ("frente", "ciclone", "corredor", "vcan", "bolivia", "jato", "outros")
ALCANCE = {"frente": 4, "ciclone": 9, "corredor": 4, "vcan": 10, "bolivia": 12, "jato": 6}
# O que costuma estar por cima onde o ar desce, na mesma ideia: vale o primeiro. E de quantos a quantos graus cada um conta: do centro do VCAN,
# do eixo do corredor para o sul e da linha da frente para o lado frio. Os outros três contam onde estão.
SEGURAM = ("vcan", "corredor", "frente", "bloqueio", "dorsal", "alta")
SECO = {"vcan": (0, 7), "corredor": (6, 16), "frente": (4, 16)}

P = GRADE[1]
LATS, LONS = GRADE[0] + P * np.arange(GRADE[2]), GRADE[3] - 360 + P * np.arange(GRADE[5])
LON, LAT = np.meshgrid(LONS, LATS)
_COS = np.cos(np.radians(LAT))
_DY, _DX = 111.2e3 * P, 111.2e3 * P * _COS
_KM2 = _DY * _DX / 1e9  # mil km² em cada célula

LIMITES = {
    "giro": 4.0,            # m/s: o que o vento de 250 hPa gira em volta do centro de um vórtice, no lado mais fraco, somado a 3°, 5° e 7° dele
    "fechada": 1.0,         # m/s: o mesmo a 850 hPa, só a 3°, para dizer que uma baixa é um ciclone
    "jato": 36.0,           # m/s a 250 hPa, no eixo
    "jato_graus": 12,       # comprimento mínimo do eixo, em graus de longitude
    "subtropical": -37,     # eixo ao norte disso: jato subtropical; ao sul, polar
    "divergencia": 1e-5,    # 1/s a 250 hPa
    "altura": 22.0,         # m: desvio da altura de 500 hPa contra a média da mesma latitude
    "alta": 1018.0, "baixa": 1008.0,  # hPa ao nível do mar
    "contraste": 4.5,       # °C em 100 km de temperatura potencial equivalente a 850 hPa
    "rotacao": 0.8,         # 1e-5/s: quanto o vento de 850 hPa gira, no sentido do ciclone, ao longo de uma frente
    "frente": 1.5,          # m/s: com que o ar frio avança sobre o quente; menos que isso, a frente está parada
    "frente_graus": 8,      # comprimento mínimo da frente
    "corredor": 5.0,        # mm por dia no eixo da faixa de chuva
    "umidade": 70.0,        # % a 850 hPa, na média do eixo
    "zcas_dias": 4,         # dias de corredor no mesmo lugar, com até um de falha no meio, para falar em ZCAS
    "zcas_graus": 6,        # quanto ele pode mudar de latitude, a 45°O, de um dia para o outro
    "jbn": 12.0,            # m/s de norte a 850 hPa
    "desce": 0.5,           # hPa por hora a 500 hPa, na média do dia: daí para cima o ar desce
    "dorsal": 10.0,         # m: desvio da altura de 500 hPa em uma dorsal a 15°S ou mais ao norte
    "dorsal_grau": 1.088,   # por quanto ele se multiplica a cada grau para o sul, porque a altura varia mais: 23 m a 25°S, 54 m a 35°S
    "bloqueio_dias": 4,     # dias seguidos de dorsal no mesmo ponto, como em Rodrigues e Woollings (2017)
    "bloqueio_area": 700.0, # mil km² de dorsal entre 15 e 35°S e 60 e 35°O
    "isobara": 1016.0,      # hPa: a borda da alta subtropical, na média de 15 a 25°S
}


# ---------------------------------------------------------------- suavizar e derivar

@lru_cache(maxsize=32)
def _peso(eixo: int, s: float, de_bruta: bool) -> np.ndarray:
    """Filtro gaussiano de `s` graus em um eixo, da grade bruta ou da própria GRADE para a GRADE."""
    alvo = LATS if eixo == 0 else LONS
    fonte = (BRUTA[0] + BRUTA[1] * np.arange(BRUTA[2]) if eixo == 0 else BRUTA[3] - 360 + BRUTA[4] * np.arange(BRUTA[5])) if de_bruta else alvo
    w = np.exp(-0.5 * ((alvo[:, None] - fonte[None, :]) / s) ** 2)
    return w / w.sum(axis=1, keepdims=True)


def _abrir(a: np.ndarray, s: float) -> np.ndarray:
    return _peso(0, s, True) @ a @ _peso(1, s, True).T


def suave(a: np.ndarray, s: float) -> np.ndarray:
    return _peso(0, s, False) @ a @ _peso(1, s, False).T


_ddx = lambda a: np.gradient(a, axis=1) / _DX
_ddy = lambda a: np.gradient(a, axis=0) / _DY


def equivalente(t: np.ndarray, ur: np.ndarray, hpa: float = 850) -> np.ndarray:
    """Temperatura potencial equivalente, em K, de °C e %: junta o calor e a umidade do ar, na fórmula de Bolton (1980).

    É nela que se vê uma frente no Sudeste no verão, quando os dois lados têm quase a mesma temperatura e o que muda é a umidade."""
    k, e = t + 273.15, np.clip(ur, 1, 100) / 100 * 6.112 * np.exp(17.67 * t / (t + 243.5))
    r = 0.622 * e / (hpa - e)
    sobe = 2840 / (3.5 * np.log(k) - np.log(e) - 4.805) + 55
    return k * (1000 / hpa) ** (0.2854 * (1 - 0.28 * r)) * np.exp((3.376 / sobe - 0.00254) * 1000 * r * (1 + 0.81 * r))


def preparar(bruto: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Os campos de um instante, de BRUTA para GRADE, com o que se deriva deles. A suavização fica na escala de uns 300 km."""
    c = {n: _abrir(bruto[n], 1.0) for n in ("u250", "v250", "z500", "rh850", "u850", "v850")}
    c |= {"msl": _abrir(bruto["msl"], 1.2), "sp": _abrir(bruto["sp"], 0.6)}
    c["vento250"] = np.hypot(c["u250"], c["v250"])
    c["divergencia"] = suave(_ddx(c["u250"]) + _ddy(c["v250"]), 2.0)
    c["desvio500"] = suave(c["z500"] - c["z500"].mean(axis=1, keepdims=True), 1.0)
    # Onde o chão passa de 850 hPa, o campo desse nível não existe; e a pressão ao nível do mar é extrapolada, com altas que não são do tempo.
    c["sob_o_chao"] = c["sp"] < 850
    # Os Andes e uns 200 km em volta; na Patagônia, onde a serra é estreita demais para esta grade, pela longitude. Ali o contraste de temperatura é do relevo.
    c["serra"] = (suave(((c["sp"] < 900) & (LON < -62)).astype(float), 1.2) > 0.15) | ((LAT < -38) & (LON > -76.5) & (LON < -69.5))
    quente = _abrir(equivalente(bruto["t850"], bruto["rh850"]), 1.2)
    c["tx"], c["ty"] = _ddx(quente), _ddy(quente)
    modulo = np.hypot(c["tx"], c["ty"])
    c["contraste"], c["avanco"] = modulo * 1e5, (c["u850"] * c["tx"] + c["v850"] * c["ty"]) / np.maximum(modulo, 1e-9)  # m/s: o vento que leva o ar frio na direção do quente
    c["ub"], c["vb"] = _abrir(bruto["u850"], 0.5), _abrir(bruto["v850"], 0.5)  # o jato de baixos níveis é estreito: menos suavização
    c["rotacao"] = suave(_ddy(c["u850"]) - _ddx(c["v850"]), 1.0) * 1e5  # positiva quando gira como um ciclone do hemisfério sul
    return c


# ---------------------------------------------------------------- ferramentas

@lru_cache(maxsize=8)
def _roda(raio: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Oito pontos a `raio` graus em volta de cada célula, e a direção de quem gira no sentido anti-horário em cada um."""
    t = 2 * np.pi * np.arange(8) / 8
    i = np.clip(np.rint((LAT[..., None] + raio * np.sin(t) - LATS[0]) / P).astype(int), 0, len(LATS) - 1)
    j = np.clip(np.rint((LON[..., None] + raio * np.cos(t) / _COS[..., None] - LONS[0]) / P).astype(int), 0, len(LONS) - 1)
    return i, j, -np.sin(t), np.cos(t)


def giros(u: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Quanto o vento gira fechado em volta de cada ponto, em m/s: no sentido anti-horário, o do anticiclone aqui no Sul, e no horário, o do ciclone.

    É o que ele gira no lado mais fraco dos oito, somado a 3°, 5° e 7° do ponto. Zero: em algum lado ele vai para o outro sentido, e a volta não se fecha."""
    anti, horario = np.zeros(u.shape), np.zeros(u.shape)
    for raio in (3.0, 5.0, 7.0):
        i, j, a, b = _roda(raio)
        t = u[i, j] * a + v[i, j] * b
        anti += np.maximum(t.min(axis=-1), 0)
        horario += np.maximum(-t.max(axis=-1), 0)
    return anti, horario


def _celula(lon, lat):
    """As posições em GRADE de um ponto, ou de vários."""
    return np.clip(np.rint((np.asarray(lat) - LATS[0]) / P).astype(int), 0, len(LATS) - 1), np.clip(np.rint((np.asarray(lon) - LONS[0]) / P).astype(int), 0, len(LONS) - 1)


def _na_caixa(sul: float, norte: float, oeste: float, leste: float) -> np.ndarray:
    return (LAT >= sul) & (LAT <= norte) & (LON >= oeste) & (LON <= leste)


def _maximo_movel(a: np.ndarray, n: int) -> np.ndarray:
    """O maior valor em um quadrado de 2n+1 células em volta de cada uma."""
    for eixo in (0, 1):
        q = np.pad(a, [(n, n) if k == eixo else (0, 0) for k in (0, 1)], mode="edge")
        a = np.lib.stride_tricks.sliding_window_view(q, 2 * n + 1, axis=eixo).max(axis=-1)
    return a


def extremos(a: np.ndarray, limite: float, graus: float, onde: np.ndarray, quantos: int = 3) -> list[list[float]]:
    """Os maiores máximos de `a` acima do limite, cada um o maior em `graus` em volta dele: [lon, lat, valor]."""
    pico = (a == _maximo_movel(a, int(graus / 2 / P))) & (a > limite) & onde
    return sorted(([float(LONS[j]), float(LATS[i]), float(a[i, j])] for i, j in zip(*np.nonzero(pico))), key=lambda p: -p[2])[:quantos]


_BOLIVIA = _na_caixa(-26, -6, -80, -45) & (LON > np.where(LAT > -16, -80, -74))  # sobre o continente ou junto à costa do Peru e do Chile


def _vortice(giro: np.ndarray, onde: np.ndarray) -> list[float] | None:
    """O vórtice de 250 hPa mais forte com centro na região. O centro se acha no mapa inteiro: um vórtice de fora não vira um de dentro, na beira dela."""
    achados = extremos(giro, LIMITES["giro"], 6, onde, 1)
    return [*achados[0][:2], round(achados[0][2], 1)] if achados else None


def manchas(m: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    """Regiões contínuas de um campo de sim e não, da maior para a menor: as linhas e as colunas de cada uma."""
    falta, saida = {*zip(*(x.tolist() for x in np.nonzero(m)))}, []
    while falta:
        fila = [falta.pop()]
        for i, j in fila:
            for viz in ((i + a, j + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
                if viz in falta:
                    falta.remove(viz)
                    fila.append(viz)
        saida.append(tuple(np.array(fila).T))
    return sorted(saida, key=lambda q: -len(q[0]))


def _caminho(valor: np.ndarray, passos: range, custo: float) -> np.ndarray:
    """A linha de maior valor somado da primeira à última coluna, andando de uma para a outra só os `passos` permitidos: a linha em que ela está em cada coluna."""
    n, m = valor.shape
    soma, de = valor[:, 0].copy(), np.zeros((n, m), int)
    for j in range(1, m):
        opcoes = np.full((len(passos), n), -np.inf)
        for k, p in enumerate(passos):  # quem chega em i vem de i - p
            opcoes[k, max(0, p) : n + min(0, p)] = soma[max(0, -p) : n - max(0, p)] - custo * abs(p)
        k = opcoes.argmax(axis=0)
        de[:, j] = np.arange(n) - np.array(passos)[k]
        soma = opcoes[k, np.arange(n)] + valor[:, j]
    linha = np.empty(m, int)
    linha[-1] = int(np.argmax(soma))
    for j in range(m - 1, 0, -1):
        linha[j - 1] = de[linha[j], j]
    return linha


def _seguidos(ok: np.ndarray) -> list[np.ndarray]:
    """Trechos de posições seguidas em que vale a condição."""
    q = np.flatnonzero(ok)
    return [t for t in np.split(q, np.flatnonzero(np.diff(q) > 1) + 1) if len(t)]


def _alisar(v: np.ndarray, n: int) -> np.ndarray:
    """Média móvel de n pontos, com as pontas repetidas."""
    q = np.pad(v, n // 2, mode="edge")
    return np.convolve(q, np.ones(n) / n, mode="valid")


def _linha(x: np.ndarray, y: np.ndarray, passo: int = 1) -> list[list[float]]:
    q = [*range(0, len(x) - 1, passo), len(x) - 1]
    return [[round(float(x[k]), 1), round(float(y[k]), 1)] for k in q]


# ---------------------------------------------------------------- altos e médios níveis

def _trecho(valor: np.ndarray, rumo: np.ndarray, custo: float) -> tuple[np.ndarray, np.ndarray, float]:
    """O trecho de maior soma de `valor`, andando uma coluna por vez: as colunas dele, a linha em cada uma e a soma. Começa e acaba onde compensa.
    `rumo`: quantas linhas subir de uma coluna para a outra em cada ponto; cada linha a mais ou a menos do que isso paga `custo`."""
    n, m = valor.shape
    passos, soma, de, antes = np.arange(-3, 4), np.empty((n, m)), np.full((n, m), -1), np.zeros(n)
    for j in range(m):
        opcoes = np.full((len(passos), n), -np.inf)
        paga = antes - custo * np.abs(passos[:, None] - (rumo[:, j - 1] if j else 0))
        for k, p in enumerate(passos):  # quem chega em i vem de i - p
            opcoes[k, max(0, p) : n + min(0, p)] = paga[k, max(0, -p) : n - max(0, p)]
        k = opcoes.argmax(axis=0)
        melhor = opcoes[k, np.arange(n)]
        de[:, j] = np.where(melhor > 0, np.arange(n) - passos[k], -1)  # -1: antes daqui não compensa
        antes = soma[:, j] = np.maximum(melhor, 0) + valor[:, j]
    i, j = np.unravel_index(soma.argmax(), soma.shape)
    linha = [int(i)]
    while (i := de[linha[-1], j]) >= 0:
        linha.append(int(i))
        j -= 1
    return np.arange(j, j + len(linha)), np.array(linha[::-1]), float(soma.max())


def jatos(c: dict) -> list[dict]:
    """Os eixos do vento máximo a 250 hPa, do mais forte para o mais fraco. Um de cada vez, a linha na direção do vento em que ele mais passa do limite; o próximo se procura longe dela."""
    i, j = np.flatnonzero((LATS >= JANELA[0]) & (LATS <= -20)), np.flatnonzero((LONS >= JANELA[2]) & (LONS <= JANELA[3]))
    pedaco = lambda a: a[np.ix_(i, j)]
    v, rumo, saida = pedaco(c["vento250"]), pedaco(c["v250"] / np.maximum(c["u250"], 1) * _COS), []
    sobra = v - LIMITES["jato"]
    sobra = np.where(sobra < 0, 4 * sobra, sobra)  # abaixo do limite custa caro: a linha passa por uma falha curta, e não de um jato para outro
    for _ in range(12):
        cols, eixo, soma = _trecho(sobra, rumo, 10)
        if soma <= 0:
            break
        longos = [t for t in _seguidos(eixo > 1) if len(t) * P >= LIMITES["jato_graus"]]  # na beira de baixo do mapa, o máximo pode estar fora dele
        for t in longos:
            y, forca = _alisar(LATS[i][eixo[t]], 9), v[eixo[t], cols[t]]
            lat = float(np.average(y, weights=forca))
            saida.append({"nome": "subtropical" if lat > LIMITES["subtropical"] else "polar", "linha": _linha(LONS[j][cols[t]], y, 3), "max": round(float(forca.max()), 1)})
        perto = np.abs(np.arange(len(i))[:, None] - eixo[None, :]) * P < (7 if longos else 2)
        sobra[:, cols] = np.where(perto, -99, sobra[:, cols])
    return saida


def cavados(c: dict, baixas: list) -> list[list[list[float]]]:
    """De cada baixa de 500 hPa, o eixo que segue o menor desvio na direção do equador."""
    d, saida = c["desvio500"], []
    for lon, lat, _ in baixas:
        x, y, cx = [lon], [lat], lon
        for la in np.arange(lat + 1, min(lat + 22, JANELA[1] - 2) + 0.01):
            i, js = int(round((la - LATS[0]) / P)), np.flatnonzero(np.abs(LONS - cx) <= 2.5)
            j = js[np.argmin(d[i, js])]
            if d[i, j] > -12:
                break
            cx = float(LONS[j])
            x.append(cx)
            y.append(float(la))
        if len(x) >= 6:
            saida.append(_linha(_alisar(np.array(x), 5), np.array(y)))
    return saida


# ---------------------------------------------------------------- baixos níveis

def frentes(c: dict) -> list[dict]:
    """Faixas de forte contraste de calor e umidade a 850 hPa em que o vento gira no sentido do ciclone, desenhadas na borda do ar quente. A linha anda com o ar quente à esquerda.

    Onde o ar frio avança, a frente é fria; onde o vento corre ao longo dela, estacionária. Onde quem avança é o ar quente, a central não traça.
    O Pacífico ao norte de 38°S fica de fora: ali o contraste é permanente, do ar que desce na alta do Pacífico junto à costa do Chile e do Peru."""
    zona = (c["contraste"] >= LIMITES["contraste"]) & ~c["serra"] & ~c["sob_o_chao"] & _na_caixa(JANELA[0], -14, JANELA[2], JANELA[3]) & ~((LON < -66) & (LAT > -38))
    perto = _maximo_movel(c["rotacao"], int(1 / P))
    saida = []
    for i, j in manchas(suave(zona.astype(float), 0.6) > 0.45):
        if len(i) < 24:
            continue
        cos = np.cos(np.radians(LATS[i].mean()))
        pontos = np.c_[LONS[j] * cos, LATS[i]]
        centro = pontos.mean(axis=0)
        ao_longo = np.linalg.svd(pontos - centro, full_matrices=False)[2][0]
        quente = np.array([-ao_longo[1], ao_longo[0]])
        if quente @ [c["tx"][i, j].mean(), c["ty"][i, j].mean()] < 0:
            ao_longo, quente = -ao_longo, -quente
        if quente[1] < -0.3:  # o ar quente e úmido está do lado do polo: é a borda seca de uma faixa de umidade, não uma frente
            continue
        s, t, w = (pontos - centro) @ ao_longo, (pontos - centro) @ quente, c["avanco"][i, j]
        faixas = [q for a in np.arange(s.min(), s.max(), 1.0) if (q := (s >= a) & (s < a + 1)).sum() >= 2]
        if len(faixas) < LIMITES["frente_graus"]:
            continue
        x = np.array([s[q].mean() for q in faixas])
        y = _alisar(np.array([np.percentile(t[q], 85) for q in faixas]), 3)
        avanco = _alisar(np.array([w[q].mean() for q in faixas]), 5)
        linha = centro + x[:, None] * ao_longo + y[:, None] * quente
        for q in _seguidos(avanco > -LIMITES["frente"]):
            lons, lats = linha[q, 0] / cos, linha[q, 1]
            if np.ptp(x[q]) >= LIMITES["frente_graus"] - 1 and perto[_celula(lons, lats)].mean() >= LIMITES["rotacao"]:
                saida.append({"tipo": "fria" if avanco[q].mean() >= LIMITES["frente"] else "parada", "linha": _linha(lons, lats)})
    return saida


def baixas(c: dict) -> list[dict]:
    """Centros de baixa pressão ao sul de 22°S, e o que eles são.

    "termica": sobre o Chaco e o noroeste da Argentina, a baixa que o calor e os Andes mantêm ali no verão. "sotavento": ao pé dos Andes, na Patagônia.
    As duas são rasas, e o vento de 850 hPa não fecha volta nelas. Quando fecha, ou em qualquer outro lugar, é "ciclone"."""
    onde, saida = _na_caixa(-54, -18, JANELA[2] + 2, JANELA[3] - 2) & ~c["serra"], []
    for lon, lat, v in extremos(-c["msl"], -LIMITES["baixa"], 12, onde):
        i, j, a, b = (q[_celula(lon, lat)] if q.ndim == 3 else q for q in _roda(3.0))
        fechada = (-(c["u850"][i, j] * a + c["v850"][i, j] * b)).min() >= LIMITES["fechada"]
        nome = "ciclone" if fechada else "termica" if -70 <= lon <= -56 and lat >= -33 else "sotavento" if -73 <= lon <= -60 and lat > -48 else "ciclone"
        if lat <= -22 or nome == "termica":
            saida.append({"nome": nome, "lon": lon, "lat": lat, "hpa": round(-v)})
    return saida


def jato_de_baixos_niveis(c: dict) -> dict | None:
    """A corrente de norte a leste dos Andes, que leva a umidade da Amazônia para o Sul: 12 m/s ou mais, e mais de norte do que de leste ou oeste."""
    u, v = c["ub"], c["vb"]
    vento = np.hypot(u, v)
    m = (vento >= LIMITES["jbn"]) & (v < 0) & (np.abs(v) > np.abs(u)) & ~c["sob_o_chao"] & _na_caixa(-34, -10, -67, -50)
    for i, j in manchas(m)[:1]:
        linhas = np.unique(i)[::-1]  # do norte para o sul, como o vento
        if len(i) < 40 or len(linhas) * P < 4:
            break
        x = np.array([np.average(LONS[j[i == k]], weights=vento[k, j[i == k]]) for k in linhas])
        return {"linha": _linha(_alisar(x, 7), LATS[linhas], 2), "max": round(float(vento[i, j].max()), 1)}
    return None


def corredor(mm: np.ndarray, umidade: np.ndarray) -> list[list[float]] | None:
    """O eixo da faixa de chuva que liga o interior do país ao Atlântico, de noroeste para sudeste, ou None. `mm`: a chuva do dia em GRADE."""
    i, j = np.flatnonzero((LATS >= -34) & (LATS <= -4)), np.flatnonzero((LONS >= -66) & (LONS <= -28))
    chuva = suave(mm, 1.0)[np.ix_(i, j)]
    eixo = _caminho(np.minimum(chuva, 25), range(-2, 1), 0.0)  # cada passo para leste fica na mesma latitude ou desce
    x, y = LONS[j], _alisar(LATS[i][eixo], 5)
    nele, ur = chuva[eixo, np.arange(len(j))], umidade[np.ix_(i, j)][eixo, np.arange(len(j))]
    meio = (x >= -52) & (x <= -40)
    for t in _seguidos(nele >= LIMITES["corredor"]):
        if x[t[0]] > -52 or x[t[-1]] < -38:
            continue
        a = max(t[0], int(np.searchsorted(x, -55)))  # a inclinação se mede de 55°O para o mar: no interior a faixa pode correr de oeste para leste
        cai = (y[a] - y[t[-1]]) / ((x[t[-1]] - x[a]) * np.cos(np.radians(20)))  # 0: de oeste para leste; 1: de noroeste para sudeste
        if 0.2 <= cai <= 1.8 and ur[t].mean() >= LIMITES["umidade"] and y[meio].min() > -28:
            return _linha(x[t], y[t], 2)
    return None


# ---------------------------------------------------------------- o que segura a chuva

_DORSAL = LIMITES["dorsal"] * LIMITES["dorsal_grau"] ** (np.maximum(-LAT, 15) - 15)
_SUDESTE = _na_caixa(-35, -15, -60, -35)  # do Rio Grande do Sul à Bahia, e o mar em frente


def paradas(m: np.ndarray) -> np.ndarray:
    """[dia, GRADE] de sim e não: onde a dorsal fica no mesmo ponto por LIMITES["bloqueio_dias"] dias seguidos ou mais. A sequência conta inteira, desde o primeiro dia."""
    n = m.astype(int)
    for d in range(1, len(n)):
        n[d] *= n[d - 1] + 1
    for d in range(len(n) - 2, -1, -1):
        n[d] = np.where(m[d] & m[d + 1], n[d + 1], n[d])
    return n >= LIMITES["bloqueio_dias"]


def dorsal(desvio: np.ndarray, parada: np.ndarray) -> dict | None:
    """A dorsal de 500 hPa de um dia sobre o Brasil, se é grande o bastante: o centro, quanto passa da média da latitude e, se está parada, o contorno dela. Parada, é um bloqueio."""
    for m, fica in ((parada, True), (desvio >= _DORSAL, False)):
        aqui = m & _SUDESTE
        if (_KM2 * aqui).sum() >= LIMITES["bloqueio_area"]:
            peso = desvio * aqui
            linha = _volta(*max(manchas(m), key=lambda q: aqui[q].sum())) if fica else None
            return {"lon": round(float((peso * LON).sum() / peso.sum()), 1), "lat": round(float((peso * LAT).sum() / peso.sum()), 1), "m": round(float((desvio * aqui).max())), "parada": fica, "linha": linha}
    return None


def _volta(i: np.ndarray, j: np.ndarray) -> list[list[float]]:
    """O contorno de uma mancha: pela borda leste do sul para o norte e, pela oeste, de volta."""
    linhas = np.unique(i)
    leste, oeste = (_alisar(np.array([LONS[lado(j[i == k])] for k in linhas]), 5) for lado in (np.max, np.min))
    return _linha(leste, LATS[linhas], 2) + _linha(oeste[::-1], LATS[linhas][::-1], 2)


def isobara(pressao: np.ndarray) -> float | None:
    """Até que longitude a alta subtropical do Atlântico entra: onde a pressão média de 15 a 25°S, vinda do mar, deixa de passar de LIMITES["isobara"]. None se nem perto de 30°O ela passa."""
    j = np.flatnonzero((LONS >= -65) & (LONS <= -20))
    acima = pressao[(LATS >= -25) & (LATS <= -15)].mean(axis=0)[j] >= LIMITES["isobara"]
    trechos = [t for t in _seguidos(acima) if LONS[j[t[-1]]] >= -32]
    return float(LONS[j[trechos[-1][0]]]) if trechos else None


def _a_direita(linha: list) -> np.ndarray:
    """Distância de cada célula a uma linha, em graus: positiva à direita de quem anda nela, que é o lado frio de uma frente e o lado sul do corredor, e negativa à esquerda."""
    x, y = np.array(linha).T
    d = np.array([_ate(a, b) for a, b in linha])
    k = d.argmin(axis=0)
    return np.where((LON - x[k]) * np.gradient(y)[k] > (LAT - y[k]) * np.gradient(x)[k], 1, -1) * d.min(axis=0)


def segura(c: dict, s: dict, parada: np.ndarray) -> np.ndarray:
    """[SEGURAM, GRADE] de sim e não: o que está por cima de cada célula em um dia. Se ali o ar desce mesmo, quem diz é o movimento vertical."""
    m, conta = {q: np.zeros(LAT.shape, bool) for q in SEGURAM}, lambda q, d: (d >= SECO[q][0]) & (d < SECO[q][1])
    if s["vcan"]:
        m["vcan"] = conta("vcan", _ate(*s["vcan"][:2]))
    if s["corredor"]:
        m["corredor"] = conta("corredor", _a_direita(s["corredor"]))
    if s["frentes"]:  # com mais de uma, vale o lado da mais próxima
        d = np.array([_a_direita(f["linha"]) for f in s["frentes"]])
        m["frente"] = conta("frente", np.take_along_axis(d, np.abs(d).argmin(axis=0)[None], axis=0)[0])
    if s["dorsal"] and s["dorsal"]["parada"]:
        m["bloqueio"] = parada
    m["dorsal"], m["alta"] = c["desvio500"] >= _DORSAL, (c["msl"] >= LIMITES["isobara"]) & ~c["serra"]
    return np.array([m[q] for q in SEGURAM])


# ---------------------------------------------------------------- tudo junto

def sistemas(c: dict) -> dict:
    """O que se acha em um instante. O corredor de umidade sai da chuva do dia, e entra à parte."""
    janela = _na_caixa(JANELA[0] + 1, JANELA[1] - 2, JANELA[2] + 2, JANELA[3] - 2)
    altas500 = extremos(c["desvio500"], LIMITES["altura"], 12, janela)
    baixas500 = [[x, y, -v] for x, y, v in extremos(-c["desvio500"], LIMITES["altura"], 12, janela)]
    anti, horario = giros(c["u250"], c["v250"])
    sobe = extremos(c["divergencia"], LIMITES["divergencia"], 8, _na_caixa(-28, 2, -68, -36), 1)
    return {
        "bolivia": _vortice(anti, _BOLIVIA), "vcan": _vortice(horario, _na_caixa(-25, -1, -50, -21)), "jatos": jatos(c),
        "divergencia": sobe[0][:2] if sobe else None,
        "altas500": [[x, y, round(v)] for x, y, v in altas500], "baixas500": [[x, y, round(v)] for x, y, v in baixas500], "cavados": cavados(c, baixas500),
        "altas": [[x, y, round(v)] for x, y, v in extremos(c["msl"], LIMITES["alta"], 14, _na_caixa(-54, -8, JANELA[2] + 2, JANELA[3] - 2) & ~c["serra"])],
        "baixas": baixas(c), "frentes": frentes(c), "jbn": jato_de_baixos_niveis(c), "isobara": isobara(c["msl"]),
    }


def _ate(lon: float, lat: float) -> np.ndarray:
    """Distância de cada célula a um ponto, em graus de latitude."""
    return np.hypot((LON - lon) * _COS, LAT - lat)


def _ate_a_linha(linha: list) -> np.ndarray:
    return np.min([_ate(x, y) for x, y in linha], axis=0)


def influencia(c: dict, s: dict) -> np.ndarray:
    """De que sistema é a chuva de cada célula em um instante, como posição em CLASSES. Falta o corredor, que sai da chuva do dia inteiro."""
    k = np.full(LAT.shape, CLASSES.index("outros"), np.uint8)
    for j in s["jatos"]:  # o lado em que o ar de cima se abre e puxa o de baixo
        x, y = np.array(j["linha"]).T
        perto = np.abs(LAT - np.interp(LONS, x, y, left=np.nan, right=np.nan)) < ALCANCE["jato"]
        k[perto & (c["divergencia"] > 0.3e-5)] = CLASSES.index("jato")
    if s["bolivia"]:
        k[(_ate(*s["bolivia"][:2]) < ALCANCE["bolivia"]) & (c["divergencia"] > 0)] = CLASSES.index("bolivia")
    if s["vcan"]:
        k[_ate(*s["vcan"][:2]) < ALCANCE["vcan"]] = CLASSES.index("vcan")
    for b in s["baixas"]:
        if b["nome"] == "ciclone":
            k[_ate(b["lon"], b["lat"]) < ALCANCE["ciclone"]] = CLASSES.index("ciclone")
    for f in s["frentes"]:
        k[_ate_a_linha(f["linha"]) < ALCANCE["frente"]] = CLASSES.index("frente")
    return k


def no_meridiano(linha: list) -> float:
    """A latitude em que o corredor cruza 45°O."""
    x, y = np.array(linha).T
    return float(np.interp(-45, x, y))


def episodios(eixos: list[list | None]) -> list[tuple[int, int]]:
    """O primeiro e o último dia, a contar de 0, de cada vez em que o corredor fica no mesmo lugar por LIMITES["zcas_dias"] dias ou mais. Um dia de falha no meio não interrompe."""
    saida, atual = [], []
    for d, eixo in enumerate([*eixos, None, None]):
        if eixo and (not atual or abs(no_meridiano(eixo) - no_meridiano(eixos[atual[-1]])) <= LIMITES["zcas_graus"]):
            atual.append(d)
        elif atual and (eixo or d - atual[-1] > 1):
            if len(atual) >= LIMITES["zcas_dias"]:
                saida.append((atual[0], atual[-1]))
            atual = [d] if eixo else []
    return saida


def analisar(campo, mm: np.ndarray) -> dict:
    """A rodada inteira. `campo(hora)`: os NOMES de um dos PASSOS, em BRUTA. `mm`: [4 * DIAS, GRADE], a chuva de cada 6 horas, a partir das 12 h da rodada.

    O dia n vai das 12Z da véspera às 12Z dele, e o estado que o representa é o das 00Z, no meio. O dia 0 é só o estado do começo da rodada."""
    estados, de_quem, ur, sobe, somas = {}, {}, {}, {}, [{n: 0 for n in NOMES} for _ in PERIODOS]
    for h in PASSOS:
        bruto = campo(h)
        c = preparar(bruto)
        s = sistemas(c)
        de_quem[h], ur[h], sobe[h] = influencia(c, s), c["rh850"], bruto["w500"]
        if h % 24 == 0:
            estados[h // 24] = (c, s)
        for (de, ate), soma in zip(PERIODOS, somas):
            if 24 * de - 12 <= h <= 24 * ate + 12:
                for n in NOMES:
                    soma[n] = soma[n] + bruto[n] / (4 * (ate - de + 1) + 1)
    do_dia = mm.reshape(DIAS, 4, *LAT.shape).sum(axis=1)
    horas = lambda de, ate: range(24 * de - 12, 24 * ate + 13, 6)
    vertical = lambda de, ate: _abrir(np.average([sobe[h] for h in horas(de, ate)], axis=0, weights=[0.5, *[1] * (4 * (ate - de + 1) - 1), 0.5]), 1.0)  # a média das mesmas horas da chuva
    eixos = [corredor(do_dia[d - 1], np.mean([ur[h] for h in horas(d, d)], axis=0)) for d in range(1, DIAS + 1)]
    por_classe, lugar = np.zeros((DIAS, len(CLASSES), *LAT.shape), np.float32), CLASSES.index("corredor")
    for d, eixo in enumerate(eixos):
        faixa = _ate_a_linha(eixo) < ALCANCE["corredor"] if eixo else np.zeros(LAT.shape, bool)
        for n, h in enumerate(horas(d + 1, d + 1)):  # a chuva de cada 6 horas vai metade para quem mandava no começo delas e metade para quem mandava no fim
            k = np.where(faixa & (de_quem[h] > lugar), lugar, de_quem[h])
            metades = sum(mm[4 * d + q] for q in (n - 1, n) if 0 <= q < 4) / 2
            for x in range(len(CLASSES)):
                por_classe[d, x] += np.where(k == x, metades, 0)
    desvios = np.array([c["desvio500"] for c, _ in estados.values()])
    parada = paradas(desvios >= _DORSAL)
    dias = [(c, s | {"corredor": eixos[d - 1] if d else None, "dorsal": dorsal(desvios[d], parada[d])}) for d, (c, s) in estados.items()]
    por_cima = np.array([segura(c, s, parada[d]) for d, (c, s) in enumerate(dias) if d])
    for d in range(1, DIAS + 1):
        dias[d][0]["vertical"] = vertical(d, d)
    medias = []
    for (de, ate), soma in zip(PERIODOS, somas):
        c = preparar(soma)
        s = sistemas(c) | {"frentes": []}  # na média de cinco dias a frente some: ela anda
        c["vertical"] = vertical(de, ate)
        medias.append((c, s | {"corredor": corredor(do_dia[de - 1 : ate].mean(axis=0), np.mean([ur[h] for h in horas(de, ate)], axis=0)),
                               "dorsal": dorsal(c["desvio500"], parada[de : ate + 1].mean(axis=0) >= 0.5)}))  # parada em metade dos dias do período
    return {
        "dias": dias, "medias": medias, "zcas": [(a + 1, b + 1) for a, b in episodios(eixos)], "por_classe": por_classe, "por_cima": por_cima,
        "bloqueios": [(int(t[0]), int(t[-1])) for t in _seguidos(np.array([bool(s["dorsal"] and s["dorsal"]["parada"]) for _, s in dias]))],
    }
