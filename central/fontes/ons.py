"""ONS: arquivos Parquet públicos, listados no catálogo do portal.

Os cinco conjuntos maiores vêm usina a usina ou cenário a cenário, em dezenas de MB por mês. Deles fica em disco só o resumo que as
páginas usam (`resumo`), feito assim que o arquivo chega.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from .. import catalogo
from ..deposito import Relatorio, Remoto, podar, sincronizar
from ..rede import Cliente


@dataclass(frozen=True)
class Arquivos:
    chave: str           # pasta em bruto/
    conjunto: str        # id no portal
    padrao: str          # nome do arquivo, com grupos (ano) e, se houver, (mês) e (dia)
    desde: int = 2000
    resumo: str = ""     # SELECT sobre {origem}: guarda só isto
    ultimos: int = 0     # quantos arquivos conferir sempre; 0: os do ano
    dias: int = 0        # arquivo por dia: quantos dias guardar
    meses: int = 0       # arquivo por mês: quantos meses guardar


def _n(coluna: str) -> str:
    return f"coalesce(try_cast({coluna} as double), 0)"


# ---------------------------------------------------------------- resumos

# Restrição de operação de eólicas e solares, por usina e meia hora. O corte é a geração não realizada apurada final.
# Duas somas em MWh: por hora, estado e razão; e por dia e usina.
CORTES = f"""
    with t as (
      select cast(din_instante as timestamp) ts, trim(id_subsistema) dim, trim(id_estado) uf, trim(nom_usina) usina, nullif(trim(cod_razaorestricao), '') razao,
             {_n('val_geracao')} g, {_n('val_geracaonaorealizadaapuradafinal')} c
      from {{origem}})
    select cast(ts as date) dia, hour(ts) hora, dim, uf, razao, usina, sum(g) / 2 geracao, sum(c) / 2 corte
    from t group by grouping sets ((dia, hora, dim, uf, razao), (dia, dim, uf, usina))"""

# Energia vertida turbinável, por usina e hora: a água que passou pelo vertedouro com máquina parada.
VERTIDA = f"""
    with t as (
      select cast(din_instante as timestamp) ts, trim(id_subsistema) dim, trim(nom_reservatorio) usina,
             {_n('val_geracao')} g, {_n('val_energiavertida')} v, {_n('val_energiavertidaturbinavel')} e
      from {{origem}})
    select cast(ts as date) dia, hour(ts) hora, dim, usina, sum(g) geracao, sum(v) vertida, sum(e) turbinavel
    from t group by grouping sets ((dia, hora, dim), (dia, dim, usina))"""

# Programa do dia seguinte, por usina e meia hora: por subsistema e fonte e, nas térmicas, também por usina. No arquivo os motivos se
# sobrepõem, e em algumas usinas passam do programado. Aqui cada um leva, nesta ordem, o que ainda falta para o programado da usina.
MOTIVOS = {"inflexibilidade": "val_inflexibilidade", "eletrica": "val_razaoeletrica", "unit": "val_uc", "energetica": "val_geracaoenergetica", "exportacao": "val_exportacao",
           "merito": "val_ordemmerito"}


def _ate(k: int) -> str:
    """O programado que os `k` primeiros motivos explicam."""
    return f"least(programado, {' + '.join([*MOTIVOS][:k])})" if k else "0"


PROGRAMA = f"""
    with t as (
      select cast(din_programacaodia as date) dia, cast(num_patamar as integer) patamar, trim(id_subsistema) dim, lower(strip_accents(trim(tip_geracao))) fonte, trim(nom_usina) usina,
             {_n('val_geracaoprogramada')} programado, {', '.join(f'{_n(c)} {k}' for k, c in MOTIVOS.items())}
      from {{origem}})
    select dia, patamar, dim, fonte, usina, sum(programado) programado, {', '.join(f'sum({_ate(i + 1)} - {_ate(i)}) {k}' for i, k in enumerate(MOTIVOS))}
    from t group by grouping sets ((dia, patamar, dim, fonte), (dia, dim, fonte, usina)) having usina is null or fonte = 'termica'"""

# Eólica e solar previstas e programadas, por conjunto de usinas e meia hora. O arquivo não diz a fonte: quem tem geração prevista
# entre 0h e 4h é eólica. O que o ONS programa abaixo do previsto é corte já planejado na véspera.
PREVISTO = f"""
    with t as (
      select cast(strptime(trim(cast(dat_programacao as varchar)), '%Y%m%d') as date) dia, cast(num_patamar as integer) patamar, trim(cast(cod_usinapdp as varchar)) cod, {_n('val_previsao')} p, {_n('val_programado')} g
      from {{origem}}),
    f as (select cod, case when sum(p) filter (patamar <= 8) > 0 then 'eolica' else 'solar' end fonte from t group by 1)
    select dia, patamar, fonte, sum(p) previsto, sum(g) programado, sum(greatest(p - g, 0)) corte from t join f using (cod) group by 1, 2, 3"""

# Simulação final do NEWAVE no PMO: média, extremos e percentis dos cenários, por mês e subsistema, na média dos patamares.
CENARIOS = {"mean": "media", "min": "p0", **{f"p{k}": f"p{k}" for k in range(5, 100, 5) if k != 50}, "median": "p50", "max": "p100"}
PMO = f"""
    select trim(cod_pmo) pmo, cast(dat_inicio as date) mes, case cod_elemento when '1' then 'SE' when '2' then 'S' when '3' then 'NE' when '4' then 'N' else 'SIN' end dim, trim(cod_variavel) variavel,
           {', '.join(f"max(val_variavel) filter (nom_cenario = '{k}') {v}" for k, v in CENARIOS.items())}
    from {{origem}} where tip_agregacao = 'SBM' and nom_patamar = '0_Média' and cod_elemento in ('1', '2', '3', '4', '99')
      and cod_variavel in ('CMO', 'EARPI', 'EARPF', 'ENAA', 'GHID', 'GTER', 'GUNS', 'MERL') group by 1, 2, 3, 4"""


# O padrão evita misturar arquivo anual e mensal do mesmo período (contagem dupla).
ARQUIVOS = [
    Arquivos("ena_sub", "ena-diario-por-subsistema", r"ENA_DIARIO_SUBSISTEMA_(\d{4})"),
    Arquivos("ena_bacia", "ena-diario-por-bacia", r"ENA_DIARIO_BACIAS_(\d{4})"),
    Arquivos("ena_ree", "ena-diario-por-ree-reservatorio-equivalente-de-energia", r"ENA_DIARIO_REE_(\d{4})"),
    Arquivos("ena_usina", "ena-diario-por-reservatorio", r"ENA_DIARIO_RESERVATORIOS_(\d{4})"),
    Arquivos("ear_sub", "ear-diario-por-subsistema", r"EAR_DIARIO_SUBSISTEMA_(\d{4})"),
    Arquivos("ear_bacia", "ear-diario-por-bacia", r"EAR_DIARIO_BACIAS_(\d{4})"),
    Arquivos("ear_ree", "ear-diario-por-ree-reservatorio-equivalente-de-energia", r"EAR_DIARIO_REE_(\d{4})"),
    Arquivos("ear_usina", "ear-diario-por-reservatorio", r"EAR_DIARIO_RESERVATORIOS_(\d{4})", 2026),
    Arquivos("hidro", "dados-hidrologicos-res", r"DADOS_HIDROLOGICOS_RES_(\d{4})"),
    Arquivos("hidro_hora", "dados_hidrologicos_ho", r"DADOS_HIDROLOGICOS_HO_(\d{4})_(\d{2})", 2026, meses=2),  # dos agentes, sem consistência, até a última hora
    Arquivos("carga", "carga-energia", r"CARGA_ENERGIA_(\d{4})"),
    Arquivos("balanco", "balanco-energia-subsistema", r"BALANCO_ENERGIA_SUBSISTEMA_(\d{4})"),
    Arquivos("intercambio", "intercambio-nacional", r"INTERCAMBIO_NACIONAL_(\d{4})", 2023),
    Arquivos("cmo_semanal", "cmo-semanal", r"CMO_SEMANAL_(\d{4})"),
    Arquivos("cmo_30min", "cmo-semi-horario", r"CMO_SEMIHORARIO_(\d{4})"),
    Arquivos("cvu", "cvu-usitermica", r"CVU_USINA_TERMICA_(\d{4})", 2015),
    Arquivos("despacho", "geracao-termica-despacho-2", r"GERACAO_TERMICA_DESPACHO-2_(\d{4})_(\d{2})", 2024),
    Arquivos("demanda", "demanda_maxima_di", r"DEMANDA_MAXIMA_DI_(\d{4})"),
    Arquivos("reservatorios", "reservatorio", r"RESERVATORIOS()"),
    Arquivos("programa", "programacao_diaria", r"PROGRAMACAO_DIARIA_(\d{4})_(\d{2})_(\d{2})", 2024, PROGRAMA, 3, 60),
    Arquivos("previsto", "programacao_x_previsao", r"PROGRAMACAO_X_PREVISAO_(\d{4})_(\d{2})_(\d{2})", 2024, PREVISTO, 3, 60),
    Arquivos("cortes_eolica", "restricao_coff_eolica_usi", r"RESTRICAO_COFF_EOLICA_(\d{4})_(\d{2})", 2024, CORTES, 2),
    Arquivos("cortes_solar", "restricao_coff_fotovoltaica", r"RESTRICAO_COFF_FOTOVOLTAICA_(\d{4})_(\d{2})", 2024, CORTES, 2),
    Arquivos("vertida", "energia-vertida-turbinavel", r"ENERGIA_VERTIDA_TURBINAVEL_(\d{4})_(\d{2})", 2024, VERTIDA, 2),
    Arquivos("pmo", "newave-resultados-pmo", r"NEWAVE_RESULTADOS_PMO_(\d{4})_(\d{2})", 2025, PMO, 2),
]


def remotos(hoje: date | None = None) -> tuple[list[Remoto], list[str]]:
    """Arquivos a manter e avisos sobre conjuntos que mudaram de formato no portal."""
    hoje = hoje or date.today()
    saida, avisos = [], []
    for a in ARQUIVOS:
        c = catalogo.conjunto("ons", a.conjunto)
        achados: dict[str, str] = {}
        for r in (c or {}).get("recursos", []):
            if r["formato"] != "PARQUET":
                continue
            m = re.fullmatch(a.padrao, r["url"].rsplit("/", 1)[-1].rsplit(".", 1)[0])
            if not m:
                continue
            partes = [g for g in m.groups() if g]
            if partes and int(partes[0]) < a.desde or a.dias and date(*map(int, partes)) <= hoje - timedelta(days=a.dias):
                continue
            achados["_".join(partes) or "atual"] = r["url"]
        if not achados:
            avisos.append(f"{a.conjunto}: nenhum arquivo reconhecido no portal")
        nomes = sorted(achados, reverse=True)[: a.meses or None]
        sempre = nomes[: a.ultimos] if a.ultimos else [n for n in nomes if n == "atual" or int(n[:4]) >= hoje.year - (1 if hoje.month <= 2 else 0)]
        saida += [Remoto(achados[n], f"{a.chave}/{n}.parquet", n in sempre, resumo=a.resumo) for n in nomes]
    return saida, avisos


def atualizar(aviso=lambda _: None) -> Relatorio:
    cliente = Cliente("ons")
    aviso("ONS: lendo o catálogo")
    catalogo.atualizar("ons", cliente)
    lista, avisos = remotos()
    rel = sincronizar(cliente, lista, aviso)
    for a in ARQUIVOS:
        if (a.dias or a.meses) and (nomes := {r.destino.split("/")[1].removesuffix(".parquet") for r in lista if r.destino.startswith(f"{a.chave}/")}):
            podar(a.chave, nomes)
    rel.falhas += [("catálogo", a) for a in avisos]
    return rel
