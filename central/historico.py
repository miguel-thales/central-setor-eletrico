"""ENA de 1970 a 1999, estimada pela vazão natural.

O ONS publica ENA em dados abertos desde 2000, e vazão natural por reservatório desde 1931. A ENA de uma usina é
a vazão natural vezes a produtibilidade, e a produtibilidade sai dos anos em que o ONS publica as duas coisas.
O resultado é a ENA que aquelas vazões dariam com as usinas de hoje, comparável com a MLT de hoje.

O arquivo referencias/ena_1970_1999.parquet já vem pronto. Só refaça se o ONS revisar a vazão antiga ou se entrar
usina grande: central.bat reconstruir
"""
from __future__ import annotations

import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from . import catalogo, config
from .deposito import brutos, con, gravar, ler_parquet
from .rede import Cliente, FalhaRede

ARQUIVO = config.RAIZ / "referencias" / "ena_1970_1999.parquet"
DE, ATE = 1970, 1999
BELO_MONTE, PIMENTAL = 288, 314  # códigos das usinas no planejamento

_ETAPAS = f"""
create table q as  -- vazão natural diária por usina
  select cast(din_instante as date) data, cod_usina cod, avg(try_cast(val_vazaonatural as double)) q
  from {{hidro}} where cod_usina is not null group by all having q is not null;
create table e as  -- ENA e MLT por usina, nos anos do ajuste
  select cast(ena_data as date) data, cod_resplanejamento cod, any_value(trim(id_subsistema)) dim,
         avg(ena_bruta_res_mwmed) ena, avg(mlt_ena) mlt
  from {{ena}} group by all;
create table m as  -- MLT de hoje, por usina e mês
  select cod, any_value(dim) dim, month(data) mes, avg(mlt) mlt from e where data > (select max(data) from e) - 365 group by cod, mes;
create table k as  -- fica fora a usina cuja ENA não acompanha a própria vazão natural, como as de desvio entre bacias
  select cod, sum(ena) / sum(q) k from e join q using (data, cod) where q > 0 group by cod
  having quantile_cont(ena / q, 0.95) - quantile_cont(ena / q, 0.05) <= 0.5 * sum(ena) / sum(q);
create table bm as  -- Belo Monte usa a vazão de Pimental menos a reserva do trecho de vazão reduzida, que muda a cada mês
  with d as (select month(e.data) mes, q.q, e.ena, max(e.ena) over () teto from e join q on q.data = e.data and q.cod = {PIMENTAL}
             where e.cod = {BELO_MONTE} and e.ena > 0)
  select mes, regr_slope(ena, q) a, regr_intercept(ena, q) b, any_value(teto) teto from d where ena < 0.97 * teto group by mes;
create table u as
  select q.data, q.cod, q.q * k.k ena from q join k using (cod) where q.cod <> {BELO_MONTE}
  union all
  select q.data, {BELO_MONTE}, least(teto, greatest(0, a * q.q + b)) from q join bm on bm.mes = month(q.data) where q.cod = {PIMENTAL};
create table estimada as  -- a razão ENA/MLT das usinas com dado vale para o subsistema inteiro
  with t as (select dim, mes, sum(mlt) mlt from m group by all),
       r as (select m.dim, u.data, sum(u.ena) / sum(m.mlt) razao, sum(m.mlt) com_dado
             from u join m on m.cod = u.cod and m.mes = month(u.data) group by all)
  select r.data, r.dim, r.razao * t.mlt mwmed, t.mlt, r.com_dado / t.mlt cobertura
  from r join t on t.dim = r.dim and t.mes = month(r.data);
"""


def _urls(conjunto: str, padrao: str) -> dict[int, str]:
    c = catalogo.conjunto("ons", conjunto)
    achados = {int(m[1]): r["url"] for r in (c or {}).get("recursos", []) if (m := re.search(padrao + r"_(\d{4})\.parquet$", r["url"]))}
    if not achados:
        raise FalhaRede(f"ONS: não achei os arquivos de {conjunto} no catálogo")
    return achados


