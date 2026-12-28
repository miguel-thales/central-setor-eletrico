"""Temperatura a 2 m: a máxima e a mínima de cada dia, previstas por GEFS e ECMWF, e a medida nos aeroportos, de hora em hora.

Só entram as rodadas das 00Z, e cada uma cobre 15 dias, a começar pelo próprio dia dela. O dia da previsão é o UTC, das 21h da véspera às
21h em Brasília: a mínima sai da madrugada e a máxima, da tarde.

GEFS (NOAA): média dos 31 membros. De cada dia vêm quatro campos: as máximas das duas janelas da tarde e as mínimas das duas da madrugada.
ECMWF: 50 cenários, sem média pronta. São 2.550 campos, uns 800 MB por rodada. Quem faz essa conta é o robô do site, uma vez por dia; a
central de cada máquina baixa de lá o resultado, de 1 MB (config.toml, [previsao] site).
Medida: boletins METAR dos aeroportos, pelo serviço da NOAA.
"""
from __future__ import annotations

import io
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .. import ajuste, config
from ..deposito import Relatorio, anotar, con, gravar_tabela, ler_parquet
from ..grades import para_diaria
from ..rede import AcessoBloqueado, Cliente, FalhaRede
from . import chuva
from .modelos import ECMWF, GEFS, campo_ecmwf, cenarios_ecmwf, datas, janela_gefs, salvar

DIAS = 15
GUARDAR = 4                        # rodadas do ECMWF publicadas no site, para a versão local
MANTER = 10                        # rodadas de cada modelo que ficam no disco: a página usa as duas últimas
METAR = "https://aviationweather.gov/api/data/metar"
POR_PEDIDO, ALCANCE = 400, 336     # boletins que o serviço entrega por vez, e até quantas horas atrás ele vai
SOBRA = 8                          # horas a mais em cada pedido: boletim atrasado
_KELVIN = 273.15


def pasta(modelo: str) -> Path:
    return config.BRUTO / f"temperatura_{modelo}"


def guardadas(modelo: str) -> list[date]:
    return datas(pasta(modelo))


def _faltam(fonte: str, quantas: int, aviso, fazer) -> Relatorio:
    """As rodadas que faltam entre as mais recentes, da mais nova para a mais velha."""
    rel, tem = Relatorio(fonte), set(guardadas(fonte))
    for rodada in (chuva._hoje() - timedelta(days=k) for k in range(quantas)):
        if rodada in tem:
            rel.iguais += 1
            continue
        aviso(f"{fonte.upper()}, temperatura da rodada de {rodada:%d/%m}")
        if chuva._colher(rel, f"temperatura, rodada de {rodada:%d/%m}", lambda: fazer(rodada)) is None:
            break
    for velha in guardadas(fonte)[:-MANTER]:
        (pasta(fonte) / f"{velha}.npz").unlink()
    return rel


# ---------------------------------------------------------------- GEFS

def dia_gefs(cliente: Cliente, rodada: date, k: int) -> np.ndarray:
    """[máxima e mínima, célula de DIARIA] do dia `k` da rodada, em °C."""
    def janela(hora: int, variavel: str) -> np.ndarray:
        c = janela_gefs(cliente, rodada, hora, variavel, "2 m above ground", variavel[1:].lower(), "K")
        return para_diaria(c.v, c.grade) - _KELVIN

    h = 24 * k
    return np.array([np.maximum(janela(h + 24, "TMAX"), janela(h + 18, "TMAX")), np.minimum(janela(h + 6, "TMIN"), janela(h + 12, "TMIN"))])


def _rodada_gefs(cliente: Cliente, rodada: date) -> tuple[str, dict]:
    ultimo = dia_gefs(cliente, rodada, DIAS - 1)  # primeiro o último: se ele não saiu, a rodada ainda está sendo feita
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        t = np.array([*ex.map(lambda k: dia_gefs(cliente, rodada, k), range(DIAS - 1)), ultimo])
    _conferir(t)
    return salvar(pasta("gefs"), rodada, max=t[:, 0].astype(np.float16), min=t[:, 1].astype(np.float16)), chuva._registro(f"{GEFS}/gefs.{rodada:%Y%m%d}/")


