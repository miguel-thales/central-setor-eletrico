"""Servidor falso das previsões de chuva, temperatura, vento e campos meteorológicos e da chuva observada, com arquivos nos formatos de verdade, e um histórico mensal de mentira."""
import io
import json
import tarfile
from dataclasses import replace
from datetime import date, datetime

import numpy as np
import pandas as pd
import requests
from PIL import Image

from central import chuva_mensal, grades, rede
from central.fontes import chuva, merge
from central.fontes.modelos import GFS
from tempo_falso import CALMO

GRADE = (10.0, -0.5, 101, 275.0, 0.5, 111)  # um pedaço do mundo que cobre o Brasil, do norte para o sul, como vem das fontes
LARGA = (20.0, -2.0, 42, 250.0, 2.0, 53)     # e um que cobre a América do Sul com folga, para os campos meteorológicos
N = grades.DIARIA[2] * grades.DIARIA[5]


def grib(mm, unidade: str, rodada: date, de: int, ate: int, grade: tuple = GRADE) -> bytes:
    """Um campo de chuva. `mm`: um número ou uma matriz [latitude, longitude] em `grade`."""
    import eccodes as e

    lat0, dlat, nlat, lon0, dlon, nlon = grade
    h = e.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    for k, v in {
        "centre": 98 if unidade == "m" else 7, "Ni": nlon, "Nj": nlat, "latitudeOfFirstGridPointInDegrees": lat0, "longitudeOfFirstGridPointInDegrees": lon0,
        "latitudeOfLastGridPointInDegrees": lat0 + dlat * (nlat - 1), "longitudeOfLastGridPointInDegrees": lon0 + dlon * (nlon - 1), "iDirectionIncrementInDegrees": dlon,
        "jDirectionIncrementInDegrees": -dlat, "dataDate": int(f"{rodada:%Y%m%d}"), "dataTime": 0, "productDefinitionTemplateNumber": 8, "stepUnits": 1,
        "paramId": 228 if unidade == "m" else 228228, "stepType": "accum", "startStep": de, "endStep": ate, "packingType": "grid_simple", "bitsPerValue": 16,
    }.items():
        e.codes_set(h, k, v)
    e.codes_set_values(h, (np.broadcast_to(np.asarray(mm, float), (nlat, nlon)) * (0.001 if unidade == "m" else 1)).ravel())
    dado = e.codes_get_message(h)
    e.codes_release(h)
    return dado


def grib_merge(mm, quando: datetime) -> bytes:
    """Um arquivo do MERGE, por dia ou por hora: a chuva do período que termina em `quando`, com a data como se fosse uma rodada. `mm`: um número ou uma matriz em GRADE."""
    import eccodes as e

    lat0, dlat, nlat, lon0, dlon, nlon = GRADE
    h = e.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    for k, v in {
        "centre": 255, "tablesVersion": 1, "localTablesVersion": 0, "Ni": nlon, "Nj": nlat, "latitudeOfFirstGridPointInDegrees": lat0, "longitudeOfFirstGridPointInDegrees": lon0,
        "latitudeOfLastGridPointInDegrees": lat0 + dlat * (nlat - 1), "longitudeOfLastGridPointInDegrees": lon0 + dlon * (nlon - 1), "iDirectionIncrementInDegrees": dlon,
        "jDirectionIncrementInDegrees": -dlat, "dataDate": int(f"{quando:%Y%m%d}"), "dataTime": int(f"{quando:%H%M}"), "productDefinitionTemplateNumber": 0,
        "parameterCategory": 15, "parameterNumber": 5, "typeOfFirstFixedSurface": 1, "packingType": "grid_simple", "bitsPerValue": 16,
    }.items():
        e.codes_set(h, k, v)
    e.codes_set_values(h, np.broadcast_to(np.asarray(mm, float), (nlat, nlon)).ravel())
    dado = e.codes_get_message(h)
    e.codes_release(h)
    return dado


# nome no índice do ECMWF -> (paramId, estatística)
EXTREMOS = {"mx2t3": (228026, "max"), "mn2t3": (228027, "min"), "mx2t6": (121, "max"), "mn2t6": (122, "min")}


