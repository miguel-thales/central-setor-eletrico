"""Armazenamento local: arquivos brutos, manifesto e Parquet via DuckDB."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache, wraps
from pathlib import Path
from typing import Callable, Iterable

import duckdb

from . import config
from .rede import AcessoBloqueado, Baixado, Cliente, FalhaRede, trocar

_trava = threading.RLock()


# ---------------------------------------------------------------- memória

def versao() -> str:
    """Muda quando qualquer dado local muda."""
    marcas = []
    for pasta in (config.SERIES, config.TABELAS, config.ESTADO):
        for a in sorted(pasta.glob("*")):
            if a.name in ("atualizando.trava", "situacao.json") or a.name.endswith(".parte"):
                continue
            try:
                marcas.append(f"{a.name}{a.stat().st_mtime_ns}")
            except FileNotFoundError:
                continue
    referencia = config.RAIZ / "referencias" / "limites_pld.csv"
    marcas.append(str(referencia.stat().st_mtime_ns if referencia.exists() else 0))
    marcas.append(date.today().isoformat())  # tarifas vigentes dependem do dia
    return hashlib.sha1("".join(marcas).encode()).hexdigest()[:16]


def guardado(f):
    """A conta se refaz só quando algum dado muda: a Mesa e a página da análise leem o mesmo resultado. Quem lê não altera."""
    feito = lru_cache(maxsize=8)(lambda _versao, *partes: f(*partes))

    @wraps(f)
    def ler(*partes):
        return feito(versao(), *partes)

    ler.cache_clear = feito.cache_clear
    return ler


# ---------------------------------------------------------------- DuckDB

def con() -> duckdb.DuckDBPyConnection:
    """Conexão em memória. Os dados ficam em Parquet, então não há trava de banco."""
    c = duckdb.connect()
    c.execute("set threads = 4")
    return c


def lista_sql(arquivos: Iterable[Path]) -> str:
    itens = [str(a).replace("\\", "/").replace("'", "''") for a in arquivos]
    if not itens:
        raise FileNotFoundError("nenhum arquivo bruto para esta série")
    return "[" + ", ".join(f"'{i}'" for i in itens) + "]"


def ler_parquet(arquivos: Iterable[Path]) -> str:
    return f"read_parquet({lista_sql(arquivos)}, union_by_name = true)"


def gravar(sql: str, destino: Path, c: duckdb.DuckDBPyConnection | None = None) -> int:
    """Grava o resultado do SELECT em Parquet, trocando o arquivo só no fim. Sem nenhuma linha sobe erro, e o arquivo anterior continua valendo."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(f"{destino.name}.{os.getpid()}.parte")
    alvo = str(parcial).replace("\\", "/").replace("'", "''")
    propria = c is None
    c = c or con()
    try:
        try:
            c.execute(f"copy ({sql}) to '{alvo}' (format parquet, compression zstd)")
            n = c.execute(f"select count(*) from read_parquet('{alvo}')").fetchone()[0]
        finally:
            if propria:
                c.close()
        if not n:
            raise ValueError("veio sem linhas")
        trocar(parcial, destino)
    finally:
        parcial.unlink(missing_ok=True)
    return n


def gravar_tabela(t, destino: Path, dias: bool = True) -> int:
    """Grava um DataFrame em Parquet. Coluna de tempo vira dia, sem hora, a não ser com dias=False."""
    with con() as c:
        c.register("t", t)
        datas = ", ".join(f"cast({x} as date) as {x}" for x in t.columns if dias and t[x].dtype.kind == "M")
        return gravar(f"select * {f'replace ({datas})' if datas else ''} from t", destino, c)