def gefs(aviso=lambda _: None) -> Relatorio:
    cliente = Cliente("gefs")
    return _faltam("gefs", chuva.RODADAS, aviso, lambda r: _rodada_gefs(cliente, r))


def _conferir(t: np.ndarray) -> None:
    t = np.asarray(t, float)  # guardada em meia precisão, a soma de um dia inteiro estouraria
    if not (np.nanmin(t) > -30 and np.nanmax(t) < 55 and np.nanmean(t[:, 0] - t[:, 1]) > 2):
        raise ValueError("a temperatura prevista não faz sentido")


# ---------------------------------------------------------------- ECMWF

def janelas_ecmwf(k: int) -> list[tuple[int, str, int]]:
    """(hora final, variável, máxima 0 ou mínima 1) do dia `k`. Até o 6º dia os extremos vêm a cada 3 horas; depois, a cada 6."""
    h = 24 * k
    return [(h + 18, "mx2t3", 0), (h + 21, "mx2t3", 0), (h + 9, "mn2t3", 1), (h + 12, "mn2t3", 1)] if h < 144 else [(h + 18, "mx2t6", 0), (h + 24, "mx2t6", 0), (h + 12, "mn2t6", 1)]


def _rodada_ecmwf(cliente: Cliente, rodada: date, aviso) -> tuple[str, dict]:
    """Média dos cenários em DIARIA e, em cada cidade, os cenários um a um."""
    lat, lon = ajuste.celulas("ecmwf")
    fora = lambda c: (np.rint((lat - c.grade[0]) / c.grade[1]).astype(int), np.rint(((lon - c.grade[3]) % 360) / c.grade[4]).astype(int) % c.grade[5])
    media, cidades = np.empty((DIAS, 2, 8811)), []

    def ler(onde, hora, variavel):
        c = campo_ecmwf(cliente, onde, rodada, hora, variavel, hora - int(variavel[-1]), "K")
        return para_diaria(c.v, c.grade) - _KELVIN, c.v[fora(c)] - _KELVIN

    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        for k in reversed(range(DIAS)):
            extremos: list[list] = [[], []]
            for hora, variavel, qual in janelas_ecmwf(k):
                campos = [*ex.map(lambda onde: ler(onde, hora, variavel), cenarios_ecmwf(cliente, ECMWF[0], rodada, hora, variavel))]
                extremos[qual].append([np.array(x) for x in zip(*campos)])
            juntos = [[f.reduce(x) for x in zip(*lado)] for f, lado in zip((np.maximum, np.minimum), extremos)]  # por cenário, antes da média
            media[k] = [lado[0].mean(axis=0) for lado in juntos]
            cidades.append([lado[1] for lado in juntos])
            aviso(f"ECMWF, temperatura de {rodada:%d/%m}: {DIAS - k} de {DIAS} dias")
    _conferir(media)
    return (salvar(pasta("ecmwf"), rodada, max=media[:, 0].astype(np.float16), min=media[:, 1].astype(np.float16),
                          cidades=np.array(cidades[::-1]).astype(np.float16), quais=ajuste.assinatura("ecmwf")), chuva._registro(f"{ECMWF[0]}/{rodada:%Y%m%d}/"))


def _do_site(cliente: Cliente, site: str, rodada: date) -> tuple[str, dict]:
    url = f"{site.rstrip('/')}/dados/pronto/temperatura_ecmwf/{rodada}.npz"
    with np.load(io.BytesIO(cliente.pedir(url).content)) as z:
        campos = {k: z[k] for k in ("max", "min", "cidades", "quais")}
    if campos["max"].shape != (DIAS, 8811) or campos["quais"].tolist() != ajuste.assinatura("ecmwf").tolist():
        raise ValueError("o site traz a temperatura do ECMWF para outras cidades ou células: atualize o código da versão local")
    _conferir(np.stack([campos["max"], campos["min"]], axis=1))
    return salvar(pasta("ecmwf"), rodada, **campos), chuva._registro(url)


