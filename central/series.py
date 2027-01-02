"""Séries normalizadas: tudo vira (data, dim, campos...) em um Parquet por série.

Para acrescentar uma série, inclua um item em SERIES. A tela, a exportação e a
similaridade passam a enxergá-la sem outra mudança.
"""
from __future__ import annotations

import re
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Callable

from . import config, historico
from .deposito import brutos, con, gravar, ler_parquet
from .fontes import carga as api_de_carga
from .regulatorio import limites_pld

SUBSISTEMAS = ("SE", "S", "NE", "N")
NOMES_DIM = {"SE": "Sudeste/Centro-Oeste", "S": "Sul", "NE": "Nordeste", "N": "Norte", "SIN": "SIN"}

# Mude ao alterar qualquer SQL abaixo: força a reconstrução das séries gravadas.
VERSAO = "11"


@dataclass(frozen=True)
class Campo:
    nome: str
    unidade: str
    casas: int = 0
    agrega: str = "media"  # como resumir em período maior: media | soma | ultimo


@dataclass(frozen=True)
class Serie:
    id: str
    nome: str
    grupo: str
    fonte: str
    conjunto: str
    frequencia: str                     # D diária, S semanal, M mensal, H horária, T 30 min
    dimensao: str
    campos: dict[str, Campo]
    origem: tuple[str, ...]             # pastas em bruto/ (ou caminho em externos/)
    sql: Callable[[], str]
    nota: str = ""
    fator: str = ""                     # campo usado na similaridade, se for fator
    ordem: tuple[str, ...] = field(default_factory=tuple)
    locais_fator: tuple[str, ...] = ()  # locais que entram na similaridade; vazio: todos


def _n(coluna: str) -> str:
    """Número, venha a coluna como DOUBLE ou texto (o ONS alterna entre os anos)."""
    return f"try_cast({coluna} as double)"


def _dia(coluna: str) -> str:
    return f"cast(cast({coluna} as timestamp) as date)"


def _ena(chave: str, coluna: str, sufixo: str, sin: bool) -> str:
    base = f"""
        select {_dia('ena_data')} data, trim({coluna}) dim,
               avg({_n(f'ena_bruta_{sufixo}_mwmed')}) mwmed,
               avg({_n(f'ena_bruta_{sufixo}_percentualmlt')}) pct,
               avg({_n(f'ena_armazenavel_{sufixo}_mwmed')}) arm_mwmed,
               avg({_n(f'ena_armazenavel_{sufixo}_percentualmlt')}) arm_pct
        from {ler_parquet(brutos(chave))} group by all"""
    # O ONS publica % da MLT; a MLT em MWmed sai da divisão e permite somar regiões
    # e meses pela razão das somas, em vez de tirar média de percentuais.
    com_mlt = f"select data, dim, mwmed, case when pct > 0 then 100 * mwmed / pct end mlt, pct, arm_mwmed, arm_pct from ({base})"
    if not sin:
        return f"{com_mlt} order by dim, data"
    return f"""
        with m as ({com_mlt})
        select * from (
          select * from m
          union all
          select data, 'SIN', sum(mwmed), sum(mlt), 100 * sum(mwmed) / sum(mlt),
                 sum(arm_mwmed), 100 * sum(arm_mwmed) / sum(mlt)
          from m group by data having count(mwmed) = 4 and count(mlt) = 4
        ) order by dim, data"""


def _ena_usina() -> str:
    """O arquivo por usina já traz a MLT. Ela vem dele, e não da divisão, que em dia de ENA zero não daria nada."""
    return f"""
        select {_dia('ena_data')} data, trim(nom_reservatorio) dim, avg({_n('ena_bruta_res_mwmed')}) mwmed, avg({_n('mlt_ena')}) mlt, avg({_n('ena_bruta_res_percentualmlt')}) pct,
               avg({_n('ena_armazenavel_res_mwmed')}) arm_mwmed, avg({_n('ena_armazenavel_res_percentualmlt')}) arm_pct
        from {ler_parquet(brutos('ena_usina'))} group by all having mwmed is not null order by dim, data"""


def _ear(chave: str, coluna: str, sufixo: str, sin: bool) -> str:
    base = f"""
        select {_dia('ear_data')} data, trim({coluna}) dim,
               avg({_n(f'ear_verif_{sufixo}_percentual')}) pct,
               avg({_n(f'ear_verif_{sufixo}_mwmes')}) mwmes,
               avg({_n(f'ear_max_{sufixo}')}) maximo
        from {ler_parquet(brutos(chave))} group by all"""
    if not sin:
        # Bacias e REEs sem reservatório de acumulação vêm com máximo zero.
        return f"select * from ({base}) where maximo > 0 order by dim, data"
    return f"""
        with m as ({base})
        select * from (
          select * from m
          union all
          select data, 'SIN', 100 * sum(mwmes) / sum(maximo), sum(mwmes), sum(maximo)
          from m group by data having count(mwmes) = 4
        ) order by dim, data"""


# Desde 29/04/2023 a solar e a carga do ONS somam a geração distribuída estimada (MMGD). Às vezes um dia sai sem ela: a solar do
# Sul, quase toda distribuída, fica em zero, e a carga do meio-dia cai à metade. O dia fica fora até o ONS completar o arquivo.
MMGD_DESDE, SOLAR_MINIMA_DO_SUL = "2023-04-29", 50  # MWmed; o menor dia completo do Sul teve 144


def _sql_sem_mmgd() -> str:
    return f"""select {_dia('din_instante')} from {ler_parquet(brutos('balanco'))}
               where trim(id_subsistema) = 'S' and {_dia('din_instante')} >= date '{MMGD_DESDE}'
               group by 1 having count(*) >= 23 and coalesce(avg({_n('val_gersolar')}), 0) < {SOLAR_MINIMA_DO_SUL}"""


def _com_mmgd() -> str:
    """Condição que deixa de fora os dias publicados sem a MMGD."""
    return f"{_dia('din_instante')} not in ({_sql_sem_mmgd()})" if brutos("balanco") else "true"


def dias_sem_mmgd() -> list[date]:
    if not brutos("balanco"):
        return []
    with con() as c:
        return [l[0] for l in c.execute(f"{_sql_sem_mmgd()} order by 1").fetchall()]


def _carga() -> str:
    return f"""
        with m as (
          select {_dia('din_instante')} data, trim(id_subsistema) dim, avg({_n('val_cargaenergiamwmed')}) mwmed
          from {ler_parquet(brutos('carga'))} where {_com_mmgd()} group by all)
        select * from (
          select * from m where mwmed is not null
          union all
          select data, 'SIN', sum(mwmed) from m group by data having count(mwmed) = 4
        ) order by dim, data"""


def _carga_programada() -> str:
    """Só dias inteiros da API de carga. À programada se junta a história que acompanha a central, de antes da primeira coleta."""
    tem = {a.stem: a for a in brutos("carga_api")}
    dias = lambda q: f"select cast(data as date) data, dim, avg(mw) v from {ler_parquet([tem[q]])} group by 1, 2 having count(*) = 48" if q in tem else "select null::date data, null::varchar dim, null::double v where false"
    antes = f"union all select cast(dia as date), dim, mwmed, 1 from {ler_parquet([api_de_carga.HISTORIA])}" if api_de_carga.HISTORIA.exists() else ""
    soma = lambda c: f"case when grouping(dim) = 0 or count({c}) = 4 then sum({c}) end {c}"
    return f"""
        with p as (select data, dim, arg_min(v, ordem) programada from (select *, 0 ordem from ({dias('programada')}) {antes}) group by 1, 2),
        j as (select data, dim, programada, v verificada from p full join ({dias('verificada')}) using (data, dim))
        select data, coalesce(dim, 'SIN') dim, {soma('programada')}, {soma('verificada')} from j group by grouping sets ((data, dim), (data)) order by dim, data"""


_FONTES_BALANCO = {
    "hidraulica": "val_gerhidraulica", "termica": "val_gertermica", "eolica": "val_gereolica",
    "solar": "val_gersolar", "carga": "val_carga", "intercambio": "val_intercambio",
}


