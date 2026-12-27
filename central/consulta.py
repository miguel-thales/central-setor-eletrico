"""Consulta livre: abre qualquer arquivo dos três catálogos, filtra e exporta.

A tela manda só identificadores; o endereço sai do catálogo guardado em disco.
"""
from __future__ import annotations

import re
import tempfile
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from . import catalogo, config
from .deposito import con, ler_json, limpar_cache, manifesto, obter, salvar_json
from .regulatorio import normalizar
from .rede import Cliente, FalhaRede

ABRE = ("PARQUET", "CSV")
VALIDADE = 3 * 3600        # segundos sem reconferir na fonte
MAX_XLSX = 100_000         # acima disso, só CSV

_travas: dict[str, threading.Lock] = defaultdict(threading.Lock)


class NaoAbre(ValueError):
    """Pedido que a tela não consegue atender; a mensagem vai para o usuário."""


# ---------------------------------------------------------------- arquivo local

def _recurso(fonte: str, conjunto: str, recurso: str) -> dict:
    c = catalogo.conjunto(fonte, conjunto) if fonte in catalogo.PORTAIS else None
    r = next((r for r in (c or {}).get("recursos", []) if r["id"] == recurso), None)
    if not r:
        raise NaoAbre("Arquivo não encontrado no catálogo.")
    return r


def abrir(fonte: str, conjunto: str, recurso: str) -> Path:
    """Caminho do Parquet local, baixando se preciso."""
    r = _recurso(fonte, conjunto, recurso)
    if r["formato"] not in ABRE:
        raise NaoAbre(f"Arquivo {r['formato'] or 'de formato não informado'}: abra pelo link da fonte.")
    for destino, m in manifesto().items():  # já veio na atualização automática
        if m.get("url") == r["url"] and (config.BRUTO / destino).exists():
            return config.BRUTO / destino

    nome = re.sub(r"\W+", "_", r["id"])
    alvo = config.CACHE / fonte / f"{nome}.parquet"
    ficha = alvo.with_suffix(".json")
    with _travas[str(alvo)]:
        antes = (ler_json(ficha, {}) or {}) if alvo.exists() else {}
        if antes and time.time() - antes["conferido"] < VALIDADE:
            return alvo
        try:
            b = obter(Cliente(fonte), r["url"], alvo, antes.get("etag"), r["formato"] == "CSV",
                      float(config.CFG["dados"]["arquivo_max_mb"]) * 1e6)
        except FalhaRede:
            if antes:  # fonte fora do ar: serve a cópia que já existe
                return alvo
            raise
        salvar_json(ficha, {"etag": b.etag or antes.get("etag"), "conferido": time.time()})
    limpar_cache()
    return alvo


# ---------------------------------------------------------------- colunas

@dataclass(frozen=True)
class Coluna:
    nome: str
    tipo: str   # texto | numero | data
    sql: str    # expressão com o valor tipado, para filtrar, ordenar e exportar


