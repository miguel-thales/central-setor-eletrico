"""Chuva de cada mês desde 1950, em grade e por bacia, para comparar meses e anos.

De 1981 em diante é o CHIRPS v3, do Climate Hazards Center da Universidade da Califórnia em Santa Bárbara: satélite e pluviômetros em
células de 0,05°, aqui em média por célula de grades.DIARIA. Antes disso não há satélite, e vale a PREC/L, da NOAA, só de pluviômetros e
em 2,5°, levada ao nível do CHIRPS pela razão entre as médias das duas de 1991 a 2020.

O histórico vem pronto em referencias/chuva_mensal.npz, que medias.py sabe refazer. Os meses seguintes são baixados por fontes/chuva.py:
primeiro o preliminar, no começo do mês seguinte, e depois o definitivo, na terceira semana.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, grades
from .deposito import gravar_tabela, ler_json, salvar_json

ARQUIVO = config.RAIZ / "referencias" / "chuva_mensal.npz"
VERSAO = "1"                                # mude ao alterar a tabela por bacia
PRECL = (8.75, -2.5, 19, 278.75, 2.5, 20)   # a grade da PREC/L sobre o Brasil, que começa em 1950
PISO = 0.3                                  # mm por dia somados às duas médias: onde quase não chove, a razão entre elas explodiria


@dataclass(frozen=True)
class Mensal:
    meses: pd.PeriodIndex
    mm: np.ndarray                          # [mês, célula de grades.DIARIA], total do mês; no mar e em mês que falta, nan
    normal: np.ndarray                      # [mês do ano, célula], média de 1991 a 2020 em mm por dia
    preliminares: tuple[str, ...] = ()      # meses que ainda esperam o dado definitivo, como "2026-12"

    def diferenca(self, desde: pd.Period | str, lado: int = 1) -> grades.Campo:
        """Diferença para a média, em mm por dia, no formato dos mapas do monitor. `lado`: quantas células de cada lado viram uma."""
        q = np.asarray(self.meses >= pd.Period(desde, "M"))
        meses, (lat0, dlat, nlat, lon0, dlon, nlon) = self.meses[q], grades.DIARIA
        linhas, colunas = nlat // lado, nlon // lado
        v = self.mm[q] / grades.dias(meses)[:, None] - self.normal[meses.month - 1]
        v = v.reshape(-1, nlat, nlon)[:, : linhas * lado, : colunas * lado].reshape(-1, linhas, lado, colunas, lado)
        tem = np.isfinite(v)
        with np.errstate(invalid="ignore", divide="ignore"):
            v = np.where(tem.mean(axis=(2, 4)) >= 0.5, np.where(tem, v, 0).sum(axis=(2, 4)) / tem.sum(axis=(2, 4)), np.nan).reshape(len(meses), -1)
        terra = np.flatnonzero(np.isfinite(v).any(axis=0))
        passo, v = float(np.nanmax(np.abs(v))) / 127 or 1.0, v[:, terra]
        grade = (lat0 + dlat * (lado - 1) / 2, dlat * lado, linhas, lon0 + dlon * (lado - 1) / 2, dlon * lado, colunas)
        return grades.Campo(grade, terra, meses, np.where(np.isfinite(v), np.rint(np.nan_to_num(v) / passo), -128).astype(np.int8), passo)


def pasta() -> Path:
    return config.BRUTO / "chuva_mensal"


def fim_do_historico() -> pd.Period:
    """Último mês do arquivo que acompanha a central."""
    with np.load(ARQUIVO) as z:
        return pd.Period(str(z["fim"]), "M")


def _media_do_mes(mm: np.ndarray, meses: pd.PeriodIndex) -> np.ndarray:
    """Média de 1991 a 2020 em cada mês do ano, em mm por dia."""
    vale = (meses.year >= 1991) & (meses.year <= 2020)
    return np.array([(mm[q] / grades.dias(meses[q])[:, None]).mean(axis=0) for m in range(1, 13) for q in [vale & (meses.month == m)]])


def _guardados() -> tuple[tuple[Path, int], ...]:
    return tuple((a, a.stat().st_mtime_ns) for a in sorted(pasta().glob("????-??.npz")))


@lru_cache(maxsize=1)
def _abrir(_marca: int, guardados: tuple[tuple[Path, int], ...]) -> Mensal:
    with np.load(ARQUIVO) as z:
        chirps, fim, precl, precl_normal = z["chirps"].astype(np.float32), pd.Period(str(z["fim"]), "M"), z["precl"], z["precl_normal"]
    meses = pd.period_range(end=fim, periods=len(chirps), freq="M")
    normal = _media_do_mes(chirps, meses)
    novos, preliminares = {p: a for a, _ in guardados if (p := pd.Period(a.stem, "M")) > fim}, []
    depois = pd.period_range(fim + 1, max(novos, default=fim), freq="M")
    mm = np.full((len(depois), chirps.shape[1]), np.nan, np.float32)  # mês que não veio fica em branco, sem puxar os outros
    for i, p in enumerate(depois):
        if p in novos:
            with np.load(novos[p]) as z:
                mm[i] = z["mm"]
                preliminares += [] if z["definitivo"] else [str(p)]
    antes = pd.period_range("1950-01", periods=len(precl), freq="M")
    na_grade = lambda v: np.array([grades.para_diaria(x.astype(float), PRECL) for x in v])
    nivel = (normal + PISO) / (na_grade(precl_normal) + PISO)
    velho = na_grade(precl) * nivel[antes.month - 1] * grades.dias(antes)[:, None]
    return Mensal(antes.append(meses).append(depois), np.concatenate([velho.astype(np.float32), chirps, mm]), normal, tuple(preliminares))


def abrir() -> Mensal:
    return _abrir(ARQUIVO.stat().st_mtime_ns, _guardados())


def _tabela(c: Mensal) -> pd.DataFrame:
    normal = grades.media_bacias(c.normal)[c.meses.month - 1] * grades.dias(c.meses)[:, None]
    return grades.linhas(c.meses.to_timestamp(), mm=grades.media_bacias(c.mm), normal=normal).dropna()


def derivar(aviso=lambda _: None) -> dict[str, str]:
    """Refaz a tabela por bacia quando entra ou muda um mês. Devolve os erros."""
    destino, guarda = pasta() / "bacias.parquet", config.ESTADO / "chuva_mensal.json"
    try:
        agora = f"{VERSAO}:{grades.CONTORNOS.stat().st_mtime_ns}:{ARQUIVO.stat().st_mtime_ns}:{[(a.stem, t) for a, t in _guardados()]}"
        if destino.exists() and ler_json(guarda) == agora:
            return {}
        aviso("Chuva de cada mês por bacia")
        gravar_tabela(_tabela(abrir()), destino)
    except Exception as e:  # como nas séries: um problema aqui não derruba o resto
        return {"chuva_mensal": f"{type(e).__name__}: {e}"[:300]}
    salvar_json(guarda, agora)
    return {}
