"""Grades e índices do monitor de teleconexões: temperatura do mar observada, mar e chuva previstos. E as contas por bacia, para qualquer grade.

Ficam em bruto/monitor/atual.zip como o monitor os serve: metadados em JSON e matrizes int8 em base64 (valor = inteiro × q; -128 é
falta). Um arquivo só, para a troca valer para todos de uma vez: metadados de um dia com a matriz de outro dariam meses errados.
Mar observado: ERSST v5. Previsão: NMME e modelos europeus do Copernicus, 2°.
Tudo é diferença para a média de 1991–2020, menos a chuva e a temperatura do ar dos europeus, que o monitor entrega contra 1993–2016.
"""
from __future__ import annotations

import base64
import json
import zipfile
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import config

ARQUIVOS = ("indices.json", "fields.json", "sst4.b64.txt", "sst2.b64.txt", "nmme.b64.txt", "c3s.b64.txt")
CONTORNOS = config.RAIZ / "referencias" / "contornos.json"

# Bacias com contorno do IBGE. O nome é o do ONS em ena.bacia; o subsistema, onde está a maior parte da ENA.
BACIAS = {
    "PARANAIBA": ("Paranaíba", "SE"), "GRANDE": ("Grande", "SE"), "TIETE": ("Tietê", "SE"), "PARANAPANEMA": ("Paranapanema", "SE"),
    "PARANA": ("Paraná até Itaipu", "SE"), "MADEIRA": ("Madeira", "SE"), "TELES PIRES": ("Teles Pires", "SE"),
    "IGUACU": ("Iguaçu", "S"), "URUGUAI": ("Uruguai", "S"), "JACUI": ("Jacuí", "S"),
    "SAO FRANCISCO": ("São Francisco", "NE"), "TOCANTINS": ("Tocantins", "N"), "XINGU": ("Xingu", "N"),
}
# A ENA que o ONS dá para a bacia do Paraná é a das usinas do tronco, que recebem a água de todas as de cima.
A_MONTANTE = {"PARANA": ("PARANAIBA", "GRANDE", "TIETE", "PARANAPANEMA", "PARANA")}
BRASIL = (-36, 8, 278, 327)    # latitude e longitude (0 a 360) dos mapas de chuva
# Chuva por dia e por mês: cada fonte tem a sua grade, e todas passam para a do GEFS sobre o Brasil, para a conta por bacia ser a mesma.
DIARIA = (-36.0, 0.5, 89, 278.0, 0.5, 99)
FINA = (-36.0, 0.25, 177, 278.0, 0.25, 197)  # a mesma área na grade do GFS: só para desenhar a chuva observada, que vem a cada 0,1°


