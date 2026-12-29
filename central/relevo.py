"""A base do mapa 3D das usinas: o chão, a imagem de satélite, a altura, os rios, as represas e as bacias. Roda à mão, uma vez, e o que sai fica em web/mapa/.

A pasta de trabalho precisa ter:
- etopo.npy: o recorte de 36°S a 8°N e de 76°W a 32°W do ETOPO 2022, da NOAA (60 segundos de arco, superfície), em float32, com a primeira linha no sul.
  Vem do servidor THREDDS da NOAA, em global/ETOPO2022/60s/60s_surface_elev_netcdf. Domínio público;
- ne_10m_rivers_lake_centerlines.zip e ne_10m_lakes.zip: os rios e os lagos do Natural Earth, em naciscdn.org/naturalearth/10m/physical. Domínio público;
- satelite/<sul>_<oeste>.jpg: quadros de 4° por 4°, com 1500 pontos de lado, da mediana de 2021 do Sentinel-2, da ESA WorldCover (CC BY 4.0). Vêm do WMS em
  titiler.terrascope.be, camada esa-worldcover-s2rgbnir-10m-2021-v2_tcc. Quadro só de mar não existe;
- bacias/geo_<código>.json: as bacias do IBGE (BHB250, de 2021) pelo código de Otto Pfafstetter, do WFS em geoservicos.ibge.gov.br, camadas CREN:bacias_nivel_3 a 5.

montar() faz relevo.webp (a cor do chão, já com a sombra das serras, o mar e as represas), altura.webp (a altura, que o navegador usa para erguer o chão) e linhas.json (os rios
e os limites dos estados, em centésimos de grau). Os limites dos estados são os simplificados de referencias/contornos.json: servem para situar, e não para medir.
satelite() faz satelite.webp, o país inteiro, e perto/, os quadros que o mapa busca quando alguém se aproxima; ela anota os quadros em linhas.json, e por isso vem depois de montar(). bacias() faz bacias.json: as bacias e a terra dos
países vizinhos, que o mapa apaga, em milésimos de grau.
"""
from __future__ import annotations

import heapq
import json
import struct
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import config
from .grades import BACIAS, CONTORNOS
from .series import fatia

SAIDA = config.RAIZ / "web" / "mapa"
RECORTE = (-36.0, 8.0, -76.0, -32.0)   # o que o etopo.npy traz: sul, norte, oeste, leste
AREA = (-34.5, 6.5, -75.0, -34.0)      # o que o mapa mostra
LADO, LADO_ALTURA = 2460, 1230         # pontos de cada imagem: a cor na resolução do ETOPO, um minuto de arco
ALTO = 4000.0                          # metros: acima disso, só os Andes, no canto. A altura vai na raiz, para o planalto ter mais degraus
FOLGA = 0.012                          # graus: a simplificação dos rios
TERRA = [(0, "#e4ecdd"), (150, "#ebefdf"), (400, "#f1eddb"), (700, "#ede2c9"), (1100, "#e2d0b2"), (1700, "#d2bb9c"), (2600, "#c6b4a2"), (4500, "#ece7e2")]
MAR = [(-6000, "#c3d7ec"), (-3000, "#cbddef"), (-200, "#d8e6f4"), (0, "#e1ecf7")]
FORA, REPRESA = "#eef1f5", "#7fb0e6"   # os países vizinhos ficam apagados


def _cor(h: str) -> np.ndarray:
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], float)


def _pintar(z: np.ndarray, escala: list[tuple[float, str]]) -> np.ndarray:
    x = [a for a, _ in escala]
    return np.stack([np.interp(z, x, [_cor(c)[k] for _, c in escala]) for k in range(3)], axis=-1)


def _sombra(z: np.ndarray, lat: np.ndarray, vezes: float = 9.0) -> np.ndarray:
    """A luz vem do noroeste, como nos mapas de papel, com um pouco de mais dois lados para o fundo dos vales não apagar. Perto de 1 no plano."""
    passo = np.radians(lat[1] - lat[0]) * 6371e3
    dy, dx = np.gradient(z, abs(passo))
    dx = dx / np.cos(np.radians(lat))[:, None]
    nx, ny, nz = -dx * vezes, -dy * np.sign(passo) * vezes, np.ones_like(z)
    n = np.sqrt(nx ** 2 + ny ** 2 + nz ** 2)
    luz = 0.0
    for azimute, peso in ((315, 0.6), (270, 0.2), (0, 0.2)):
        a, alto = np.radians(azimute), np.radians(45)
        luz = luz + peso * np.clip((nx * np.sin(a) + ny * np.cos(a)) * np.cos(alto) / n + nz * np.sin(alto) / n, 0, 1)
    return luz / np.sin(np.radians(45))


