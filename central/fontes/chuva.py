"""Chuva por dia, prevista e observada (GEFS, ECMWF e a análise da NOAA), e a de cada mês (CHIRPS).

Tudo passa para a mesma grade de 0,5° (grades.DIARIA). Por dia, vale o do pluviômetro: das 9h da véspera às 9h do dia, em Brasília (12Z).
Assim a previsão, o observado e a média se comparam dia a dia. Só entram as rodadas das 00Z, que ficam completas antes das 6h.

GEFS (NOAA): média dos 31 membros, em blocos de 6 horas. De cada arquivo vem só o pedaço da chuva, achado pelo índice.
ECMWF: 50 cenários, em metros, acumulados desde o início da rodada. São pesados (0,5 MB por cenário e passo, sem média pronta), então a
central busca só os passos em que uma semana operativa começa ou termina.
Observado: CPC Unified Gauge, a análise de pluviômetros da NOAA, um arquivo por dia, refeito por uns dois dias.
CHIRPS v3 (Universidade da Califórnia em Santa Bárbara): os meses depois do histórico que acompanha a central (chuva_mensal.py).
"""
from __future__ import annotations

import io
import json
import os
import tarfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from .. import chuva_mensal, config, grib
from ..deposito import Relatorio, anotar, manifesto
from ..grades import media_bacias, para_diaria
from ..rede import AcessoBloqueado, Cliente, FalhaRede, NaoEncontrado, trocar

GEFS = "https://noaa-gefs-pds.s3.amazonaws.com"
ECMWF = ("https://storage.googleapis.com/ecmwf-open-data", "https://data.ecmwf.int/forecasts")  # o espelho responde mais rápido que a origem
CPC = "https://ftp.cpc.ncep.noaa.gov/precip/CPC_UNI_PRCP/GAUGE_GLB/RT"
CHIRPS = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0"
DEFINITIVO, PRELIMINAR = CHIRPS + "/monthly/latam/bils/chirps-v3.0.{:%Y%m}.tar.gz", CHIRPS + "/prelim/monthly/global/tifs/chirps-v3.0.{:%Y.%m}.tif"

DIAS_GEFS, DIAS_ECMWF = 15, 14     # dias inteiros de pluviômetro que cabem em cada rodada
RODADAS = 4                        # na primeira vez, e depois de dias desligada: quantas rodadas do GEFS buscar
OBSERVADOS, REVER = 45, 3          # dias de chuva observada na primeira vez, e quantos dos últimos conferir de novo
_CPC_GRADE = (-36.25, 0.5, 90, 0.25, 0.5, 720)  # as linhas do arquivo que cobrem o Brasil
_CPC_INICIO, _CPC_BYTES = 107 * 720 * 4, 90 * 720 * 4
_LATINA, _MUNDO = (34.975, -0.05, 1900, 240.025, 0.05, 1720), (59.975, -0.05, 2400, -179.975, 0.05, 7200)  # do CHIRPS: o definitivo e o preliminar


def pasta(fonte: str) -> Path:
    return config.BRUTO / f"chuva_{fonte}"


def guardadas(fonte: str) -> list[date]:
    """Datas já guardadas: das rodadas ou dos dias observados."""
    return sorted(date.fromisoformat(a.stem) for a in pasta(fonte).glob("????-??-??.npz"))


def _salvar(fonte: str, dia: date | str, **campos) -> str:
    destino = pasta(fonte) / f"{dia}.npz"
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(f"{destino.name}.{os.getpid()}.parte")
    with parcial.open("wb") as f:
        np.savez_compressed(f, **campos)
    trocar(parcial, destino)
    return f"{destino.parent.name}/{destino.name}"


def _hoje() -> date:
    return datetime.now(timezone.utc).date()


def _registro(url: str, **outros) -> dict:
    agora = datetime.now().isoformat(timespec="seconds")
    return {"url": url, "conferido": agora, "baixado": agora, **outros}


def fins_de_semana_operativa(rodada: date, dias: int = DIAS_ECMWF) -> list[int]:
    """Dias da rodada (1 é o seguinte a ela) em que uma semana operativa, de sábado a sexta, termina; o último dia sempre entra."""
    return [n for n in range(1, dias + 1) if n == dias or (rodada + timedelta(days=n)).weekday() == 4]


# ---------------------------------------------------------------- GEFS

