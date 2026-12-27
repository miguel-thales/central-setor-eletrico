"""Índices climáticos públicos da NOAA: El Niño, Atlântico tropical, PDO e Oscilação Antártica.

Cada arquivo de texto vira um Parquet em bruto/<chave>/. Para acrescentar outro índice: um item em ARQUIVOS, uma função
que devolva as linhas e a série em series.py. Se o dado já está em planilha, basta a pasta externos/ (externos/LEIA-ME.md).
"""
from __future__ import annotations

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .. import config
from ..deposito import Relatorio, anotar, con, gravar, lista_sql, manifesto
from ..rede import AcessoBloqueado, Cliente, FalhaRede

CPC = "https://www.cpc.ncep.noaa.gov/"
PSL = "https://psl.noaa.gov/data/correlation/"

# Cada trimestre móvel vai para o mês central: DJF -> janeiro, JFM -> fevereiro...
_TRIMESTRES = {s: i for i, s in enumerate("DJF JFM FMA MAM AMJ MJJ JJA JAS ASO SON OND NDJ".split(), 1)}
_MESES = {s: i for i, s in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
_REGIOES = {"NINO12": "Niño 1+2", "NINO3": "Niño 3", "NINO34": "Niño 3.4", "NINO4": "Niño 4"}
_NUMERO = re.compile(r"-?\d+\.\d+")


def _mes(ano, mes) -> str:
    return f"{int(ano):04d}-{int(mes):02d}-01"


def trimestral(texto: str) -> list[tuple]:
    """RONI e ONI: “SON 2026 2.15”. O valor é a última coluna."""
    partes = (l.split() for l in texto.splitlines())
    return [(_mes(p[1], _TRIMESTRES[p[0]]), float(p[-1])) for p in partes if len(p) in (3, 4) and p[0] in _TRIMESTRES]


def mensal(texto: str) -> list[tuple]:
    """Oscilação Antártica: “2026 11 0.9945”."""
    partes = (l.split() for l in texto.splitlines())
    return [(_mes(p[0], p[1]), float(p[2])) for p in partes if len(p) == 3 and p[0].isdigit()]


def anual(texto: str) -> list[tuple]:
    """Uma linha por ano, doze meses. Há números colados (-1.1-999.9), e a falta vem como -999.9, -99.99 ou 99.99."""
    linhas = []
    for linha in texto.splitlines():
        ano, valores = re.match(r"\s*(\d{4})(?=[\s-])", linha), [float(v) for v in _NUMERO.findall(linha)]
        if ano and len(valores) == 12:
            linhas += [(_mes(ano[1], m), v) for m, v in enumerate(valores, 1) if abs(v) < 90]
    return linhas


def soi(texto: str) -> list[tuple]:
    """O arquivo traz a anomalia e, embaixo, o índice padronizado, que é o que se usa."""
    return anual(texto.partition("STANDARDIZED")[2])


def nino(texto: str) -> list[tuple]:
    """Regiões Niño, por mês ou por semana. A ordem das colunas muda entre os arquivos, então sai do cabeçalho."""
    linhas, regioes = [], []
    for linha in texto.upper().splitlines():
        if len(regioes) != 4:
            nomes = (re.sub(r"[^A-Z0-9]", "", t).removeprefix("R") for t in linha.split())
            regioes = [_REGIOES[n] for n in nomes if n in _REGIOES]
            continue
        if m := re.match(r"\s*(\d{2})([A-Z]{3})(\d{4})\s", linha):
            data = f"{m[3]}-{_MESES[m[2]]:02d}-{m[1]}"
        elif m := re.match(r"\s*(\d{4})\s+(\d{1,2})\s", linha):
            data = _mes(m[1], m[2])
        else:
            continue
        v = [float(x) for x in _NUMERO.findall(linha[m.end():])]
        if len(v) in (4, 8):  # só a anomalia relativa, ou temperatura e anomalia
            n = len(v) // 4
            linhas += [(data, r, *v[i * n : (i + 1) * n]) for i, r in enumerate(regioes)]
    return linhas


@dataclass(frozen=True)
class Arquivo:
    chave: str
    url: str
    ler: Callable[[str], list[tuple]]
    campos: tuple[str, ...]
    minimo: int                 # menos linhas que isso: não veio o arquivo esperado
    limite: float = 15          # valor maior que isso, em módulo, não existe na natureza


ARQUIVOS = [
    Arquivo("roni", CPC + "data/indices/RONI.ascii.txt", trimestral, ("anomalia",), 900),
    Arquivo("oni", CPC + "data/indices/oni.ascii.txt", trimestral, ("anomalia",), 900),
    Arquivo("nino_mensal", CPC + "data/indices/sstoi.indices", nino, ("tsm", "anomalia"), 2000),
    Arquivo("nino_mensal_rel", CPC + "data/indices/rel_mthsst9120.txt", nino, ("relativa",), 2000),
    Arquivo("nino_semanal", CPC + "data/indices/wksst9120.for", nino, ("tsm", "anomalia"), 9000),
    Arquivo("nino_semanal_rel", CPC + "data/indices/rel_wksst9120.txt", nino, ("relativa",), 9000),
    Arquivo("soi", CPC + "data/indices/soi", soi, ("indice",), 900),
    Arquivo("aao", CPC + "products/precip/CWlink/daily_ao_index/aao/monthly.aao.index.b79.current.ascii", mensal, ("indice",), 550),
    Arquivo("pdo", "https://www.ncei.noaa.gov/pub/data/cmb/ersst/v5/index/ersst.v5.pdo.dat", anual, ("indice",), 2000),
    Arquivo("tna", PSL + "tna.data", anual, ("anomalia",), 900),
    Arquivo("tsa", PSL + "tsa.data", anual, ("anomalia",), 900),
]


def _guardar(a: Arquivo, texto: str, fonte: str) -> None:
    """Confere e grava. Arquivo estranho sobe erro, e o anterior continua valendo."""
    linhas, destino = a.ler(texto), config.BRUTO / a.chave / "atual.parquet"
    if len(linhas) < a.minimo:
        raise FalhaRede(f"o arquivo da {fonte} mudou de formato: li {len(linhas)} valores e esperava ao menos {a.minimo}")
    for campo, valores in zip(reversed(a.campos), zip(*(l[::-1] for l in linhas))):
        limite = 45 if campo == "tsm" else a.limite
        if ruim := next((v for v in valores if abs(v) > limite), None):
            raise FalhaRede(f"o arquivo da {fonte} traz valor impossível ({ruim})")
    colunas = ("data date", *(["dim varchar"] if len(linhas[0]) > 1 + len(a.campos) else []), *(f"{c} double" for c in a.campos))
    with con() as c:
        if destino.exists():
            antes = c.execute(f"select cast(max(data) as varchar) from read_parquet({lista_sql([destino])})").fetchone()[0]
            if antes and max(l[0] for l in linhas) < antes:
                raise FalhaRede(f"o arquivo da {fonte} termina antes do que já está guardado ({antes})")
        c.execute(f"create table t ({', '.join(colunas)})")
        c.executemany(f"insert into t values ({', '.join('?' * len(colunas))})", linhas)
        gravar("select * from t order by all", destino, c)


def colher(fonte: str, arquivos: list[Arquivo]) -> Relatorio:
    """Baixa os arquivos de texto de uma fonte e grava os que mudaram."""
    rel, cliente, antes = Relatorio(fonte), Cliente(fonte), manifesto()
    agora = datetime.now().isoformat(timespec="seconds")

    def um(a: Arquivo):
        nome = f"{a.chave}/atual.parquet"
        try:
            r = cliente.pedir(a.url)
            resumo = hashlib.sha1(r.content).hexdigest()
            anterior = antes.get(nome, {})
            # Estes servidores não mandam ETag em todos os arquivos: a comparação é pelo conteúdo.
            novo = anterior.get("resumo") != resumo or not (config.BRUTO / nome).exists()
            if novo:
                _guardar(a, r.text, fonte.upper())
            return a, nome, novo, anterior | {"url": a.url, "conferido": agora, "resumo": resumo} | (
                {"baixado": agora, "modificado": r.headers.get("Last-Modified")} if novo else {})
        except AcessoBloqueado as e:
            rel.bloqueio = str(e)
            return a, nome, None, str(e)
        except FalhaRede as e:
            return a, nome, None, str(e)

    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        feitos = list(ex.map(um, arquivos))
    for a, nome, novo, registro in feitos:
        if novo is None:
            rel.falhas.append((a.chave, registro))
        elif novo:
            rel.novos.append(nome)
        else:
            rel.iguais += 1
    anotar({nome: registro for _, nome, novo, registro in feitos if novo is not None})
    return rel


def atualizar(aviso=lambda _: None) -> Relatorio:
    aviso("NOAA: índices climáticos")
    return colher("noaa", ARQUIVOS)
