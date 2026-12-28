"""O vento das rodadas das 00Z nas regiões dos parques eólicos, para a conta que o leva à geração prevista (central/vento.py).

De cada rodada fica só o que a conta usa: em cada região, de 6 em 6 horas, a velocidade média e o que uma curva de aerogerador tiraria dela.
São uns 3 kB, contra 120 MB de campos baixados.

GEFS (NOAA): média dos 31 membros, vento a 10 m, em 0,5°. ECMWF: a rodada de um cenário só, vento a 100 m, em 0,25°.
A rodada nova vem inteira. Das anteriores, que só acertam o nível da conta, basta o dia seguinte a cada uma.
Quem baixa os campos é o robô do site; a central de cada máquina pega de lá o resultado (config.toml, [previsao] site).
"""
from __future__ import annotations

import io
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .. import config
from .. import vento as conta
from ..deposito import Relatorio
from ..rede import Cliente
from . import chuva
from .modelos import ECMWF, GEFS, campo_ecmwf, campos_gefs, indice_ecmwf, salvar

INTEIRAS = 2                       # as rodadas mais novas, que se buscam até o último passo; a página compara as duas
MANTER = 45                        # rodadas de cada modelo que ficam no disco
_CLIENTE = {"gefs": "gefs", "ecmwf": "ecmwf_nuvem"}


def pasta(modelo: str) -> Path:
    return config.BRUTO / f"vento_{modelo}"


def arquivo(modelo: str) -> Path:
    return pasta(modelo) / "rodadas.npz"


def _ler(origem, modelo: str) -> dict[date, np.ndarray] | None:
    """rodada -> [passo, região, curva e velocidade]. None: foi feito com outros parques."""
    with np.load(origem) as z:
        return {date.fromisoformat(r): x for r, x in zip(z["rodadas"].tolist(), z["x"])} if str(z["quais"]) == conta.assinatura(modelo) else None


def rodadas(modelo: str) -> dict[date, np.ndarray]:
    return (_ler(arquivo(modelo), modelo) or {}) if arquivo(modelo).exists() else {}


def guardadas(modelo: str) -> list[date]:
    return sorted(rodadas(modelo))


def _gravar(modelo: str, tem: dict[date, np.ndarray]) -> str:
    ficam = sorted(tem)[-MANTER:]
    return salvar(pasta(modelo), arquivo(modelo).stem, rodadas=np.array([f"{r}" for r in ficam]), x=np.stack([tem[r] for r in ficam]).astype(np.float32), quais=conta.assinatura(modelo))


# ---------------------------------------------------------------- os campos

def componentes(cliente: Cliente, modelo: str, rodada: date, hora: int) -> list:
    """Os dois campos do vento, para leste e para norte, em m/s."""
    if modelo == "gefs":
        return campos_gefs(cliente, rodada, hora, ("UGRD", "VGRD"), "10 m above ground", f"{hora} hour fcst" if hora else "anl", hora, "m s**-1")
    onde = indice_ecmwf(cliente, ECMWF[0], rodada, hora, ("100u", "100v"))
    return [campo_ecmwf(cliente, onde[n], rodada, hora, n, hora, "m s**-1") for n in ("100u", "100v")]


def _passo(cliente: Cliente, modelo: str, rodada: date, hora: int) -> np.ndarray:
    """[região, curva e velocidade]"""
    lat, lon = conta.abrir()[f"celula_{modelo}"].T
    u, v = (c.v[np.rint((lat - c.grade[0]) / c.grade[1]).astype(int), np.rint(((lon - c.grade[3]) % 360) / c.grade[4]).astype(int) % c.grade[5]]
            for c in componentes(cliente, modelo, rodada, hora))
    x = conta.nas_regioes(modelo, u, v)
    if not (np.isfinite(x).all() and x[:, 1].max() < 40):
        raise ValueError("o vento previsto não faz sentido")
    return x


def _rodada(cliente: Cliente, modelo: str, rodada: date, inteira: bool) -> np.ndarray:
    passos = range(conta.PASSOS) if inteira else range(4, 9)
    x = np.full((conta.PASSOS, len(conta.REGIOES), 2), np.nan)
    x[passos[-1]] = _passo(cliente, modelo, rodada, 6 * passos[-1])  # primeiro o último: se ele não saiu, a rodada ainda está sendo feita
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        for i, v in zip(passos[:-1], ex.map(lambda i: _passo(cliente, modelo, rodada, 6 * i), passos[:-1])):
            x[i] = v
    return x


# ---------------------------------------------------------------- as duas atualizações

def _das_fontes(modelo: str, aviso) -> Relatorio:
    rel, cliente, hoje = Relatorio(modelo), Cliente(_CLIENTE[modelo]), chuva._hoje()
    for k in range(conta.NIVEL + 1):
        rodada, tem = hoje - timedelta(days=k), rodadas(modelo)
        if rodada in tem:
            rel.iguais += 1
            continue
        aviso(f"{modelo.upper()}, vento da rodada de {rodada:%d/%m}")
        origem = f"{GEFS}/gefs.{rodada:%Y%m%d}/" if modelo == "gefs" else f"{ECMWF[0]}/{rodada:%Y%m%d}/"
        if chuva._colher(rel, f"vento, rodada de {rodada:%d/%m}", lambda: (_gravar(modelo, tem | {rodada: _rodada(cliente, modelo, rodada, k < INTEIRAS)}), chuva._registro(origem))) is None:
            break
    rel.novos = list(dict.fromkeys(rel.novos))  # o arquivo é um só
    return rel


def _do_site(modelo: str, site: str) -> Relatorio:
    rel, url = Relatorio(modelo), f"{site.rstrip('/')}/dados/pronto/vento_{modelo}.npz"

    def buscar():
        novas = _ler(io.BytesIO(Cliente("monitor").pedir(url).content), modelo)  # outra página do GitHub, com o mesmo trato
        if novas is None:
            raise ValueError("o site traz o vento de outros parques: atualize o código da versão local")
        return (_gravar(modelo, novas), chuva._registro(url)) if sorted(novas) != guardadas(modelo) else None

    chuva._colher(rel, "vento previsto", buscar)
    return rel


def atualizar(modelo: str, aviso=lambda _: None) -> Relatorio:
    """No robô do site, as rodadas que faltam, da mais nova para a mais velha. Nas outras máquinas, o arquivo que ele publica."""
    p = config.CFG["previsao"]
    if modelo == "ecmwf" and not p["ecmwf"]:
        return Relatorio(modelo)
    return _do_site(modelo, p["site"]) if p["site"] and os.environ.get("GITHUB_ACTIONS") != "true" else _das_fontes(modelo, aviso)
