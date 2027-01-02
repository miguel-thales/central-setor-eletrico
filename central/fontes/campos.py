"""Os campos meteorológicos das rodadas das 00Z sobre a América do Sul, para achar os sistemas do tempo e a chuva que cada um traz (central/sinotica.py).

Vento a 250 e a 850 hPa, altura e sobe e desce do ar a 500, temperatura e umidade a 850 e pressão, no começo da rodada e de 6 em 6 horas até o 14º dia de chuva; e a
chuva de cada 6 horas. GFS (NOAA), em 1°, com a chuva em 0,5°: uns 55 MB por rodada. ECMWF, a rodada de um cenário só, em 0,25°: uns 350 MB.
De cada rodada fica o recorte da área, em células de 1° e de 0,5°, com uns 5,5 MB. Uma por dia, porque a página mostra a mais nova.
Quem baixa os campos é o robô do site; a central de cada máquina pega de lá o recorte (config.toml, [previsao] site).
"""
from __future__ import annotations

import io
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .. import config
from ..deposito import Relatorio
from ..grades import para_grade
from ..rede import Cliente
from ..sinotica import BRUTA, DIAS, GRADE, NOMES, PASSOS
from . import chuva
from .modelos import ECMWF, GFS, campo_ecmwf, campos_gfs, chuva_gfs, datas, indice_ecmwf, salvar

MODELOS = {"gfs": "gefs", "ecmwf": "ecmwf"}  # e de que fonte da central cada um é
MANTER = 2                         # rodadas de cada modelo que ficam no disco
RECUO = 2                          # se a de hoje ainda não saiu, vale a de ontem
# Como cada campo se chama e em que unidade vem em cada modelo, na ordem de NOMES.
_GFS = [("UGRD", "250 mb", "m s**-1"), ("VGRD", "250 mb", "m s**-1"), ("HGT", "500 mb", "gpm"), ("UGRD", "850 mb", "m s**-1"), ("VGRD", "850 mb", "m s**-1"),
        ("TMP", "850 mb", "K"), ("RH", "850 mb", "%"), ("PRMSL", "mean sea level", "Pa"), ("PRES", "surface", "Pa"), ("VVEL", "500 mb", "Pa s**-1")]
_ECMWF = [("250u", "m s**-1"), ("250v", "m s**-1"), ("500gh", "gpm"), ("850u", "m s**-1"), ("850v", "m s**-1"), ("850t", "K"), ("850r", "%"), ("msl", "Pa"), ("sp", "Pa"), ("500w", "Pa s**-1")]
# Para as unidades de sinotica.NOMES: o que se soma e por quanto se multiplica. E quanto vale um passo do inteiro em que cada campo é guardado.
_CONVERTE = {"t850": (-273.15, 1), "msl": (0, 0.01), "sp": (0, 0.01), "w500": (0, 36)}  # 1 Pa/s são 36 hPa por hora
_PASSO = {"u250": 0.1, "v250": 0.1, "z500": 1, "u850": 0.05, "v850": 0.05, "t850": 0.05, "rh850": 0.5, "msl": 0.05, "sp": 0.5, "w500": 0.1}
_PASSO_CHUVA = 0.05                # mm
_FAIXA = {"u250": (-130, 130), "v250": (-130, 130), "z500": (4500, 6100), "u850": (-80, 80), "v850": (-80, 80), "t850": (-45, 50), "rh850": (-1, 130), "msl": (920, 1070), "sp": (450, 1070), "w500": (-3000, 3000)}  # um temporal isolado passa de 1.000 hPa por hora em uma célula do GFS


def pasta(modelo: str) -> Path:
    return config.BRUTO / f"campos_{modelo}"


def guardadas(modelo: str) -> list[date]:
    return datas(pasta(modelo))


def completa(modelo: str, rodada: date) -> bool:
    """Se a rodada guardada traz todos os NOMES. A que é de antes de a central pedir mais um campo não serve: baixa-se de novo."""
    with np.load(pasta(modelo) / f"{rodada}.npz") as z:
        return len(z["campos"]) == len(NOMES)