def grib_temperatura(celsius, nome: str, rodada: date, de: int, ate: int) -> bytes:
    """Máxima ou mínima a 2 m do período, em kelvin, como GEFS e ECMWF publicam."""
    import eccodes as e

    lat0, dlat, nlat, lon0, dlon, nlon = GRADE
    h = e.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    param, conta = EXTREMOS[nome]
    for k, v in {
        "centre": 98, "Ni": nlon, "Nj": nlat, "latitudeOfFirstGridPointInDegrees": lat0, "longitudeOfFirstGridPointInDegrees": lon0,
        "latitudeOfLastGridPointInDegrees": lat0 + dlat * (nlat - 1), "longitudeOfLastGridPointInDegrees": lon0 + dlon * (nlon - 1), "iDirectionIncrementInDegrees": dlon,
        "jDirectionIncrementInDegrees": -dlat, "dataDate": int(f"{rodada:%Y%m%d}"), "dataTime": 0, "productDefinitionTemplateNumber": 8, "stepUnits": 1,
        "stepType": conta, "startStep": de, "endStep": ate, "paramId": param, "packingType": "grid_simple", "bitsPerValue": 16,
    }.items():
        e.codes_set(h, k, v)
    e.codes_set_values(h, (np.broadcast_to(np.asarray(celsius, float), (nlat, nlon)) + 273.15).ravel())
    dado = e.codes_get_message(h)
    e.codes_release(h)
    return dado


def grib_vento(ms, nome: str, rodada: date, hora: int, tabela: int = 4) -> bytes:
    """Uma componente do vento em um instante: 10u ou 10v, do GEFS, e 100u ou 100v, do ECMWF. `ms`: um número ou uma matriz em GRADE.
    tabela: até fevereiro de 2026 o ECMWF usava a 34, e com ela a ecCodes lê 100u como u."""
    import eccodes as e

    lat0, dlat, nlat, lon0, dlon, nlon = GRADE
    h = e.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    for k, v in {
        "centre": 98, "Ni": nlon, "Nj": nlat, "latitudeOfFirstGridPointInDegrees": lat0, "longitudeOfFirstGridPointInDegrees": lon0,
        "latitudeOfLastGridPointInDegrees": lat0 + dlat * (nlat - 1), "longitudeOfLastGridPointInDegrees": lon0 + dlon * (nlon - 1), "iDirectionIncrementInDegrees": dlon,
        "jDirectionIncrementInDegrees": -dlat, "dataDate": int(f"{rodada:%Y%m%d}"), "dataTime": 0, "stepUnits": 1, "step": hora,
        "paramId": {"10u": 165, "10v": 166, "100u": 228246, "100v": 228247}[nome], "packingType": "grid_simple", "bitsPerValue": 16, "tablesVersion": tabela,
    }.items():
        e.codes_set(h, k, v)
    e.codes_set_values(h, np.broadcast_to(np.asarray(ms, float), (nlat, nlon)).ravel())
    dado = e.codes_get_message(h)
    e.codes_release(h)
    return dado


# nome em sinotica.py -> (paramId, nível, soma e fator que levam à unidade do arquivo, e como o índice do GFS e o do ECMWF o chamam)
CAMPOS = {
    "u250": (131, 250, 0, 1, "UGRD:250 mb", "u"), "v250": (132, 250, 0, 1, "VGRD:250 mb", "v"), "z500": (156, 500, 0, 1, "HGT:500 mb", "gh"),
    "u850": (131, 850, 0, 1, "UGRD:850 mb", "u"), "v850": (132, 850, 0, 1, "VGRD:850 mb", "v"), "t850": (130, 850, 273.15, 1, "TMP:850 mb", "t"),
    "rh850": (157, 850, 0, 1, "RH:850 mb", "r"), "msl": (151, 0, 0, 100, "PRMSL:mean sea level", "msl"), "sp": (134, 0, 0, 100, "PRES:surface", "sp"),
    "w500": (135, 500, 0, 1 / 36, "VVEL:500 mb", "w"),
}