def _balanco_horario() -> str:
    cols = ", ".join(f"{_n(c)} {k}" for k, c in _FONTES_BALANCO.items())
    return f"""select cast(din_instante as timestamp) data, trim(id_subsistema) dim, {cols}
               from {ler_parquet(brutos('balanco'))} where {_com_mmgd()} order by dim, data"""


def _balanco_diario() -> str:
    cols = ", ".join(f"avg({_n(c)}) {k}" for k, c in _FONTES_BALANCO.items())
    # 23 horas: dias de início do horário de verão (até 2018).
    return f"""select {_dia('din_instante')} data, trim(id_subsistema) dim, {cols}
               from {ler_parquet(brutos('balanco'))} where {_com_mmgd()} group by all having count(*) >= 23 order by dim, data"""


# Desde 2026 o ONS troca origem e destino conforme o sentido do fluxo. Aqui o par
# tem sentido fixo, e o sinal negativo indica fluxo contrário.
_PARES = {("N", "NE"), ("N", "SE"), ("NE", "SE"), ("SE", "S")}


def _intercambio(por_hora: bool) -> str:
    casos_par = " ".join(
        f"when o = '{a}' and d = '{b}' then '{a}-{b}' when o = '{b}' and d = '{a}' then '{a}-{b}'" for a, b in sorted(_PARES)
    )
    sinal = " or ".join(f"(o = '{a}' and d = '{b}')" for a, b in sorted(_PARES))
    tempo = "h" if por_hora else "cast(h as date)"
    minimo = "" if por_hora else "having count(*) >= 23"
    return f"""
        with b as (
          select cast(din_instante as timestamp) h, trim(id_subsistema_origem) o, trim(id_subsistema_destino) d,
                 {_n('val_intercambiomwmed')} v, {_n('val_intercambioprogmwmed')} p
          from {ler_parquet(brutos('intercambio'))}),
        s as (select h, case {casos_par} end dim, case when {sinal} then 1 else -1 end k, v, p from b)
        select {tempo} data, dim, avg(k * v) verificado, avg(k * p) programado
        from s where dim is not null group by all {minimo} order by dim, data"""


def _cmo_semanal() -> str:
    return f"""select {_dia('din_instante')} data, trim(id_subsistema) dim, avg({_n('val_cmomediasemanal')}) medio,
                 avg({_n('val_cmoleve')}) leve, avg({_n('val_cmomedia')}) media, avg({_n('val_cmopesada')}) pesada
               from {ler_parquet(brutos('cmo_semanal'))} group by all order by dim, data"""


def _cmo_30min() -> str:
    return f"""select cast(din_instante as timestamp) data, trim(id_subsistema) dim, avg({_n('val_cmo')}) cmo
               from {ler_parquet(brutos('cmo_30min'))} group by all order by dim, data"""


def _cmo_diario() -> str:
    return f"""select {_dia('din_instante')} data, trim(id_subsistema) dim, avg({_n('val_cmo')}) medio,
                 min({_n('val_cmo')}) minimo, max({_n('val_cmo')}) maximo
               from {ler_parquet(brutos('cmo_30min'))} group by all having count(*) >= 46 order by dim, data"""


def _cvu() -> str:
    # O código de planejamento só entra no nome quando faz falta: dois CVUs na mesma semana
    # sob o mesmo nome, ou grafias que dariam o mesmo endereço ("W.ARJONA F" e "W.ARJONA_F").
    return f"""
        with b as (
          select {_dia('dat_fimsemana')} data, regexp_replace(trim(nom_usina), '\\.\\s+', '.', 'g') nome,
                 cod_usinaplanejamento codigo, avg({_n('val_cvu')}) cvu, any_value(trim(id_subsistema)) subsistema
          from {ler_parquet(brutos('cvu'))} group by all),
        juntos as (select nome from b group by data, nome having max(cvu) - min(cvu) > 0.005),
        grafias as (select replace(nome, '_', ' ') chave from b group by 1 having count(distinct nome) > 1)
        select data, case when nome in (select nome from juntos) or replace(nome, '_', ' ') in (select chave from grafias)
                          then nome || ' (' || codigo || ')' else nome end dim,
               avg(cvu) cvu, any_value(subsistema) subsistema, any_value(codigo) codigo
        from b group by 1, 2 order by dim, data"""


_MOTIVOS = {
    "inflexibilidade": "val_verifinflexpura", "merito": "val_verifordemmerito", "eletrica": "val_verifrazaoeletrica",
    "energetica": "val_verifgarantiaenergetica", "unit": "val_verifunitcommitment", "exportacao": "val_verifexportacao",
    "reserva": "val_verifreservapotencia", "gfom": "val_verifgfom", "perdas": "val_verifreposicaoperdas",
    "gsub": "val_verifgsub",
}


def _despacho() -> str:
    somas = ", ".join(f"sum({_n(c)}) {k}" for k, c in {"total": "val_verifgeracao", **_MOTIVOS}.items())
    medias = ", ".join(f"avg({k}) {k}" for k in ("total", *_MOTIVOS))
    return f"""
        with h as (
          select cast(din_instante as timestamp) h, trim(id_subsistema) dim, {somas}
          from {ler_parquet(brutos('despacho'))} group by all),
        t as (select * from h union all
              select h, 'SIN', {', '.join(f'sum({k})' for k in ('total', *_MOTIVOS))} from h group by h)
        select cast(h as date) data, dim, {medias} from t group by all having count(*) >= 23 order by dim, data"""


def _reservatorio() -> str:
    return f"""
        select {_dia('din_instante')} data, trim(nom_reservatorio) dim, avg({_n('val_volumeutilcon')}) volume,
               avg({_n('val_nivelmontante')}) nivel, avg({_n('val_vazaoafluente')}) afluente,
               avg({_n('val_vazaodefluente')}) defluente, avg({_n('val_vazaoturbinada')}) turbinada,
               avg({_n('val_vazaovertida')}) vertida, avg({_n("val_vazaonatural")}) vaz_natural
        from {ler_parquet(brutos('hidro'))} where trim(tip_reservatorio) not in ('FIC', 'ART')
        group by all order by dim, data"""


def _demanda() -> str:
    # A média de uma hora fica a poucos % do pico instantâneo; muito abaixo disso, o ONS ainda não tinha o dia inteiro.
    return f"""
        with m as (
          select {_dia('dat_referencia')} data, trim(id_subsistema) dim, max({_n('val_demandaintegralizada')}) horaria,
                 max({_n('val_demandainstantanea')}) instantanea
          from {ler_parquet(brutos('demanda'))} group by all)
        select data, dim, case when horaria < 0.8 * instantanea then null else horaria end horaria, instantanea from m order by dim, data"""


def _bandeira() -> str:
    v = "try_cast(replace(VlrAdicionalBandeira, ',', '.') as double)"
    return f"""select cast(DatCompetencia as date) data, 'Brasil' dim, max({v}) adicional,
                 max(case NomBandeiraAcionada when 'Verde' then 0 when 'Amarela' then 1 when 'Vermelha P1' then 2
                       when 'Vermelha P2' then 3 when 'Escassez Hídrica' then 4 end) nivel
               from {ler_parquet(brutos('bandeiras'))} group by all order by data"""


def _ena_longa() -> str:
    """ENA publicada de 2000 em diante e, antes, a estimativa de historico.py."""
    antiga = str(historico.ARQUIVO).replace("\\", "/").replace("'", "''")
    antes = f"""select data, dim, mwmed, mlt from read_parquet('{antiga}')
                union all select data, 'SIN', sum(mwmed), sum(mlt) from read_parquet('{antiga}') group by data
                union all""" if historico.ARQUIVO.exists() else ""
    return f"""select data, dim, 100 * mwmed / mlt pct, mwmed, mlt from ({antes}
                 select data, dim, mwmed, mlt from ({_ena('ena_sub', 'id_subsistema', 'regiao', True)}) where mwmed is not null and mlt > 0)
               order by dim, data"""