@dataclass(frozen=True)
class Campo:
    """Uma variável por mês e célula. `celulas` é a posição na grade cheia, linha a linha."""

    grade: tuple                # lat0, dlat, nlat, lon0, dlon, nlon
    celulas: np.ndarray
    meses: pd.PeriodIndex
    bruto: np.ndarray           # int8 [mês, célula]
    q: float

    @cached_property
    def v(self) -> np.ndarray:
        return np.where(self.bruto == -128, np.nan, self.bruto.astype(np.float32) * self.q)

    @cached_property
    def lat(self) -> np.ndarray:
        return self.grade[0] + self.grade[1] * (self.celulas // self.grade[5])

    @cached_property
    def lon(self) -> np.ndarray:
        return (self.grade[3] + self.grade[4] * (self.celulas % self.grade[5])) % 360

    @cached_property
    def peso(self) -> np.ndarray:
        return np.cos(np.radians(self.lat))

    def recorte(self, caixa: tuple, desde: str | None = None) -> "Campo":
        s, n, o, l = caixa
        q = (self.lat >= s) & (self.lat <= n) & (self.lon >= o) & (self.lon <= l)
        m = np.ones(len(self.meses), bool) if desde is None else np.asarray(self.meses >= pd.Period(desde, "M"))
        return Campo(self.grade, self.celulas[q], self.meses[m], self.bruto[np.ix_(m, q)], self.q)

    def media(self, pesos: np.ndarray) -> np.ndarray:
        """Média por mês com um peso por célula, só com as que têm dado."""
        q = pesos > 0
        v, w = self.v[:, q], pesos[q]
        tem = np.isfinite(v)
        soma = (tem * w).sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(soma >= 0.5 * w.sum(), np.where(tem, v, 0) @ w / soma, np.nan)

    def tela(self) -> dict:
        """O que o navegador precisa para desenhar."""
        return {"grade": list(self.grade), "celulas": self.celulas.tolist(), "inicio": str(self.meses[0]), "n": len(self.meses), "q": self.q,
                "b64": base64.b64encode(self.bruto.tobytes()).decode()}


def _grade(m: dict) -> tuple:
    return tuple(m[k] for k in ("lat0", "dlat", "nlat", "lon0", "dlon", "nlon"))


class Grades:
    """O conjunto de arquivos de uma publicação. Sobe ValueError ou KeyError se eles não casarem entre si."""

    def __init__(self, origem: Path):
        with zipfile.ZipFile(origem) as z:
            self._texto = {a: z.read(a) for a in ARQUIVOS}
        self.indices = json.loads(self._texto.pop("indices.json"))
        self.campos = json.loads(self._texto.pop("fields.json"))

    def _matriz(self, nome: str, *forma: int) -> np.ndarray:
        dado = np.frombuffer(base64.b64decode(self._texto.pop(f"{nome}.b64.txt")), np.int8)
        if dado.size != np.prod(forma):
            raise ValueError(f"{nome}: vieram {dado.size} valores e os metadados pedem {np.prod(forma)}")
        return dado.reshape(forma)

    def _mar(self, nome: str, grade: str) -> Campo:
        m, g = self.campos[nome], self.campos[grade]
        celulas = np.array(g["ocean"])
        return Campo(_grade(g), celulas, pd.period_range(m["start"], periods=m["n"], freq="M"), self._matriz(nome, m["n"], len(celulas)), self.campos["q"])

    @cached_property
    def mar(self) -> Campo:
        """Temperatura do mar desde 1950, 4°."""
        return self._mar("sst4", "g4")

    @cached_property
    def mar_recente(self) -> Campo:
        """Temperatura do mar nos últimos 24 meses, 2°."""
        return self._mar("sst2", "g2")

    @cached_property
    def previstos(self) -> dict[tuple[str, str], Campo]:
        """(conjunto, variável) -> campo. Conjuntos: nmme, europeus e, para o mar, cada modelo europeu."""
        g, saida = self.campos["g2"], {}
        n = g["nlat"] * g["nlon"]
        for nome, dado in (("nmme", self.campos["nmme"]), ("c3s", self.campos.get("c3s"))):
            if not dado:
                continue  # o monitor publica sem os europeus quando o Copernicus não responde
            vs = dado["vars"]
            tudo = self._matriz(nome, len(vs), max(v["n"] for v in vs), n)
            for i, v in enumerate(vs):
                conjunto = "nmme" if nome == "nmme" else "europeus" if v["src"] == "mean" else v["src"]
                saida[conjunto, v["var"]] = Campo(_grade(g), np.arange(n), pd.period_range(v["start"], periods=v["n"], freq="M"), tudo[i, : v["n"]], v["q"])
        return saida

    @cached_property
    def oceano(self) -> np.ndarray:
        """Células de mar na grade das previsões."""
        q = np.zeros(self.campos["g2"]["nlat"] * self.campos["g2"]["nlon"], bool)
        q[self.campos["g2"]["ocean"]] = True
        return q

    def rodada(self, conjunto: str) -> str | None:
        """Mês em que a previsão foi feita, como 2026-12."""
        m = self.campos.get("nmme" if conjunto == "nmme" else "c3s")
        return m["init"] if m else None


def arquivo() -> Path:
    return config.BRUTO / "monitor" / "atual.zip"


@lru_cache(maxsize=1)
def _abrir(_marca: int) -> Grades:
    return Grades(arquivo())


def abrir() -> Grades | None:
    """As grades guardadas, ou None se o monitor ainda não foi baixado."""
    a = arquivo()
    return _abrir(a.stat().st_mtime_ns) if a.exists() else None


# ---------------------------------------------------------------- médias por área

def caixa(c: Campo, sul: float, norte: float, oeste: float = 0, leste: float = 360, mar: np.ndarray | None = None) -> np.ndarray:
    """Média por mês em um retângulo, pesada pela área."""
    q = (c.lat >= sul) & (c.lat <= norte) & (c.lon >= oeste) & (c.lon <= leste)
    return c.media(np.where(q if mar is None else q & mar[c.celulas], c.peso, 0))


@lru_cache(maxsize=1)
def contornos() -> dict:
    return json.loads(CONTORNOS.read_text("utf-8"))


def _dentro(x: np.ndarray, y: np.ndarray, anel: list[float]) -> np.ndarray:
    """Ponto em polígono, pela paridade dos cruzamentos."""
    px, py = np.array(anel[::2]), np.array(anel[1::2])
    dentro = np.zeros(x.shape, bool)
    for x1, y1, x2, y2 in zip(px, py, np.roll(px, -1), np.roll(py, -1)):
        if y1 != y2:
            dentro ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    return dentro


@lru_cache(maxsize=64)
def _fracoes(bacia: str, grade: tuple, passo: float = 0.1, so: bool = False) -> dict[int, float]:
    """Parte da área da bacia em cada célula da grade, contando pontos a cada 0,1°. `so`: sem as bacias de cima."""
    lat0, dlat, nlat, lon0, dlon, nlon = grade
    soma: dict[int, float] = {}
    for anel in (a for b in ((bacia,) if so else A_MONTANTE.get(bacia, (bacia,))) for a in contornos()["bacias"][b]):
        xs = np.arange(min(anel[::2]), max(anel[::2]), passo) + passo / 2
        ys = np.arange(min(anel[1::2]), max(anel[1::2]), passo) + passo / 2
        x, y = (m.ravel() for m in np.meshgrid(xs, ys))
        q = _dentro(x, y, anel)
        i, j = np.rint((y[q] - lat0) / dlat).astype(int), np.rint((x[q] - lon0) % 360 / dlon).astype(int) % nlon
        for celula, w in zip(i * nlon + j, np.cos(np.radians(y[q]))):
            soma[int(celula)] = soma.get(int(celula), 0) + float(w)
    total = sum(soma.values())
    return {k: v / total for k, v in soma.items()}


def pesos_bacia(c: Campo, bacia: str) -> np.ndarray:
    f = _fracoes(bacia, c.grade)
    return np.array([f.get(int(k), 0.0) for k in c.celulas])


@lru_cache(maxsize=2)
def terra(grade: tuple) -> np.ndarray:
    """Células com o centro em terra firme, pela linha de costa dos mapas."""
    lat, lon = (m.ravel() for m in np.meshgrid(grade[0] + grade[1] * np.arange(grade[2]), (grade[3] + grade[4] * np.arange(grade[5]) + 180) % 360 - 180, indexing="ij"))
    dentro = np.zeros(lat.shape, bool)
    for anel in contornos()["costa"]:
        dentro ^= _dentro(lon, lat, anel)
    return np.flatnonzero(dentro)


@lru_cache(maxsize=1)
def pesos_diaria() -> np.ndarray:
    """[bacia, célula de DIARIA], na ordem de BACIAS. Cada linha soma 1."""
    w = np.zeros((len(BACIAS), DIARIA[2] * DIARIA[5]))
    for k, b in enumerate(BACIAS):
        f = _fracoes(b, DIARIA)
        w[k, list(f)] = list(f.values())
    return w


@lru_cache(maxsize=1)
def pesos_contorno() -> np.ndarray:
    """Os de pesos_diaria com cada bacia só na área que o mapa contorna: o Paraná fica sem as de cima, que têm o contorno delas."""
    w = pesos_diaria().copy()
    for b in A_MONTANTE:
        f, k = _fracoes(b, DIARIA, so=True), list(BACIAS).index(b)
        w[k] = 0
        w[k, list(f)] = list(f.values())
    return w


@lru_cache(maxsize=12)
def _sobreposicao(grade: tuple, alvo: tuple) -> tuple[tuple[np.ndarray, np.ndarray], ...]:
    """Para linhas e para colunas: quais da grade tocam a de chegada, e quanto de cada uma cai em cada linha ou coluna dela, em graus."""
    def eixo(c0, dc, nc, s0, ds, ns, volta):
        chega, fonte = c0 + dc * np.arange(nc)[:, None], s0 + ds * np.arange(ns)[None, :]
        fonte = fonte % 360 if volta else fonte
        comum = np.minimum(chega + dc / 2, fonte + abs(ds) / 2) - np.maximum(chega - dc / 2, fonte - abs(ds) / 2)
        comum = np.where(comum > 1e-6, comum, 0)
        quais = np.flatnonzero(comum.any(axis=0))
        return quais, comum[:, quais]

    return eixo(*alvo[:3], *grade[:3], False), eixo(*alvo[3:], *grade[3:], True)


def para_grade(v: np.ndarray, grade: tuple, alvo: tuple) -> np.ndarray:
    """Um campo [latitude, longitude] de qualquer grade, em média por célula de outra. Falta metade, falta a célula."""
    (i, linhas), (j, colunas) = _sobreposicao(grade, alvo)
    v = v[np.ix_(i, j)]
    tem = np.isfinite(v)
    # einsum e não @: as matrizes são pequenas e chegam às centenas, e o @ perderia mais tempo dividindo a conta entre os núcleos do que fazendo.
    soma, area = (np.einsum("ab,cb->ac", np.einsum("ab,bc->ac", linhas, x), colunas) for x in (np.where(tem, v, 0), tem.astype(float)))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(area >= 0.5 * alvo[1] * alvo[4], soma / area, np.nan).ravel()


def para_diaria(v: np.ndarray, grade: tuple) -> np.ndarray:
    return para_grade(v, grade, DIARIA)


def nas_cidades(c: Campo, onde: list[tuple[float, float]]) -> np.ndarray:
    """[mês, cidade]: a célula mais próxima de cada (latitude, longitude)."""
    quais = [int(np.argmin((c.lat - lat) ** 2 + (((c.lon - lon + 180) % 360 - 180) * np.cos(np.radians(lat))) ** 2)) for lat, lon in onde]
    return c.v[:, quais]


def media_bacias(campos: np.ndarray, pesos: np.ndarray | None = None) -> np.ndarray:
    """[..., célula de DIARIA] em [..., bacia], pesado pela área, só com as células que têm dado. Falta metade da bacia, falta a bacia."""
    tem = np.isfinite(campos)
    soma, area = (np.einsum("...c,bc->...b", x, pesos_diaria() if pesos is None else pesos) for x in (np.where(tem, campos, 0).astype(float), tem.astype(float)))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(area >= 0.5, soma / area, np.nan)


def linhas(datas, **colunas: np.ndarray) -> pd.DataFrame:
    """Matrizes [data, bacia] em uma linha por data e bacia."""
    n = len(BACIAS)
    return pd.DataFrame({"data": np.repeat(pd.DatetimeIndex(datas), n), "dim": list(BACIAS) * len(datas), **{k: v.ravel() for k, v in colunas.items()}})


def dias(meses: pd.PeriodIndex) -> np.ndarray:
    return np.asarray(meses.days_in_month, float)


def indice(g: Grades, id: str) -> pd.Series:
    """Índice do monitor por mês."""
    i = g.indices["idx"][id]
    return pd.Series(i["v"], index=pd.period_range(i["start"], periods=len(i["v"]), freq="M"), dtype=float)