def grib_campo(v, nome: str, rodada: date, hora: int) -> bytes:
    """O estado do tempo em um instante, em kelvin e pascal, como GFS e ECMWF publicam. `v`: um número ou uma matriz em LARGA, nas unidades da central."""
    import eccodes as e

    lat0, dlat, nlat, lon0, dlon, nlon = LARGA
    param, nivel, soma, vezes, *_ = CAMPOS[nome]
    h = e.codes_grib_new_from_samples("regular_ll_pl_grib2" if nivel else "regular_ll_sfc_grib2")
    for k, x in {
        "centre": 98, "Ni": nlon, "Nj": nlat, "latitudeOfFirstGridPointInDegrees": lat0, "longitudeOfFirstGridPointInDegrees": lon0,
        "latitudeOfLastGridPointInDegrees": lat0 + dlat * (nlat - 1), "longitudeOfLastGridPointInDegrees": lon0 + dlon * (nlon - 1), "iDirectionIncrementInDegrees": dlon,
        "jDirectionIncrementInDegrees": -dlat, "dataDate": int(f"{rodada:%Y%m%d}"), "dataTime": 0, "stepUnits": 1, "step": hora, "paramId": param,
        **({"level": nivel} if nivel else {}), "packingType": "grid_simple", "bitsPerValue": 16,
    }.items():
        e.codes_set(h, k, x)
    e.codes_set_values(h, (np.broadcast_to(np.asarray(v, float), (nlat, nlon)) * vezes + soma).ravel())
    dado = e.codes_get_message(h)
    e.codes_release(h)
    return dado


def arquivo_chirps(mm, grade: tuple, imagem: bool = False) -> bytes:
    """Um mês como a universidade entrega, do norte para o sul: .tar.gz com a matriz crua ou, no preliminar, uma imagem TIFF. mm(latitude, longitude)."""
    lat, lon = np.meshgrid(grade[0] + grade[1] * np.arange(grade[2]), grade[3] + grade[4] * np.arange(grade[5]), indexing="ij")
    v, saida = mm(lat, lon % 360).astype("<f4"), io.BytesIO()
    if imagem:
        Image.fromarray(v).save(saida, "TIFF", compression="tiff_lzw")
        return saida.getvalue()
    with tarfile.open(fileobj=saida, mode="w:gz", compresslevel=1) as t:
        for nome, x in (("chirps.hdr", b"NROWS 1900"), ("chirps.bil", v.tobytes())):
            info = tarfile.TarInfo(nome)
            info.size = len(x)
            t.addfile(info, io.BytesIO(x))
    return saida.getvalue()


def historico(mm=lambda mes: 5 * mes.days_in_month, fim: str = "2025-12", precl: float = 5.0, precl_normal: float = 5.0) -> None:
    """No lugar do histórico que acompanha a central: `mm(mês)` de 1981 a `fim`, por igual ou por célula, e antes disso a PREC/L, em mm por dia."""
    meses = pd.period_range("1981-01", fim, freq="M")
    chirps = np.array([np.broadcast_to(np.asarray(mm(p), np.float16), N) for p in meses])
    np.savez(chuva_mensal.ARQUIVO, chirps=chirps, fim=fim, precl=np.full((372, 19, 20), precl, np.float16), precl_normal=np.full((12, 19, 20), precl_normal, np.float32))


def guardar_mes(mes: str, mm, definitivo: bool = True) -> None:
    """Como se a central já tivesse baixado."""
    chuva._salvar("mensal", mes, mm=np.array(np.broadcast_to(mm, N), np.float32), definitivo=definitivo)