# ---- cortes, água vertida, programa do dia e GSF

def _com_sin(chave: str, medidas: str, onde: str = "usina is null", dia: str = "dia", de: str | None = None) -> str:
    """Uma linha por dia e subsistema e mais uma para o SIN, dos arquivos que a coleta já resumiu."""
    return f"""select {dia} data, coalesce(dim, 'SIN') dim, {medidas} from {de or ler_parquet(brutos(chave))} where {onde}
               group by grouping sets ((dia, dim), (dia))"""


def _cortes() -> str:
    if falta := [c for c in ("cortes_eolica", "cortes_solar") if not brutos(c)]:
        raise FileNotFoundError(f"faltam os arquivos de {' e '.join(falta)}")
    parte = lambda f: _com_sin(f"cortes_{f}", f"sum(corte) / count(distinct hora) {f}, 100 * sum(corte) / nullif(sum(geracao + corte), 0) {f}_pct")
    return f"select * from ({parte('eolica')}) full join ({parte('solar')}) using (data, dim) order by dim, data"


def vertida_inteira() -> str:
    """A energia vertida, só dos dias com todos os submercados que o arquivo traz: o ONS publica Itaipu antes das outras usinas, e a soma dela sozinha passaria pela do SIN."""
    a = ler_parquet(brutos("vertida"))
    return f"(select * from {a} where dia in (select dia from {a} where usina is null group by dia qualify count(distinct dim) = max(count(distinct dim)) over ()))"


def _vertida() -> str:
    return _com_sin("vertida", "sum(turbinavel) / count(distinct hora) turbinavel, sum(vertida) / count(distinct hora) total", de=vertida_inteira()) + " order by dim, data"


_PROGRAMA = ("hidraulica", "termica", "eolica", "solar")
_NO_PROGRAMA = ("inflexibilidade", "merito", "eletrica", "energetica", "unit", "exportacao")


def _programa() -> str:
    fontes = ", ".join(f"sum(programado) filter (fonte = '{f}') / count(distinct patamar) {f}" for f in _PROGRAMA)
    return _com_sin("programa", f"{fontes}, {', '.join(f'sum({m}) / count(distinct patamar) {m}' for m in _NO_PROGRAMA)}") + " order by dim, data"


POUCOS_DIAS = 5  # do mês corrente: antes disso o GSF não diz nada


def _garantia_do_mre() -> str:
    """MWmed por mês. O MRE mensal traz o valor contabilizado; nos meses que ainda não fecharam vale o da sazonalização do ano."""
    fontes = [(c, x) for c, x in (("mre_mensal", "GARANTIA_FISICA_SAZONALIZADA_MRE"), ("sazonalizacao", "GARANTIA_FISICA_SAZONALIZADA")) if brutos(c)]
    if not fontes:
        raise FileNotFoundError("falta a garantia física do MRE")
    partes = [f"""select cast(strptime(regexp_replace(MES_REFERENCIA, '\\D', '', 'g'), '%Y%m') as date) mes, try_cast(replace({x}, ',', '.') as double) garantia, {i} ordem
                  from {ler_parquet(brutos(c))}""" for i, (c, x) in enumerate(fontes)]
    return f"select mes, arg_min(garantia, ordem) garantia from ({' union all '.join(partes)}) where garantia > 0 group by 1"


def _gsf() -> str:
    return f"""with g as (select cast(date_trunc('month', data) as date) mes, avg(hidraulica) geracao, count(*) dias from ({_balanco_diario()}) where dim = 'SIN' group by 1)
               select mes data, 'MRE' dim, 100 * geracao / garantia gsf, geracao, garantia from g join ({_garantia_do_mre()}) using (mes) where dias >= {POUCOS_DIAS} order by 1"""


# ---- NOAA

def _indice(chave: str, dim: str, campo: str = "indice", desde: str = "1950-01-01") -> str:
    return f"select data, '{dim}' dim, {campo} from {ler_parquet(brutos(chave))} where data >= date '{desde}' order by data"


def _nino(chave: str) -> str:
    """Anomalia comum e relativa vêm em arquivos separados."""
    return f"""select data, dim, r.relativa, a.anomalia, a.tsm from {ler_parquet(brutos(chave))} a
               full join {ler_parquet(brutos(chave + '_rel'))} r using (data, dim) order by dim, data"""


def _atlantico() -> str:
    n, s = (f"(select data, anomalia from {ler_parquet(brutos(c))} where data >= date '1950-01-01')" for c in ("tna", "tsa"))
    return f"""select data, 'Dipolo do Atlântico' dim, n.anomalia - s.anomalia anomalia from {n} n join {s} s using (data)
               union all select data, 'Norte (TNA)', anomalia from {n} union all select data, 'Sul (TSA)', anomalia from {s} order by dim, data"""


# ---- monitor de teleconexões

# Só o que a central não tinha: RONI, ONI, regiões Niño, SOI, PDO, AAO e Atlântico tropical vêm direto da NOAA.
_MAR = {"hc": "Calor do Pacífico até 300 m", "atl3": "Atlântico equatorial (Atl3)", "saodi": "Dipolo do Atlântico Sul (SAODI)", "swatl": "Atlântico Sudoeste",
        "amo": "Atlântico Norte (AMO)", "dmi": "Dipolo do Índico (DMI)", "siod": "Dipolo subtropical do Índico (SIOD)", "gsst": "Oceano global"}
_PADROES = {"mei": "MEI", "tni": "TNI", "ao": "AO", "nao": "NAO", "pna": "PNA", "wp": "WP", "epnp": "EP-NP", "ea": "EA", "eawr": "EA/WR", "sca": "SCA", "pol": "POL"}


def _do_monitor(nomes: dict[str, str], campo: str) -> str:
    casos = " ".join(f"when '{k}' then '{v}'" for k, v in nomes.items())
    return f"""select data, case id {casos} end dim, valor {campo} from {ler_parquet(brutos('monitor'))}
               where id in ({', '.join(f"'{k}'" for k in nomes)}) order by dim, data"""


def _nino_longo() -> str:
    casos = " ".join(f"when '{k}' then '{v}'" for k, v in {"n12": "Niño 1+2", "n3": "Niño 3", "n34": "Niño 3.4", "n4": "Niño 4"}.items())
    return f"""select data, case replace(id, '_rel', '') {casos} end dim, max(valor) filter (id like '%_rel') relativa, max(valor) filter (id not like '%_rel') anomalia
               from {ler_parquet(brutos('monitor'))} where replace(id, '_rel', '') in ('n12', 'n3', 'n34', 'n4') group by all order by dim, data"""


def _atlantico_sul() -> str:
    partes = {"sasdi": "Dipolo subtropical (SASDI)", "itsmrg2": "Uruguai e Sul do Brasil (RG2)", "itsmrg2_rg3": "Argentina ao Sul do Brasil (RG2+RG3)"}
    return " union all ".join(f"select data, '{n}' dim, anomalia from {ler_parquet(brutos(k))}" for k, n in partes.items() if brutos(k)) + " order by dim, data"


def _chuva_prevista() -> str:
    """A última rodada de cada conjunto, em mm no mês. O monitor dá a diferença para a média; aqui ela volta a ser chuva."""
    return f"""
        with p as (select * from {ler_parquet(brutos('previsao'))} where variavel = 'chuva'),
        u as (select * from p qualify rodada = max(rodada) over (partition by conjunto)),
        n as (select dim, month(data) mes, any_value(normal / day(last_day(data))) por_dia from {ler_parquet(brutos('chuva_mensal'))} group by all),
        j as (select u.data, u.dim, conjunto, por_dia * day(last_day(u.data)) normal, greatest(0, normal + valor) mm from u join n on n.dim = u.dim and n.mes = month(u.data))
        select data, dim, max(mm) filter (conjunto = 'nmme') nmme, max(mm) filter (conjunto = 'europeus') europeus, max(normal) normal,
               100 * nmme / max(normal) nmme_pct, 100 * europeus / max(normal) europeus_pct
        from j group by data, dim order by dim, data"""