def _passo_gefs(cliente: Cliente, rodada: date, hora: int) -> np.ndarray:
    """Chuva das 6 horas que terminam em `hora`, em mm."""
    base = f"{GEFS}/gefs.{rodada:%Y%m%d}/00/atmos/pgrb2ap5/geavg.t00z.pgrb2a.0p50.f{hora:03d}"
    linhas = [l.split(":") for l in cliente.pedir(f"{base}.idx").text.splitlines()]
    k = next((i for i, l in enumerate(linhas) if l[3:6] == ["APCP", "surface", f"{hora - 6}-{hora} hour acc fcst"]), None)
    if k is None or k + 1 == len(linhas):
        raise ValueError(f"o índice do GEFS não traz a chuva do passo {hora}")
    ini = int(linhas[k][1])
    c = grib.abrir(cliente.trecho(base, ini, int(linhas[k + 1][1]) - ini))
    if (c.rodada, c.de, c.ate, c.unidade) != (f"{rodada:%Y%m%d}00", hora - 6, hora, "kg m**-2"):
        raise ValueError(f"o GEFS mandou {c.nome} de {c.de} a {c.ate} h da rodada {c.rodada}, em {c.unidade}")
    return para_diaria(c.v, c.grade)


def rodada_gefs(cliente: Cliente, rodada: date) -> dict[str, np.ndarray]:
    """mm [dia, célula] de uma rodada, nova ou antiga: a NOAA guarda todas desde setembro de 2020."""
    horas = [12 + 6 * k for k in range(1, 4 * DIAS_GEFS + 1)]
    # O último passo primeiro: se ele não saiu, a rodada ainda está sendo feita.
    ultimo = _passo_gefs(cliente, rodada, horas[-1])
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        blocos = np.array([*ex.map(lambda h: _passo_gefs(cliente, rodada, h), horas[:-1]), ultimo])
    return {"mm": blocos.reshape(DIAS_GEFS, 4, -1).sum(axis=1).astype(np.float16)}


# ---------------------------------------------------------------- ECMWF

def _acumulado_ecmwf(cliente: Cliente, base: str, rodada: date, hora: int, andou) -> np.ndarray:
    """[cenário, célula]: chuva desde o início da rodada até `hora`, em mm."""
    nome = f"{base}/{rodada:%Y%m%d}/00z/ifs/0p25/enfo/{rodada:%Y%m%d}000000-{hora}h-enfo-ef"
    itens = [i for l in cliente.pedir(f"{nome}.index").text.splitlines() if (i := json.loads(l))["param"] == "tp"]
    if len({i.get("number") for i in itens}) < 40:
        raise ValueError(f"o índice do ECMWF traz {len(itens)} cenários de chuva no passo {hora}")
    campos = []
    for i in sorted(itens, key=lambda i: int(i.get("number", 0))):
        c = grib.abrir(cliente.trecho(f"{nome}.grib2", i["_offset"], i["_length"]))
        if (c.nome, c.rodada, c.de, c.ate, c.unidade) != ("tp", f"{rodada:%Y%m%d}00", 0, hora, "m"):
            raise ValueError(f"o ECMWF mandou {c.nome} de {c.de} a {c.ate} h da rodada {c.rodada}, em {c.unidade}")
        campos.append(1000 * para_diaria(c.v, c.grade))
        andou()
    return np.array(campos)


def _rodada_ecmwf(cliente: Cliente, base: str, rodada: date, aviso) -> str:
    dias = [0, *fins_de_semana_operativa(rodada)]
    feitos = [0]

    def andou():
        feitos[0] += 1
        if feitos[0] % 25 == 0:
            aviso(f"ECMWF, rodada de {rodada:%d/%m}: {feitos[0]} de {50 * len(dias)} campos")

    # De trás para a frente: se o último passo não saiu, a rodada ainda está sendo feita.
    acumulado = np.array([_acumulado_ecmwf(cliente, base, rodada, 12 + 24 * n, andou) for n in reversed(dias)][::-1])
    janelas = np.clip(np.diff(acumulado, axis=0), 0, None)  # [janela, cenário, célula]; o arredondamento do arquivo dá -0,01
    return _salvar("ecmwf", rodada, dias=np.array(dias), cenarios=media_bacias(janelas).astype(np.float32),
                   media=janelas.mean(axis=1).astype(np.float16))


# ---------------------------------------------------------------- observado

