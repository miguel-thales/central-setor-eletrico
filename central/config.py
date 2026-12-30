"""Caminhos e parâmetros, lidos de config.toml."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

_PADRAO = {
    "servidor": {"porta": 8055, "rede_local": False},
    "atualizacao": {"intervalo_horas": 3, "revisar_historico_dias": 7},
    "ccee": {"ativa": True, "deck": True, "intervalo_segundos": 5, "pausa_apos_bloqueio_horas": 12},
    "monitor": {"endereco": "https://miguel-thales.github.io/monitor-teleconexoes/data"},
    "previsao": {"ecmwf": True, "site": "https://miguel-thales.github.io/central-setor-eletrico"},
    "dados": {"pasta": "dados", "cache_max_gb": 2, "arquivo_max_mb": 400},
}


def _carregar() -> dict:
    cfg = {secao: dict(valores) for secao, valores in _PADRAO.items()}
    arquivo = RAIZ / "config.toml"
    if arquivo.exists():
        with arquivo.open("rb") as f:
            for secao, valores in tomllib.load(f).items():
                cfg.setdefault(secao, {}).update(valores)
    return cfg


CFG = _carregar()

# CENTRAL_DADOS permite apontar para outra pasta (os testes usam isso).
DADOS = Path(os.environ.get("CENTRAL_DADOS") or RAIZ / CFG["dados"]["pasta"])
BRUTO = DADOS / "bruto"        # arquivos como vieram da fonte
SERIES = DADOS / "series"      # séries normalizadas: data, dim, campos
TABELAS = DADOS / "tabelas"    # tabelas regulatórias tratadas
CACHE = DADOS / "cache"        # arquivos abertos pelo catálogo
ESTADO = DADOS / "estado"      # catálogos, manifesto e situação das fontes
EXTERNOS = Path(os.environ.get("CENTRAL_EXTERNOS") or RAIZ / "externos")


def preparar_pastas() -> None:
    for pasta in (BRUTO, SERIES, TABELAS, CACHE, ESTADO):
        pasta.mkdir(parents=True, exist_ok=True)