class Nuvem:
    """Endereço -> conteúdo. Sabe entregar pedaços, dizer que nada mudou e responder 404 ou um erro combinado."""

    def __init__(self):
        self.arquivos: dict[str, bytes] = {}
        self.erros: dict[str, int] = {}  # começo do endereço -> status
        self.pedidos: list[str] = []

    def ligar(self, monkeypatch, hoje: date):
        monkeypatch.setattr(requests.Session, "get", lambda _, url, **k: self.responder(url, **k))
        monkeypatch.setattr(chuva, "_hoje", lambda: hoje)
        monkeypatch.setattr(chuva, "_LATINA", (34.75, -0.5, 190, 240.25, 0.5, 172))  # dez vezes mais grossas, para o teste andar
        monkeypatch.setattr(chuva, "_MUNDO", (59.75, -0.5, 240, -179.75, 0.5, 720))
        for fonte in ("gefs", "ecmwf", "ecmwf_nuvem", "monitor", "cpc", "merge", "chirps"):  # sem espera entre chamadas nem novas tentativas
            monkeypatch.setitem(rede.POLITICAS, fonte, replace(rede.POLITICAS[fonte], intervalo=0, tentativas=1))
        return self

    def responder(self, url, headers=None, **_):
        self.pedidos.append(url)
        r, cab = requests.Response(), headers or {}
        r.url, r.status_code = url, next((s for e, s in self.erros.items() if url.startswith(e)), 200 if url in self.arquivos else 404)
        r._content = b""
        if r.status_code != 200:
            return r
        dado = self.arquivos[url]
        r.headers["ETag"] = etag = str(hash(dado))
        if cab.get("If-None-Match") == etag:
            r.status_code = 304
        elif "Range" in cab:
            a, b = map(int, cab["Range"].removeprefix("bytes=").split("-"))
            r.status_code, r._content = 206, dado[a : b + 1]
        else:
            r._content = dado
        return r

    # ---- o que cada fonte guarda

    def gefs(self, rodada: date, mm, ate: int = 372):
        """mm(hora): chuva das 6 horas que terminam nela."""
        outro = grib(0, "mm", rodada, 0, 6)
        for hora in range(6, ate + 1, 6):
            campo = grib(mm(hora), "mm", rodada, hora - 6, hora)
            base = f"{chuva.GEFS}/gefs.{rodada:%Y%m%d}/00/atmos/pgrb2ap5/geavg.t00z.pgrb2a.0p50.f{hora:03d}"
            d = f"d={rodada:%Y%m%d}00"
            self.arquivos[base] = outro + campo + outro
            self.arquivos[f"{base}.idx"] = (f"1:0:{d}:HGT:10 mb:{hora} hour fcst:ens mean\n2:{len(outro)}:{d}:APCP:surface:{hora - 6}-{hora} hour acc fcst:ens mean\n"
                                            f"3:{len(outro) + len(campo)}:{d}:TMP:2 m above ground:{hora} hour fcst:ens mean\n").encode()

    def ecmwf(self, rodada: date, horas, mm, base: str = chuva.ECMWF[0], cenarios: int = 50):
        """mm(hora, cenário): chuva desde o início da rodada."""
        for hora in horas:
            nome, dado, linhas = f"{base}/{rodada:%Y%m%d}/00z/ifs/0p25/enfo/{rodada:%Y%m%d}000000-{hora}h-enfo-ef", b"", []
            for n in range(1, cenarios + 1):
                campo = grib(mm(hora, n), "m", rodada, 0, hora)
                linhas += [{"param": "2t", "number": str(n), "_offset": 0, "_length": 9}, {"param": "tp", "number": str(n), "_offset": len(dado), "_length": len(campo)}]
                dado += campo
            self.arquivos[f"{nome}.grib2"], self.arquivos[f"{nome}.index"] = dado, "\n".join(map(json.dumps, linhas)).encode()

    def gefs_temperatura(self, rodada: date, maxima, minima, dias: int = 15):
        """maxima(hora) e minima(hora), em °C: os extremos das 6 horas que terminam nela."""
        for hora in range(6, 24 * dias + 1, 6):
            mx, mn = grib_temperatura(maxima(hora), "mx2t6", rodada, hora - 6, hora), grib_temperatura(minima(hora), "mn2t6", rodada, hora - 6, hora)
            base, d = f"{chuva.GEFS}/gefs.{rodada:%Y%m%d}/00/atmos/pgrb2ap5/geavg.t00z.pgrb2a.0p50.f{hora:03d}", f"d={rodada:%Y%m%d}00"
            self.arquivos[base] = mx + mn + mx
            self.arquivos[f"{base}.idx"] = (f"1:0:{d}:TMAX:2 m above ground:{hora - 6}-{hora} hour max fcst:ens mean\n2:{len(mx)}:{d}:TMIN:2 m above ground:{hora - 6}-{hora} hour min fcst:ens mean\n"
                                            f"3:{len(mx) + len(mn)}:{d}:RH:2 m above ground:{hora} hour fcst:ens mean\n").encode()

    def ecmwf_temperatura(self, rodada: date, janelas, valor, cenarios: int = 50):
        """janelas: [(hora final, nome)]; valor(hora, nome, cenário), em °C."""
        for hora in {h for h, _ in janelas}:
            nome, dado, linhas = f"{chuva.ECMWF[0]}/{rodada:%Y%m%d}/00z/ifs/0p25/enfo/{rodada:%Y%m%d}000000-{hora}h-enfo-ef", b"", []
            for v in (v for h, v in janelas if h == hora):
                for n in range(1, cenarios + 1):
                    campo = grib_temperatura(valor(hora, v, n), v, rodada, hora - int(v[-1]), hora)
                    linhas.append({"param": v, "number": str(n), "_offset": len(dado), "_length": len(campo)})
                    dado += campo
            self.arquivos[f"{nome}.grib2"], self.arquivos[f"{nome}.index"] = dado, "\n".join(map(json.dumps, linhas)).encode()

    def gefs_vento(self, rodada: date, u, v, passos=range(61)):
        """u(hora) e v(hora), em m/s, a 10 m."""
        for hora in (6 * p for p in passos):
            a, b = grib_vento(u(hora), "10u", rodada, hora), grib_vento(v(hora), "10v", rodada, hora)
            base, d = f"{chuva.GEFS}/gefs.{rodada:%Y%m%d}/00/atmos/pgrb2ap5/geavg.t00z.pgrb2a.0p50.f{hora:03d}", f"d={rodada:%Y%m%d}00"
            resto = f"10 m above ground:{f'{hora} hour fcst' if hora else 'anl'}:ens mean"
            self.arquivos[base] = a + b + a
            self.arquivos[f"{base}.idx"] = f"1:0:{d}:UGRD:{resto}\n2:{len(a)}:{d}:VGRD:{resto}\n3:{len(a) + len(b)}:{d}:TMP:2 m above ground:{hora} hour fcst:ens mean\n".encode()

    def ecmwf_vento(self, rodada: date, u, v, passos=range(61), tabela: int = 4):
        """u(hora) e v(hora), em m/s, a 100 m, na rodada de um cenário só."""
        for hora in (6 * p for p in passos):
            nome, dado, linhas = f"{chuva.ECMWF[0]}/{rodada:%Y%m%d}/00z/ifs/0p25/oper/{rodada:%Y%m%d}000000-{hora}h-oper-fc", b"", []
            for variavel, campo in (("100v", grib_vento(v(hora), "100v", rodada, hora, tabela)), ("100u", grib_vento(u(hora), "100u", rodada, hora, tabela))):
                linhas.append({"param": variavel, "_offset": len(dado), "_length": len(campo)})
                dado += campo
            self.arquivos[f"{nome}.grib2"], self.arquivos[f"{nome}.index"] = dado, "\n".join(map(json.dumps, linhas)).encode()

    def chirps(self, mes: str, mm: float, preliminar: bool = False):
        """A mesma chuva em todo lugar. `mes`: como 2026-11."""
        t, grade = pd.Timestamp(mes), chuva._MUNDO if preliminar else chuva._LATINA
        self.arquivos[(chuva.PRELIMINAR if preliminar else chuva.DEFINITIVO).format(t)] = arquivo_chirps(lambda lat, lon: 0 * lat + mm, grade, preliminar)

    def merge(self, dia: date, mm):
        """O dia que acaba às 12Z, como o INPE publica no começo da tarde."""
        self.arquivos[merge.DO_DIA.format(dia)] = grib_merge(mm, datetime(dia.year, dia.month, dia.day, 12))

    def merge_hora(self, quando: datetime, mm):
        """A hora que termina em `quando`, em UTC."""
        self.arquivos[merge.DA_HORA.format(quando)] = grib_merge(mm, quando)

    def gfs(self, rodada: date, mm, hora: int = 12, arquivo: str = "pgrb2.0p25", grade: tuple = GRADE):
        """A chuva das 6 horas que terminam em `hora`."""
        outro, campo, d = grib(99, "mm", rodada, 0, hora, grade), grib(mm, "mm", rodada, hora - 6, hora, grade), f"d={rodada:%Y%m%d}00"
        base = f"{GFS}/gfs.{rodada:%Y%m%d}/00/atmos/gfs.t00z.{arquivo}.f{hora:03d}"
        self.arquivos[base] = campo + outro  # o GFS traz também a soma desde o começo da rodada
        self.arquivos[f"{base}.idx"] = (f"1:0:{d}:APCP:surface:{hora - 6}-{hora} hour acc fcst:\n2:{len(campo)}:{d}:APCP:surface:0-{hora} hour acc fcst:\n"
                                        f"3:{len(campo) + len(outro)}:{d}:CPOFP:surface:{hora} hour fcst:\n").encode()

    def gfs_campos(self, rodada: date, campo, mm, passos):
        """campo(hora): o que muda em CALMO, ou None no que falta ao arquivo. mm(hora): a chuva das 6 horas que terminam nela."""
        d = f"d={rodada:%Y%m%d}00"
        for hora in passos:
            base, quando = f"{GFS}/gfs.{rodada:%Y%m%d}/00/atmos/gfs.t00z.pgrb2.1p00.f{hora:03d}", f"{hora} hour fcst" if hora else "anl"
            dado, linhas = b"", [f"1:0:{d}:UGRD:700 mb:{quando}:"]
            for n, v in (CALMO | campo(hora)).items():
                if v is not None:
                    linhas.append(f"{len(linhas) + 1}:{len(dado)}:{d}:{CAMPOS[n][4]}:{quando}:")
                    dado += grib_campo(v, n, rodada, hora)
            self.arquivos[base] = dado
            self.arquivos[f"{base}.idx"] = "\n".join([*linhas, f"{len(linhas) + 1}:{len(dado)}:{d}:ICEC:surface:{quando}:"]).encode()
            if hora > 12:
                self.gfs(rodada, mm(hora), hora, "pgrb2full.0p50", LARGA)

    def ecmwf_campos(self, rodada: date, campo, mm, passos):
        """O mesmo na rodada de um cenário só do ECMWF. mm(hora): a chuva desde o começo da rodada."""
        for hora in passos:
            nome, dado = f"{chuva.ECMWF[0]}/{rodada:%Y%m%d}/00z/ifs/0p25/oper/{rodada:%Y%m%d}000000-{hora}h-oper-fc", b""
            linhas = [{"param": "u", "levtype": "pl", "levelist": "700", "_offset": 0, "_length": 9}]
            itens = [(CAMPOS[n][5], CAMPOS[n][1], grib_campo(v, n, rodada, hora)) for n, v in (CALMO | campo(hora)).items() if v is not None]
            for param, nivel, x in itens + ([("tp", 0, grib(mm(hora), "m", rodada, 0, hora, LARGA))] if hora else []):
                linhas.append({"param": param, "levtype": "pl" if nivel else "sfc", **({"levelist": str(nivel)} if nivel else {}), "_offset": len(dado), "_length": len(x)})
                dado += x
            self.arquivos[f"{nome}.grib2"], self.arquivos[f"{nome}.index"] = dado, "\n".join(map(json.dumps, linhas)).encode()

    def observada(self, dia: date, mm: float):
        """Terra com `mm` e, a leste de 45° O, falta."""
        v = np.full((2, 360, 720), -999.0, "<f4")
        v[0, :, : 2 * 315] = 10 * mm
        self.arquivos[f"{chuva.CPC}/{dia:%Y}/PRCP_CU_GAUGE_V1.0GLB_0.50deg.lnx.{dia:%Y%m%d}.RT"] = v.tobytes()