def _dia_observado(cliente: Cliente, dia: date, antes: dict) -> tuple[str, dict] | None:
    """Guarda o dia, se ele é novo ou mudou. None: igual ao que já está guardado."""
    url = f"{CPC}/{dia:%Y}/PRCP_CU_GAUGE_V1.0GLB_0.50deg.lnx.{dia:%Y%m%d}.RT"
    nome = f"chuva_observada/{dia}.npz"
    tem = (config.BRUTO / nome).exists()
    cab = {"Range": f"bytes={_CPC_INICIO}-{_CPC_INICIO + _CPC_BYTES - 1}"}
    if tem and antes.get("etag"):
        cab["If-None-Match"] = antes["etag"]
    r = cliente.pedir(url, headers=cab)
    modificado = r.headers.get("Last-Modified")
    if r.status_code == 304 or (tem and modificado and modificado == antes.get("modificado")):
        return None
    if r.status_code != 206 or len(r.content) != _CPC_BYTES:
        raise FalhaRede(f"a chuva observada de {dia:%d/%m} veio incompleta")
    v = np.frombuffer(r.content, "<f4").reshape(_CPC_GRADE[2], _CPC_GRADE[5]).astype(float)
    v = np.where(v < 0, np.nan, v / 10)  # décimos de mm; -999 é falta
    if np.isnan(v).all() or np.nanmax(v) > 1000:
        raise ValueError(f"a chuva observada de {dia:%d/%m} não faz sentido")
    _salvar("observada", dia, mm=para_diaria(v, _CPC_GRADE).astype(np.float16))
    return nome, _registro(url, etag=r.headers.get("ETag"), modificado=modificado)


# ---------------------------------------------------------------- a chuva de cada mês

def ler_chirps(dado: bytes, grade: tuple) -> np.ndarray:
    """Chuva do mês em cada célula, em mm. O definitivo é um .tar.gz com a matriz crua; o preliminar, uma imagem TIFF."""
    if dado[:2] == b"\x1f\x8b":
        with tarfile.open(fileobj=io.BytesIO(dado)) as t:
            v = np.frombuffer(t.extractfile(next(m for m in t.getmembers() if m.name.endswith(".bil"))).read(), "<f4")
    else:
        v = np.asarray(Image.open(io.BytesIO(dado)))
    v = v.reshape(grade[2], grade[5])
    mm = para_diaria(np.where(v < 0, np.nan, v), grade)  # -9999 no mar
    if not np.isfinite(media_bacias(mm)).all() or np.nanmax(mm) > 5000:
        raise ValueError("a chuva do mês não faz sentido")
    return mm


def _mes(cliente: Cliente, mes: pd.Timestamp, antes: dict) -> tuple[str, dict] | None:
    """Guarda o dado definitivo do mês ou, enquanto ele não sai, o preliminar. None: nada mudou."""
    nome, definitivo = f"chuva_mensal/{mes:%Y-%m}.npz", DEFINITIVO.format(mes)
    tem = (config.BRUTO / nome).exists()
    try:
        r = cliente.pedir(url := definitivo, headers={"If-None-Match": antes["etag"]} if tem and antes.get("url") == definitivo and antes.get("etag") else {})
    except NaoEncontrado:
        if tem:
            return None
        r = cliente.pedir(url := PRELIMINAR.format(mes))
    if r.status_code == 304:
        anotar({nome: antes | {"conferido": datetime.now().isoformat(timespec="seconds")}})
        return None
    mm = ler_chirps(r.content, _LATINA if url == definitivo else _MUNDO)
    _salvar("mensal", f"{mes:%Y-%m}", mm=mm.astype(np.float32), definitivo=url == definitivo)
    return nome, _registro(url, etag=r.headers.get("ETag"), modificado=r.headers.get("Last-Modified"))


# ---------------------------------------------------------------- as quatro atualizações

def _colher(rel: Relatorio, chave: str, faz) -> bool | None:
    """Roda um passo e anota no relatório. Verdadeiro: guardou dado novo. None: não adianta seguir para o próximo."""
    try:
        if feito := faz():
            nome, registro = feito
            anotar({nome: registro})
            rel.novos.append(nome)
            return True
        rel.iguais += 1
    except NaoEncontrado:
        rel.iguais += 1  # ainda não saiu
    except (AcessoBloqueado, grib.SemLeitor) as e:
        rel.bloqueio = str(e) if isinstance(e, AcessoBloqueado) else None
        rel.falhas.append((chave, str(e)))
        return None
    except (FalhaRede, ValueError, KeyError, OSError) as e:
        rel.falhas.append((chave, (str(e) if isinstance(e, (FalhaRede, ValueError)) else f"{type(e).__name__}: {e}")[:300]))
    return False