def abrir(modelo: str, rodada: date) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Os NOMES, [passo, BRUTA], e a chuva de cada 6 horas, [4 * DIAS, GRADE], em mm."""
    with np.load(pasta(modelo) / f"{rodada}.npz") as z:
        return {n: v * _PASSO[n] for n, v in zip(NOMES, z["campos"].astype(np.float32))}, z["chuva"] * _PASSO_CHUVA


# ---------------------------------------------------------------- os campos

def _passo(cliente: Cliente, modelo: str, rodada: date, hora: int) -> tuple[np.ndarray, np.ndarray | None]:
    """[campo, BRUTA] e a chuva em GRADE, em mm: no GFS, a das 6 horas que terminam em `hora`; no ECMWF, a que se acumulou desde o começo da rodada."""
    if modelo == "gfs":
        campos = campos_gfs(cliente, rodada, hora, _GFS)
        mm = chuva_gfs(cliente, rodada, hora, "pgrb2full.0p50") if hora > PASSOS[1] else None
    else:
        onde = indice_ecmwf(cliente, ECMWF[0], rodada, hora, tuple(n for n, _ in _ECMWF) + (("tp",) if hora else ()))
        campos = [campo_ecmwf(cliente, onde[n], rodada, hora, n, hora, unidade) for n, unidade in _ECMWF]
        mm = campo_ecmwf(cliente, onde["tp"], rodada, hora, "tp", 0, "m") if hora else None
    x = np.empty((len(NOMES), BRUTA[2], BRUTA[5]))
    for k, (n, c) in enumerate(zip(NOMES, campos)):
        soma, vezes = _CONVERTE.get(n, (0, 1))
        x[k] = (para_grade(c.v, c.grade, BRUTA).reshape(x[k].shape) + soma) * vezes
        if not (_FAIXA[n][0] < x[k].min() and x[k].max() < _FAIXA[n][1]):  # com falta no meio, também não passa
            raise ValueError(f"{n} do {modelo.upper()} não faz sentido no passo {hora}")
    return x, None if mm is None else para_grade(mm.v, mm.grade, GRADE).reshape(GRADE[2], GRADE[5]) * (1000 if modelo == "ecmwf" else 1)


def _rodada(cliente: Cliente, modelo: str, rodada: date, aviso) -> tuple[str, dict]:
    ultimo = _passo(cliente, modelo, rodada, PASSOS[-1])  # primeiro o último: se ele não saiu, a rodada ainda está sendo feita
    feitos = []
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        for p in ex.map(lambda h: _passo(cliente, modelo, rodada, h), PASSOS[:-1]):
            feitos.append(p)
            if len(feitos) % 15 == 0:
                aviso(f"{modelo.upper()}, campos da rodada de {rodada:%d/%m}: {len(feitos)} de {len(PASSOS)} horários")
    feitos.append(ultimo)
    mm = np.array([p for _, p in feitos if p is not None])
    if modelo == "ecmwf":
        mm = np.diff(mm, axis=0)
    mm = np.clip(mm, 0, None)  # o arredondamento do arquivo dá -0,01
    if mm.shape[0] != 4 * DIAS or not np.isfinite(mm).all() or mm.max() > 1000:
        raise ValueError(f"a chuva do {modelo.upper()} não faz sentido")
    escala = np.array([_PASSO[n] for n in NOMES])[:, None, None]
    return (salvar(pasta(modelo), rodada, campos=np.rint(np.stack([x / escala for x, _ in feitos], axis=1)).astype(np.int16), chuva=np.rint(mm / _PASSO_CHUVA).astype(np.int16)),
            chuva._registro(f"{GFS}/gfs.{rodada:%Y%m%d}/" if modelo == "gfs" else f"{ECMWF[0]}/{rodada:%Y%m%d}/"))


def _do_site(cliente: Cliente, site: str, modelo: str, rodada: date) -> tuple[str, dict]:
    url = f"{site.rstrip('/')}/dados/pronto/campos_{modelo}/{rodada}.npz"
    with np.load(io.BytesIO(cliente.pedir(url).content)) as z:
        campos = {k: z[k] for k in ("campos", "chuva")}
    if campos["campos"].shape != (len(NOMES), len(PASSOS), BRUTA[2], BRUTA[5]) or campos["chuva"].shape != (4 * DIAS, GRADE[2], GRADE[5]):
        raise ValueError("o site traz os campos em outra grade: atualize o código da versão local")
    return salvar(pasta(modelo), rodada, **campos), chuva._registro(url)


def atualizar(modelo: str, aviso=lambda _: None) -> Relatorio:
    """A rodada mais nova. No robô do site, os campos vêm das fontes; nas outras máquinas, de lá, já recortados."""
    rel, p = Relatorio(MODELOS[modelo]), config.CFG["previsao"]
    if modelo == "ecmwf" and not p["ecmwf"]:
        return rel
    site = p["site"] if os.environ.get("GITHUB_ACTIONS") != "true" else None
    cliente = Cliente("monitor" if site else "ecmwf_nuvem" if modelo == "ecmwf" else "gefs")
    for rodada in (chuva._hoje() - timedelta(days=k) for k in range(RECUO)):
        if rodada in guardadas(modelo) and completa(modelo, rodada):
            rel.iguais += 1
            break
        aviso(f"{modelo.upper()}, campos da rodada de {rodada:%d/%m}")
        if chuva._colher(rel, f"campos, rodada de {rodada:%d/%m}", lambda: _do_site(cliente, site, modelo, rodada) if site else _rodada(cliente, modelo, rodada, aviso)) is not False:
            break
    for velha in guardadas(modelo)[:-MANTER]:
        (pasta(modelo) / f"{velha}.npz").unlink()
    return rel