def _nino_previsto() -> str:
    nomes = {"nmme": "NMME", "europeus": "Média dos europeus", "ecmwf": "ECMWF", "ukmo": "Met Office", "meteo_france": "Météo-France", "dwd": "DWD", "cmcc": "CMCC"}
    casos = " ".join(f"when '{k}' then '{v}'" for k, v in nomes.items())
    return f"""
        with p as (select * from {ler_parquet(brutos('previsao'))} where dim = 'Niño 3.4'),
        u as (select * from p qualify rodada = max(rodada) over (partition by conjunto))
        select data, case modelo {casos} else modelo end dim, max(valor) filter (variavel = 'nino34_relativo') relativa, max(valor) filter (variavel = 'nino34') anomalia
        from u group by 1, 2 order by dim, data"""


# ---- CCEE

def _colunas(chave: str) -> set[str]:
    with con() as c:
        return {l[0] for l in c.execute(f"describe select * from {ler_parquet(brutos(chave))}").fetchall()}


def _pld_base() -> str:
    """PLD horário: MES_REFERENCIA (AAAAMM), DIA, HORA, SUBMERCADO e o valor.

    Aceita hora de 0 a 23 ou de 1 a 24, e milhar com ponto. Se a CCEE mudar as colunas, falha com
    mensagem clara em vez de gravar vazio.
    """
    arquivos = [a for a in brutos("pld_horario") if a.stem.startswith("pld_horario_2")]
    if not arquivos:
        raise FileNotFoundError("PLD horário ainda não montado")
    with con() as c:
        cols = {l[0].upper(): l[0] for l in c.execute(f"describe select * from {ler_parquet(arquivos)}").fetchall()}
    valor = next((cols[k] for k in cols if k.startswith("PLD")), None)
    faltam = [k for k in ("MES_REFERENCIA", "DIA", "HORA", "SUBMERCADO") if k not in cols]
    if faltam or not valor:
        raise ValueError(f"PLD horário: colunas inesperadas no arquivo da CCEE ({', '.join(cols)})")
    return f"""
        with b as (
          select regexp_replace({cols['MES_REFERENCIA']}, '\\D', '', 'g') || lpad(trim({cols['DIA']}), 2, '0') dia,
                 cast({cols['HORA']} as integer) hora, upper(strip_accents(trim({cols['SUBMERCADO']}))) sub, trim({valor}) v
          from {ler_parquet(arquivos)})
        select cast(strptime(dia, '%Y%m%d') as timestamp) + to_hours(hora - (select min(hora) from b)) data,
               case when sub like 'SE%' or sub like 'SUDESTE%' then 'SE' when sub in ('S', 'SUL') then 'S'
                    when sub in ('NE', 'NORDESTE') then 'NE' when sub in ('N', 'NORTE') then 'N' end dim,
               try_cast(replace(case when contains(v, ',') then replace(v, '.', '') else v end, ',', '.') as double) pld
        from b"""


def _pld_horario() -> str:
    """Confere o PLD lido antes de gravar: preço errado na tela da mesa é pior do que aviso de erro."""
    base = _pld_base()
    faixas = ", ".join(f"({l['ano']}, {l['minimo']}, {l['maximo_horario']})" for l in limites_pld()) or "(0, 0.0, 0.0)"
    with con() as c:
        sem_sub, ilegivel, fora = c.execute(f"""
            select count(*) filter (dim is null), count(*) filter (pld is null),
                   count(*) filter (pld < piso - 0.01 or pld > teto + 0.01)
            from ({base}) left join (values {faixas}) f(ano, piso, teto) on ano = year(data)""").fetchone()
    for n, texto in ((sem_sub, "com submercado desconhecido"), (ilegivel, "com valor ilegível"), (fora, "fora do piso ou do teto da ANEEL")):
        if n:
            raise ValueError(f"PLD horário: {n} linha(s) {texto}. Nada foi gravado: confira o arquivo da CCEE.")
    return f"select data, dim, avg(pld) pld from ({base}) group by all order by dim, data"


def _pld_diario() -> str:
    return f"""select cast(data as date) data, dim, avg(pld) medio, min(pld) minimo, max(pld) maximo
               from ({_pld_horario()}) group by 1, 2 having count(*) >= 23 order by dim, data"""


_ENA = {
    "mwmed": Campo("ENA bruta", "MWmed"),
    "mlt": Campo("MLT", "MWmed"),
    "pct": Campo("ENA bruta", "% da MLT", 1),
    "arm_mwmed": Campo("ENA armazenável", "MWmed"),
    "arm_pct": Campo("ENA armazenável", "% da MLT", 1),
}
_EAR = {
    "pct": Campo("EAR", "% do máximo", 1, "ultimo"),
    "mwmes": Campo("EAR", "MWmês", 0, "ultimo"),
    "maximo": Campo("EAR máxima", "MWmês", 0, "ultimo"),
}
_BALANCO = {
    "hidraulica": Campo("Hidráulica", "MWmed"), "termica": Campo("Térmica", "MWmed"),
    "eolica": Campo("Eólica", "MWmed"), "solar": Campo("Solar", "MWmed"),
    "carga": Campo("Carga", "MWmed"), "intercambio": Campo("Intercâmbio líquido", "MWmed"),
}
_REAIS = "R$/MWh"
_COM_SIN = ("SIN", *SUBSISTEMAS)
NOTA_CARGA = (
    "Mudança de medição: até fev/2021 a série não inclui usinas não despachadas pelo ONS; "
    "desde 29/04/2023 inclui a MMGD estimada. Comparar anos antes e depois dessas datas distorce o resultado."
)
_LOCAIS_TEMPERATURA = ("SIN", "SE", "S", "NE", "N", "SE/CO, pesos em uso")
_REGIOES = ("Niño 1+2", "Niño 3", "Niño 3.4", "Niño 4")  # do leste para o oeste
_NINO = {"relativa": Campo("Anomalia relativa", "°C", 2), "anomalia": Campo("Anomalia da TSM", "°C", 2), "tsm": Campo("Temperatura do mar", "°C", 2)}
NOTA_RELATIVA = "A anomalia relativa desconta a média dos trópicos, como o RONI. Base 1991–2020."
NOTA_MLT = "A MLT é um valor por mês: no dia 1º o % da MLT muda de patamar mesmo com a afluência estável."

