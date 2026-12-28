"""Campos em GRIB2, o formato das previsões e da chuva observada do CPTEC. Quem abre é a ecCodes, biblioteca do ECMWF."""
from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np

_trava = threading.Lock()  # a ecCodes não garante o uso por duas threads ao mesmo tempo


class SemLeitor(RuntimeError):
    """A biblioteca que abre GRIB2 falta ou não carregou. O resto da central não depende dela."""


@dataclass(frozen=True)
class CampoGrib:
    nome: str        # nome curto da variável, como tp
    unidade: str
    rodada: str      # 2026122700
    de: int          # horas da rodada em que o acumulado começa e termina
    ate: int
    grade: tuple     # lat0, dlat, nlat, lon0, dlon, nlon, como em grades.py
    v: np.ndarray    # [latitude, longitude]; falta é nan
    nivel: int = 0   # altura em metros, no vento


def _biblioteca():
    try:
        import eccodes
    except Exception as e:  # além de ImportError: a DLL pode ter sido barrada pela máquina
        raise SemLeitor("a biblioteca eccodes, que abre os arquivos de previsão, não carregou nesta máquina") from e
    return eccodes


def abrir(dado: bytes) -> CampoGrib:
    """O primeiro campo do trecho. Sobe ValueError se ele não estiver inteiro ou vier em uma grade que a central não conhece."""
    if dado[:4] != b"GRIB" or dado[7:8] != b"\x02":
        raise ValueError("o arquivo não está em GRIB2")
    n = int.from_bytes(dado[8:16], "big")
    if len(dado) < n or dado[n - 4 : n] != b"7777":
        raise ValueError("o campo veio cortado")
    e = _biblioteca()
    with _trava:
        try:
            h = e.codes_new_from_message(dado[:n])
            try:
                g = lambda chave: e.codes_get(h, chave)
                if g("gridType") != "regular_ll" or g("scanningMode") not in (0, 64):
                    raise ValueError("o campo veio em outra grade")
                sobe, forma = g("jScansPositively"), (g("Nj"), g("Ni"))
                v = np.array(e.codes_get_values(h), float).reshape(forma)
                if g("bitmapPresent"):
                    v[v == g("missingValue")] = np.nan
                return CampoGrib(
                    g("shortName"), g("units"), f"{g('dataDate')}{int(g('dataTime')) // 100:02d}", int(g("startStep")), int(g("endStep")),
                    (g("latitudeOfFirstGridPointInDegrees"), g("jDirectionIncrementInDegrees") * (1 if sobe else -1), forma[0],
                     g("longitudeOfFirstGridPointInDegrees"), g("iDirectionIncrementInDegrees"), forma[1]), v, int(g("level")))
            finally:
                e.codes_release(h)
        except e.CodesInternalError as erro:
            raise ValueError(f"o campo não abriu ({erro})") from erro
