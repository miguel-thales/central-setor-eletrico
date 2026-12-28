"""ONS: carga programada e verificada por meia hora, da API aberta do portal (conjuntos carga-energia-programada e carga-energia-verificada).

Ela vai mais longe que os arquivos diários: a verificada chega à última meia hora e a programada, ao dia seguinte. Responde até três meses por
chamada; a cada atualização a central pede só os últimos dias, que o ONS ainda corrige, e o que faltar desde a última vez.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .. import config
from ..deposito import Relatorio, anotar, con, gravar_tabela, ler_parquet
from ..rede import AcessoBloqueado, Cliente, FalhaRede, NaoEncontrado

API = "https://apicarga.ons.org.br/prd"
AREAS = {"SE": "SECO", "S": "S", "NE": "NE", "N": "N"}
CAMPOS = {"programada": "val_cargaglobalprogramada", "verificada": "val_cargaglobal"}
POR_CHAMADA, GUARDA, REVISAO = 85, 89, 3     # dias: em cada chamada, de meia em meia hora no disco, e que se pedem de novo
HISTORIA = config.RAIZ / "referencias" / "carga_programada.parquet"  # dia, dim e mwmed, de março de 2021 a dezembro de 2026
_ATE_O_INICIO = pd.Timedelta(hours=3, minutes=30)  # a API dá o fim de cada meia hora, em UTC


def guardada(qual: str) -> Path:
    return config.BRUTO / "carga_api" / f"{qual}.parquet"


def _ler(a: Path, colunas: str) -> pd.DataFrame:
    with con() as c:
        return c.execute(f"select {colunas} from {ler_parquet([a])}").df()


def meia_hora(qual: str) -> pd.DataFrame:
    """[data, dim, mw]: o começo de cada meia hora, em Brasília."""
    if not guardada(qual).exists():
        return pd.DataFrame({"data": pd.Series(dtype="datetime64[us]"), "dim": pd.Series(dtype=str), "mw": pd.Series(dtype=float)})
    return _ler(guardada(qual), "data, dim, mw")


def _pedir(cliente: Cliente, qual: str, dim: str, de: date, ate: date) -> pd.DataFrame:
    try:
        corpo = cliente.json(f"{API}/carga{qual}", dat_inicio=de.isoformat(), dat_fim=ate.isoformat(), cod_areacarga=AREAS[dim])
    except NaoEncontrado:  # o programa de amanhã ainda não saiu
        return meia_hora("")
    t = pd.DataFrame(corpo, columns=["din_referenciautc", CAMPOS[qual]])
    t = pd.DataFrame({"data": pd.to_datetime(t["din_referenciautc"], utc=True).dt.tz_localize(None) - _ATE_O_INICIO, "dim": dim, "mw": pd.to_numeric(t[CAMPOS[qual]])})
    t = t[t["mw"] > 0]  # as horas que ainda não chegaram vêm com zero
    if len(t) and not (t["mw"].between(500, 150_000).all() and (t["data"].dt.minute % 30 == 0).all()):
        raise ValueError("carga fora do que faz sentido")
    return t


def _desde(qual: str, tem: pd.DataFrame, hoje: date) -> date:
    """Com três meses guardados, só os últimos dias. Sem eles, os três meses e, na programada, o que vier depois do fim da história."""
    inicio = hoje - timedelta(days=GUARDA)
    if len(tem) and tem["data"].min().date() <= inicio + timedelta(days=REVISAO):
        return tem["data"].max().date() - timedelta(days=REVISAO)
    if qual == "programada" and not len(tem) and HISTORIA.exists():
        inicio = min(inicio, _ler(HISTORIA, "max(cast(dia as date)) dia")["dia"][0].date() - timedelta(days=REVISAO))
    return max(inicio, date(2021, 3, 5))  # onde a API começa


def atualizar(aviso=lambda _: None, hoje: date | None = None) -> Relatorio:
    rel, cliente, hoje = Relatorio("ons"), Cliente("ons_api"), hoje or date.today()
    aviso("ONS: carga programada e verificada")
    for qual in CAMPOS:
        tem, fim = meia_hora(qual), hoje + timedelta(days=1)
        de = _desde(qual, tem, hoje)
        partes = [(dim, a, min(fim, a + timedelta(days=POR_CHAMADA - 1))) for dim in AREAS for a in (de + timedelta(days=k) for k in range(0, (fim - de).days + 1, POR_CHAMADA))]
        try:
            with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
                novos = pd.concat(list(ex.map(lambda p: _pedir(cliente, qual, *p), partes)), ignore_index=True)
        except AcessoBloqueado as e:
            rel.bloqueio = str(e)
            return rel
        except (FalhaRede, ValueError, KeyError, TypeError) as e:
            rel.falhas.append((f"carga {qual}", str(e)[:300]))
            continue
        tudo = pd.concat([tem, novos], ignore_index=True).drop_duplicates(["data", "dim"], keep="last").sort_values(["dim", "data"])
        if qual == "verificada":
            tudo = tudo[tudo["data"] >= pd.Timestamp(hoje - timedelta(days=GUARDA))]
        if not len(tudo) or tudo.reset_index(drop=True).equals(tem.sort_values(["dim", "data"]).reset_index(drop=True)):
            rel.iguais += 1
            continue
        guardada(qual).parent.mkdir(parents=True, exist_ok=True)
        gravar_tabela(tudo, guardada(qual), dias=False)
        agora = datetime.now().isoformat(timespec="seconds")
        anotar({f"carga_api/{qual}.parquet": {"conferido": agora, "url": f"{API}/carga{qual}", "baixado": agora}})
        rel.novos.append(f"carga_api/{qual}.parquet")
    return rel