SERIES: list[Serie] = [
    Serie("ena.subsistema", "ENA por subsistema", "Hidrologia", "ONS", "ena-diario-por-subsistema", "D", "Subsistema",
          _ENA, ("ena_sub",), lambda: _ena("ena_sub", "id_subsistema", "regiao", True),
          "SIN calculado pela soma dos quatro subsistemas. " + NOTA_MLT, "", _COM_SIN),
    Serie("ena.longa", "ENA desde 1970", "Hidrologia", "ONS", "dados-hidrologicos-res", "D", "Subsistema",
          {k: _ENA[k] for k in ("pct", "mwmed", "mlt")}, ("ena_sub",), _ena_longa,
          "Até 1999 é estimativa da central: vazão natural publicada pelo ONS vezes a produtibilidade das usinas de hoje. "
          "De 2000 em diante é a ENA publicada. " + NOTA_MLT, "pct", _COM_SIN, SUBSISTEMAS),
    Serie("ena.ree", "ENA por REE", "Hidrologia", "ONS", "ena-diario-por-ree-reservatorio-equivalente-de-energia", "D",
          "REE", _ENA, ("ena_ree",), lambda: _ena("ena_ree", "nom_reservatorioee", "ree", False), NOTA_MLT),
    Serie("ena.bacia", "ENA por bacia", "Hidrologia", "ONS", "ena-diario-por-bacia", "D", "Bacia",
          _ENA, ("ena_bacia",), lambda: _ena("ena_bacia", "nom_bacia", "bacia", False), NOTA_MLT),
    Serie("ena.usina", "ENA por usina", "Hidrologia", "ONS", "ena-diario-por-reservatorio", "D", "Usina",
          _ENA, ("ena_usina",), _ena_usina, "Cada usina entra na série no dia em que o ONS passa a publicar a ENA dela. " + NOTA_MLT),
    Serie("ear.subsistema", "EAR por subsistema", "Hidrologia", "ONS", "ear-diario-por-subsistema", "D", "Subsistema",
          _EAR, ("ear_sub",), lambda: _ear("ear_sub", "id_subsistema", "subsistema", True),
          "SIN calculado pela soma dos quatro subsistemas.", "pct", _COM_SIN, SUBSISTEMAS),
    Serie("ear.ree", "EAR por REE", "Hidrologia", "ONS", "ear-diario-por-ree-reservatorio-equivalente-de-energia", "D",
          "REE", _EAR, ("ear_ree",), lambda: _ear("ear_ree", "nom_ree", "ree", False)),
    Serie("ear.bacia", "EAR por bacia", "Hidrologia", "ONS", "ear-diario-por-bacia", "D", "Bacia",
          _EAR, ("ear_bacia",), lambda: _ear("ear_bacia", "nomecurto", "bacia", False)),
    Serie("reservatorio.diario", "Reservatórios", "Hidrologia", "ONS", "dados-hidrologicos-res", "D", "Reservatório",
          {"volume": Campo("Volume útil", "%", 1, "ultimo"), "nivel": Campo("Nível a montante", "m", 2, "ultimo"),
           "afluente": Campo("Vazão afluente", "m³/s"), "defluente": Campo("Vazão defluente", "m³/s"),
           "turbinada": Campo("Vazão turbinada", "m³/s"), "vertida": Campo("Vazão vertida", "m³/s"),
           "vaz_natural": Campo("Vazão natural", "m³/s")},
          ("hidro",), _reservatorio),
    Serie("carga.diaria", "Carga de energia", "Carga e geração", "ONS", "carga-energia", "D", "Subsistema",
          {"mwmed": Campo("Carga", "MWmed")}, ("carga", "balanco"), _carga, NOTA_CARGA, "", _COM_SIN),
    Serie("carga.programada", "Carga programada e verificada", "Carga e geração", "ONS", "carga-energia-programada e carga-energia-verificada", "D", "Subsistema",
          {"programada": Campo("Programada", "MWmed"), "verificada": Campo("Verificada", "MWmed")}, ("carga_api",), _carga_programada,
          "Da API de carga do ONS. A programada sai na véspera e começa em março de 2021. A verificada chega a ontem, ainda provisória, e a central guarda os últimos 89 dias; "
          "costuma ficar um pouco acima da série diária de carga, que o ONS consolida depois.", "", _COM_SIN),
    Serie("demanda.maxima", "Demanda máxima", "Carga e geração", "ONS", "demanda_maxima_di", "D", "Subsistema",
          {"horaria": Campo("Máxima horária", "MW", 0), "instantanea": Campo("Máxima instantânea", "MW", 0)},
          ("demanda",), _demanda, "A máxima horária fica em branco quando vem abaixo de 80% da instantânea: o ONS ainda não completou o dia.", "", _COM_SIN),
    Serie("balanco.diario", "Balanço de energia", "Carga e geração", "ONS", "balanco-energia-subsistema", "D", "Subsistema",
          _BALANCO, ("balanco",), _balanco_diario, "Intercâmbio positivo: o subsistema exporta. " + NOTA_CARGA, "", _COM_SIN),
    Serie("balanco.horario", "Balanço de energia, hora a hora", "Carga e geração", "ONS", "balanco-energia-subsistema", "H",
          "Subsistema", _BALANCO, ("balanco",), _balanco_horario, "Intercâmbio positivo: o subsistema exporta.", "", _COM_SIN),
    Serie("intercambio.diario", "Intercâmbio entre subsistemas", "Carga e geração", "ONS", "intercambio-nacional", "D", "Par",
          {"verificado": Campo("Verificado", "MWmed"), "programado": Campo("Programado", "MWmed")},
          ("intercambio",), lambda: _intercambio(False), "Sentido fixo por par; valor negativo é fluxo contrário."),
    Serie("cmo.semanal", "CMO semanal (DECOMP)", "Preço", "ONS", "cmo-semanal", "S", "Subsistema",
          {"medio": Campo("CMO médio", _REAIS, 2), "leve": Campo("Leve", _REAIS, 2), "media": Campo("Média", _REAIS, 2),
           "pesada": Campo("Pesada", _REAIS, 2)}, ("cmo_semanal",), _cmo_semanal,
          "Data: sexta-feira que encerra a semana operativa. CMO não é PLD: não tem piso nem teto.", "", SUBSISTEMAS),
    Serie("cmo.diario", "CMO semi-horário (DESSEM), por dia", "Preço", "ONS", "cmo-semi-horario", "D", "Subsistema",
          {"medio": Campo("CMO médio do dia", _REAIS, 2), "minimo": Campo("Mínimo", _REAIS, 2),
           "maximo": Campo("Máximo", _REAIS, 2)}, ("cmo_30min",), _cmo_diario,
          "CMO não é PLD: não tem piso nem teto.", "", SUBSISTEMAS),
    Serie("cmo.semihorario", "CMO semi-horário (DESSEM)", "Preço", "ONS", "cmo-semi-horario", "T", "Subsistema",
          {"cmo": Campo("CMO", _REAIS, 2)}, ("cmo_30min",), _cmo_30min, "", "", SUBSISTEMAS),
    Serie("pld.diario", "PLD médio diário", "Preço", "CCEE", "pld_horario", "D", "Submercado",
          {"medio": Campo("PLD médio do dia", _REAIS, 2), "minimo": Campo("Mínimo", _REAIS, 2),
           "maximo": Campo("Máximo", _REAIS, 2)}, ("pld_horario",), _pld_diario, "", "", SUBSISTEMAS),
    Serie("pld.horario", "PLD horário", "Preço", "CCEE", "pld_horario", "H", "Submercado",
          {"pld": Campo("PLD", _REAIS, 2)}, ("pld_horario",), _pld_horario, "", "", SUBSISTEMAS),
    Serie("cvu.semanal", "CVU das térmicas", "Preço", "ONS", "cvu-usitermica", "S", "Usina",
          {"cvu": Campo("CVU", _REAIS, 2)}, ("cvu",), _cvu, "Data: sexta-feira que encerra a semana operativa."),
    Serie("despacho.diario", "Geração térmica por motivo de despacho", "Preço", "ONS", "geracao-termica-despacho-2", "D",
          "Subsistema",
          {"total": Campo("Total verificado", "MWmed"), "inflexibilidade": Campo("Inflexibilidade", "MWmed"),
           "merito": Campo("Ordem de mérito", "MWmed"), "eletrica": Campo("Razão elétrica", "MWmed"),
           "energetica": Campo("Garantia energética", "MWmed"), "unit": Campo("Unit commitment", "MWmed"),
           "exportacao": Campo("Exportação", "MWmed"), "reserva": Campo("Reserva de potência", "MWmed"),
           "gfom": Campo("Fora do mérito (GFOM)", "MWmed"), "perdas": Campo("Reposição de perdas", "MWmed"),
           "gsub": Campo("Geração substituta", "MWmed")},
          ("despacho",), _despacho, "Inflexibilidade embutida no mérito aparece em ordem de mérito.", "", _COM_SIN),
    Serie("programa.diario", "Programa do dia, por fonte e motivo", "Carga e geração", "ONS", "programacao_diaria", "D", "Subsistema",
          {**{k: _BALANCO[k] for k in _PROGRAMA}, "inflexibilidade": Campo("Térmica por inflexibilidade", "MWmed"), "merito": Campo("Térmica por ordem de mérito", "MWmed"),
           "eletrica": Campo("Térmica por razão elétrica", "MWmed"), "energetica": Campo("Térmica por garantia energética", "MWmed"), "unit": Campo("Térmica por unit commitment", "MWmed"),
           "exportacao": Campo("Térmica para exportação", "MWmed")}, ("programa",), _programa,
          "Programado pelo ONS na véspera. A central guarda os últimos 60 dias. No arquivo os motivos se sobrepõem; aqui cada usina leva primeiro a inflexibilidade, e o mérito fica com o que sobra.", "", _COM_SIN),
    Serie("sobra.cortes", "Corte de eólicas e solares", "Carga e geração", "ONS", "restricao_coff_eolica_usi e restricao_coff_fotovoltaica", "D", "Subsistema",
          {"eolica": Campo("Corte na eólica", "MWmed"), "eolica_pct": Campo("Corte na eólica", "% do potencial", 1), "solar": Campo("Corte na solar", "MWmed"),
           "solar_pct": Campo("Corte na solar", "% do potencial", 1)}, ("cortes_eolica", "cortes_solar"), _cortes,
          "Geração não realizada que o ONS apura nas usinas que programa ou supervisiona (tipos I, II-B e II-C). Potencial é o que se gerou mais o corte. Não inclui a geração distribuída.", "", _COM_SIN),
    Serie("sobra.vertida", "Energia vertida turbinável", "Carga e geração", "ONS", "energia-vertida-turbinavel", "D", "Subsistema",
          {"turbinavel": Campo("Vertida turbinável", "MWmed"), "total": Campo("Vertida total", "MWmed")}, ("vertida",), _vertida,
          "Água que passou pelo vertedouro. A parte turbinável cabia nas máquinas disponíveis: podia ter virado energia.", "", _COM_SIN),
    Serie("gsf.mensal", "GSF do MRE, estimado", "Preço", "ONS", "balanco-energia-subsistema, com a garantia física do MRE (CCEE)", "M", "Conjunto",
          {"gsf": Campo("GSF", "% da garantia física", 1), "geracao": Campo("Geração hidráulica do SIN", "MWmed"), "garantia": Campo("Garantia física sazonalizada do MRE", "MWmed")},
          ("balanco", "mre_mensal", "sazonalizacao"), _gsf, "Estimativa da central: geração hidráulica do SIN sobre a garantia física sazonalizada do MRE. O mês corrente vai até o último dia publicado."),
    Serie("pmo.pld", "PLD esperado em cada PMO", "Preço", "ONS", "newave-resultados-pmo", "M", "Submercado",
          {"corrente": Campo("Resto do ano da edição", _REAIS, 0), "seguinte": Campo("Ano seguinte", _REAIS, 0), "segundo": Campo("Dois anos depois", _REAIS, 0)}, ("pmo_esperado",),
          lambda: f"select * from {ler_parquet(brutos('pmo_esperado'))} order by dim, data",
          "Conta da central: média dos cenários de CMO da simulação do NEWAVE, cada um limitado ao piso e ao teto estrutural do ano. A data é a da edição do PMO.", "", SUBSISTEMAS),
    Serie("bandeira.mensal", "Bandeira tarifária", "Regulatório", "ANEEL", "bandeiras-tarifarias", "M", "País",
          {"adicional": Campo("Adicional", _REAIS, 2), "nivel": Campo("Nível", "0 verde a 4 escassez", 0)},
          ("bandeiras",), _bandeira),
    Serie("clima.roni", "RONI: El Niño e La Niña", "Clima", "NOAA", "RONI.ascii.txt", "M", "Região",
          {"anomalia": Campo("Anomalia relativa", "°C", 2)}, ("roni",), lambda: _indice("roni", "Niño 3.4", "anomalia"),
          "Índice oficial da NOAA desde fevereiro de 2026: anomalia do Niño 3.4 menos a média dos trópicos, em trimestre móvel, "
          "atribuída ao mês central. Acima de +0,5: El Niño; abaixo de −0,5: La Niña. Os últimos dois meses ainda podem ser revistos.",
          "anomalia"),
    Serie("clima.oni", "ONI: índice oficial até jan/2026", "Clima", "NOAA", "oni.ascii.txt", "M", "Região",
          {"anomalia": Campo("Anomalia da TSM", "°C", 2)}, ("oni",), lambda: _indice("oni", "Niño 3.4", "anomalia"),
          "Anomalia do Niño 3.4 em trimestre móvel, sem descontar o aquecimento dos trópicos. A NOAA o trocou pelo RONI."),
    Serie("clima.nino", "Regiões Niño, por mês", "Clima", "NOAA", "sstoi.indices", "M", "Região", _NINO,
          ("nino_mensal", "nino_mensal_rel"), lambda: _nino("nino_mensal"), NOTA_RELATIVA, "", _REGIOES),
    Serie("clima.nino_longo", "Regiões Niño desde 1950", "Clima", "Monitor", "indices.json", "M", "Região", {k: _NINO[k] for k in ("relativa", "anomalia")},
          ("monitor",), _nino_longo, "Do ERSST v5, que recua até 1950. A série da NOAA por mês e por semana vem do OISST, de satélite, desde 1981; as duas andam juntas, "
          "mas no auge de um El Niño o ERSST mostra menos calor junto à costa. " + NOTA_RELATIVA, "relativa", _REGIOES, ("Niño 3",)),
    Serie("clima.nino_semanal", "Regiões Niño, por semana", "Clima", "NOAA", "wksst9120.for", "S", "Região", _NINO,
          ("nino_semanal", "nino_semanal_rel"), lambda: _nino("nino_semanal"),
          "A data é a quarta-feira no centro da semana. " + NOTA_RELATIVA, "", _REGIOES),
    Serie("clima.soi", "SOI: Oscilação Sul", "Clima", "NOAA", "soi", "M", "Índice",
          {"indice": Campo("Índice padronizado", "desvios", 1)}, ("soi",), lambda: _indice("soi", "Taiti − Darwin"),
          "Diferença de pressão entre Taiti e Darwin. Negativo por meses seguidos acompanha El Niño."),
    Serie("clima.atlantico", "Atlântico tropical: norte, sul e dipolo", "Clima", "NOAA", "tna.data e tsa.data", "M", "Área",
          {"anomalia": Campo("Anomalia da TSM", "°C", 2)}, ("tna", "tsa"), _atlantico,
          "Norte (TNA): 5,5°N a 23,5°N. Sul (TSA): 0° a 20°S. Dipolo é o norte menos o sul: positivo quando o norte está mais quente.",
          "anomalia", ("Dipolo do Atlântico", "Norte (TNA)", "Sul (TSA)"), ("Dipolo do Atlântico",)),
    Serie("clima.pdo", "PDO: Oscilação Decadal do Pacífico", "Clima", "NOAA", "ersst.v5.pdo.dat", "M", "Índice",
          {"indice": Campo("Índice", "desvios", 2)}, ("pdo",), lambda: _indice("pdo", "Pacífico Norte"),
          "Versão da NOAA (NCEI), calculada com a temperatura do mar do Pacífico Norte.", "indice"),
    Serie("clima.aao", "AAO: Oscilação Antártica", "Clima", "NOAA", "monthly.aao.index", "M", "Índice",
          {"indice": Campo("Índice", "desvios", 2)}, ("aao",), lambda: _indice("aao", "Hemisfério Sul"),
          "Anomalia de altura em 700 hPa ao sul de 20°S. Positiva: ventos de oeste mais próximos da Antártica.", "indice"),
    Serie("clima.mar", "Outras áreas do oceano", "Clima", "Monitor", "indices.json", "M", "Área",
          {"anomalia": Campo("Anomalia da temperatura", "°C", 2)}, ("monitor",), lambda: _do_monitor(_MAR, "anomalia"),
          "Do ERSST v5, base 1991–2020, sem descontar o aquecimento global, exceto o AMO, que desconta a média de 60°S a 60°N. "
          "O calor até 300 m vai de 180° a 100°O e costuma se mexer meses antes do Niño 3.4.", "", tuple(_MAR.values())),
    Serie("clima.padroes", "MEI, TNI e padrões da atmosfera", "Clima", "Monitor", "indices.json", "M", "Índice",
          {"indice": Campo("Índice", "desvios", 2)}, ("monitor",), lambda: _do_monitor(_PADROES, "indice"),
          "MEI: El Niño por pressão, vento, mar e nuvens, bimestral. TNI: Niño 1+2 menos Niño 4, positivo quando o calor está no leste. "
          "Os demais são padrões do Hemisfério Norte, da NOAA; o EP-NP não existe em dezembro e janeiro.", "", tuple(_PADROES.values())),
    Serie("clima.qbo", "QBO: vento equatorial a 30 hPa", "Clima", "Monitor", "indices.json", "M", "Nível",
          {"indice": Campo("Vento de oeste", "m/s", 1)}, ("monitor",), lambda: _do_monitor({"qbo": "30 hPa"}, "indice"), "Positivo: vento de oeste na estratosfera equatorial."),
    Serie("clima.atlantico_sul", "Atlântico Sul: índices da UNIFEI", "Clima", "UNIFEI", "teleconexoes", "M", "Área",
          {"anomalia": Campo("Anomalia da TSM", "°C", 2)}, ("sasdi", "itsmrg2", "itsmrg2_rg3"), _atlantico_sul,
          "Calculados pela UNIFEI (Souza e Reboita, 2021). O dipolo subtropical é positivo quando o nordeste do Atlântico Sul está mais quente que o "
          "sudoeste: parte dos estudos usa o sinal contrário. RG2 é a área onde nascem ciclones entre o Uruguai e o Sul do Brasil. "
          "A UNIFEI não atualiza RG2+RG3 desde setembro de 2025."),
    Serie("clima.anticiclone", "IASAS: anticiclone do Atlântico Sul", "Clima", "UNIFEI", "teleconexoes", "M", "Índice",
          {"indice": Campo("Intensidade", "Pa", 0)}, ("iasas",), lambda: _indice("iasas", "Atlântico Sul", "indice"),
          "Anomalia da pressão no Anticiclone Subtropical do Atlântico Sul, calculada pela UNIFEI com a reanálise ERA5."),
    Serie("chuva.bacia", "Chuva por bacia", "Clima", "CHC/UCSB", "CHIRPS v3", "M", "Bacia",
          {"mm": Campo("Chuva no mês", "mm", 0, "soma"), "normal": Campo("Média de 1991 a 2020", "mm", 0, "soma")}, ("chuva_mensal",),
          lambda: f"select data, dim, mm, normal from {ler_parquet(brutos('chuva_mensal'))} order by dim, data",
          "Média na área da bacia, do CHIRPS v3, que junta satélite e pluviômetros, com contornos do IBGE. Até 1980, a análise PREC/L da NOAA, levada ao nível do CHIRPS. "
          "O mês mais novo é preliminar até a terceira semana do mês seguinte. Em mm, o CHIRPS soma mais que o MERGE, do INPE: compare em % da média. "
          "Paraná é toda a área a montante de Itaipu; São Francisco, até Sobradinho; Madeira, até Santo Antônio."),
    Serie("chuva.prevista", "Chuva prevista por bacia", "Clima", "Monitor", "nmme e c3s", "M", "Bacia",
          {"nmme": Campo("NMME", "mm"), "europeus": Campo("Média dos europeus", "mm"), "normal": Campo("Média de 1991 a 2020", "mm"),
           "nmme_pct": Campo("NMME", "% da média"), "europeus_pct": Campo("Média dos europeus", "% da média")}, ("previsao", "chuva_mensal"), _chuva_prevista,
          "Última rodada do NMME e dos modelos europeus do Copernicus, média de cada conjunto. A diferença dos europeus é contra a média de 1993 a 2016. "
          "Fora das estações chuvosas, a % da média diz pouco."),
    Serie("chuva.observada", "Chuva observada por dia e bacia", "Clima", "NOAA", "CPC Unified Gauge", "D", "Bacia", {"mm": Campo("Chuva no dia", "mm", 1, "soma")},
          ("chuva_observada",), lambda: f"select data, dim, mm from {ler_parquet(brutos('chuva_observada'))} order by dim, data",
          "Média na área da bacia, da análise de pluviômetros da NOAA em grade de 0,5°. O dia vai das 9h da véspera às 9h, em Brasília, e a NOAA refaz os dois últimos. "
          "Soma de 10% a 15% menos que o MERGE, do INPE, e tem poucos postos no Tocantins, no Teles Pires e no Xingu."),
    Serie("chuva.merge", "Chuva observada por dia e bacia, MERGE", "Clima", "INPE", "MERGE, GPM diário", "D", "Bacia", {"mm": Campo("Chuva no dia", "mm", 1, "soma")},
          ("chuva_merge",), lambda: f"select data, dim, mm from {ler_parquet(brutos('chuva_merge'))} order by dim, data",
          "Média na área da bacia, do MERGE, que junta satélite e pluviômetros em grade de 0,1°. O dia vai das 9h da véspera às 9h, em Brasília. O INPE publica o arquivo por volta das 13h20 e o refaz antes da meia-noite. "
          "A central guarda desde novembro de 2026."),
    Serie("chuva.gefs", "Chuva prevista por dia e bacia, GEFS", "Clima", "NOAA", "GEFS", "D", "Bacia",
          {"mm": Campo("Chuva no dia", "mm", 1, "soma"), "media": Campo("Média do GEFS para a época", "mm", 1, "soma")}, ("chuva_gefs",),
          lambda: f"select data, dim, arg_max(mm, rodada) mm, arg_max(media, rodada) media from {ler_parquet(brutos('chuva_gefs'))} group by all order by dim, data",
          "Média dos 31 membros, como o modelo publica. Cada dia vem da rodada das 00Z mais nova que o previu: para os dias passados, a da véspera. "
          "O GEFS chove mais do que os pluviômetros medem; compare com a média dele, não com a observada."),
    Serie("temperatura.medida", "Temperatura medida, por cidade e subsistema", "Temperatura", "NOAA", "METAR", "D", "Local",
          {"media": Campo("Média do dia", "°C", 1), "max": Campo("Máxima", "°C", 1), "min": Campo("Mínima", "°C", 1)}, ("temperatura",),
          lambda: f"select data, dim, media, max, min from {ler_parquet([a for a in brutos('temperatura') if a.stem == 'medida'])} order by dim, data",
          "Boletins dos aeroportos, de hora em hora, em dias inteiros de Brasília. O subsistema é a média das cidades que a previsão de carga do DESSEM usa, cada área com o peso da carga dela.", "",
          _LOCAIS_TEMPERATURA),
    Serie("temperatura.prevista", "Temperatura prevista para 15 dias", "Temperatura", "NOAA", "GEFS e ECMWF", "D", "Local",
          {f"{m}_{k}": Campo(f"{n}, {rotulo}", "°C", 1) for m, n in (("gefs", "GEFS"), ("ecmwf", "ECMWF")) for k, rotulo in (("media", "média do dia"), ("max", "máxima"), ("min", "mínima"))}, ("temperatura",),
          lambda: f"select * from {ler_parquet([a for a in brutos('temperatura') if a.stem == 'prevista'])} order by dim, data",
          "Rodada das 00Z mais nova de cada modelo, média do conjunto, corrigida pelo viés medido em cada cidade.", "", _LOCAIS_TEMPERATURA),
    Serie("clima.nino_previsto", "Niño 3.4 previsto", "Clima", "Monitor", "nmme e c3s", "M", "Modelo",
          {"relativa": Campo("Anomalia relativa", "°C", 2), "anomalia": Campo("Anomalia da TSM", "°C", 2)}, ("previsao",), _nino_previsto,
          "Última rodada. A relativa desconta a média dos trópicos do próprio modelo e não tem o ajuste de escala do RONI.", "",
          ("NMME", "Média dos europeus", "ECMWF", "Met Office", "Météo-France", "DWD", "CMCC")),
]


