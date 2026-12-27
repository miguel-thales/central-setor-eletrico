"""Pasta externos/: planilhas próprias que viram séries da central.

Cada CSV vira uma série `ext.<nome>`. Formato longo, com cabeçalho:

    data;local;valor
    2026-12-01;Grande;12,4

`local` é opcional, e pode haver mais de uma coluna de valor. Um JSON com o mesmo
nome descreve a série (ver externos/LEIA-ME.md). Arquivos que começam com "_"
são ignorados.
"""
from __future__ import annotations

import json
import re

from . import config
from .deposito import gravar

_FREQUENCIAS = {"diaria": "D", "semanal": "S", "mensal": "M", "horaria": "H"}


def _id(arquivo) -> str:
    return "ext." + re.sub(r"[^a-z0-9]+", "_", arquivo.stem.casefold()).strip("_")


def _meta(arquivo) -> dict:
    lateral = arquivo.with_suffix(".json")
    if not lateral.exists():
        return {}
    try:
        meta = json.loads(lateral.read_text("utf-8-sig"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{lateral.name}: erro de escrita na linha {e.lineno}, coluna {e.colno}") from None
    if not isinstance(meta, dict):
        raise ValueError(f"{lateral.name}: o conteúdo precisa estar entre chaves")
    return meta


def _campos(meta: dict, colunas: list[str]):
    from .series import Campo

    descritos = meta.get("campos", {})
    agrega = meta.get("agregacao", "media")
    return {
        c: Campo(
            descritos.get(c, {}).get("nome", meta.get("nome", c) if len(colunas) == 1 else c),
            descritos.get(c, {}).get("unidade", meta.get("unidade", "")),
            int(descritos.get(c, {}).get("casas", 2)),
            descritos.get(c, {}).get("agregacao", agrega),
        )
        for c in colunas
    }


def _cabecalho(arquivo) -> tuple[str, list[str]]:
    linha = arquivo.open(encoding="utf-8-sig").readline().strip()
    sep = max(";,\t", key=linha.count)
    return sep, [re.sub(r"\W+", "_", c.strip().strip('"').casefold()) for c in linha.split(sep)]


def _arquivos():
    if not config.EXTERNOS.exists():
        return []
    return [a for a in sorted(config.EXTERNOS.glob("*.csv")) if not a.name.startswith("_")]


def series_externas():
    """Séries da pasta externos/ já importadas."""
    from .series import Serie

    saida = []
    for a in _arquivos():
        if not (config.SERIES / f"{_id(a)}.parquet").exists():
            continue
        try:
            meta = _meta(a)
            _, cols = _cabecalho(a)
        except (OSError, ValueError):
            continue
        valores = [c for c in cols if c not in ("data", "local")]
        fator = meta.get("fator")
        saida.append(
            Serie(
                _id(a), meta.get("nome", a.stem), meta.get("grupo", "Meus dados"), meta.get("fonte", "Interno"), a.name,
                _FREQUENCIAS.get(meta.get("frequencia", "diaria"), "D"), meta.get("dimensao", "Local"),
                _campos(meta, valores), (), lambda: "", meta.get("nota", ""),
                (fator if isinstance(fator, str) else valores[0]) if fator else "",
            )
        )
    return saida


def importar() -> dict[str, str]:
    """Lê todos os CSVs de externos/. Devolve os erros por arquivo, em português."""
    from .series import _descrever

    erros = {}
    for a in _arquivos():
        destino = config.SERIES / f"{_id(a)}.parquet"
        lateral = a.with_suffix(".json")
        recente = max([a.stat().st_mtime] + ([lateral.stat().st_mtime] if lateral.exists() else []))
        if destino.exists() and destino.stat().st_mtime > recente:
            continue
        try:
            _meta(a)
            _importar(a, destino)
        except Exception as e:
            erros[a.name] = str(e)[:300]
    _descrever.cache_clear()
    return erros


def _importar(a, destino) -> None:
    from .deposito import con

    sep, cols = _cabecalho(a)
    if "data" not in cols:
        raise ValueError("falta a coluna “data”")
    valores = [c for c in cols if c not in ("data", "local")]
    if not valores:
        raise ValueError("falta ao menos uma coluna de valor")
    caminho = str(a).replace("\\", "/").replace("'", "''")
    nomes = "[" + ", ".join(f"'{c}'" for c in cols) + "]"
    csv = f"read_csv('{caminho}', delim='{sep}', header=true, all_varchar=true, names={nomes})"
    data = (
        "coalesce(try_strptime(data, '%Y-%m-%d'), try_strptime(data, '%d/%m/%Y'), try_strptime(data, '%Y-%m'), "
        "try_strptime(data, '%Y-%m-%d %H:%M'), try_strptime(data, '%d/%m/%Y %H:%M'))"
    )

    def numero(c: str) -> str:
        # "1.234,5" e "1234.5" são aceitos; com vírgula, o ponto é separador de milhar.
        return (
            f"try_cast(case when {c} like '%,%' then replace(replace({c}, '.', ''), ',', '.') else {c} end as double)"
        )

    local = "coalesce(nullif(trim(local), ''), 'Único')" if "local" in cols else "'Único'"
    campos = ", ".join(f"avg({numero(c)}) {c}" for c in valores)
    with con() as c:
        ruins = c.execute(f"select count(*), min(data) from {csv} where {data} is null").fetchone()
        if ruins[0]:
            raise ValueError(f"{ruins[0]} linha(s) com data que não reconheço, por exemplo “{ruins[1]}”")
        for v in valores:
            r = c.execute(
                f"select count(*), min({v}) from {csv} where {numero(v)} is null and trim(coalesce({v}, '')) <> ''"
            ).fetchone()
            if r[0]:
                raise ValueError(f"coluna “{v}”: {r[0]} valor(es) que não são número, por exemplo “{r[1]}”")
        n = gravar(f"select {data} data, {local} dim, {campos} from {csv} group by all order by dim, data", destino, c)
    if not n:
        raise ValueError("arquivo sem linhas")
