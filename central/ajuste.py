"""Do modelo para o termômetro: a temperatura de cada cidade a partir da que GEFS e ECMWF preveem, e o que é normal para a época.

O modelo dá a média de uma célula de 25 a 50 km, não a do aeroporto: cru, o GEFS prevê a máxima do Rio 2,8 °C abaixo da medida e a de
Cuiabá, 2,3 °C acima. Aqui cada cidade tem uma conta por modelo, tirada de rodadas passadas: a máxima, a mínima e a média do dia saem da
máxima e da mínima previstas e da época do ano. A célula é a da vizinhança que melhor acompanha a estação, para a cidade de praia não
ficar com a temperatura do mar. Medida em anos que não entraram na conta, ela leva o erro da média do dia de 1,2 para 0,8 °C no dia
seguinte e segue melhor do que a média da época até o 12º dia.

Nos mapas não há estação em cada ponto, então cada modelo se compara com a média dele mesmo para a época, como na chuva.

temperatura_modelos.npz já vem pronto. Refaça quando um dos modelos trocar de versão ou quando mudar referencias/cidades.csv:
central.bat ajuste <pasta de trabalho>. Baixa uns 5 GB em cerca de uma hora e retoma de onde parou.
"""
from __future__ import annotations

import csv
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, grades

CIDADES = config.RAIZ / "referencias" / "cidades.csv"
ARQUIVO = config.RAIZ / "referencias" / "temperatura_modelos.npz"
MODELOS = ("gefs", "ecmwf")
MEDIDAS = ("media", "max", "min")
FINA = (-36.0, 0.25, 177, 278.0, 0.25, 197)  # o Brasil na grade do ECMWF
SUBS = ("SIN", "SE", "S", "NE", "N")
EM_USO = "USO"                                # SE/CO com os pesos da versão do PrevCargaDESSEM em uso até janeiro de 2027
_VIZINHOS = {"gefs": 1, "ecmwf": 2}           # quantas células para cada lado da cidade entram na escolha


@dataclass(frozen=True)
class Cidade:
    id: str
    nome: str
    uf: str
    subsistema: str
    area: str              # área de carga do PrevCargaDESSEM 3.0; vazia: fora do método
    peso_area: float       # parte da cidade na temperatura da área
    carga_area: float      # MWmed da área em 12 meses, no deck do ONS
    peso_uso: float        # peso na versão em uso, só no SE/CO
    estacao: str           # aeroporto dos boletins; vazia: sem boletim público
    lat: float
    lon: float
    populacao: int
    posicao: int           # entre as mais populosas; 0: fora das 20

    @property
    def metodo(self) -> bool:
        return bool(self.area)


@lru_cache(maxsize=1)
def _cidades(_marca: int) -> tuple[Cidade, ...]:
    n = lambda t: float((t or "0").replace(",", "."))
    with CIDADES.open(encoding="utf-8-sig", newline="") as f:
        return tuple(Cidade(l["id"], l["nome"], l["uf"], l["subsistema"], l["area"], n(l["peso_area"]), n(l["carga_area"]), n(l["peso_uso"]), l["estacao"],
                            n(l["lat"]), n(l["lon"]), int(n(l["populacao"])), int(n(l["posicao"]))) for l in csv.DictReader(f, delimiter=";"))


def cidades() -> tuple[Cidade, ...]:
    return _cidades(CIDADES.stat().st_mtime_ns)


def pesos(dim: str) -> dict[str, float]:
    """cidade -> peso na média do subsistema, em ordem decrescente. A área pesa pela carga dela; dentro da área, o peso é o do ONS."""
    p = {c.id: c.peso_uso if dim == EM_USO else c.carga_area * c.peso_area * (dim in ("SIN", c.subsistema)) for c in cidades()}
    total = sum(p.values())
    return {k: v / total for k, v in sorted(p.items(), key=lambda x: -x[1]) if v}


# ---------------------------------------------------------------- a conta pronta

@lru_cache(maxsize=1)
def _abrir(_marca: int) -> dict[str, np.ndarray]:
    with np.load(ARQUIVO) as z:
        return {k: z[k] for k in z.files}


def abrir() -> dict[str, np.ndarray]:
    a = _abrir(ARQUIVO.stat().st_mtime_ns)
    if a["cidades"].tolist() != [c.id for c in cidades()]:
        raise ValueError("referencias/cidades.csv mudou e a conta das cidades não acompanhou: rode central.bat ajuste <pasta>")
    return a