# ---------------------------------------------------------------- registro e gravação

def registro() -> dict[str, Serie]:
    from .externos import series_externas

    return {s.id: s for s in [*SERIES, *series_externas()]}


def arquivo(id: str):
    return config.SERIES / f"{id}.parquet"


def _sem_dados(id: str) -> FileNotFoundError:
    s = registro()[id]
    return FileNotFoundError(f"Ainda sem dados: {s.nome} ({s.fonte}). Atualize a central para baixar.")


def _assinatura(s: Serie) -> str:
    partes = [VERSAO]
    arquivos = [a for chave in s.origem for a in brutos(chave)]
    arquivos += [a for sql, a in ((_ena_longa, historico.ARQUIVO), (_carga_programada, api_de_carga.HISTORIA)) if s.sql is sql and a.exists()]
    for a in arquivos:
        e = a.stat()
        partes.append(f"{a.name}:{e.st_size}:{e.st_mtime_ns}")
    import hashlib

    return hashlib.sha1("|".join(partes).encode()).hexdigest()


_obras = threading.Lock()


def construir(aviso=lambda _: None) -> dict[str, str]:
    """Reconstrói só as séries cujos arquivos brutos mudaram. Devolve os erros por série."""
    from .deposito import ler_json, salvar_json

    erros: dict[str, str] = {}
    with _obras:
        guarda = config.ESTADO / "series.json"
        assinaturas = ler_json(guarda, {})
        for s in SERIES:
            if not any(brutos(ch) for ch in s.origem):
                erros[s.id] = "sem dados baixados"
                continue
            nova = _assinatura(s)
            if assinaturas.get(s.id) == nova and arquivo(s.id).exists():
                continue
            aviso(f"Montando {s.nome}")
            try:
                gravar(s.sql(), arquivo(s.id))
                assinaturas[s.id] = nova
            except Exception as e:  # uma série com problema não derruba as outras
                erros[s.id] = f"{type(e).__name__}: {e}"[:300]
        salvar_json(guarda, assinaturas)
    _descrever.cache_clear()
    return erros


