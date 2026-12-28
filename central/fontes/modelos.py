"""Pedaços das previsões globais: acha o campo no índice do arquivo e baixa só ele. Serve à chuva e à temperatura.

Só as rodadas das 00Z: ficam completas antes das 6h de Brasília e se comparam de um dia para o outro sem misturar horários.
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import numpy as np

from .. import grib
from ..rede import Cliente, trocar

GEFS = "https://noaa-gefs-pds.s3.amazonaws.com"
ECMWF = ("https://storage.googleapis.com/ecmwf-open-data", "https://data.ecmwf.int/forecasts")  # o espelho responde mais rápido que a origem
CENARIOS = 40  # menos que isso no índice do ECMWF: a rodada ainda está sendo feita


def salvar(pasta: Path, dia: date | str, **campos) -> str:
    """Grava as matrizes de uma rodada ou de um dia, trocando o arquivo só no fim. Devolve o nome dele no manifesto."""
    destino = pasta / f"{dia}.npz"
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(f"{destino.name}.{os.getpid()}.parte")
    with parcial.open("wb") as f:
        np.savez_compressed(f, **campos)
    trocar(parcial, destino)
    return f"{pasta.name}/{destino.name}"


def datas(pasta: Path) -> list[date]:
    """Datas já guardadas: das rodadas ou dos dias observados."""
    return sorted(date.fromisoformat(a.stem) for a in pasta.glob("????-??-??.npz"))


def janela_gefs(cliente: Cliente, rodada: date, hora: int, variavel: str, nivel: str, conta: str, unidade: str) -> grib.CampoGrib:
    """Média dos 31 membros nas 6 horas que terminam em `hora`. `conta`: acc (soma), max ou min."""
    base = f"{GEFS}/gefs.{rodada:%Y%m%d}/00/atmos/pgrb2ap5/geavg.t00z.pgrb2a.0p50.f{hora:03d}"
    linhas = [l.split(":") for l in cliente.pedir(f"{base}.idx").text.splitlines()]
    k = next((i for i, l in enumerate(linhas) if l[3:6] == [variavel, nivel, f"{hora - 6}-{hora} hour {conta} fcst"]), None)
    if k is None or k + 1 == len(linhas):
        raise ValueError(f"o índice do GEFS não traz {variavel} no passo {hora}")
    ini = int(linhas[k][1])
    c = grib.abrir(cliente.trecho(base, ini, int(linhas[k + 1][1]) - ini))
    if (c.rodada, c.de, c.ate, c.unidade) != (f"{rodada:%Y%m%d}00", hora - 6, hora, unidade):
        raise ValueError(f"o GEFS mandou {c.nome} de {c.de} a {c.ate} h da rodada {c.rodada}, em {c.unidade}")
    return c


def cenarios_ecmwf(cliente: Cliente, base: str, rodada: date, hora: int, variavel: str, unica: bool = False) -> list[tuple[str, int, int]]:
    """Onde está cada cenário: endereço, início e tamanho, na ordem dos cenários. `unica`: a rodada de um cenário só, do mesmo modelo."""
    nome = f"{base}/{rodada:%Y%m%d}/00z/ifs/0p25/{'oper' if unica else 'enfo'}/{rodada:%Y%m%d}000000-{hora}h-{'oper-fc' if unica else 'enfo-ef'}"
    itens = [i for l in cliente.pedir(f"{nome}.index").text.splitlines() if (i := json.loads(l))["param"] == variavel]
    if len({i.get("number") for i in itens}) < (1 if unica else CENARIOS):
        raise ValueError(f"o índice do ECMWF traz {len(itens)} cenários de {variavel} no passo {hora}")
    return [(f"{nome}.grib2", i["_offset"], i["_length"]) for i in sorted(itens, key=lambda i: int(i.get("number", 0)))]


def campo_ecmwf(cliente: Cliente, onde: tuple[str, int, int], rodada: date, hora: int, nome: str, de: int, unidade: str) -> grib.CampoGrib:
    c = grib.abrir(cliente.trecho(*onde))
    if (c.nome, c.rodada, c.de, c.ate, c.unidade) != (nome, f"{rodada:%Y%m%d}00", de, hora, unidade):
        raise ValueError(f"o ECMWF mandou {c.nome} de {c.de} a {c.ate} h da rodada {c.rodada}, em {c.unidade}")
    return c
