"""Chuva observada do MERGE, do INPE, que junta satélite e pluviômetros, e o que o ECMWF tinha previsto para os mesmos dias.

O dia vai das 9h da véspera às 9h, em Brasília (12Z), e leva a data em que acaba. O arquivo dele sai por volta das 13h20 e é refeito antes da meia-noite.
Enquanto ele não sai, a central monta o MERGE+GFS: as 18 horas que o MERGE por hora já mediu, até as 3h, e as 6 que faltam, até as 9h, previstas pelo GFS
das 00Z. As horas de que ele precisa estão no ar perto das 7h30. As duas versões ficam guardadas, cada uma na sua pasta: vale o MERGE do dia e, na falta dele,
o montado. Os dias que têm as duas dizem quanto a da manhã costuma diferir.

Para conferir a previsão, cada período de N dias se compara com a rodada de N dias antes. As do GEFS a central guarda dia a dia (chuva.py). As do ECMWF pesam
0,5 MB por cenário e passo, sem média pronta, e delas vem só a soma de cada período dos mapas: dois passos, uns 54 MB. Quem faz essa conta é o robô do site;
a central de cada máquina baixa de lá o resultado (config.toml, [previsao] site).
"""
from __future__ import annotations

import io
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from .. import config, grib
from ..deposito import Relatorio, manifesto
from ..grades import FINA, para_diaria, para_grade
from ..rede import Cliente, NaoEncontrado
from . import chuva
from .modelos import ECMWF, chuva_gfs

BASE = "https://ftp.cptec.inpe.br/modelos/tempo/MERGE/GPM"
DO_DIA, DA_HORA = BASE + "/DAILY/{0:%Y/%m}/MERGE_CPTEC_{0:%Y%m%d}.grib2", BASE + "/HOURLY/{0:%Y/%m/%d}/MERGE_CPTEC_{0:%Y%m%d%H}.grib2"
PERIODOS = (1, 3, 7, 14)           # dias de cada mapa
DIAS, REVER = 45, 3                # dias buscados na primeira vez, e quantos dos últimos conferir de novo
MONTADOS = 14                      # dos últimos dias, quantos a central monta também, para medir a diferença
MANTER = 20                        # arquivos que ficam no disco, dos dias montados e das somas do ECMWF


# ---------------------------------------------------------------- o observado

def _nas_grades(c: grib.CampoGrib) -> dict[str, np.ndarray]:
    """O campo em duas grades: a das contas por bacia e uma mais fina, a do desenho."""
    mm = {"mm": para_diaria(c.v, c.grade), "fino": para_grade(c.v, c.grade, FINA)}
    if not all(np.isfinite(v).all() and v.min() > -0.1 and v.max() < 1000 for v in mm.values()):
        raise ValueError(f"a chuva de {c.rodada} veio incompleta ou não faz sentido")
    return mm


def _ler(dado: bytes, quando: str) -> dict[str, np.ndarray]:
    c = grib.abrir(dado)
    if (c.nome, c.unidade, c.rodada) != ("rdp", "kg m**-2", quando):
        raise ValueError(f"o MERGE mandou {c.nome} de {c.rodada}, em {c.unidade}")
    return _nas_grades(c)


def _guardar(fonte: str, dia: date, mm: dict[str, np.ndarray]) -> str:
    return chuva._salvar(fonte, dia, **{k: v.astype(np.float16) for k, v in mm.items()})


def _dia(cliente: Cliente, dia: date, antes: dict) -> tuple[str, dict] | None:
    """Guarda o MERGE do dia, se ele é novo ou mudou. None: igual ao que já está guardado."""
    url, tem = DO_DIA.format(dia), (chuva.pasta("merge") / f"{dia}.npz").exists()
    r = cliente.pedir(url, headers={"If-None-Match": antes["etag"]} if tem and antes.get("etag") else {})
    modificado = r.headers.get("Last-Modified")
    if r.status_code == 304 or (tem and modificado and modificado == antes.get("modificado")):
        return None
    return _guardar("merge", dia, _ler(r.content, f"{dia:%Y%m%d}12")), chuva._registro(url, etag=r.headers.get("ETag"), modificado=modificado)


def _montar(cliente: Cliente, nuvem: Cliente, dia: date) -> tuple[str, dict]:
    """O MERGE+GFS do dia. Primeiro a última hora medida: se ela não saiu, ainda não dá para montar."""
    fim = datetime(dia.year, dia.month, dia.day, 6)

    def medida(k: int) -> dict[str, np.ndarray]:
        h = fim - timedelta(hours=k)
        return _ler(cliente.pedir(DA_HORA.format(h)).content, f"{h:%Y%m%d%H}")

    partes = [medida(0), _nas_grades(chuva_gfs(nuvem, dia, 12))]
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        partes += ex.map(medida, range(1, 18))
    return _guardar("montada", dia, {k: sum(p[k] for p in partes) for k in partes[0]}), chuva._registro(DA_HORA.format(fim))