# ---------------------------------------------------------------- leitura

def _sql_str(v: str) -> str:
    return "'" + v.replace("'", "''") + "'"


def _fonte_sql(s: Serie) -> str:
    return f"read_parquet({_sql_str(str(arquivo(s.id)).replace(chr(92), '/'))})"


def ler(id: str, dim: str | None = None, de: str | None = None, ate: str | None = None):
    s = registro().get(id)
    if not s:
        raise KeyError(f"série desconhecida: {id}. Veja series_disponiveis().")
    if not arquivo(id).exists():
        raise _sem_dados(id)
    cond, par = ["true"], []
    if dim:
        cond.append("dim = ?")
        par.append(dim)
    if de:
        cond.append("data >= cast(? as timestamp)")
        par.append(str(de))
    if ate:
        # Data sem hora inclui o dia inteiro.
        fim = f"{ate} 23:59:59" if len(str(ate)) == 10 else str(ate)
        cond.append("data <= cast(? as timestamp)")
        par.append(fim)
    campos = ", ".join(s.campos)
    with con() as c:
        df = c.execute(
            f"select data, dim, {campos} from {_fonte_sql(s)} where {' and '.join(cond)} order by dim, data", par
        ).df()
    return df.drop(columns="dim").set_index("data") if dim else df.set_index("data")


