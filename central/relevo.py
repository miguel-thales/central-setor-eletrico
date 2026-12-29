"""A base do mapa 3D das usinas: o chão, a altura dele, os rios e as represas. Roda à mão, uma vez, e o que sai fica em web/mapa/.

A pasta de trabalho precisa ter três arquivos, os três de domínio público:
- etopo.npy: o recorte de 36°S a 8°N e de 76°W a 32°W do ETOPO 2022, da NOAA (60 segundos de arco, superfície), em float32, com a primeira linha no sul.
  Vem do servidor THREDDS da NOAA, em global/ETOPO2022/60s/60s_surface_elev_netcdf;
- ne_10m_rivers_lake_centerlines.zip e ne_10m_lakes.zip: os rios e os lagos do Natural Earth, em naciscdn.org/naturalearth/10m/physical.

Saem relevo.webp (a cor do chão, já com a sombra das serras, o mar e as represas), altura.webp (a altura, que o navegador usa para erguer o chão) e linhas.json (os rios
e os limites dos estados, em centésimos de grau). Os limites dos estados são os simplificados de referencias/contornos.json: servem para situar, e não para medir.
"""
from __future__ import annotations

import json
import struct
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import config
from .grades import CONTORNOS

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


def _mascara(partes, lado: int) -> np.ndarray:
    """Quanto de cada ponto da imagem está dentro das formas, de 0 a 1. O furo é a parte que gira ao contrário."""
    s, n, o, l = AREA
    grande = Image.new("L", (2 * lado, 2 * lado))
    d = ImageDraw.Draw(grande)
    for anel in partes:
        x, y = (anel[:, 0] - o) / (l - o) * 2 * lado, (n - anel[:, 1]) / (n - s) * 2 * lado
        giro = np.sum((np.roll(anel[:, 0], -1) - anel[:, 0]) * (np.roll(anel[:, 1], -1) + anel[:, 1]))
        if len(anel) > 3:
            d.polygon(list(zip(x.tolist(), y.tolist())), fill=255 if giro > 0 else 0)
    return np.asarray(grande.resize((lado, lado), Image.BOX), float) / 255


def montar(pasta: Path, saida: Path = SAIDA) -> dict[str, int]:
    s, n, o, l = AREA
    z = np.load(pasta / "etopo.npy")
    por_grau = z.shape[0] / (RECORTE[1] - RECORTE[0])
    a, b, c, d = (int(round(v * por_grau)) for v in (s - RECORTE[0], n - RECORTE[0], o - RECORTE[2], l - RECORTE[2]))
    z = z[a:b, c:d][::-1]  # da linha do norte para a do sul, como a imagem
    lat = n - (np.arange(len(z)) + 0.5) / por_grau
    ufs = [np.array(u).reshape(-1, 2) for u in json.loads(CONTORNOS.read_text("utf-8"))["ufs"]]
    lagos = [(f, partes) for f, partes in _formas(pasta / "ne_10m_lakes.zip")]

    para = lambda m, lado, modo=Image.BOX: np.asarray(Image.fromarray(m.astype("float32"), "F").resize((lado, lado), modo), float)
    chao, sombra = para(z, LADO, Image.LANCZOS), para(_sombra(np.maximum(z, 0), lat), LADO)
    fundo_do_mar = para(_sombra(np.minimum(z, 0), lat, 3.0), LADO)
    brasil = np.asarray(Image.fromarray((_mascara([u if np.sum((np.roll(u[:, 0], -1) - u[:, 0]) * (np.roll(u[:, 1], -1) + u[:, 1])) > 0 else u[::-1] for u in ufs], LADO) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(5)), float)[..., None] / 255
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