def reconstruir(aviso=print, destino: Path = ARQUIVO) -> list[dict]:
    """Refaz o arquivo e devolve a prova: estimativa contra a ENA publicada, por subsistema."""
    cliente = Cliente("ons")
    if not catalogo.conjunto("ons", "dados-hidrologicos-res"):
        catalogo.atualizar("ons", cliente)
    hidro, ena = _urls("dados-hidrologicos-res", "DADOS_HIDROLOGICOS_RES"), _urls("ena-diario-por-reservatorio", "ENA_DIARIO_RESERVATORIOS")
    ajuste = [a for a in sorted(ena) if a >= max(ena) - 5]
    locais = {int(a.stem): a for a in brutos("hidro")}
    with tempfile.TemporaryDirectory(prefix="central_ena_") as tmp:
        fila = {Path(tmp) / f"hidro_{a}.parquet": u for a, u in hidro.items() if a >= DE and a not in locais}
        fila |= {Path(tmp) / f"ena_{a}.parquet": ena[a] for a in ajuste}
        aviso(f"ONS: baixando {len(fila)} arquivos de vazão natural e de ENA por reservatório")
        with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
            list(ex.map(lambda x: cliente.baixar(x[1], x[0]), fila.items()))
        aviso("Calculando")
        vazao = [*locais.values(), *sorted(Path(tmp).glob("hidro_*.parquet"))]
        with con() as c:
            c.execute(_ETAPAS.format(hidro=ler_parquet(vazao), ena=ler_parquet(sorted(Path(tmp).glob("ena_*.parquet")))))
            dias = dict(c.execute(f"select dim, count(*) from estimada where year(data) between {DE} and {ATE} group by 1").fetchall())
            total = (date(ATE + 1, 1, 1) - date(DE, 1, 1)).days
            if faltam := [f"{d} ({total - dias.get(d, 0)} dias)" for d in ("SE", "S", "NE", "N") if dias.get(d) != total]:
                raise ValueError(f"sem estimativa em {', '.join(faltam)}. O arquivo anterior foi mantido.")
            gravar(f"""select data, dim, round(mwmed, 1) mwmed, round(mlt, 1) mlt from estimada
                       where year(data) between {DE} and {ATE} order by dim, data""", destino, c)
            return _prova(c, min(ajuste)) if brutos("ena_sub") else []


def _prova(c, ajuste: int) -> list[dict]:
    """Mês a mês, de 2000 em diante. As diferenças antigas vêm das usinas que ainda não existiam na ENA publicada."""
    linhas = c.execute(f"""
        with a as (select dim, date_trunc('month', data) mes, 100 * sum(mwmed) / sum(mlt) est, min(cobertura) cobertura from estimada group by all),
             b as (select trim(id_subsistema) dim, date_trunc('month', cast(ena_data as date)) mes,
                          100 * sum(try_cast(ena_bruta_regiao_mwmed as double)) /
                          sum(try_cast(ena_bruta_regiao_mwmed as double) / nullif(try_cast(ena_bruta_regiao_percentualmlt as double), 0) * 100) pub
                   from {ler_parquet(brutos('ena_sub'))} group by all)
        select dim, corr(est, pub), avg(abs(est - pub)), corr(est, pub) filter (year(mes) >= {ajuste}), avg(abs(est - pub)) filter (year(mes) >= {ajuste}),
               (select min(cobertura) from estimada x where x.dim = a.dim and year(x.data) between {DE} and {ATE})
        from a join b using (dim, mes) where mes < date '{date.today():%Y-%m-01}' group by dim order by dim""").fetchall()
    nomes = ("dim", "correlacao", "erro", "correlacao_ajuste", "erro_ajuste", "cobertura_minima")
    return [dict(zip(nomes, l)) | {"ajuste": ajuste} for l in linhas]