def fatia(nome: str) -> str:
    """Nome para endereço: “TRÊS MARIAS” vira “tres-marias”. A tela usa a mesma regra."""
    t = "".join(ch for ch in unicodedata.normalize("NFKD", nome.casefold()) if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def resolver(id: str, dim: str) -> str:
    """Aceita o nome do local ou a sua fatia."""
    d = next((d for d in descrever() if d["id"] == id), None)
    if not d:
        if id not in registro():
            raise KeyError(f"série desconhecida: {id}")
        raise _sem_dados(id)
    achado = dim if dim in d["dims"] else next((x for x in d["dims"] if fatia(x) == dim), None)
    if not achado:
        raise KeyError(f"{id} não tem “{dim}”")
    return achado


def periodo(id: str, dim: str, qual: str = "tudo") -> dict:
    """Série em colunas para a tela. `qual`: tudo, um ano (2026) ou os últimos dias (30d)."""
    s = registro().get(id)
    if not s:
        raise KeyError(f"série desconhecida: {id}")
    de = ate = None
    if re.fullmatch(r"\d{4}", qual):
        de, ate = f"{qual}-01-01", f"{qual}-12-31"
    elif m := re.fullmatch(r"(\d{1,4})d", qual):
        with con() as c:
            fim = c.execute(f"select max(data) from {_fonte_sql(s)} where dim = ?", [dim]).fetchone()[0]
        if fim is None:
            raise KeyError(f"{id} não tem “{dim}”")
        de = (fim - timedelta(days=int(m[1]) - 1)).strftime("%Y-%m-%d")
    elif qual != "tudo":
        raise KeyError(f"período desconhecido: {qual}")
    d = ler(id, dim, de, ate)
    formato = "%Y-%m-%d" if s.frequencia not in "HT" else "%Y-%m-%d %H:%M"
    campos = {}
    for nome, c in s.campos.items():
        col = d[nome].astype("float64").round(c.casas + 1)
        campos[nome] = [None if v != v else (int(v) if v == int(v) else v) for v in col.tolist()]
    return {"id": id, "dim": dim, "datas": d.index.strftime(formato).tolist(), "campos": campos}


def dias_que_nao_fecham() -> list[date]:
    """Dias em que a soma das fontes se afasta mais de 2% da carga do SIN: geração incompleta no arquivo do ONS."""
    if not arquivo("balanco.diario").exists():
        return []
    with con() as c:
        return [l[0] for l in c.execute(f"""
            select cast(data as date) from {_fonte_sql(registro()['balanco.diario'])} where dim = 'SIN' and carga > 0
              and abs(hidraulica + termica + eolica + solar - intercambio - carga) > 0.02 * carga order by 1""").fetchall()]


def _nota(s: Serie) -> str:
    lista = lambda dias: ("os últimos são " if len(dias) > 6 else "") + ", ".join(f"{d:%d/%m/%Y}" for d in dias[-6:])
    nota, balanco = s.nota, s.id in ("balanco.diario", "balanco.horario")
    if (balanco or s.id == "carga.diaria") and (dias := dias_sem_mmgd()):
        nota += f" Fora da série, porque o ONS publicou sem a geração distribuída: {lista(dias)}."
    if balanco and (dias := dias_que_nao_fecham()):
        nota += f" Geração incompleta no arquivo do ONS em {len(dias)} dia(s), quando a soma das fontes não fecha com a carga: {lista(dias)}."
    return nota


def descrever() -> list[dict]:
    """Metadados das séries que têm dados."""
    marcas = tuple((a.name, a.stat().st_mtime) for a in sorted(config.SERIES.glob("*.parquet")))
    return _descrever(marcas)


@lru_cache(maxsize=2)
def _descrever(_marcas) -> list[dict]:
    saida = []
    for s in registro().values():
        if not arquivo(s.id).exists():
            continue
        with con() as c:
            dims = [l[0] for l in c.execute(f"select distinct dim from {_fonte_sql(s)} order by 1").fetchall()]
            ini, fim, n = c.execute(f"select min(data), max(data), count(*) from {_fonte_sql(s)}").fetchone()
        if s.ordem:
            dims = [d for d in s.ordem if d in dims] + [d for d in dims if d not in s.ordem]
        saida.append(
            {
                "id": s.id, "nome": s.nome, "grupo": s.grupo, "fonte": s.fonte, "conjunto": s.conjunto,
                "frequencia": s.frequencia, "dimensao": s.dimensao, "dims": dims,
                "campos": {k: vars(c) for k, c in s.campos.items()},
                "inicio": _iso(ini), "fim": _iso(fim), "linhas": n, "nota": _nota(s), "fator": s.fator,
            }
        )
    return saida


def _iso(v) -> str:
    if isinstance(v, datetime):
        return v.isoformat(sep=" ", timespec="minutes")
    return v.isoformat() if isinstance(v, date) else str(v)