def _id(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def _de(arquivo: Path) -> str:
    return "read_parquet('" + str(arquivo).replace("\\", "/").replace("'", "''") + "')"


_NUMERICOS = re.compile(r"^(U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?|FLOAT|DOUBLE|DECIMAL.*)$")


@lru_cache(maxsize=128)
def _colunas(arquivo: str, _versao: float) -> tuple[Coluna, ...]:
    """Tipo de cada coluna. Texto que é todo número ou data ganha conversão.

    A inferência usa as primeiras 50 mil linhas; o valor mostrado é sempre o original.
    """
    de = _de(Path(arquivo))
    with con() as c:
        tipos = [(l[0], l[1]) for l in c.execute(f"describe select * from {de}").fetchall()]
        textos = [n for n, t in tipos if t == "VARCHAR"]
        testes = {}
        if textos:
            medidas = ", ".join(
                f"""count(x{i}), coalesce(bool_and(regexp_matches(x{i}, '^[-+]?[0-9.]*,?[0-9]+$')), false),
                    coalesce(bool_or(contains(x{i}, ',')), false),
                    coalesce(bool_or(regexp_matches(x{i}, '^0[0-9]') or length(x{i}) > 15), false),
                    coalesce(bool_and(regexp_matches(x{i}, '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}([ T][0-9:.]+)?$')), false),
                    coalesce(bool_and(regexp_matches(x{i}, '^[0-9]{{2}}/[0-9]{{2}}/[0-9]{{4}}$')), false)"""
                for i in range(len(textos))
            )
            amostra = ", ".join(f"nullif(trim({_id(n)}), '') x{i}" for i, n in enumerate(textos))
            r = c.execute(f"select {medidas} from (select {amostra} from {de} limit 50000)").fetchone()
            testes = {n: r[6 * i : 6 * i + 6] for i, n in enumerate(textos)}
    saida = []
    for nome, tipo in tipos:
        col = _id(nome)
        if _NUMERICOS.match(tipo):
            saida.append(Coluna(nome, "numero", col))
        elif tipo == "DATE" or tipo.startswith("TIMESTAMP"):
            saida.append(Coluna(nome, "data", col))
        elif nome in testes:
            n, numero, virgula, codigo, iso, br = testes[nome]
            if n and numero and not codigo:
                x = f"replace(replace(trim({col}), '.', ''), ',', '.')" if virgula else f"trim({col})"
                saida.append(Coluna(nome, "numero", f"try_cast({x} as double)"))
            elif n and iso:
                saida.append(Coluna(nome, "data", f"try_cast(trim({col}) as timestamp)"))
            elif n and br:
                saida.append(Coluna(nome, "data", f"try_strptime(trim({col}), '%d/%m/%Y')"))
            else:
                saida.append(Coluna(nome, "texto", col))
        else:
            saida.append(Coluna(nome, "texto", f"cast({col} as varchar)"))
    return tuple(saida)


def colunas(arquivo: Path) -> tuple[Coluna, ...]:
    return _colunas(str(arquivo), arquivo.stat().st_mtime)


# ---------------------------------------------------------------- filtros

# "is distinct from": quem pede "diferente de X" espera ver também as linhas vazias.
_COMPARA = {"igual": "=", "diferente": "is distinct from", "minimo": ">=", "maximo": "<="}


def _numero(v: str) -> float:
    v = v.strip()
    try:
        return float(v.replace(".", "").replace(",", ".") if "," in v else v)
    except ValueError:
        raise NaoAbre(f"“{v}” não é um número.") from None


def _data(v: str) -> date:
    for f in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(v.strip(), f).date()
        except ValueError:
            pass
    raise NaoAbre(f"“{v}” não é uma data. Use dd/mm/aaaa.")


def _onde(cols: tuple[Coluna, ...], filtros: list, busca: str) -> tuple[str, list]:
    por_nome = {c.nome: c for c in cols}
    cond, par = ["true"], []
    for f in filtros:
        if not isinstance(f, (list, tuple)) or len(f) != 3:
            raise NaoAbre("Filtro em formato inválido.")
        nome, op, valor = (str(x) for x in f)
        c = por_nome.get(nome)
        if not c:
            raise NaoAbre(f"A coluna “{nome}” não existe neste arquivo.")
        if op == "contem":
            cond.append(f"contains(lower(strip_accents(cast({_id(nome)} as varchar))), ?)")
            par.append(normalizar(valor))
        elif op in _COMPARA:
            if c.tipo == "numero":
                cond.append(f"{c.sql} {_COMPARA[op]} ?")
                par.append(_numero(valor))
            elif c.tipo == "data":
                cond.append(f"cast({c.sql} as date) {_COMPARA[op]} ?")
                par.append(_data(valor))
            else:
                cond.append(f"lower(strip_accents(trim({c.sql}))) {_COMPARA[op]} ?")
                par.append(normalizar(valor.strip()))
        else:
            raise NaoAbre("Operação de filtro desconhecida.")
    if busca.strip():
        tudo = "lower(strip_accents(concat_ws(' ', " + ", ".join(f"cast({_id(c.nome)} as varchar)" for c in cols) + ")))"
        for palavra in busca.split():
            cond.append(f"contains({tudo}, ?)")
            par.append(normalizar(palavra))
    return " and ".join(cond), par


def ver(arquivo: Path, filtros=(), busca="", ordem="", desc=False, pagina=0, por_pagina=50) -> dict:
    """Uma página de linhas, com o total que atende aos filtros."""
    cols = colunas(arquivo)
    onde, par = _onde(cols, list(filtros), busca)
    ordenar = ""
    if ordem:
        c = next((c for c in cols if c.nome == ordem), None)
        if not c:
            raise NaoAbre(f"A coluna “{ordem}” não existe neste arquivo.")
        # A posição no arquivo desempata: sem isso, linhas iguais poderiam se repetir entre páginas.
        ordenar = f"order by {c.sql} {'desc' if desc else 'asc'} nulls last, file_row_number"
    por_pagina = max(1, min(int(por_pagina), 500))
    with con() as c:
        total = c.execute(f"select count(*) from {_de(arquivo)} where {onde}", par).fetchone()[0]
        linhas = c.execute(
            f"select * exclude (file_row_number) from {_de(arquivo)[:-1]}, file_row_number = true) where {onde} {ordenar} limit ? offset ?",
            [*par, por_pagina, max(0, int(pagina)) * por_pagina],
        ).fetchall()
    return {
        "colunas": [{"nome": c.nome, "tipo": c.tipo} for c in cols], "total": total,
        "pagina": pagina, "por_pagina": por_pagina, "linhas": [list(l) for l in linhas],
    }


# ---------------------------------------------------------------- exportação

def _sem_sobra(c: Coluna) -> str:
    """O ONS completa textos com espaços no fim, e isso quebra um PROCV."""
    return f"trim({c.sql}) as {_id(c.nome)}"


def exportar(arquivo: Path, formato: str, filtros=(), busca="") -> Path:
    """Arquivo temporário com todas as linhas filtradas. Quem chama apaga."""
    cols = colunas(arquivo)
    onde, par = _onde(cols, list(filtros), busca)
    de = f"from {_de(arquivo)} where {onde}"
    if formato == "csv":
        # Ponto e vírgula, vírgula decimal e BOM: abre certo no Excel em português.
        campos = ", ".join(
            f"replace(cast({c.sql} as varchar), '.', ',') as {_id(c.nome)}" if c.tipo == "numero"
            else _sem_sobra(c) if c.tipo == "texto" else _id(c.nome) for c in cols
        )
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as f:
            corpo = Path(f.name)
        final = corpo.with_name(corpo.stem + "_bom.csv")
        try:
            with con() as c:
                alvo = str(corpo).replace("\\", "/").replace("'", "''")
                c.execute(f"copy (select {campos} {de}) to '{alvo}' (format csv, delimiter ';', header true)", par)
            with corpo.open("rb") as origem, final.open("wb") as saida:
                saida.write(b"\xef\xbb\xbf")
                while bloco := origem.read(1 << 20):
                    saida.write(bloco)
        finally:
            corpo.unlink(missing_ok=True)
        return final
    if formato != "xlsx":
        raise NaoAbre("Formato de exportação desconhecido.")
    with con() as c:
        n = c.execute(f"select count(*) {de}", par).fetchone()[0]
        if n > MAX_XLSX:
            raise NaoAbre(f"São {n:,} linhas. O Excel vai até {MAX_XLSX:,}: filtre mais ou exporte em CSV.".replace(",", "."))
        linhas = c.execute(f"select {', '.join(_sem_sobra(c) if c.tipo == 'texto' else f'{c.sql} as {_id(c.nome)}' for c in cols)} {de}", par).fetchall()
    return planilha([(c.nome, c.tipo) for c in cols], linhas)


def planilha(cols: list[tuple], linhas, nota: str = "") -> Path:
    """Grava um .xlsx temporário com cabeçalho fixo e filtro. Cada coluna é (nome, tipo) ou (nome, tipo, casas decimais)."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Dados")
    ws.freeze_panes = "A2"
    for i, (nome, *_) in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = min(48, max(12, len(nome) + 2))
    # As casas decimais só mudam como o número aparece; a célula guarda o valor inteiro.
    formatos = [None if len(c) < 3 or c[2] is None else "#,##0" + ("." + "0" * min(c[2], 8) if c[2] > 0 else "") for c in cols]

    def celula(v, tipo, formato):
        if tipo == "data" and isinstance(v, str):
            try:
                v = datetime.fromisoformat(v)
            except ValueError:
                pass
        if isinstance(v, datetime) and not (v.hour or v.minute):
            v = v.date()
        c = WriteOnlyCell(ws, value=v)
        if isinstance(v, str):
            c.data_type = "s"  # texto que começa com "=" não vira fórmula
        elif isinstance(v, datetime):
            c.number_format = "dd/mm/yyyy hh:mm"
        elif isinstance(v, date):
            c.number_format = "dd/mm/yyyy"
        elif formato and isinstance(v, (int, float)):
            c.number_format = formato
        return c

    titulo = []
    for nome, *_ in cols:
        c = WriteOnlyCell(ws, value=nome)
        c.font = Font(bold=True)
        titulo.append(c)
    ws.append(titulo)
    n = 1
    for l in linhas:
        ws.append([celula(v, c[1], f) for v, c, f in zip(l, cols, formatos)])
        n += 1
    if cols:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{n}"
    if nota:
        aba = wb.create_sheet("Fonte")
        for parte in nota.split("\n"):
            aba.append([parte])
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        destino = Path(f.name)
    wb.save(destino)
    return destino
