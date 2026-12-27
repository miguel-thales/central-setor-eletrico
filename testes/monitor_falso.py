"""Uma publicação do monitor em miniatura: grades grossas e valores sorteados, nos mesmos nomes e formatos dos arquivos de verdade."""
from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from central import grades

MAR4 = {"lat0": 55, "dlat": -10, "nlat": 12, "lon0": 5, "dlon": 10, "nlon": 36}
MAR2 = {"lat0": 56, "dlat": -8, "nlat": 15, "lon0": 0, "dlon": 8, "nlon": 45}
EUROPEUS = ("ecmwf", "ukmo", "meteo_france", "dwd", "cmcc")
INDICES = ("n12", "n3", "n34", "n4", "aao", "mei", "tni", "qbo", "dmi", "amo")


def posicoes(g: dict) -> tuple[np.ndarray, np.ndarray]:
    i = np.arange(g["nlat"] * g["nlon"])
    return g["lat0"] + g["dlat"] * (i // g["nlon"]), g["lon0"] + g["dlon"] * (i % g["nlon"])


def inteiros(v: np.ndarray, q: float) -> np.ndarray:
    return np.where(np.isnan(v), -128, np.clip(np.rint(np.nan_to_num(v) / q), -127, 127)).astype(np.int8)


class MonitorFalso:
    """Altere `mar`, `previsto` ou `indices` antes de `arquivos()`. A chuva prevista é a diferença para a média, em mm por dia.

    `europeus = False` imita o dia em que o Copernicus não respondeu ao monitor.
    """

    europeus = True

    def __init__(self, fim: str = "2026-11", rodada: str = "2026-12", semente: int = 1):
        rng = np.random.default_rng(semente)
        self.rodada, self.meses = rodada, pd.period_range("1950-01", fim, freq="M")
        lat, lon = posicoes(MAR4)
        self.oceano = np.flatnonzero(~((abs(lat) <= 35) & (lon >= 285) & (lon <= 320)))
        self.mar = np.round(rng.normal(0, 0.8, (len(self.meses), len(self.oceano))) / 0.05) * 0.05
        lat, lon = posicoes(MAR2)
        self.oceano2 = np.flatnonzero(~((abs(lat) <= 35) & (lon >= 285) & (lon <= 320)))
        self.mar_recente = rng.normal(0, 0.8, (24, len(self.oceano2)))
        n = MAR2["nlat"] * MAR2["nlon"]
        self.previsto = {("nmme", "prate"): np.zeros((9, n)), ("nmme", "tmpsfc"): np.zeros((9, n)), ("europeus", "prate"): np.zeros((6, n)),
                         **{(m, "tmpsfc"): np.zeros((6, n)) for m in ("europeus", *EUROPEUS)}}
        self.indices = {id: np.round(rng.normal(0, 1, len(self.meses)), 2) for id in INDICES}
        self.nino34 = {"nmme": [1.0] * 9, "europeus": [1.0] * 6, **{m: [1.0] * 6 for m in EUROPEUS}}
        self.dias = [str(d.date()) for d in pd.date_range("2026-11-12", periods=60)]

    def arquivos(self) -> dict[str, bytes]:
        b64 = lambda v, q: base64.b64encode(inteiros(np.asarray(v, float), q).tobytes())
        inicio, q = str(self.meses[0]), {"nmme": 0.1, "c3s": 0.1}
        conjunto = {"nmme": [k for k in self.previsto if k[0] == "nmme"], "c3s": [k for k in self.previsto if k[0] != "nmme"]}

        def previsao(nome):
            cheio = max(len(self.previsto[k]) for k in conjunto[nome])
            return b64(np.stack([np.vstack([self.previsto[k], np.full((cheio - len(self.previsto[k]), self.previsto[k].shape[1]), np.nan)]) for k in conjunto[nome]]), q[nome])

        variaveis = lambda nome: [{"src": "mean" if m == "europeus" else m, "var": v, "start": self.rodada, "n": len(self.previsto[m, v]), "q": 0.1} for m, v in conjunto[nome]]
        n34 = {m: list(v) for m, v in self.nino34.items()}
        indices = {
            "meta": {"generated": "2026-12-26 16:24 UTC"},
            "idx": {id: {"start": inicio, "v": list(map(float, v)), **({"fc": {"start": self.rodada, "v": n34["nmme"]}} if id == "n34" else {})} for id, v in self.indices.items()},
            "c3s": {"idx": {"n34": {"start": self.rodada, "mean": n34["europeus"], "members": {m: n34[m] for m in EUROPEUS}}}},
            "gefs": {"aao": {"init": "2026-12-26", "obs_dates": self.dias[:45], "obs": [1.0] * 45, "fc_dates": self.dias[45:], "fc_mean": [0.5] * 15, "fc_p10": [0.0] * 15, "fc_p90": [1.0] * 15}},
            "mjo": {"dates": self.dias[:45], "x": [0.5] * 45, "y": [-1.5] * 45, "amp": [1.58] * 45},
        }
        campos = {
            "q": 0.05, "g4": MAR4 | {"ocean": self.oceano.tolist()}, "g2": MAR2 | {"ocean": self.oceano2.tolist()},
            "sst4": {"start": inicio, "n": len(self.meses)}, "sst2": {"start": str(self.meses[-24]), "n": 24},
            "nmme": {"init": self.rodada, "vars": variaveis("nmme")}, "c3s": {"init": self.rodada, "vars": variaveis("c3s")},
        }
        if not self.europeus:
            indices["c3s"] = campos["c3s"] = None
        return {"indices.json": json.dumps(indices).encode(), "fields.json": json.dumps(campos).encode(), "sst4.b64.txt": b64(self.mar, 0.05), "sst2.b64.txt": b64(self.mar_recente, 0.05),
                "nmme.b64.txt": previsao("nmme"), "c3s.b64.txt": previsao("c3s")}

    def publicar(self, pasta: Path) -> Path:
        """Como uma cópia local do site: um arquivo ao lado do outro."""
        pasta.mkdir(parents=True, exist_ok=True)
        for nome, corpo in self.arquivos().items():
            (pasta / nome).write_bytes(corpo)
        return pasta

    def guardar(self) -> grades.Grades:
        """Como se a central já tivesse baixado."""
        pacote = io.BytesIO()
        with zipfile.ZipFile(pacote, "w") as z:
            for nome, corpo in self.arquivos().items():
                z.writestr(nome, corpo)
        grades.arquivo().parent.mkdir(parents=True, exist_ok=True)
        grades.arquivo().write_bytes(pacote.getvalue())
        grades._abrir.cache_clear()
        return grades.abrir()