def csv_para_parquet(origem: Path, destino: Path) -> int:
    """CSV da ANEEL/CCEE (ponto e vírgula, tudo texto) para Parquet."""
    amostra = origem.open("rb").read(1 << 20)
    try:
        amostra.decode("utf-8")
        codificacao = "utf-8"
    except UnicodeDecodeError as e:
        # Corte no meio de um caractere no fim da amostra não é erro de codificação.
        codificacao = "utf-8" if e.start > len(amostra) - 4 else "latin-1"
    cabecalho = amostra.split(b"\n", 1)[0]
    sep = max(";,\t|", key=lambda s: cabecalho.count(s.encode()))
    if codificacao == "latin-1":
        texto = origem.read_text("latin-1")
        origem = origem.with_suffix(".utf8.csv")
        origem.write_text(texto, "utf-8", newline="")
    caminho = str(origem).replace("\\", "/").replace("'", "''")
    try:
        return gravar(
            f"select * from read_csv('{caminho}', delim='{sep}', quote='\"', escape='\"', header=true, "
            "all_varchar=true, null_padding=true, strict_mode=false, max_line_size=20000000)",
            destino,
        )
    except ValueError as e:
        raise FalhaRede(f"o arquivo {e}") from None
    finally:
        if origem.suffixes[-2:] == [".utf8", ".csv"]:
            origem.unlink()


# ---------------------------------------------------------------- manifesto

def _arquivo_manifesto() -> Path:
    return config.ESTADO / "manifesto.json"


def manifesto() -> dict:
    with _trava:
        try:
            return json.loads(_arquivo_manifesto().read_text("utf-8"))
        except (FileNotFoundError, ValueError):
            return {}


def anotar(entradas: dict[str, dict]) -> None:
    """Grava entradas no manifesto sem perder as de outra fonte que esteja rodando junto."""
    with _trava:
        m = manifesto()
        m.update(entradas)
        salvar_json(_arquivo_manifesto(), m)


def salvar_json(arquivo: Path, dado) -> None:
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    parcial = arquivo.with_name(f"{arquivo.name}.{os.getpid()}.parte")
    parcial.write_text(json.dumps(dado, ensure_ascii=False, separators=(",", ":")), "utf-8")
    trocar(parcial, arquivo)