def ecmwf(aviso=lambda _: None) -> Relatorio:
    """No robô do site, faz a conta dos 50 cenários da rodada nova. Nas outras máquinas, baixa de lá as que ele guarda."""
    p = config.CFG["previsao"]
    if not p["ecmwf"]:
        return Relatorio("ecmwf")
    for r in guardadas("ecmwf"):  # se a conta das cidades mudou de célula, a rodada guardada não serve mais
        with np.load(pasta("ecmwf") / f"{r}.npz") as z:
            vale = z["quais"].tolist() == ajuste.assinatura("ecmwf").tolist()
        if not vale:
            (pasta("ecmwf") / f"{r}.npz").unlink()
    if p["site"] and os.environ.get("GITHUB_ACTIONS") != "true":
        site = Cliente("monitor")  # outra página do GitHub, com o mesmo trato
        return _faltam("ecmwf", GUARDAR, aviso, lambda r: _do_site(site, p["site"], r))
    cliente = Cliente("ecmwf_nuvem")
    return _faltam("ecmwf", 2 if guardadas("ecmwf") else 3, aviso, lambda r: _rodada_ecmwf(cliente, r, aviso))


# ---------------------------------------------------------------- medida

def _arquivo_horas() -> Path:
    return config.BRUTO / "metar" / "horas.parquet"


def horas() -> pd.DataFrame:
    """Boletins guardados: estacao, hora (UTC, sem fuso) e t."""
    if not (a := _arquivo_horas()).exists():
        return pd.DataFrame({"estacao": pd.Series(dtype=str), "hora": pd.Series(dtype="datetime64[us]"), "t": pd.Series(dtype=float)})
    with con() as c:
        return c.execute(f"select * from {ler_parquet([a])}").df()


def _boletins(cliente: Cliente, estacoes: list[str], quantas: int) -> list[tuple[str, datetime, float]]:
    r = cliente.pedir(METAR, params={"ids": ",".join(estacoes), "format": "json", "hours": quantas})
    if r.status_code == 204:
        return []
    saida = []
    for b in r.json():
        t, hora = b.get("temp"), pd.Timestamp(b["reportTime"]).tz_convert("UTC").tz_localize(None)
        if b.get("metarType") == "METAR" and hora.minute == 0 and isinstance(t, (int, float)) and -15 < t < 48:
            saida.append((b["icaoId"], hora, float(t)))
    return saida


def observada(aviso=lambda _: None) -> Relatorio:
    """As horas que faltam em cada estação. Depois de dias desligada, volta até duas semanas."""
    rel, cliente, antes = Relatorio("metar"), Cliente("metar"), horas()
    agora, ultima = datetime.now(timezone.utc).replace(tzinfo=None), antes.groupby("estacao")["hora"].max()
    grupos = defaultdict(list)
    for e in sorted({c.estacao for c in ajuste.cidades() if c.estacao}):
        falta = (agora - ultima[e]).total_seconds() / 3600 if e in ultima else ALCANCE
        grupos[24 if falta <= 24 - SOBRA else 72 if falta <= 72 - SOBRA else ALCANCE].append(e)
    aviso("NOAA: temperatura nos aeroportos")
    novos = []
    for quantas, estacoes in grupos.items():
        por_vez = max(1, int(POR_PEDIDO / (1.15 * quantas)))  # folga para os boletins especiais, que também contam
        for lote in (estacoes[i : i + por_vez] for i in range(0, len(estacoes), por_vez)):
            try:
                novos += _boletins(cliente, lote, quantas)
            except AcessoBloqueado as e:
                rel.bloqueio = str(e)
                break
            except (FalhaRede, ValueError, KeyError) as e:
                rel.falhas.append((", ".join(lote), str(e)[:300]))
    if not novos:
        return rel
    tudo = pd.concat([antes, pd.DataFrame(novos, columns=["estacao", "hora", "t"])], ignore_index=True).drop_duplicates(["estacao", "hora"], keep="last").sort_values(["estacao", "hora"])
    if len(tudo) == len(antes):
        rel.iguais += 1
    else:
        _arquivo_horas().parent.mkdir(parents=True, exist_ok=True)
        gravar_tabela(tudo, _arquivo_horas(), dias=False)
        anotar({"metar/horas.parquet": chuva._registro(METAR)})
        rel.novos.append("metar/horas.parquet")
    return rel

