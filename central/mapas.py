"""Mapas: recortes das grades de mar e de chuva no tamanho que a tela precisa.

O navegador desenha e, no mapa de correlação, também calcula: são 38 séries, 12 trimestres e 3 defasagens para dois mapas, e guardar
todos prontos ocuparia mais do que mandar o dado. A regra é a mesma de indices.py: entre anos, sem a tendência, limite de 5%.
"""
from __future__ import annotations

import json
from functools import partial

import numpy as np

from . import campos, chuva_mensal, chuva_observada, config, grades, quinzena, temperatura
from .indices import INDICES, LOCAIS, _valores
from .previsao import CONJUNTOS
from .series import ler
from .similaridade import ANO0, ENA, ena_seguinte, marca

DESDE = f"{ANO0}-01"
RECENTES = 12                  # meses observados nos mapas do mês
MUNDO = (-50, 50, 0, 360)      # latitude e longitude do mapa do mar
# Onde o mapa escreve o número de cada bacia, em longitude e latitude: dentro dela e sem encostar no da vizinha, mesmo com sinal e três algarismos.
NUMERO = {"PARANAIBA": (-49.4, -18.0), "GRANDE": (-45.0, -21.5), "TIETE": (-49.2, -21.8), "PARANAPANEMA": (-50.0, -23.6), "PARANA": (-53.5, -21.5), "MADEIRA": (-65.1, -14.4),
          "TELES PIRES": (-56.0, -10.0), "IGUACU": (-52.2, -25.8), "URUGUAI": (-51.7, -27.5), "JACUI": (-52.1, -29.3), "SAO FRANCISCO": (-44.4, -14.6), "TOCANTINS": (-49.5, -11.4), "XINGU": (-53.0, -8.3)}


def _grades() -> grades.Grades:
    if not (g := grades.abrir()):
        raise FileNotFoundError("Ainda sem dados do monitor de teleconexões. Atualize a central para baixar.")
    return g


def america() -> dict:
    """Costa e fronteiras dos países da América do Sul, mais finas que a costa dos contornos, para os mapas que chegam à Patagônia."""
    return json.loads((config.RAIZ / "referencias" / "america.json").read_text("utf-8"))


def contornos() -> dict:
    """Bacias com nome e subsistema, estados e linha de costa. Cada anel é [lon, lat, lon, lat, ...]."""
    c = grades.contornos()
    return {"bacias": [{"id": b, "nome": nome, "subsistema": sub, "aneis": c["bacias"][b], "numero": NUMERO[b]} for b, (nome, sub) in grades.BACIAS.items()],
            "ufs": c["ufs"], "costa": c["costa"]}


def mar() -> dict:
    """Temperatura do mar por mês desde 1968, 4°: serve à correlação e à comparação entre anos."""
    return _grades().mar.recorte(MUNDO, DESDE).tela()


def chuva() -> dict:
    """Chuva por mês desde 1968 na América do Sul, em células de 1,5°, como diferença para a média em mm por dia: serve à correlação."""
    return chuva_mensal.abrir().diferenca(DESDE, 3).tela()


def meses() -> dict:
    """Os últimos meses observados e os previstos, de chuva e de temperatura do mar, e a temperatura do ar prevista."""
    g, caiu = _grades(), chuva_mensal.abrir()

    def previsto(conjunto: str, variavel: str, caixa: tuple, so_mar: bool = False) -> dict | None:
        if not (c := g.previstos.get((conjunto, variavel))):
            return None
        if so_mar:
            c = grades.Campo(c.grade, c.celulas[g.oceano], c.meses, c.bruto[:, g.oceano], c.q)
        return c.recorte(caixa).tela()

    recente = lambda c: str(c.meses[-1] - RECENTES + 1)
    return {
        "chuva": {"observado": caiu.diferenca(recente(caiu)).tela(), **{c: previsto(c, "prate", grades.BRASIL) for c in CONJUNTOS}},
        "temperatura": {c: previsto(c, "tmp2m", grades.BRASIL) for c in CONJUNTOS},
        "mar": {"observado": g.mar_recente.recorte(MUNDO, recente(g.mar_recente)).tela(), **{c: previsto(c, "tmpsfc", MUNDO, True) for c in CONJUNTOS}},
    }


def series() -> dict:
    """O que se pode cruzar com os mapas: a ENA dos três meses seguintes a cada mês, por ano, e os índices por mês."""
    ref, versao = ler(ENA, "SE").index[-1], marca()
    limpo = lambda v, casas: [None if not np.isfinite(x) else round(float(x), casas) for x in v]
    indices = []
    for i in INDICES:
        if i.relacao and len(v := _valores(i)):  # índice que ainda não foi baixado fica fora, sem derrubar os outros
            v = v[DESDE:].asfreq("MS")
            indices.append({"id": i.id, "nome": i.nome.removesuffix(" desde 1950"), "grupo": i.grupo, "inicio": f"{v.index[0]:%Y-%m}", "v": limpo(v, 2)})
    return {"ano0": ANO0, "mes": ref.month, "ano": ref.year, "ena": {d: [limpo(l, 1) for l in ena_seguinte(d, ref.year, versao)] for d in LOCAIS}, "indices": indices}


MAPAS = {"contornos": contornos, "mar": mar, "chuva": chuva, "meses": meses, "series": series, "quinzena": quinzena.mapa, "chuva-observada": chuva_observada.mapa, "temperatura": temperatura.mapa,
         "america": america, **{f"campos-{g}": partial(campos.mapa, g) for g in (*campos.GRUPOS, "chuva")}}
