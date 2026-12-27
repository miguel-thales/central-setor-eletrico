"""Servidor falso das previsões de chuva e da chuva observada, com arquivos nos formatos de verdade, e um histórico mensal de mentira."""
import io
import json
import tarfile
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import requests
from PIL import Image

from central import chuva_mensal, grades, rede
from central.fontes import chuva

GRADE = (10.0, -0.5, 101, 275.0, 0.5, 111)  # um pedaço do mundo que cobre o Brasil, do norte para o sul, como vem das fontes
N = grades.DIARIA[2] * grades.DIARIA[5]


def grib(mm, unidade: str, rodada: date, de: int, ate: int) -> bytes:
    """Um campo de chuva. `mm`: um número ou uma matriz [latitude, longitude] em GRADE."""
    import eccodes as e

    lat0, dlat, nlat, lon0, dlon, nlon = GRADE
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
        for fonte in ("gefs", "ecmwf", "cpc", "chirps"):  # sem espera entre chamadas nem novas tentativas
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

    def chirps(self, mes: str, mm: float, preliminar: bool = False):
        """A mesma chuva em todo lugar. `mes`: como 2026-11."""
        t, grade = pd.Timestamp(mes), chuva._MUNDO if preliminar else chuva._LATINA
        self.arquivos[(chuva.PRELIMINAR if preliminar else chuva.DEFINITIVO).format(t)] = arquivo_chirps(lambda lat, lon: 0 * lat + mm, grade, preliminar)

    def observada(self, dia: date, mm: float):
        """Terra com `mm` e, a leste de 45° O, falta."""
        v = np.full((2, 360, 720), -999.0, "<f4")
        v[0, :, : 2 * 315] = 10 * mm
        self.arquivos[f"{chuva.CPC}/{dia:%Y}/PRCP_CU_GAUGE_V1.0GLB_0.50deg.lnx.{dia:%Y%m%d}.RT"] = v.tobytes()