def _harmonicos(dias, quantos: int) -> np.ndarray:
    """[dia, 1 + 2 x quantos]: constante, seno e cosseno do ano."""
    x = 2 * np.pi * (pd.DatetimeIndex(dias).day_of_year.to_numpy() - 1) / 365.25
    return np.column_stack([np.ones(len(x)), *(f(k * x) for k in range(1, quantos + 1) for f in (np.cos, np.sin))])


def _entradas(maxima: np.ndarray, minima: np.ndarray, dias) -> np.ndarray:
    """[..., dia, 5]: o que a conta da cidade usa."""
    h = _harmonicos(dias, 1)
    return np.stack([maxima, minima, *(np.broadcast_to(h[:, k], maxima.shape) for k in range(3))], axis=-1)


def nas_cidades(modelo: str, maxima: np.ndarray, minima: np.ndarray, dias) -> np.ndarray:
    """[medida, ..., dia, cidade] a partir da máxima e da mínima do modelo na célula de cada cidade, [..., dia, cidade]."""
    conta = abrir()[f"conta_{modelo}"]  # [cidade, medida, 5]
    x = _entradas(np.moveaxis(maxima, -1, 0), np.moveaxis(minima, -1, 0), dias)  # [cidade, ..., dia, 5]
    y = np.moveaxis(np.einsum("c...e,cme->mc...", x, conta), 1, -1)
    y[1], y[2] = np.maximum(y[1], y[0]), np.minimum(y[2], y[0])  # a média não passa da máxima nem fica abaixo da mínima
    return y


def normal(dias) -> np.ndarray:
    """[medida, dia, cidade]: a média da época em cada cidade."""
    return np.einsum("de,cme->mdc", _harmonicos(dias, 2), abrir()["normal"])


def normal_do_mapa(modelo: str, dias) -> np.ndarray:
    """[máxima e mínima, dia, célula de DIARIA]: o que o modelo costuma prever para a época."""
    return np.einsum("de,vec->vdc", _harmonicos(dias, 2), abrir()[f"mapa_{modelo}"].astype(float))


def celulas(modelo: str) -> tuple[np.ndarray, np.ndarray]:
    """Latitude e longitude, de 0 a 360, da célula de cada cidade."""
    return tuple(abrir()[f"celula_{modelo}"].T)


def assinatura(modelo: str) -> np.ndarray:
    """Cidade e célula de cada coluna: vai junto da rodada guardada, que deixa de valer se a conta mudar de célula."""
    return np.array([f"{c.id} {lat:g} {lon:g}" for c, lat, lon in zip(cidades(), *celulas(modelo))])


# ---------------------------------------------------------------- de onde vem

# Dias da rodada que entram: o seguinte faz a conta, os distantes medem o erro. O ECMWF, só para a conta e o mapa.
ANTES = {"gefs": (0, 1, 6, 12), "ecmwf": (0, 1)}
DESDE = {"gefs": date(2020, 12, 1), "ecmwf": date(2024, 11, 15)}  # a versão atual do GEFS, e quando o ECMWF passou a dar a máxima e a mínima
CADA = 3                                                          # dias entre uma rodada e outra


def _dia_ecmwf(cliente, rodada: date, k: int) -> np.ndarray:
    """[máxima e mínima, célula de FINA] em °C, da rodada única: mesmo modelo e resolução dos 50 cenários, com um campo em vez de 50."""
    from .fontes import modelos, temperatura

    extremos: list[list] = [[], []]
    for hora, variavel, qual in temperatura.janelas_ecmwf(k):
        onde = modelos.cenarios_ecmwf(cliente, modelos.ECMWF[0], rodada, hora, variavel, unica=True)[0]
        c = modelos.campo_ecmwf(cliente, onde, rodada, hora, variavel, hora - int(variavel[-1]), "K")
        i = np.rint((FINA[0] + FINA[1] * np.arange(FINA[2]) - c.grade[0]) / c.grade[1]).astype(int)
        j = np.rint(((FINA[3] + FINA[4] * np.arange(FINA[5]) - c.grade[3]) % 360) / c.grade[4]).astype(int) % c.grade[5]
        extremos[qual].append(c.v[np.ix_(i, j)].ravel() - 273.15)
    return np.array([np.max(extremos[0], axis=0), np.min(extremos[1], axis=0)])


def _guardada(destino: Path, fazer: Callable[[], np.ndarray]) -> np.ndarray | None:
    """[antecedência, máxima e mínima, célula] de uma rodada, da pasta de trabalho ou da fonte. None: o portal não a guarda mais."""
    from .fontes.modelos import salvar
    from .rede import NaoEncontrado

    if not destino.exists():
        try:
            salvar(destino.parent, destino.stem, t=fazer().astype(np.float16))
        except NaoEncontrado:
            return None
    with np.load(destino) as z:
        return z["t"].astype(np.float32)