def _formas(pacote: Path):
    """(atributos, [partes]) de cada forma de um shapefile. Cada parte é uma lista de pontos (lon, lat)."""
    with zipfile.ZipFile(pacote) as z:
        nome = next(n for n in z.namelist() if n.endswith(".shp"))
        shp, dbf = z.read(nome), z.read(nome[:-4] + ".dbf")
    n, cabeca, registro = struct.unpack("<IHH", dbf[4:12])
    campos = [(dbf[32 + 32 * i:43 + 32 * i].split(b"\0")[0].decode(), dbf[48 + 32 * i]) for i in range((cabeca - 33) // 32)]
    p = 100
    for i in range(n):
        linha, x, atributos = dbf[cabeca + i * registro + 1:cabeca + (i + 1) * registro], 0, {}
        for c, t in campos:
            atributos[c.lower()] = linha[x:x + t].decode("utf-8", "replace").strip()
            x += t
        tamanho = struct.unpack(">I", shp[p + 4:p + 8])[0] * 2
        corpo, partes = shp[p + 8:p + 8 + tamanho], []
        p += 8 + tamanho
        if struct.unpack("<I", corpo[:4])[0] in (3, 5):
            np_, nt = struct.unpack("<II", corpo[36:44])
            inicio = [*struct.unpack(f"<{np_}I", corpo[44:44 + 4 * np_]), nt]
            pontos = np.frombuffer(corpo, "<f8", 2 * nt, 44 + 4 * np_).reshape(-1, 2)
            partes = [pontos[a:b] for a, b in zip(inicio, inicio[1:])]
        yield atributos, partes


def _simplificar(p: np.ndarray, folga: float) -> np.ndarray:
    """Douglas e Peucker: tira os pontos que ficam a menos de `folga` da reta entre os vizinhos."""
    fica, pilha = np.zeros(len(p), bool), [(0, len(p) - 1)]
    fica[[0, -1]] = True
    while pilha:
        a, b = pilha.pop()
        if b - a < 2:
            continue
        d, v = p[b] - p[a], p[a + 1:b] - p[a]
        longe = np.hypot(*(v - np.outer(v @ d / max(d @ d, 1e-12), d)).T) if d @ d else np.hypot(*v.T)
        k = int(longe.argmax())
        if longe[k] > folga:
            fica[a + 1 + k] = True
            pilha += [(a, a + 1 + k), (a + 1 + k, b)]
    return p[fica]


def _dentro(p: np.ndarray) -> list[np.ndarray]:
    """Os trechos da linha que passam pela área do mapa."""
    s, n, o, l = AREA
    d = (p[:, 0] > o) & (p[:, 0] < l) & (p[:, 1] > s) & (p[:, 1] < n)
    cortes = np.flatnonzero(np.diff(d.astype(int))) + 1
    return [t for t, k in zip(np.split(p, cortes), np.split(d, cortes)) if k[0] and len(t) > 1]


def _em_centesimos(p: np.ndarray) -> list[int]:
    """O primeiro ponto e, depois, o passo de cada ponto para o seguinte: números pequenos, que o site comprime bem."""
    q = np.round(p * 100).astype(int)
    q = q[np.r_[True, np.any(np.diff(q, axis=0), axis=1)]]
    return [] if len(q) < 2 else np.vstack([q[:1], np.diff(q, axis=0)]).ravel().tolist()


def _mascara(partes, lado: int, area: tuple[float, float, float, float] = AREA) -> np.ndarray:
    """Quanto de cada ponto da imagem está dentro das formas, de 0 a 1, em uma imagem de `lado` pontos de largura. O furo é a parte que gira ao contrário."""
    s, n, o, l = area
    alto = round(lado * (n - s) / (l - o))
    grande = Image.new("L", (2 * lado, 2 * alto))
    d = ImageDraw.Draw(grande)
    for anel in partes:
        if len(anel) <= 3 or anel[:, 0].max() < o or anel[:, 0].min() > l or anel[:, 1].max() < s or anel[:, 1].min() > n:
            continue
        x, y = (anel[:, 0] - o) / (l - o) * 2 * lado, (n - anel[:, 1]) / (n - s) * 2 * alto
        giro = np.sum((np.roll(anel[:, 0], -1) - anel[:, 0]) * (np.roll(anel[:, 1], -1) + anel[:, 1]))
        d.polygon(list(zip(x.tolist(), y.tolist())), fill=255 if giro > 0 else 0)
    return np.asarray(grande.resize((lado, alto), Image.BOX), float) / 255


def _estados() -> list[np.ndarray]:
    return [np.array(u).reshape(-1, 2) for u in json.loads(CONTORNOS.read_text("utf-8"))["ufs"]]


def _do_brasil(lado: int) -> np.ndarray:
    """Quanto de cada ponto é Brasil, de 0 a 1."""
    horario = lambda u: np.sum((np.roll(u[:, 0], -1) - u[:, 0]) * (np.roll(u[:, 1], -1) + u[:, 1])) > 0
    return _mascara([u if horario(u) else u[::-1] for u in _estados()], lado).astype("float32")


def montar(pasta: Path, saida: Path = SAIDA) -> dict[str, int]:
    s, n, o, l = AREA
    z = np.load(pasta / "etopo.npy")
    por_grau = z.shape[0] / (RECORTE[1] - RECORTE[0])
    a, b, c, d = (int(round(v * por_grau)) for v in (s - RECORTE[0], n - RECORTE[0], o - RECORTE[2], l - RECORTE[2]))
    z = z[a:b, c:d][::-1]  # da linha do norte para a do sul, como a imagem
    lat = n - (np.arange(len(z)) + 0.5) / por_grau
    ufs = _estados()
    lagos = [(f, partes) for f, partes in _formas(pasta / "ne_10m_lakes.zip")]

    para = lambda m, lado, modo=Image.BOX: np.asarray(Image.fromarray(m.astype("float32"), "F").resize((lado, lado), modo), float)
    chao, sombra = para(z, LADO, Image.LANCZOS), para(_sombra(np.maximum(z, 0), lat), LADO)
    fundo_do_mar = para(_sombra(np.minimum(z, 0), lat, 3.0), LADO)
    brasil = np.asarray(Image.fromarray((_do_brasil(LADO) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(5)), float)[..., None] / 255
    agua = _mascara([p for _, partes in lagos for p in partes], LADO)[..., None]
    terra = _pintar(chao, TERRA) * np.clip(0.30 + 0.70 * sombra, 0.55, 1.10)[..., None]
    fora = _cor(FORA) * np.clip(0.62 + 0.38 * sombra, 0.7, 1.05)[..., None]
    terra = terra * brasil + fora * (1 - brasil)
    terra = terra * (1 - agua) + _cor(REPRESA) * agua
    seco = np.clip(para((z > 0).astype(float), LADO), 0, 1)[..., None]
    mar = _pintar(chao, MAR) * np.clip(0.75 + 0.25 * fundo_do_mar, 0.8, 1.06)[..., None]
    cor = np.clip(terra * seco + mar * (1 - seco), 0, 255).astype("uint8")
    altura = np.sqrt(np.clip(para(np.maximum(z, 0), LADO_ALTURA), 0, ALTO) / ALTO)

    rios = []
    for f, partes in _formas(pasta / "ne_10m_rivers_lake_centerlines.zip"):
        for t in (t for p in partes for t in _dentro(p)):
            if q := _em_centesimos(_simplificar(t, FOLGA)):
                rios.append([round(float(f.get("strokeweig") or 0.3), 2), *q])
    # O limite entre dois estados está no contorno dos dois: entra uma vez só.
    vistos, limites = set(), []
    for u in ufs:
        trecho = [u[0]]
        for p, q in zip(u, np.roll(u, -1, axis=0)):
            par = frozenset((tuple(p), tuple(q)))
            if par in vistos or tuple(p) == tuple(q):
                if len(trecho) > 1:
                    limites.append(_em_centesimos(np.array(trecho)))
                trecho = [q]
            else:
                vistos.add(par)
                trecho.append(q)
        if len(trecho) > 1:
            limites.append(_em_centesimos(np.array(trecho)))

    saida.mkdir(parents=True, exist_ok=True)
    Image.fromarray(cor).save(saida / "relevo.webp", quality=84, method=6)
    Image.fromarray(np.round(altura * 255).astype("uint8")).convert("RGB").save(saida / "altura.webp", lossless=True, method=6)
    (saida / "linhas.json").write_text(json.dumps({"area": AREA, "alto": ALTO, "rios": rios, "ufs": [t for t in limites if t]}, separators=(",", ":")), "utf-8", newline="\n")
    return {f.name: f.stat().st_size for f in sorted(saida.iterdir())} | {"rios": len(rios), "pontos dos rios": sum(len(r) // 2 for r in rios), "limites": len(limites)}


# ---------------------------------------------------------------- as bacias

FINO = 200                             # pontos por grau do quadro em que as bacias são pintadas: 550 m
OTTO = {"GRANDE": "6868", "TIETE": "6866", "PARANAPANEMA": "6864", "IGUACU": "6862", "MADEIRA": "646", "TELES PIRES": "6444", "URUGUAI": "682", "JACUI": "6796", "SAO FRANCISCO": "676", "XINGU": "642"}
PRATA, TOCANTINS = "686", ("66", "662", "664")  # o Paraná inteiro; e o Tocantins, com as duas bacias vizinhas que o código junta a ele
FOZ_TOCANTINS, FOZ_GRANDE, ITAIPU = -2.68, -20.06, -25.405  # latitudes: ao norte da primeira a bacia já se abre no estuário do Pará; as outras duas separam os trechos do rio Paraná


def _quadro(pasta: Path, codigo: str) -> np.ndarray:
    s, n, o, l = AREA
    lado = round((n - s) * FINO)
    im = Image.new("L", (lado, lado))
    for f in json.loads((pasta / "bacias" / f"geo_{codigo}.json").read_text("utf-8"))["features"]:
        for p in f["geometry"]["coordinates"] if f["geometry"]["type"] == "MultiPolygon" else [f["geometry"]["coordinates"]]:
            a = np.array([q[:2] for q in p[0]], float)
            ImageDraw.Draw(im).polygon(list(zip(((a[:, 0] - o) * FINO).tolist(), ((n - a[:, 1]) * FINO).tolist())), fill=1)
    return np.asarray(im, bool)


def _trechos_do_parana(pasta: Path, resto: np.ndarray) -> np.ndarray:
    """Do que sobra do Paraná sem as quatro bacias com código próprio: 1 é o Paranaíba, 2 é o que chega a Itaipu por outro caminho e 3 é o que entra depois dela. O IBGE
    não separa os três. A linha sai da altura do chão: cada ponto é do trecho de rio de onde se chega a ele subindo menos, como a água que enche um vale."""
    z, por, (s, n, o, l) = np.load(pasta / "etopo.npy"), 60, (-28.6, -14.6, -59.0, -46.0)
    z = z[round((s - RECORTE[0]) * por):round((n - RECORTE[0]) * por), round((o - RECORTE[2]) * por):round((l - RECORTE[2]) * por)][::-1].astype(float)
    alto, larg = z.shape
    onde = lambda lat, lon: (np.clip(((AREA[1] - lat) * FINO).astype(int), 0, len(resto) - 1), np.clip(((lon - AREA[2]) * FINO).astype(int), 0, len(resto) - 1))
    dentro = resto[np.ix_(*onde(n - (np.arange(alto) + 0.5) / por, o + (np.arange(larg) + 0.5) / por))]
    de_quem, fila = np.zeros((alto, larg), np.int8), []

    def tomar(i: int, j: int, quem: int, nivel: float) -> None:
        de_quem[i, j] = quem
        heapq.heappush(fila, (nivel, len(fila), i, j))

    for f, partes in _formas(pasta / "ne_10m_rivers_lake_centerlines.zip"):
        if (rio := f.get("rivernum", "").strip()) not in ("99", "108"):  # 108 é o Paranaíba até São Simão; 99 é o Paraná, que o Natural Earth começa lá
            continue
        for p in partes:
            for (x1, y1), (x2, y2) in zip(p, p[1:]):
                for k in np.linspace(0, 1, max(2, int(np.hypot(x2 - x1, y2 - y1) * por * 2))):
                    x, y = x1 + (x2 - x1) * k, y1 + (y2 - y1) * k
                    i, j = int((n - y) * por), int((x - o) * por)
                    if 0 <= i < alto and 0 <= j < larg and not de_quem[i, j]:
                        tomar(i, j, 1 if rio == "108" or y > FOZ_GRANDE else 2 if y > ITAIPU else 3, z[i, j])
    while fila:
        nivel, _, i, j = heapq.heappop(fila)
        for a, b in ((i, j + 1), (i + 1, j), (i, j - 1), (i - 1, j), (i + 1, j + 1), (i + 1, j - 1), (i - 1, j + 1), (i - 1, j - 1)):
            if 0 <= a < alto and 0 <= b < larg and dentro[a, b] and not de_quem[a, b]:
                tomar(a, b, de_quem[i, j], max(nivel, z[a, b]))
    peso = np.stack([np.asarray(Image.fromarray((de_quem == q).astype("float32"), "F").resize((round((l - o) * FINO), round((n - s) * FINO)), Image.BICUBIC)) for q in (1, 2, 3)])
    saida, (i,), (j,) = np.zeros(resto.shape, np.int8), *onde(np.array([n - 1e-6]), np.array([o + 1e-6]))
    saida[i:i + peso.shape[1], j:j + peso.shape[2]] = np.where(peso.max(axis=0) > 0.05, peso.argmax(axis=0) + 1, 0)
    return np.where(resto, saida, 0)


def _sem_lascas(quadro: np.ndarray, bloco: int = 200) -> np.ndarray:
    """Dá a cada ponto a bacia da maioria dos vizinhos, o que tira as lascas entre duas bacias. Só olha os blocos em que há mais de uma: o resto não muda."""
    saida = quadro.copy()
    for i in range(0, len(quadro), bloco):
        for j in range(0, len(quadro), bloco):
            a, b = max(i - 3, 0), max(j - 3, 0)
            q = quadro[a:i + bloco + 3, b:j + bloco + 3]
            if q.min() != q.max():
                saida[i:i + bloco, j:j + bloco] = np.asarray(Image.fromarray(q).filter(ImageFilter.ModeFilter(7)))[i - a:i - a + bloco, j - b:j - b + bloco]
    return saida


def _divisas(quadro: np.ndarray) -> list[np.ndarray]:
    """As linhas entre pontos de bacias diferentes, de encontro a encontro, em (linha, coluna). Entre duas vizinhas a linha é uma só."""
    q = np.pad(quadro, 1)
    vizinhos: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for i, j in np.argwhere(q[:-1] != q[1:]).tolist():
        vizinhos.setdefault((i, j - 1), []).append((i, j)), vizinhos.setdefault((i, j), []).append((i, j - 1))
    for i, j in np.argwhere(q[:, :-1] != q[:, 1:]).tolist():
        vizinhos.setdefault((i - 1, j), []).append((i, j)), vizinhos.setdefault((i, j), []).append((i - 1, j))
    linhas, andou = [], set()

    def andar(a: tuple[int, int], b: tuple[int, int]) -> None:
        linha = [a, b]
        andou.update(((a, b), (b, a)))
        while len(vizinhos[b]) == 2 and b != linha[0]:
            a, b = b, next(v for v in vizinhos[b] if v != a)
            andou.update(((a, b), (b, a)))
            linha.append(b)
        if len(vizinhos[linha[0]]) != 2 or len(linha) > 200:  # volta curta e solta é sobra de um ou dois pontos do quadro
            linhas.append(np.array(linha))

    for soltos in (False, True):  # primeiro as que saem de um encontro; o que sobrar são as bacias sem vizinha, que fecham em si mesmas
        for a, vs in vizinhos.items():
            for b in vs if soltos or len(vs) != 2 else ():
                if (a, b) not in andou:
                    andar(a, b)
    return linhas


def _em_milesimos(linha: np.ndarray, folga: float, por: float = FINO) -> list[int]:
    """Do quadro para graus: o primeiro ponto e, depois, o passo de cada um para o seguinte."""
    g = np.c_[AREA[2] + linha[:, 1] / por, AREA[1] - linha[:, 0] / por]
    meio = len(g) // 2  # em duas metades, porque a linha fechada começa e acaba no mesmo ponto
    q = np.round(np.vstack([_simplificar(g[:meio + 1], folga), _simplificar(g[meio:], folga)[1:]]) * 1000)
    return np.vstack([q[:1], np.diff(q, axis=0)]).astype(int).ravel().tolist()


def _voltas(partes: list[tuple[int, tuple, tuple]]) -> list[list[int]]:
    """Emenda as linhas de uma bacia em voltas fechadas. A linha percorrida ao contrário vai com o número trocado: ~n."""
    voltas, soltas = [], {n: (a, b) for n, a, b in partes}
    while soltas:
        n, (inicio, fim) = soltas.popitem()
        volta = [n]
        while fim != inicio:
            m, (a, b) = next((m, p) for m, p in soltas.items() if fim in p)
            del soltas[m]
            volta.append(m if a == fim else ~m)
            fim = b if a == fim else a
        voltas.append(volta)
    return voltas


def _miolo(m: np.ndarray, passo: int = 20) -> tuple[int, int]:
    """O ponto mais longe da borda, em (linha, coluna): é onde o nome da bacia cabe."""
    p = np.pad(m[passo // 2::passo, passo // 2::passo], 1).astype(int)
    longe = p.copy()
    while (p := p & np.roll(p, 1, 0) & np.roll(p, -1, 0) & np.roll(p, 1, 1) & np.roll(p, -1, 1)).any():
        longe += p
    i, j = np.argwhere(longe == longe.max()).mean(axis=0) if (longe == longe.max()).sum() < 4 else np.argwhere(longe == longe.max())[0]
    return round((i - 0.5) * passo), round((j - 0.5) * passo)


def _vizinhos(pasta: Path, brasil: Image.Image) -> list[list[int]]:
    """A terra que não é Brasil. Uma faixa de 9 km em volta dele fica de fora, para o contorno simplificado não apagar a costa; e também as ilhas e as lagoas."""
    lado, por = brasil.width, brasil.width / (AREA[1] - AREA[0])
    caixa = tuple(v * 60 for v in (AREA[2] - RECORTE[2], RECORTE[1] - AREA[1], AREA[3] - RECORTE[2], RECORTE[1] - AREA[0]))
    z = np.asarray(Image.fromarray(np.load(pasta / "etopo.npy")[::-1].astype("float32"), "F").resize((lado, lado), Image.BILINEAR, box=caixa))
    terra = np.asarray(Image.fromarray(((z > 0) * 255).astype("uint8")).filter(ImageFilter.ModeFilter(7))) > 0
    return [_em_milesimos(p, 0.02, por) for p in _divisas(terra & ~(np.asarray(brasil.filter(ImageFilter.MaxFilter(9))) > 0)) if len(p) > 600]


def _cantos(m: np.ndarray) -> list[list[float]]:
    """Os pontos extremos da forma em oito direções, em (lon, lat): o que basta para a câmera saber se ela cabe na tela."""
    i, j = np.nonzero(m[::4, ::4])
    quais = {int(np.argmax(j * np.cos(a) - i * np.sin(a))) for a in np.radians(np.arange(0, 360, 45))}
    return [[round(AREA[2] + 4 * int(j[q]) / FINO, 2), round(AREA[1] - 4 * int(i[q]) / FINO, 2)] for q in sorted(quais)]


def bacias(pasta: Path, saida: Path = SAIDA) -> dict[str, float]:
    """As 13 bacias de grades.BACIAS, aqui inteiras. As da chuva param na última usina, porque lá interessa a água que chega a ela. Devolve a área de cada uma, em km²."""
    m = {b: _quadro(pasta, c) for b, c in OTTO.items()}
    trecho = _trechos_do_parana(pasta, _quadro(pasta, PRATA) & ~m["GRANDE"] & ~m["TIETE"] & ~m["PARANAPANEMA"] & ~m["IGUACU"])
    lat = AREA[1] - (np.arange(len(trecho)) + 0.5) / FINO
    tudo, *fora = (_quadro(pasta, c) for c in TOCANTINS)
    m |= {"PARANAIBA": trecho == 1, "PARANA": trecho == 2, "TOCANTINS": tudo & ~fora[0] & ~fora[1] & (lat < FOZ_TOCANTINS)[:, None]}
    nomes, quadro = list(BACIAS), np.zeros(trecho.shape, np.uint8)
    for k, b in enumerate(nomes, 1):
        quadro[m[b] & (quadro == 0)] = k
    quadro = _sem_lascas(quadro)
    linhas, lados = _divisas(quadro), {k: [] for k in range(1, len(nomes) + 1)}
    q, arcos = np.pad(quadro, 1), []
    for n, p in enumerate(linhas):
        (i1, j1), (i2, j2) = p[0], p[1]
        i, j = max(i1, i2), max(j1, j2)
        for k in {int(q[i, j]), int(q[i + 1, j]) if i1 == i2 else int(q[i, j + 1])} - {0}:
            lados[k].append((n, tuple(p[0]), tuple(p[-1])))
        arcos.append(_em_milesimos(p, 0.007))
    # Os contornos simplificados dos estados deixam frestas entre um e outro: engordar e emagrecer o país as fecha.
    brasil = Image.fromarray(((_do_brasil(len(quadro) // 4) > 0.5) * 255).astype("uint8")).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    fora, lista, brasil = _vizinhos(pasta, brasil), [], (np.asarray(brasil) > 0).repeat(4, axis=0).repeat(4, axis=1)
    for k, b in enumerate(nomes, 1):
        daqui = (quadro == k) & brasil  # o Uruguai e o Madeira seguem pelos vizinhos; o nome e a câmera ficam do lado de cá
        i, j = _miolo(daqui)
        lista.append({"id": fatia(b), "nome": BACIAS[b][0], "sub": BACIAS[b][1], "miolo": [round(AREA[2] + j / FINO, 2), round(AREA[1] - i / FINO, 2)], "cantos": _cantos(daqui), "voltas": _voltas(lados[k])})
    (saida / "bacias.json").write_text(json.dumps({"bacias": lista, "arcos": arcos, "vizinhos": fora}, ensure_ascii=False, separators=(",", ":")), "utf-8", newline="\n")
    peso = np.cos(np.radians(lat)) * (111.2 / FINO) ** 2
    return {b: round(float(((quadro == k).sum(axis=1) * peso).sum())) for k, b in enumerate(nomes, 1)}


# ---------------------------------------------------------------- a imagem de satélite

LADOS, PONTO, INTEIRO = 20, 512, 2560  # os quadros de perto, em cada direção; os pontos de lado de cada um, com 445 m cada ponto; e os da imagem do país inteiro
VEM = 375                              # pontos por grau dos quadros da ESA
AGUA = ("#235a85", 0.66)               # a cor das represas na imagem, e quanto dela entra
FUNDO = [(-6000, "#173349"), (-3000, "#1c3d56"), (-200, "#285470"), (0, "#34677f")]


def satelite(pasta: Path, saida: Path = SAIDA) -> dict[str, float]:
    """A imagem do Sentinel-2 com a sombra das serras e, no mar, a profundidade do ETOPO, que entra aos poucos perto de onde a imagem acaba. O serviço reduz pulando pontos, o que
    deixa um chuvisco: a mediana de cada ponto com os vizinhos o tira. O clareado é o mesmo no país todo. As represas ganham azul por cima, no contorno do Natural Earth: a água
    delas é barrenta e some na imagem. Os quadros de perto só existem onde há Brasil."""
    s, n, o, l = AREA
    passo, por, lado = (n - s) / LADOS, 60, 4 * VEM
    z = np.load(pasta / "etopo.npy")[::-1]
    lat = RECORTE[1] - (np.arange(len(z)) + 0.5) / por
    altura, luz, mar = (Image.fromarray(m.astype("float32"), "F") for m in (z, _sombra(np.maximum(z, 0), lat, 6.0), _sombra(np.minimum(z, 0), lat, 3.0)))
    entra, *longe = (Image.fromarray(m, "F") for m in _beira(_de_longe(pasta), z))
    lagos = [p for _, partes in _formas(pasta / "ne_10m_lakes.zip") for p in partes]
    brasil = _do_brasil(LADOS * 16).reshape(LADOS, 16, LADOS, 16).max(axis=(1, 3)) > 0.02
    (saida / "perto").mkdir(parents=True, exist_ok=True)
    chao = lambda campo, tamanho, caixa: np.asarray(campo.resize(tamanho, Image.BICUBIC, box=tuple(v * por for v in caixa)))

    def faixa(r: int) -> np.ndarray:
        """Uma linha de quadros de perto, da mais ao norte para a mais ao sul. Devolve a parte dela na imagem do país inteiro."""
        caixa = (o - RECORTE[2], RECORTE[1] - n + r * passo, l - RECORTE[2], RECORTE[1] - n + (r + 1) * passo)  # em graus, a partir do canto noroeste do recorte
        x0, y0, x1, y1 = (int(v * VEM) + b for v, b in zip(caixa, (-12, -12, 14, 14)))  # com borda, para os filtros não verem o fim da faixa
        im = Image.new("RGB", (x1 - x0, y1 - y0))
        for i in range(y0 // lado, (y1 - 1) // lado + 1):
            for j in range(x0 // lado, (x1 - 1) // lado + 1):
                if (f := pasta / "satelite" / f"{4 - 4 * i}_{4 * j - 76}.jpg").exists():
                    im.paste(Image.open(f), (j * lado - x0, i * lado - y0))
        alto = chao(altura, im.size, (x0 / VEM, y0 / VEM, x1 / VEM, y1 / VEM))
        im = Image.fromarray(_areia(np.asarray(im), alto > 2)).filter(ImageFilter.MedianFilter(3))
        falta = Image.fromarray(((np.asarray(im).max(axis=2) < 7) * 255).astype("uint8")).filter(ImageFilter.MaxFilter(7))
        im.paste((0, 0, 0), mask=falta)
        corte, tamanho = (caixa[0] * VEM - x0, caixa[1] * VEM - y0, caixa[2] * VEM - x0, caixa[3] * VEM - y0), (LADOS * PONTO, PONTO)
        reduzir = lambda q: np.asarray(q.resize(tamanho, Image.BOX, box=corte), "float32") / 255
        terra = reduzir(im) + np.dstack([chao(c, tamanho, caixa) for c in longe]) * reduzir(falta)[..., None]
        terra = _tom(terra) * np.clip(0.36 + 0.64 * chao(luz, tamanho, caixa), 0.45, 1.22)[..., None]
        agua = chao(entra, tamanho, caixa)[..., None]
        represa = AGUA[1] * _mascara(lagos, tamanho[0], (n - (r + 1) * passo, n - r * passo, o, l))[..., None]
        terra = terra * (1 - represa) + _cor(AGUA[0]) / 255 * (0.75 + 0.7 * terra.mean(axis=2, keepdims=True)) * represa
        fundo = _pintar(np.minimum(chao(altura, tamanho, caixa), 0), FUNDO) / 255 * np.clip(0.7 + 0.3 * chao(mar, tamanho, caixa), 0.8, 1.1)[..., None]
        pronto = Image.fromarray((np.clip(terra * (1 - agua) + fundo * agua, 0, 1) * 255).astype("uint8"))
        for c in np.flatnonzero(brasil[r]):
            pronto.crop((c * PONTO, 0, (c + 1) * PONTO, PONTO)).save(saida / "perto" / f"{r}-{c}.webp", quality=82, method=6)
        return np.asarray(pronto.resize((INTEIRO, INTEIRO // LADOS), Image.BOX))

    with ThreadPoolExecutor(4) as varios:
        Image.fromarray(np.vstack(list(varios.map(faixa, range(LADOS))))).save(saida / "satelite.webp", quality=80, method=6)
    linhas = json.loads((saida / "linhas.json").read_text("utf-8"))
    linhas["perto"] = {"lados": LADOS, "ponto": PONTO, "tem": ["".join("01"[int(v)] for v in f) for f in brasil]}
    (saida / "linhas.json").write_text(json.dumps(linhas, separators=(",", ":")), "utf-8", newline="\n")
    perto = [f.stat().st_size for f in (saida / "perto").iterdir()]
    return {"satelite.webp": (saida / "satelite.webp").stat().st_size, "quadros": len(perto), "perto": sum(perto)}


def _de_longe(pasta: Path) -> np.ndarray:
    """A imagem do satélite reduzida aos pontos do recorte do ETOPO, com a primeira linha no norte. Onde ela não tem nada, zero."""
    cor = np.zeros((11 * 240, 11 * 240, 3), "uint8")
    for i in range(11):
        for j in range(11):
            if (f := pasta / "satelite" / f"{4 - 4 * i}_{4 * j - 76}.jpg").exists():
                im = Image.open(f)
                im.draft("RGB", (375, 375))
                cor[i * 240:(i + 1) * 240, j * 240:(j + 1) * 240] = np.asarray(im.resize((240, 240), Image.BOX))
    return cor


def _beira(cor: np.ndarray, z: np.ndarray):
    """O que fazer onde a imagem acaba, em quadrados, sobre a água barrenta da costa: quanto do mar entra em cada ponto e, para os três tons, a cor da imagem estendida para dentro
    do que falta. Assim a beira dos quadrados não aparece, e um quadrado que falta no meio do Amazonas fica da cor do rio."""
    nada = (cor.max(axis=2) < 7) & (z < 3)
    borrar = lambda m, raio: np.asarray(Image.fromarray(m.astype("uint8")).filter(ImageFilter.GaussianBlur(raio)), "float32")
    fim = np.clip((borrar(nada * 255, 6) / 255 - 0.12) / 0.33, 0, 1)
    yield (fim * fim * (3 - 2 * fim) * np.maximum(np.clip((-0.5 - z) / 2, 0, 1), borrar(nada * 255, 1) / 255)).astype("float32")
    tem = np.maximum(borrar(~nada * 255, 4), 1)
    yield from (borrar(np.where(nada, 0, cor[..., c]), 4) / tem for c in range(3))


def _areia(a: np.ndarray, terra: np.ndarray) -> np.ndarray:
    """Nas dunas dos Lençóis e do Rio Grande do Sul, a areia passa do branco máximo, e a conta da ESA recomeça do zero: ficam pontos pretos e vermelhos. Aqui eles voltam a ser areia."""
    perto = lambda m, raio: np.asarray(Image.fromarray((m * 255).astype("uint8")).filter(ImageFilter.BoxBlur(raio)))
    branco = a.max(axis=2) >= 250
    duna = terra & (perto(branco | (a.min(axis=2) <= 12), 2) > 100) & (perto(branco, 8) > 8)
    return np.where((duna | terra & (perto(duna, 12) > 120))[..., None] & (a < 150), np.uint8(248), a)


def _tom(cor: np.ndarray) -> np.ndarray:
    """Do escuro que vem do satélite para o que se vê bem na tela: clareia, e devolve um pouco da cor que clarear tira."""
    c = np.clip(cor, 0, 1) ** 0.62
    cinza = c.mean(axis=2, keepdims=True)
    return np.clip(cinza + (c - cinza) * 1.12, 0, 1)
