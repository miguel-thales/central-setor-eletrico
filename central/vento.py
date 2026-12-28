"""Geração eólica prevista para o SIN, hora a hora, do vento das rodadas das 00Z do GEFS e do ECMWF.

O ONS prevê a geração eólica de cada dia na noite da véspera. Esta conta antecipa essa previsão para a manhã e vai além dela, até o 14º dia.
Em cada região de parques entram a velocidade do vento e o que uma curva de aerogerador tiraria dela, com cada parque pesando pela potência
que tem no cadastro da ANEEL. Cada hora do dia tem uma regressão, ajustada contra a previsão do próprio ONS, a de antes dos cortes.

A potência instalada e o critério do ONS mudam com o tempo: o que a conta errou nos últimos 30 dias acerta o nível dela. No fim, a média dos
dois modelos se mistura com o que o ONS informou para o último dia e com a média das quatro semanas; quanto mais longe, menos o modelo pesa.

Os pesos, os coeficientes e o erro de cada antecedência estão em referencias/carga_liquida.npz, que prova.py sabe refazer.
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from datetime import date
from functools import lru_cache

import numpy as np
import pandas as pd

from . import config

ARQUIVO = config.RAIZ / "referencias" / "carga_liquida.npz"
MODELOS = ("gefs", "ecmwf")
REGIOES = ("RN", "BA", "CE", "PI", "PE", "MA", "RS")  # RN leva a Paraíba; CE, o litoral do Piauí; PI, o Araripe pernambucano; RS, Santa Catarina
ALTURA = {"gefs": 1.35, "ecmwf": 1.0}  # do vento a 10 m, que é o que se usa do GEFS, para o da altura do rotor; o do ECMWF já é a 100 m
PASSOS = 61                            # de 6 em 6 horas, de 0 a 360
DIAS = 14                              # dias inteiros de Brasília que cabem na rodada, depois do dia dela
NIVEL, CONFIA = 30, 5                  # dias que acertam o nível da conta, e com quantos deles o acerto vale pela metade
MES = 28                               # dias da média a que a previsão volta quando o modelo já não diz nada
RIGIDEZ = 40.0                         # penalidade da regressão
_DIA = pd.Timedelta(days=1)


@lru_cache(maxsize=1)
def _abrir(_marca: int) -> dict[str, np.ndarray]:
    with np.load(ARQUIVO) as z:
        return {k: z[k] for k in z.files}


def abrir() -> dict[str, np.ndarray]:
    return _abrir(ARQUIVO.stat().st_mtime_ns)


def assinatura(modelo: str) -> str:
    """Muda quando mudam as células ou o peso dos parques: a rodada guardada com outra não serve mais."""
    z = abrir()
    return hashlib.sha1(b"".join(np.ascontiguousarray(z[f"{c}_{modelo}"]).tobytes() for c in ("celula", "peso"))).hexdigest()[:12]


# ---------------------------------------------------------------- do vento às entradas

def curva(v: np.ndarray) -> np.ndarray:
    """Parte da potência que um aerogerador típico entrega com o vento `v`, em m/s, na altura do rotor."""
    return 1 / (1 + np.exp(-(v - 8) / 1.45)) - 1 / (1 + np.exp(8 / 1.45))


def nas_regioes(modelo: str, u: np.ndarray, v: np.ndarray, peso: np.ndarray | None = None) -> np.ndarray:
    """[..., região, curva e velocidade], das componentes do vento em cada célula da conta, [..., célula]. peso: [região, célula]."""
    s, p = np.hypot(u, v), abrir()[f"peso_{modelo}"] if peso is None else peso
    return np.stack([curva(ALTURA[modelo] * s) @ p.T, s @ p.T], axis=-1)


def entradas(x: np.ndarray, dias: Iterable, k: int) -> np.ndarray:
    """[caso, hora de Brasília, entrada] do dia que começa no passo 4k. x: [caso, passo, região, curva e velocidade]; dias: o dia previsto em cada caso."""
    a = 2 * np.pi * pd.DatetimeIndex(dias).day_of_year.to_numpy() / 365.25
    epoca, saida = np.column_stack([np.sin(a), np.cos(a), np.ones(len(a))]), []
    for h in range(24):
        antes, depois = (4 * k + min((h + 3) // 6 + d, 4) for d in (0, 1))  # 0h em Brasília são 3h em UTC; as três últimas horas ficam no passo final do dia
        saida.append(np.concatenate([x[:, antes, :, 0], x[:, depois, :, 0], x[:, antes, :, 1], x[:, depois, :, 1], epoca], axis=1))
    return np.stack(saida, axis=1)


def geracao(modelo: str, x: np.ndarray, dias: Iterable, k: int, z: Mapping | None = None) -> np.ndarray:
    """[caso, hora] em MW, sem o acerto do nível. z: no lugar da conta que acompanha a central."""
    z = abrir() if z is None else z
    return np.clip(np.einsum("che,he->ch", entradas(x, dias, k), z[f"conta_{modelo}"]), 0, 1) * float(z["potencia"])


# ---------------------------------------------------------------- a previsão

def mistura(k: int, z: Mapping | None = None) -> tuple[float, float, float]:
    """Quanto pesam o modelo, o último dia do ONS e a média de quatro semanas, `k` dias depois desse último dia."""
    m = (abrir() if z is None else z)["mistura"]  # linhas: antecedência, peso do modelo e peso do último dia
    modelo, ultimo = (float(np.interp(k, m[:, 0], m[:, c])) for c in (1, 2))
    return modelo, ultimo, 1 - modelo - ultimo


def do_modelo(modelo: str, do_ons: pd.DataFrame, rodadas: Mapping[date, np.ndarray], dias: pd.DatetimeIndex, z: Mapping | None = None) -> dict:
    """O que a rodada mais nova que cobre cada dia dá para ele, em MW, já no nível dos últimos 30 dias. NaN no dia que nenhuma cobre."""
    ultimo, nova = do_ons.index[-1], max(rodadas)
    # O que a conta teria dito para o dia seguinte de cada rodada guardada, contra o que o ONS informou depois.
    alvo = {pd.Timestamp(r) + _DIA: r for r in sorted(rodadas)}
    passados = [d for d in alvo if ultimo - NIVEL * _DIA < d <= ultimo and d in do_ons.index]
    errou = np.array([])
    if passados:
        errou = (do_ons.loc[passados].to_numpy() - geracao(modelo, np.stack([rodadas[alvo[d]] for d in passados]), passados, 1, z)).mean(axis=1)
        errou = errou[np.isfinite(errou)]
    nivel, v = float(errou.sum() / (len(errou) + CONFIA)), np.full((len(dias), 24), np.nan)
    for i, d in enumerate(dias):  # quase sempre é a última; só o dia que já passou, com o programa do ONS atrasado, precisa de outra
        for r in sorted((r for r in rodadas if 0 <= (d - pd.Timestamp(r)).days <= DIAS), reverse=True):
            mw = geracao(modelo, rodadas[r][None], dias[i : i + 1], (d - pd.Timestamp(r)).days, z)[0]
            if np.isfinite(mw).all():
                v[i] = np.maximum(mw + nivel, 0)
                break
    return {"rodada": nova, "nivel": nivel, "conferidos": len(errou), "mw": v}


def previsto(do_ons: pd.DataFrame, rodadas: Mapping[str, Mapping[date, np.ndarray]], dias: Iterable, z: Mapping | None = None) -> tuple[pd.DataFrame, dict[str, dict]]:
    """A geração eólica, [dia x hora] em MW, e o que cada modelo deu. Fica em NaN o dia que nenhum deles cobre.

    do_ons: [dia x hora], a previsão do ONS já publicada; o último dia dela é o último conhecido. rodadas: modelo -> rodada -> [passo, região, 2],
    como fontes/vento.py guarda.
    """
    do_ons, dias = do_ons.dropna().sort_index(), pd.DatetimeIndex(dias)
    if do_ons.empty:
        raise FileNotFoundError("Ainda sem dados da geração eólica prevista pelo ONS. Atualize a central para baixar.")
    cada = {m: do_modelo(m, do_ons, r, dias, z) for m, r in rodadas.items() if r}
    if not cada:
        raise FileNotFoundError("Ainda sem dados do vento previsto. Atualize a central para baixar.")
    v = np.stack([c["mw"] for c in cada.values()])
    tem = np.isfinite(v)
    media = np.where(tem.any(axis=0), np.where(tem, v, 0).sum(axis=0) / np.maximum(tem.sum(axis=0), 1), np.nan)
    peso = np.array([mistura((d - do_ons.index[-1]).days, z) for d in dias])
    return pd.DataFrame(peso[:, :1] * media + peso[:, 1:2] * do_ons.to_numpy()[-1] + peso[:, 2:] * do_ons.to_numpy()[-MES:].mean(axis=0), index=dias, columns=range(24)), cada


# ---------------------------------------------------------------- como a conta é feita

def _regressao(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """O coeficiente de cada entrada. A última é a constante, que não leva penalidade."""
    mu, sd = x[:, :-1].mean(axis=0), x[:, :-1].std(axis=0) + 1e-9
    z = (x[:, :-1] - mu) / sd
    b = np.linalg.solve(z.T @ z + RIGIDEZ * np.eye(z.shape[1]), z.T @ (y - y.mean())) / sd
    return np.r_[b, y.mean() - b @ mu]


def ajustar(e: np.ndarray, y: np.ndarray) -> np.ndarray:
    """[hora, entrada]. e: [caso, hora, entrada]; y: [caso, hora], a geração como parte da potência instalada. Cada hora aprende também com as vizinhas."""
    saida = []
    for h in range(24):
        perto = [q for q in (h - 1, h, h + 1) if 0 <= q <= 23]
        a, b = (np.concatenate([t[:, q] for q in perto]) for t in (e, y))
        bom = np.isfinite(b) & np.isfinite(a).all(axis=1)
        saida.append(_regressao(a[bom], b[bom]))
    return np.array(saida)