def atualizar(aviso=lambda _: None) -> Relatorio:
    """Os dias que faltam, os últimos, que o INPE refaz, e a montagem dos que ainda não a têm."""
    rel, cliente, nuvem, m = Relatorio("merge"), Cliente("merge"), Cliente("gefs"), manifesto()
    tem, montados, hoje = set(chuva.guardadas("merge")), set(chuva.guardadas("montada")), chuva._hoje()
    aviso("INPE: chuva observada do MERGE")
    ultimo = max(tem, default=hoje)
    quantos = max(DIAS, (hoje - ultimo).days + REVER)  # depois de meses desligada, o buraco se fecha
    fila = [d for k in range(quantos) if (d := hoje - timedelta(days=k)) not in tem or d > ultimo - timedelta(days=REVER)]
    rel.iguais = quantos - len(fila)
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        list(ex.map(lambda d: chuva._colher(rel, f"dia {d:%d/%m}", lambda: _dia(cliente, d, m.get(f"chuva_merge/{d}.npz", {}))), fila))
    for d in (hoje - timedelta(days=k) for k in range(MONTADOS)):
        if d in montados:
            rel.iguais += 1
        elif rel.bloqueio or chuva._colher(rel, f"MERGE+GFS de {d:%d/%m}", lambda: _montar(cliente, nuvem, d)) is None:
            break
    _podar("montada")
    return rel


def _podar(fonte: str) -> None:
    for velho in chuva.guardadas(fonte)[:-MANTER]:
        (chuva.pasta(fonte) / f"{velho}.npz").unlink()


def dias() -> list[date]:
    """Dias com chuva observada, publicados pelo INPE ou montados pela central."""
    return sorted({*chuva.guardadas("merge"), *chuva.guardadas("montada")})


def abrir(dia: date) -> dict:
    """mm [célula de DIARIA] e fino [célula de FINA] de um dia, e se ele ainda é o montado."""
    montado = not (chuva.pasta("merge") / f"{dia}.npz").exists()
    with np.load(chuva.pasta("montada" if montado else "merge") / f"{dia}.npz") as z:
        return {"mm": z["mm"].astype(float), "fino": z["fino"].astype(float), "montado": montado}


# ---------------------------------------------------------------- o que o ECMWF previa

def _somas(rodada: date) -> dict[str, np.ndarray]:
    a = chuva.pasta("ecmwf_somas") / f"{rodada}.npz"
    if not a.exists():
        return {}
    with np.load(a) as z:
        return {k: z[k] for k in z.files}


def somas_guardadas() -> list[Path]:
    """Um arquivo por rodada: o que o site publica para a versão local."""
    return [chuva.pasta("ecmwf_somas") / f"{r}.npz" for r in chuva.guardadas("ecmwf_somas")]


def soma_ecmwf(rodada: date, n: int) -> np.ndarray | None:
    """Chuva que a rodada previu para os `n` dias seguintes a ela, média dos cenários, em mm por célula de DIARIA."""
    v = _somas(rodada).get(f"dias{n}")
    return None if v is None else v.astype(float)


def _ja_guardada(rodada: date, n: int) -> np.ndarray | None:
    """A rodada guardada para a página de 15 dias traz a soma dos 14 dias e, quando o período acaba em uma sexta-feira, a dele."""
    a = chuva.pasta("ecmwf") / f"{rodada}.npz"
    if not a.exists():
        return None
    with np.load(a) as z:
        limites = z["dias"].tolist()
        return z["media"][: limites.index(n)].sum(axis=0, dtype=np.float32) if n in limites else None


def _calculada(cliente: Cliente, rodada: date, n: int) -> tuple[np.ndarray, str]:
    """Do fim para o começo: sem o último passo, não adianta baixar o primeiro."""
    fim, inicio = (chuva._acumulado_ecmwf(cliente, ECMWF[0], rodada, hora).mean(axis=0) for hora in (12 + 24 * n, 12))
    return np.clip(fim - inicio, 0, None), f"{ECMWF[0]}/{rodada:%Y%m%d}/"


def _do_site(cliente: Cliente, site: str, rodada: date, n: int) -> tuple[np.ndarray, str]:
    url = f"{site.rstrip('/')}/dados/pronto/chuva_ecmwf/{rodada}.npz"
    with np.load(io.BytesIO(cliente.pedir(url).content)) as z:
        if f"dias{n}" not in z.files:
            raise NaoEncontrado(f"o site ainda não tem a soma de {n} dias da rodada de {rodada:%d/%m}")
        v = z[f"dias{n}"]
    if v.shape != (8811,) or not np.isfinite(v).all():
        raise ValueError("o site traz a chuva do ECMWF em outra grade: atualize o código da versão local")
    return v, url


def ecmwf(aviso=lambda _: None) -> Relatorio:
    """As somas que os mapas do último dia observado pedem. No robô do site, faz a conta; nas outras máquinas, baixa de lá."""
    rel, tem, p = Relatorio("ecmwf"), dias(), config.CFG["previsao"]
    if not p["ecmwf"] or not tem:
        return rel
    site = p.get("site") if os.environ.get("GITHUB_ACTIONS") != "true" else None
    cliente = Cliente("monitor" if site else "ecmwf_nuvem")

    def buscar(rodada: date, n: int) -> tuple[str, dict]:
        mm, url = _ja_guardada(rodada, n), f"{ECMWF[0]}/{rodada:%Y%m%d}/"
        if mm is None:
            mm, url = _do_site(cliente, site, rodada, n) if site else _calculada(cliente, rodada, n)
        return chuva._salvar("ecmwf_somas", rodada, **_somas(rodada) | {f"dias{n}": mm.astype(np.float16)}), chuva._registro(url)

    for n in PERIODOS:
        rodada = tem[-1] - timedelta(days=n)
        if soma_ecmwf(rodada, n) is not None:
            rel.iguais += 1
            continue
        aviso(f"ECMWF, chuva de {n} {'dia' if n == 1 else 'dias'} da rodada de {rodada:%d/%m}")
        if chuva._colher(rel, f"soma de {n} {'dia' if n == 1 else 'dias'}, rodada de {rodada:%d/%m}", lambda: buscar(rodada, n)) is None:
            break
    _podar("ecmwf_somas")
    return rel