def refazer(trabalho: str | Path, medido: pd.DataFrame, aviso=print, destino: Path = ARQUIVO, rodadas: dict[str, list[date]] | None = None) -> dict[str, int]:
    """Baixa as rodadas que faltam na pasta de trabalho e refaz a conta das cidades. Devolve quantas rodadas de cada modelo entraram."""
    from .fontes import temperatura
    from .rede import Cliente

    fim = date.today() - timedelta(days=ANTES["gefs"][-1] + 2)  # a rodada precisa já ter acontecido inteira
    abertas, trabalho = {}, Path(trabalho)
    for m in MODELOS:
        cliente = Cliente({"gefs": "gefs", "ecmwf": "ecmwf_nuvem"}[m])
        ler = temperatura.dia_gefs if m == "gefs" else _dia_ecmwf
        quais = (rodadas or {}).get(m) or [DESDE[m] + timedelta(days=i) for i in range(0, (fim - DESDE[m]).days, CADA)]
        with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
            partes = []
            for i, (r, t) in enumerate(zip(quais, ex.map(lambda r: _guardada(trabalho / m / f"{r}.npz", lambda: np.array([ler(cliente, r, k) for k in ANTES[m]])), quais)), 1):
                if t is not None and np.isfinite(t[:2]).any():
                    partes.append((r, t))
                if i % 25 == 0:
                    aviso(f"{m.upper()}: {i} de {len(quais)} rodadas")
        abertas[m] = pd.DatetimeIndex([r for r, _ in partes]), list(ANTES[m]), np.array([t for _, t in partes])
    contas = calcular(abertas, medido)
    np.savez_compressed(destino, **{k: v.astype(np.float32) if v.dtype == np.float64 else v for k, v in contas.items()})
    return {m: len(abertas[m][0]) for m in MODELOS}


# ---------------------------------------------------------------- como a conta é feita

