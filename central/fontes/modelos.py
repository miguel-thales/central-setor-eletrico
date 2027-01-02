"""Pedaços das previsões globais: acha o campo no índice do arquivo e baixa só ele. Serve à chuva, à temperatura e ao vento.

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

GEFS, GFS = "https://noaa-gefs-pds.s3.amazonaws.com", "https://noaa-gfs-bdp-pds.s3.amazonaws.com"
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


def _campos_noaa(cliente: Cliente, modelo: str, base: str, rodada: date, hora: int, variaveis: tuple[str, ...], nivel: str, quando: str, de: int, unidade: str) -> list[grib.CampoGrib]:
    linhas, saida = [l.split(":") for l in cliente.pedir(f"{base}.idx").text.splitlines()], []
    for variavel in variaveis:
        k = next((i for i, l in enumerate(linhas) if l[3:6] == [variavel, nivel, quando]), None)
        if k is None or k + 1 == len(linhas):
            raise ValueError(f"o índice do {modelo} não traz {variavel} no passo {hora}")
        ini = int(linhas[k][1])
        c = grib.abrir(cliente.trecho(base, ini, int(linhas[k + 1][1]) - ini))
        if (c.rodada, c.de, c.ate, c.unidade) != (f"{rodada:%Y%m%d}00", de, hora, unidade):
            raise ValueError(f"o {modelo} mandou {c.nome} de {c.de} a {c.ate} h da rodada {c.rodada}, em {c.unidade}")
        saida.append(c)
    return saida


def campos_gefs(cliente: Cliente, rodada: date, hora: int, variaveis: tuple[str, ...], nivel: str, quando: str, de: int, unidade: str) -> list[grib.CampoGrib]:
    """Média dos 31 membros, um campo por variável. `quando`: como o índice diz o instante, ou a janela que vai de `de` a `hora`."""
    return _campos_noaa(cliente, "GEFS", f"{GEFS}/gefs.{rodada:%Y%m%d}/00/atmos/pgrb2ap5/geavg.t00z.pgrb2a.0p50.f{hora:03d}", rodada, hora, variaveis, nivel, quando, de, unidade)


def janela_gefs(cliente: Cliente, rodada: date, hora: int, variavel: str, nivel: str, conta: str, unidade: str) -> grib.CampoGrib:
    """Média dos 31 membros nas 6 horas que terminam em `hora`. `conta`: acc (soma), max ou min."""
    return campos_gefs(cliente, rodada, hora, (variavel,), nivel, f"{hora - 6}-{hora} hour {conta} fcst", hora - 6, unidade)[0]


def chuva_gfs(cliente: Cliente, rodada: date, hora: int) -> grib.CampoGrib:
    """Chuva das 6 horas que terminam em `hora`, em mm, no GFS: um cenário só, em grade de 0,25°."""
    return _campos_noaa(cliente, "GFS", f"{GFS}/gfs.{rodada:%Y%m%d}/00/atmos/gfs.t00z.pgrb2.0p25.f{hora:03d}", rodada, hora, ("APCP",), "surface", f"{hora - 6}-{hora} hour acc fcst", hora - 6, "kg m**-2")[0]


def _itens_ecmwf(cliente: Cliente, base: str, rodada: date, hora: int, unica: bool) -> tuple[str, list[dict]]:
    nome = f"{base}/{rodada:%Y%m%d}/00z/ifs/0p25/{'oper' if unica else 'enfo'}/{rodada:%Y%m%d}000000-{hora}h-{'oper-fc' if unica else 'enfo-ef'}"
    return f"{nome}.grib2", [json.loads(l) for l in cliente.pedir(f"{nome}.index").text.splitlines()]


def cenarios_ecmwf(cliente: Cliente, base: str, rodada: date, hora: int, variavel: str, unica: bool = False) -> list[tuple[str, int, int]]:
    """Onde está cada cenário: endereço, início e tamanho, na ordem dos cenários. `unica`: a rodada de um cenário só, do mesmo modelo."""
    arquivo, itens = _itens_ecmwf(cliente, base, rodada, hora, unica)
    itens = [i for i in itens if i["param"] == variavel]
    if len({i.get("number") for i in itens}) < (1 if unica else CENARIOS):
        raise ValueError(f"o índice do ECMWF traz {len(itens)} cenários de {variavel} no passo {hora}")
    return [(arquivo, i["_offset"], i["_length"]) for i in sorted(itens, key=lambda i: int(i.get("number", 0)))]


def indice_ecmwf(cliente: Cliente, base: str, rodada: date, hora: int, variaveis: tuple[str, ...]) -> dict[str, tuple[str, int, int]]:
    """Onde está cada variável na rodada de um cenário só."""
    arquivo, itens = _itens_ecmwf(cliente, base, rodada, hora, True)
    saida = {i["param"]: (arquivo, i["_offset"], i["_length"]) for i in itens if i["param"] in variaveis}
    if falta := [v for v in variaveis if v not in saida]:
        raise ValueError(f"o índice do ECMWF não traz {' nem '.join(falta)} no passo {hora}")
    return saida


def campo_ecmwf(cliente: Cliente, onde: tuple[str, int, int], rodada: date, hora: int, nome: str, de: int, unidade: str) -> grib.CampoGrib:
    c = grib.abrir(cliente.trecho(*onde))
    veio = f"{c.nivel}{c.nome}" if c.nome in ("u", "v") else c.nome  # até fevereiro de 2026 o vento a 100 m vinha como u e v, com a altura à parte
    if (veio, c.rodada, c.de, c.ate, c.unidade) != (nome, f"{rodada:%Y%m%d}00", de, hora, unidade):
        raise ValueError(f"o ECMWF mandou {veio} de {c.de} a {c.ate} h da rodada {c.rodada}, em {c.unidade}")
    return c