def ler_json(arquivo: Path, padrao=None):
    try:
        return json.loads(arquivo.read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return padrao


# ---------------------------------------------------------------- sincronização

@dataclass(frozen=True)
class Remoto:
    """Um arquivo da fonte e onde ele fica em `bruto/`."""

    url: str
    destino: str             # caminho relativo, sempre .parquet
    recente: bool = True     # False: histórico, reconferido de tempos em tempos
    csv: bool = False        # True: chega em CSV e é convertido
    resumo: str = ""         # SELECT sobre {origem}: o arquivo é grande, e só o resultado fica em disco

    @property
    def marca(self) -> str:
        """Muda junto com o resumo: aí o arquivo precisa vir de novo."""
        return hashlib.sha1(self.resumo.encode()).hexdigest()[:12] if self.resumo else ""


@dataclass
class Relatorio:
    fonte: str
    novos: list[str] = field(default_factory=list)
    iguais: int = 0
    falhas: list[tuple[str, str]] = field(default_factory=list)
    bloqueio: str | None = None

    def juntar(self, outro: "Relatorio") -> "Relatorio":
        self.novos += outro.novos
        self.iguais += outro.iguais
        self.falhas += outro.falhas
        self.bloqueio = self.bloqueio or outro.bloqueio
        return self


def obter(cliente: Cliente, url: str, alvo: Path, etag: str | None = None, csv: bool = False,
          limite: float = float("inf")) -> Baixado:
    """Traz um arquivo para `alvo` (.parquet), convertendo se vier em CSV."""
    if not csv:
        return cliente.baixar(url, alvo, etag, limite)
    texto = alvo.with_suffix(".csv")
    try:
        b = cliente.baixar(url, texto, etag, limite)
        if b.mudou:
            csv_para_parquet(texto, alvo)
    finally:
        texto.unlink(missing_ok=True)
    return b


def _resumido(cliente: Cliente, r: Remoto, alvo: Path, etag: str | None) -> Baixado:
    """Traz o arquivo para um provisório, grava em `alvo` só o resumo e apaga o resto."""
    inteiro = alvo.with_suffix(".inteiro")
    try:
        b = cliente.baixar(r.url, inteiro, etag)
        if b.mudou:
            try:
                gravar(r.resumo.replace("{origem}", ler_parquet([inteiro])), alvo)
            except ValueError as e:
                raise FalhaRede(f"o arquivo {e}") from None
    finally:
        inteiro.unlink(missing_ok=True)
    return b


def podar(chave: str, manter: set[str]) -> None:
    """Apaga de bruto/<chave>/ os arquivos que saíram da janela que a central guarda."""
    velhos = [a for a in brutos(chave) if a.stem not in manter]
    for a in velhos:
        a.unlink(missing_ok=True)
    if velhos:
        with _trava:
            m = manifesto()
            salvar_json(_arquivo_manifesto(), {k: v for k, v in m.items() if k not in {f"{chave}/{a.name}" for a in velhos}})


def sincronizar(
    cliente: Cliente, remotos: list[Remoto], aviso: Callable[[str], None] = lambda _: None
) -> Relatorio:
    """Baixa só o que mudou. Arquivo que falhar mantém a versão anterior no disco."""
    rel = Relatorio(cliente.fonte)
    m = manifesto()
    revisar = timedelta(days=float(config.CFG["atualizacao"]["revisar_historico_dias"]))
    agora = datetime.now()

    def precisa(r: Remoto) -> bool:
        atual = m.get(r.destino)
        if r.recente or not atual or atual.get("resumo", "") != r.marca or not (config.BRUTO / r.destino).exists():
            return True
        return agora - datetime.fromisoformat(atual["conferido"]) > revisar

    fila = [r for r in remotos if precisa(r)]
    rel.iguais = len(remotos) - len(fila)
    parar = threading.Event()

    def uma(r: Remoto):
        if parar.is_set():
            return r, None, "não tentado após bloqueio"
        alvo = config.BRUTO / r.destino
        antes = m.get(r.destino, {})
        etag = antes.get("etag") if alvo.exists() and antes.get("url") == r.url and antes.get("resumo", "") == r.marca else None
        try:
            return r, _resumido(cliente, r, alvo, etag) if r.resumo else obter(cliente, r.url, alvo, etag, r.csv), None
        except AcessoBloqueado as e:
            parar.set()
            rel.bloqueio = str(e)
            return r, None, str(e)
        except (FalhaRede, duckdb.Error, OSError) as e:
            return r, None, (str(e) if isinstance(e, FalhaRede) else f"{type(e).__name__}: {e}")[:300]

    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        for i, (r, b, erro) in enumerate(ex.map(uma, fila), 1):
            if erro:
                rel.falhas.append((r.destino, erro))
                continue
            registro = m.setdefault(r.destino, {})
            registro["conferido"] = agora.isoformat(timespec="seconds")
            if b.mudou:
                rel.novos.append(r.destino)
                registro.update(
                    url=r.url, etag=b.etag, modificado=b.modificado, bytes=b.bytes,
                    baixado=agora.isoformat(timespec="seconds"), **({"resumo": r.marca} if r.resumo else {}),
                )
            else:
                rel.iguais += 1
            if i % 25 == 0:
                aviso(f"{cliente.fonte.upper()}: {i} de {len(fila)} arquivos")
    anotar({r.destino: m[r.destino] for r in fila if r.destino in m})
    return rel


def brutos(chave: str) -> list[Path]:
    """Arquivos brutos de um conjunto, em ordem."""
    return sorted((config.BRUTO / chave).glob("*.parquet"))


def limpar_cache() -> None:
    """Mantém o cache do catálogo abaixo do limite, apagando os menos usados."""
    limite = float(config.CFG["dados"]["cache_max_gb"]) * 1e9
    arquivos = sorted(
        (a for a in config.CACHE.rglob("*") if a.is_file()), key=lambda a: a.stat().st_atime, reverse=True
    )
    total = 0
    for a in arquivos:
        total += a.stat().st_size
        if total > limite and time.time() - a.stat().st_atime > 600:
            a.unlink(missing_ok=True)