def _ajustar(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.linalg.lstsq(x, y, rcond=None)[0]


def _vizinhanca(c: Cidade, grade: tuple, alcance: int) -> list[int]:
    i, j = round((c.lat - grade[0]) / grade[1]), round((c.lon % 360 - grade[3]) / grade[4])
    return [(i + a) * grade[5] + j + b for a in range(-alcance, alcance + 1) for b in range(-alcance, alcance + 1)]


def _melhor_celula(t: np.ndarray, y: np.ndarray, dias, quais: list[int]) -> int:
    """A célula cuja conta erra menos na média do dia. t: [caso, máxima e mínima, célula]."""
    def erro(k: int) -> float:
        x = _entradas(t[:, 0, k], t[:, 1, k], dias)
        return float(((y - x @ _ajustar(x, y)) ** 2).mean())

    return min(quais, key=erro)


def calcular(rodadas: dict[str, tuple[pd.DatetimeIndex, list[int], np.ndarray]], medido: pd.DataFrame) -> dict[str, np.ndarray]:
    """O conteúdo de temperatura_modelos.npz.

    rodadas: modelo -> datas, antecedências em dias e temperaturas [rodada, antecedência, máxima e mínima, célula] em °C, o GEFS em DIARIA
    e o ECMWF em FINA. A conta sai da segunda antecedência, a do dia seguinte. medido: colunas estacao, dia, media, max e min.
    """
    lista, saida = cidades(), {"cidades": np.array([c.id for c in cidades()])}
    obs = {e: q.set_index("dia")[list(MEDIDAS)].sort_index() for e, q in medido.groupby("estacao")}
    das = [obs[c.estacao or c.id] for c in lista]
    saida["normal"] = np.array([_ajustar(_harmonicos(o.index, 2), o.to_numpy()).T for o in das])
    for m, grade in (("gefs", grades.DIARIA), ("ecmwf", FINA)):
        datas, antes, t = rodadas[m]
        alvo = datas + pd.Timedelta(days=antes[1])
        contas, onde = [], []
        for c, o in zip(lista, das):
            y = o.reindex(alvo)
            ok = y.notna().all(axis=1).to_numpy() & np.isfinite(t[:, 1, :, 0]).all(axis=1)
            k = _melhor_celula(t[ok, 1], y[ok]["media"].to_numpy(), alvo[ok], _vizinhanca(c, grade, _VIZINHOS[m]))
            contas.append(_ajustar(_entradas(t[ok, 1, 0, k], t[ok, 1, 1, k], alvo[ok]), y[ok].to_numpy()).T)
            onde.append((grade[0] + grade[1] * (k // grade[5]), grade[3] + grade[4] * (k % grade[5])))
        saida[f"conta_{m}"], saida[f"celula_{m}"] = np.array(contas), np.array(onde)
        saida[f"rodadas_{m}"] = np.array([len(datas), datas.min().year, datas.max().year])
    saida["mapa_gefs"], saida["mapa_ecmwf"] = _mapas(rodadas)
    saida["erro"] = _erros(rodadas["gefs"], das)
    return saida


def _mapas(rodadas: dict) -> tuple[np.ndarray, np.ndarray]:
    """[máxima e mínima, termo, célula de DIARIA] de cada modelo. O ECMWF tem dois anos de rodadas: a média dele é a do GEFS mais a diferença entre os dois."""
    datas, antes, t = rodadas["gefs"]
    perto = [(datas + pd.Timedelta(days=antes[a]), t[:, a]) for a in (0, 1)]
    dias, v = perto[0][0].append(perto[1][0]), np.concatenate([perto[0][1], perto[1][1]])
    h = _harmonicos(dias, 2)
    gefs = np.array([_ajustar(h, v[:, k]) for k in range(2)])
    de, onde = rodadas["ecmwf"], {}
    for r, campo in zip(de[0], de[2]):
        for a in (0, 1):
            if np.isfinite(campo[a]).all():
                onde[r + pd.Timedelta(days=de[1][a]), a] = np.array([grades.para_diaria(x.reshape(FINA[2], FINA[5]), FINA) for x in campo[a]])
    do_gefs = {(d, a): v[a * len(datas) + i] for a in (0, 1) for i, d in enumerate(perto[a][0])}
    comuns = [k for k in onde if k in do_gefs]
    dif, h1 = np.array([onde[k] - do_gefs[k] for k in comuns]), _harmonicos([d for d, _ in comuns], 1)
    extra = np.array([_ajustar(h1, dif[:, k]) for k in range(2)])
    ecmwf = gefs.copy()
    ecmwf[:, :3] += extra
    return gefs.astype(np.float32), ecmwf.astype(np.float32)


def _erros(gefs: tuple, das: list[pd.DataFrame]) -> np.ndarray:
    """[subsistema, antecedência e média da época]: erro médio da média do dia, em °C, sempre em um ano que não entrou na conta."""
    datas, antes, t = gefs
    lista, anos, alvo = cidades(), datas.year.to_numpy(), datas + pd.Timedelta(days=antes[1])
    previsto = {a: np.full((len(datas), len(lista)), np.nan) for a in range(1, len(antes))}
    real, epoca = {a: p.copy() for a, p in previsto.items()}, np.full((len(datas), len(lista)), np.nan)
    for n, (c, o) in enumerate(zip(lista, das)):
        y, quais = o["media"].reindex(alvo).to_numpy(), _vizinhanca(c, grades.DIARIA, _VIZINHOS["gefs"])
        ok = np.isfinite(y) & np.isfinite(t[:, 1, :, 0]).all(axis=1)
        k = _melhor_celula(t[ok, 1], y[ok], alvo[ok], quais)
        for ano in np.unique(anos):
            treino, teste = ok & (anos != ano), anos == ano
            b = _ajustar(_entradas(t[treino, 1, 0, k], t[treino, 1, 1, k], alvo[treino]), y[treino])
            fora = o[o.index.year != ano]["media"]
            epoca[teste, n] = _harmonicos(alvo[teste], 2) @ _ajustar(_harmonicos(fora.index, 2), fora.to_numpy())
            for a in previsto:
                d = datas[teste] + pd.Timedelta(days=antes[a])
                previsto[a][teste, n], real[a][teste, n] = _entradas(t[teste, a, 0, k], t[teste, a, 1, k], d) @ b, o["media"].reindex(d).to_numpy()
    linhas = []
    for s in SUBS:
        p = pesos(s)
        w = np.array([p.get(c.id, 0) for c in lista])
        usa = w > 0

        def erro(x, y):
            tem = np.isfinite(x[:, usa]) & np.isfinite(y[:, usa])
            parte = tem @ w[usa]
            bom = parte >= 0.8  # no dia sem uma estação pesada, a média do subsistema não se compara
            return float(np.abs((np.where(tem, x[:, usa] - y[:, usa], 0) @ w[usa])[bom] / parte[bom]).mean())

        linhas.append([*(erro(previsto[a], real[a]) for a in previsto), erro(epoca, real[1])])
    return np.array(linhas)
