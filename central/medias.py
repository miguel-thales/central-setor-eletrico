"""Referências de chuva que acompanham a central: a média de cada modelo para a época e, para quem precisar, como refazer as duas.

chuva_modelos.npz diz quanto cada modelo costuma prever em cada mês, perto (dias 1 a 7) e longe (do 8 em diante).

GEFS e ECMWF chovem mais do que os pluviômetros medem, e as bases de chuva observada nem concordam no nível entre si. Comparar o modelo
com a média dele mesmo resolve os dois problemas. A média sai de rodadas passadas: o que o modelo previu, dividido pelo quanto aquele
período choveu em relação ao normal de 1991 a 2020 no CHIRPS v3, da Universidade da Califórnia em Santa Bárbara.

chuva_mensal.npz é o histórico que chuva_mensal.py abre. Os dois já vêm prontos. Só refaça quando um dos modelos ou o CHIRPS trocar de
versão, porque o viés e o nível mudam junto: central.bat medias <pasta de trabalho>. Baixa uns 3 GB em cerca de uma hora e retoma de onde parou.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import chuva_mensal, config, grades, grib
from .fontes import chuva
from .rede import Cliente, NaoEncontrado, trocar

ARQUIVO = config.RAIZ / "referencias" / "chuva_modelos.npz"
MODELOS = ("gefs", "ecmwf")
PERTO = 7                          # o viés muda com a antecedência: um até este dia, outro depois
# Quanto a previsão acompanha o desvio da chuva em relação ao normal, perto e longe: longe, ela volta para a média do modelo.
# Medido mês a mês e por bacia em 216 rodadas do GEFS (0,85 e 0,59) e 143 do ECMWF (0,79 e 0,69), de 10/2023 a 12/2026.
ACOMPANHA = (0.8, 0.6)
SUAVE = 1.5                        # graus: vizinhança em que se mede o quanto o período choveu
CENARIOS = (1, 14, 27, 40)         # do ECMWF: para a média de muitas rodadas, quatro bastam


@lru_cache(maxsize=1)
def _medias(_marca: int) -> dict[str, np.ndarray]:
    with np.load(ARQUIVO) as z:
        return {m: z[m].astype(float) for m in MODELOS}


def do_modelo(modelo: str, rodada: date, dias: int) -> np.ndarray:
    """[dia da rodada, célula de grades.DIARIA]: quanto o modelo costuma prever, em mm. Fora de terra firme é nan."""
    media = _medias(ARQUIVO.stat().st_mtime_ns)[modelo]  # [perto ou longe, mês, célula], em mm por dia
    d = pd.date_range(rodada + timedelta(days=1), periods=dias)
    longe = (np.arange(dias) >= PERTO).astype(int)
    # A média do mês vale para o meio dele; entre um meio e outro, linha reta.
    x = (d.month - 1 + (d.day - 0.5) / d.days_in_month - 0.5).to_numpy()
    antes = np.floor(x).astype(int)
    w = (x - antes)[:, None]
    return (1 - w) * media[longe, antes % 12] + w * media[longe, (antes + 1) % 12]


# ---------------------------------------------------------------- a conta

def _vizinhanca(v: np.ndarray) -> np.ndarray:
    """Soma pesada das células em volta, com alcance de SUAVE graus. Entra e sai [..., célula]."""
    nlat, nlon = grades.DIARIA[2], grades.DIARIA[5]
    pesos = [np.exp(-0.5 * ((np.arange(n)[:, None] - np.arange(n)) * grades.DIARIA[1] / SUAVE) ** 2) for n in (nlat, nlon)]
    return np.einsum("ab,...bc,cd->...ad", pesos[0], v.reshape(*v.shape[:-1], nlat, nlon), pesos[1], optimize=True).reshape(v.shape)


def calcular(observado: chuva_mensal.Mensal, previsto: dict[date, np.ndarray]) -> np.ndarray:
    """[perto ou longe, mês, célula], em mm por dia.

    previsto: rodada -> mm no dia [dia, célula]. Só contam os dias de meses com observação.
    Cada mês usa também metade dos dois vizinhos, para não depender de poucas rodadas.
    """
    normal, onde_mes = observado.normal, {p: i for i, p in enumerate(observado.meses)}
    por_dia = observado.mm / grades.dias(observado.meses)[:, None]
    soma, choveu, vezes = np.zeros((2, *normal.shape)), np.zeros((2, *normal.shape)), np.zeros((2, 12, 1))
    for rodada, v in previsto.items():
        for k, d in enumerate(rodada + timedelta(days=i) for i in range(1, len(v) + 1)):
            i = onde_mes.get(pd.Period(d, "M"))
            if i is None or np.isnan(por_dia[i]).all():
                continue
            onde = int(k >= PERTO), d.month - 1
            soma[onde] += v[k]
            choveu[onde] += por_dia[i]
            vezes[onde] += 1
    if not vezes.all():
        raise ValueError("falta rodada em algum mês do ano; sem ela a média do modelo não fecha")
    terra = np.isfinite(normal).all(axis=0)
    tres = lambda x: np.where(terra, np.nan_to_num(x + 0.5 * (np.roll(x, 1, axis=1) + np.roll(x, -1, axis=1))), 0)
    esperado = np.maximum(tres(vezes * normal), 1e-6)             # o que teria chovido nesses dias em anos normais
    vies = tres(soma) / esperado
    razao = _vizinhanca(tres(choveu)) / _vizinhanca(esperado)     # 1,1: choveu 10% acima do normal
    media = normal * vies / (1 + np.array(ACOMPANHA)[:, None, None] * (razao.clip(0.5, 2) - 1))
    return np.where(terra, media, np.nan)


# ---------------------------------------------------------------- de onde vem

def _amostra_ecmwf(cliente: Cliente, rodada: date) -> np.ndarray:
    """[dia, célula]: média de CENARIOS. Vem em dois blocos, dos dias 1 a 7 e 8 a 14, repartidos por igual entre os dias."""
    acumulado = []
    for hora in (348, 180, 12):
        nome = f"{chuva.ECMWF[0]}/{rodada:%Y%m%d}/00z/ifs/0p25/enfo/{rodada:%Y%m%d}000000-{hora}h-enfo-ef"
        itens = {int(i.get("number", 0)): i for l in cliente.pedir(f"{nome}.index").text.splitlines() if (i := json.loads(l))["param"] == "tp"}
        campos = [grib.abrir(cliente.trecho(f"{nome}.grib2", itens[k]["_offset"], itens[k]["_length"])) for k in CENARIOS]
        acumulado.append(np.mean([1000 * grades.para_diaria(c.v, c.grade) for c in campos], axis=0))
    return np.repeat(np.clip(-np.diff(acumulado, axis=0)[::-1], 0, None) / 7, 7, axis=0)


def _guardado(destino: Path, fazer: Callable[[], np.ndarray]) -> np.ndarray | None:
    if not destino.exists():
        try:
            mm = fazer()
        except NaoEncontrado:
            return None  # o portal não guarda essa rodada, ou o ano do CHIRPS ainda não fechou
        destino.parent.mkdir(parents=True, exist_ok=True)
        parcial = destino.with_name(destino.name + ".parte")
        with parcial.open("wb") as f:
            np.savez_compressed(f, mm=mm.astype(np.float32))
        trocar(parcial, destino)
    with np.load(destino) as z:
        return z["mm"].astype(float)


def refazer_historico(trabalho: str | Path, aviso=print) -> str:
    """Refaz chuva_mensal.npz com os anos fechados do CHIRPS e devolve o último mês. A PREC/L, até 1980, passa do arquivo atual para o novo."""
    c, anos = Cliente("chirps"), []
    with ThreadPoolExecutor(c.politica.paralelo) as ex:
        for ano in range(1981, date.today().year):
            aviso(f"CHIRPS de {ano}")
            mes = lambda m: chuva.ler_chirps(c.pedir(chuva.DEFINITIVO.format(date(ano, m, 1))).content, chuva._LATINA)
            if (v := _guardado(Path(trabalho) / "chirps" / f"{ano}.npz", lambda: np.array([*ex.map(mes, range(1, 13))]))) is None:
                break
            anos.append(np.rint(v))
    with np.load(chuva_mensal.ARQUIVO) as z:
        antes = {k: z[k] for k in ("precl", "precl_normal")}
    fim = f"{1980 + len(anos)}-12"
    np.savez_compressed(chuva_mensal.ARQUIVO, chirps=np.concatenate(anos).astype(np.float16), fim=fim, **antes)
    return fim


def refazer(trabalho: str | Path, aviso=print, destino: Path = ARQUIVO, rodadas: dict[str, list[date]] | None = None) -> dict[str, int]:
    """Baixa as rodadas que faltam na pasta de trabalho e refaz a média dos modelos. Devolve quantas rodadas de cada um entraram."""
    trabalho, hoje = Path(trabalho), date.today()
    fim = hoje.replace(day=1) - timedelta(days=46)  # a rodada alcança 15 dias, e o CHIRPS do mês precisa ter saído
    rodadas = rodadas or {"gefs": [fim - timedelta(days=6 * k) for k in range(190)], "ecmwf": [fim - timedelta(days=6 * k) for k in range(125)]}
    observado, medias, quantas = chuva_mensal.abrir(), {}, {}
    for m in MODELOS:
        cliente, previsto = Cliente(m), {}
        buscar = (lambda r: chuva.rodada_gefs(cliente, r)["mm"]) if m == "gefs" else (lambda r: _amostra_ecmwf(cliente, r))
        for i, r in enumerate(rodadas[m]):
            aviso(f"{m.upper()} de {r:%d/%m/%Y}, {i + 1} de {len(rodadas[m])}")
            if (v := _guardado(trabalho / m / f"{r}.npz", lambda: buscar(r))) is not None:
                previsto[r] = v
        medias[m], quantas[m] = calcular(observado, previsto).astype(np.float16), len(previsto)
    np.savez_compressed(destino, **medias)
    return quantas