def gefs(aviso=lambda _: None) -> Relatorio:
    """As rodadas das 00Z que faltam entre as mais recentes, da mais nova para a mais velha."""
    rel, cliente, tem = Relatorio("gefs"), Cliente("gefs"), set(guardadas("gefs"))
    for rodada in (_hoje() - timedelta(days=k) for k in range(RODADAS)):
        if rodada in tem:
            rel.iguais += 1
            continue
        aviso(f"GEFS, rodada de {rodada:%d/%m}")
        if _colher(rel, f"rodada de {rodada:%d/%m}", lambda: (_salvar("gefs", rodada, **rodada_gefs(cliente, rodada)), _registro(f"{GEFS}/gefs.{rodada:%Y%m%d}/"))) is None:
            break
    return rel


def ecmwf(aviso=lambda _: None) -> Relatorio:
    """A rodada mais nova das 00Z. Na primeira vez, também a da véspera, para já mostrar o que mudou."""
    rel, tem = Relatorio("ecmwf"), guardadas("ecmwf")
    if not config.CFG["previsao"]["ecmwf"]:
        return rel
    cliente, faltam = Cliente("ecmwf"), 1 if tem else 2

    def buscar(rodada: date) -> tuple[str, dict]:
        for base in ECMWF:
            try:
                return _rodada_ecmwf(cliente, base, rodada, aviso), _registro(f"{base}/{rodada:%Y%m%d}/")
            except (NaoEncontrado, AcessoBloqueado):
                raise
            except FalhaRede as e:
                erro = e
        raise erro

    for rodada in (_hoje() - timedelta(days=k) for k in range(3)):
        if tem and rodada <= tem[-1]:
            rel.iguais += 1
            break
        aviso(f"ECMWF, rodada de {rodada:%d/%m}")
        novo = _colher(rel, f"rodada de {rodada:%d/%m}", lambda: buscar(rodada))
        if novo is None or not (faltam := faltam - novo):
            break
    return rel


def observada(aviso=lambda _: None) -> Relatorio:
    """Os dias que faltam e os últimos, que a NOAA refaz quando chegam mais postos."""
    rel, cliente, m = Relatorio("cpc"), Cliente("cpc"), manifesto()
    tem, hoje = set(guardadas("observada")), _hoje()
    aviso("NOAA: chuva observada")
    ultimo = max(tem, default=hoje)
    quantos = max(OBSERVADOS, (hoje - ultimo).days + REVER)  # depois de meses desligada, o buraco se fecha
    fila = [d for k in range(1, quantos + 1) if (d := hoje - timedelta(days=k)) not in tem or d > ultimo - timedelta(days=REVER)]
    rel.iguais = quantos - len(fila)
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        list(ex.map(lambda d: _colher(rel, f"dia {d:%d/%m}", lambda: _dia_observado(cliente, d, m.get(f"chuva_observada/{d}.npz", {}))), fila))
    return rel


def mensal(aviso=lambda _: None) -> Relatorio:
    """Os meses depois do histórico. O definitivo já guardado se confere de tempos em tempos, porque a universidade revê os últimos."""
    rel, cliente, m = Relatorio("chirps"), Cliente("chirps"), manifesto()
    aviso("CHIRPS: chuva de cada mês")
    meses = pd.period_range(chuva_mensal.fim_do_historico() + 1, pd.Period(_hoje(), "M") - 1, freq="M").to_timestamp()
    revisar, agora = timedelta(days=float(config.CFG["atualizacao"]["revisar_historico_dias"])), datetime.now()

    def precisa(mes: pd.Timestamp) -> bool:
        nome = f"chuva_mensal/{mes:%Y-%m}.npz"
        antes = m.get(nome, {})
        return not (config.BRUTO / nome).exists() or antes.get("url") != DEFINITIVO.format(mes) or agora - datetime.fromisoformat(antes["conferido"]) > revisar

    fila = [mes for mes in meses if precisa(mes)]
    rel.iguais = len(meses) - len(fila)
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        list(ex.map(lambda mes: _colher(rel, f"mês {mes:%m/%Y}", lambda: _mes(cliente, mes, m.get(f"chuva_mensal/{mes:%Y-%m}.npz", {}))), fila))
    return rel
