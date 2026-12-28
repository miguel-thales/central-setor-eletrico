"""Visão da mesa: situação do dia, comparações e fatos em destaque.

Regra: nenhum número vai sozinho. Cada um leva a data e uma referência
(sete dias antes, mesma data do ano anterior, MLT, posição no histórico).
"""
from __future__ import annotations

import traceback
from datetime import date, timedelta

import pandas as pd

from .deposito import brutos, ler_parquet
from .regulatorio import limites_pld, linhas
from .series import NOMES_DIM, SUBSISTEMAS, arquivo, dias_sem_mmgd, ler

# Os fatos da Mesa, na ordem em que aparecem.
GRUPOS = {
    "Preço e regulação": ("PLD", "PLD estimado", "CMO", "Preço por hora", "Projeção do PMO", "Limites do PLD", "Bandeira"),
    "Água": ("ENA", "Reservatórios", "GSF"),
    "Carga e geração": ("Programa do dia", "Carga", "Carga líquida", "Carga em 15 dias", "Sobra de energia"),
    "Tempo e clima": ("Chuva em 15 dias", "Temperatura", "Chuva em 3 meses", "Clima"),
}
CURTO = {"SE": "SE/CO", "S": "S", "NE": "NE", "N": "N", "SIN": "SIN"}
MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()


def pt(v: float, casas: int = 0, sinal: bool = False) -> str:
    """Número em português: 1.234,5. O sinal de menos é o tipográfico."""
    v = round(v, casas) + 0.0
    s = f"{abs(v):,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("−" if v < 0 else "+" if sinal and v > 0 else "") + s


def _num(v, casas=2):
    """Arredonda para as casas mostradas ou deixa casas de sobra; no meio do caminho, 122,46 viraria 122,5 e a tela mostraria 123."""
    return None if v is None or pd.isna(v) else round(float(v), casas)


def mesmo_dia(d: date, ano: int) -> date:
    try:
        return d.replace(year=ano)
    except ValueError:  # 29 de fevereiro
        return date(ano, 2, 28)


def _posicao(valores: dict[int, float], ano: int) -> dict:
    """Posição do ano no histórico, 1 = maior."""
    ordem = sorted(valores, key=lambda a: valores[a], reverse=True)
    return {"posicao": ordem.index(ano) + 1, "anos": len(ordem), "desde": min(ordem)}


def _ear(dim: str) -> dict:
    s = ler("ear.subsistema", dim)["pct"].dropna()
    s.index = s.index.date
    fim = s.index[-1]
    ha7, ano = s.get(fim - timedelta(days=7)), s.get(mesmo_dia(fim, fim.year - 1))
    no_dia = {a: s[mesmo_dia(fim, a)] for a in range(s.index[0].year, fim.year + 1) if mesmo_dia(fim, a) in s.index}
    return {
        "data": fim.isoformat(), "pct": _num(s.iloc[-1], 4),
        "delta7": _num(s.iloc[-1] - ha7, 4) if ha7 is not None else None,
        "delta_ano": _num(s.iloc[-1] - ano, 4) if ano is not None else None,
        "media_data": _num(sum(no_dia.values()) / len(no_dia), 4),
        "tendencia": [_num(v, 1) for v in s.iloc[-60:]],
        **_posicao(no_dia, fim.year),
    }


def _ena(dim: str) -> dict:
    d = ler("ena.subsistema", dim)[["mwmed", "mlt", "pct"]].dropna()
    fim = d.index[-1].date()

    def parcial(ano: int, mes: int, ate: int) -> float | None:
        ini = pd.Timestamp(ano, mes, 1)
        j = d.loc[ini : ini + pd.Timedelta(days=ate - 1)]
        j = j[j.index.month == mes]
        return 100 * j["mwmed"].sum() / j["mlt"].sum() if len(j) else None

    mes = {a: v for a in range(d.index[0].year, fim.year + 1) if (v := parcial(a, fim.month, fim.day)) is not None}
    ant = (fim.replace(day=1) - timedelta(days=1))
    j7 = d.iloc[-7:]
    return {
        "data": fim.isoformat(), "mwmed": _num(d["mwmed"].iloc[-1], 0), "pct_dia": _num(d["pct"].iloc[-1], 4),
        "pct_7d": _num(100 * j7["mwmed"].sum() / j7["mlt"].sum(), 4),
        "pct_mes": _num(mes[fim.year], 4),
        "mwmed_mes": _num(d.loc[pd.Timestamp(fim.year, fim.month, 1) :, "mwmed"].mean(), 0),
        "pct_mes_anterior": _num(parcial(ant.year, ant.month, 31), 4), "mes_anterior": ant.month,
        "tendencia": [_num(v, 0) for v in d["pct"].iloc[-60:]],
        **_posicao(mes, fim.year),
    }


def _carga(dim: str) -> dict:
    s = ler("carga.diaria", dim)["mwmed"].dropna()
    s.index = s.index.date
    fim = s.index[-1]
    semana = s.get(fim - timedelta(days=7))
    ini = fim.replace(day=1)
    atual = s[[d for d in s.index if ini <= d <= fim]]
    # Os mesmos dias nos dois anos: se um falta em um ano, sai do outro também.
    pares = [(v, p) for d, v in atual.items() if (p := s.get(mesmo_dia(d, fim.year - 1)))]
    return {
        "data": fim.isoformat(), "mwmed": _num(s.iloc[-1], 0),
        "var_semana": _num(100 * (s.iloc[-1] / semana - 1), 1) if semana else None,
        "mwmed_mes": _num(atual.mean(), 0),
        "var_ano": _num(100 * (sum(v for v, _ in pares) / sum(p for _, p in pares) - 1), 1) if pares else None,
        "tendencia": [_num(v, 0) for v in s.iloc[-60:]],
    }


def _cmo(dim: str) -> dict | None:
    if dim == "SIN":
        return None
    s = ler("cmo.semanal", dim)["medio"].dropna()
    d = ler("cmo.diario", dim)
    repetido = 1
    while repetido < len(s) and s.iloc[-1 - repetido] == s.iloc[-1]:
        repetido += 1
    return {
        "semana": s.index[-1].date().isoformat(), "semanal": _num(s.iloc[-1]), "anterior": _num(s.iloc[-2]),
        "semanas_iguais": repetido,
        "data": d.index[-1].date().isoformat(), "dia": _num(d["medio"].iloc[-1]),
        "minimo": _num(d["minimo"].iloc[-1]), "maximo": _num(d["maximo"].iloc[-1]),
        "media7": _num(d["medio"].iloc[-7:].mean()), "tendencia": [_num(v) for v in d["medio"].iloc[-60:]],
    }


def _pld(dim: str) -> dict | None:
    if dim == "SIN" or not arquivo("pld.diario").exists():
        return None
    d = ler("pld.diario", dim)["medio"]
    fim = d.index[-1]
    ini, ano = fim.replace(day=1), fim.year - 1
    vespera = ini - pd.Timedelta(days=1)
    return {
        "data": fim.date().isoformat(), "dia": _num(d.iloc[-1]), "mes": _num(d[ini:].mean()),
        "mes_anterior": _num(d[vespera.replace(day=1) : vespera].mean()),
        "mes_ano": _num(d[pd.Timestamp(mesmo_dia(ini.date(), ano)) : pd.Timestamp(mesmo_dia(fim.date(), ano))].mean()),
        "tendencia": [_num(v) for v in d.iloc[-60:]],
    }


def _bandeira() -> dict | None:
    if not arquivo("bandeira.mensal").exists():
        return None
    d = ler("bandeira.mensal", "Brasil").iloc[-1]
    nomes = ["verde", "amarela", "vermelha patamar 1", "vermelha patamar 2", "escassez hídrica"]
    return {"mes": d.name.date().isoformat(), "nome": nomes[int(d["nivel"])], "adicional": _num(d["adicional"])}


def fase(v: float) -> str:
    """El Niño ou La Niña e a força, pelas faixas usuais de 0,5 °C."""
    forca = next((n for lim, n in ((2, "muito forte"), (1.5, "forte"), (1, "moderado"), (0.5, "fraco")) if abs(v) >= lim), "")
    if not forca:
        return "neutro"
    return f"El Niño {forca}" if v > 0 else "La Niña " + forca.replace("moderado", "moderada").replace("fraco", "fraca")


def _roni() -> dict | None:
    """O índice oficial do trimestre e a semana mais recente, que sai antes."""
    if not arquivo("clima.roni").exists():
        return None
    s = ler("clima.roni", "Niño 3.4")["anomalia"].dropna()
    fim, v = s.index[-1], float(s.iloc[-1])
    saida = {"mes": fim.date().isoformat(), "valor": _num(v), "fase": fase(v), **_posicao({d.year: float(x) for d, x in s.items() if d.month == fim.month}, fim.year)}
    if arquivo("clima.nino_semanal").exists():
        w = ler("clima.nino_semanal", "Niño 3.4")["relativa"].dropna()
        saida |= {"semana": w.index[-1].date().isoformat(), "semanal": _num(w.iloc[-1], 1)}
    return saida


def _lista(itens: list[str]) -> str:
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


def _maiuscula(t: str) -> str:
    return t[0].upper() + t[1:]


def _dia(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}"


def _ordinal(p: dict) -> str:
    n, total = p["posicao"], p["anos"]
    if n <= total / 2:
        return "o maior" if n == 1 else f"o {n}º maior"
    m = total - n + 1
    return "o menor" if m == 1 else f"o {m}º menor"


def _texto_pld(p: dict[str, dict], limites: list[dict]) -> str:
    """O último dia nos quatro submercados; o mês em SE/CO contra o anterior e o mesmo período do outro ano; quanto dele ficou no piso."""
    ref, fim = p["SE"], pd.Timestamp(p["SE"]["data"])
    piso = next((x["minimo"] for x in limites if x["ano"] == fim.year), None)
    por_valor: dict[float, list[str]] = {}
    for s in SUBSISTEMAS:
        por_valor.setdefault(p[s]["dia"], []).append(CURTO[s])
    no_piso = lambda v: ", o piso," if v == piso else ""
    precos = "; ".join(f"R$ {pt(v, 2)}{no_piso(v)} em {'todos os submercados' if len(q) == 4 else _lista(q)}" for v, q in por_valor.items())
    contra = [f"R$ {pt(v, 2)} {quando}" for v, quando in ((ref["mes_anterior"], f"em {MESES[(fim.month - 2) % 12]}"), (ref["mes_ano"], f"no mesmo período de {fim.year - 1}")) if v is not None]
    texto = (f"PLD médio de {fim:%d/%m}: {precos}. A média de {MESES[fim.month - 1]}, até o dia {fim.day}, está em R$ {pt(ref['mes'], 2)} em SE/CO"
             f"{', contra ' + _lista(contra) if contra else ''}.")
    h = ler("pld.horario", "SE")["pld"]
    h = h[h.index >= fim.replace(day=1)]
    if piso and (h <= piso).all():
        return texto + " Todas as horas do mês ficaram no piso."
    parte = f"{pt(100 * (h <= piso).mean())}% das horas do mês ficaram no piso; a" if piso else "A"
    return f"{texto} {parte} mais cara foi R$ {pt(h.max(), 2)}, em {h.idxmax():%d/%m às %Hh}."


def _texto_limites(limites: list[dict], ano: int) -> str | None:
    por_ano = {x["ano"]: x for x in limites}
    antes, a, b = (por_ano.get(ano + k) for k in (-1, 0, 1))
    if not a:
        return None
    r = lambda v: pt(v, 2)
    if not b:
        era = lambda campo, quando="": f" (R$ {r(antes[campo])}{quando})" if antes else ""
        return (f"Em {ano}, piso de R$ {r(a['minimo'])}/MWh{era('minimo', f' em {ano - 1}')}, teto estrutural de R$ {r(a['maximo_estrutural'])}{era('maximo_estrutural')} "
                f"e teto horário de R$ {r(a['maximo_horario'])}{era('maximo_horario')}.")
    return (f"Em 1º de janeiro o piso passa de R$ {r(a['minimo'])} para R$ {r(b['minimo'])}/MWh, o teto estrutural de "
            f"R$ {r(a['maximo_estrutural'])} para R$ {r(b['maximo_estrutural'])} e o horário de R$ {r(a['maximo_horario'])} "
            f"para R$ {r(b['maximo_horario'])}.")


def _se_der(f, *partes) -> dict | None:
    """A linha de uma análise. Se a conta falhar, a Mesa sai sem ela."""
    try:
        return f(*partes)
    except Exception:
        traceback.print_exc()
        return None


def _destaques(l: dict[str, dict], bandeira, roni, limites, outros) -> list[dict]:
    """outros: as linhas que cada análise já traz prontas."""
    saida = []
    e = l["SIN"]["ear"]
    dif = (
        f", {pt(abs(e['delta_ano']), 1)} p.p. {'acima' if e['delta_ano'] >= 0 else 'abaixo'} de {int(e['data'][:4]) - 1}"
        if e["delta_ano"] is not None else ""
    )
    saida.append({
        "tema": "Reservatórios",
        "texto": f"O SIN está com {pt(e['pct'], 1)}% da energia armazenável em {_dia(e['data'])}: "
                 f"{pt(e['delta7'], 1, True)} p.p. em sete dias{dif}. É {_ordinal(e)} nível para a data desde {e['desde']}.",
    })
    a = l["SIN"]["ena"]
    # “Na média” até 5 pontos da MLT: diferença menor que isso não é notícia.
    grupos = {"acima da média": [], "perto da média": [], "abaixo da média": []}
    for s in SUBSISTEMAS:
        p = l[s]["ena"]["pct_mes"]
        g = "acima da média" if p > 105 else "abaixo da média" if p < 95 else "perto da média"
        grupos[g].append(f"{CURTO[s]} ({pt(p)}%)")
    partes = "; ".join(f"{g}: {_lista(v)}" for g, v in grupos.items() if v)
    saida.append({
        "tema": "ENA",
        "texto": f"Em {MESES[int(a['data'][5:7]) - 1]}, até o dia {int(a['data'][8:10])}, a ENA do SIN soma "
                 f"{pt(a['pct_mes'])}% da MLT. {partes[0].upper() + partes[1:]}.",
    })
    c = {s: l[s]["cmo"] for s in SUBSISTEMAS}
    por_valor: dict[float, list[str]] = {}
    for s in SUBSISTEMAS:
        por_valor.setdefault(c[s]["semanal"], []).append(CURTO[s])
    precos = "; ".join(f"R$ {pt(v, 2)} em {_lista(q)}" for v, q in por_valor.items())
    texto = f"CMO da semana encerrada em {_dia(c['SE']['semana'])}: {precos}."
    for s in SUBSISTEMAS:
        if c[s]["semanas_iguais"] >= 4 and c[s]["semanal"]:
            texto += (
                f" O valor do {NOMES_DIM[s]} se repete há {c[s]['semanas_iguais']} semanas na publicação do ONS, "
                f"enquanto o CMO semi-horário da região teve média de R$ {pt(c[s]['media7'], 2)} nos últimos sete dias."
            )
    meia_hora = ler("cmo.semihorario", "SE")["cmo"]
    meia_hora = meia_hora[meia_hora.index >= meia_hora.index[-1].normalize() - pd.Timedelta(days=13)]  # 14 dias corridos
    pico = meia_hora.idxmax()
    texto += (f" Em SE/CO, o CMO semi-horário teve média de R$ {pt(meia_hora.mean(), 2)} em 14 dias e pico de "
              f"R$ {pt(meia_hora.max(), 2)} em {pico:%d/%m às %H:%M}.")
    saida.append({"tema": "CMO", "texto": texto})
    if all(l[s]["pld"] for s in SUBSISTEMAS):
        saida.append({"tema": "PLD", "texto": _texto_pld({s: l[s]["pld"] for s in SUBSISTEMAS}, limites)})
    if texto := _texto_limites(limites, int(max(e["data"], (l["SE"]["pld"] or e)["data"])[:4])):  # o PLD de amanhã já sai hoje: em 31/12, o ano novo começou
        saida.append({"tema": "Limites do PLD", "texto": texto})
    g = l["SIN"]["carga"]
    if g["var_ano"] is not None:
        saida.append({
            "tema": "Carga",
            "texto": f"Carga média do SIN em {MESES[int(g['data'][5:7]) - 1]}, até o dia {int(g['data'][8:10])}: "
                     f"{pt(g['mwmed_mes'])} MWmed, {pt(abs(g['var_ano']), 1)}% {'acima' if g['var_ano'] >= 0 else 'abaixo'} "
                     f"do mesmo período de {int(g['data'][:4]) - 1}.",
        })
    if roni:
        m = int(roni["mes"][5:7])
        texto = (f"RONI em {pt(roni['valor'], 2, True)} °C de {MESES[(m - 2) % 12][:3]} a {MESES[m % 12][:3]}: {roni['fase']}, "
                 f"{_ordinal(roni)} valor para a época desde {roni['desde']}.")
        if roni.get("semana"):
            texto += f" Na semana de {_dia(roni['semana'])}, o Niño 3.4 estava em {pt(roni['semanal'], 1, True)} °C contra a média dos trópicos."
        saida.append({"tema": "Clima", "texto": texto})
    if bandeira:
        extra = f", adicional de R$ {pt(bandeira['adicional'], 2)}/MWh" if bandeira["adicional"] else ", sem adicional"
        saida.append({"tema": "Bandeira", "texto": f"{MESES[int(bandeira['mes'][5:7]) - 1].capitalize()} com bandeira {bandeira['nome']}{extra}."})
    por_tema = {d["tema"]: d for d in (*saida, *outros) if d}
    if perdidos := set(por_tema) - {t for temas in GRUPOS.values() for t in temas}:
        raise KeyError(f"tema sem grupo na Mesa: {', '.join(sorted(perdidos))}")
    return [{"grupo": g} | por_tema[t] for g, temas in GRUPOS.items() for t in temas if t in por_tema]


def resumo() -> dict:
    from . import carga_prevista, forma, gsf, liquida, pld_estimado, pmo, previsao, programa, quinzena, sobra, temperatura  # todos usam os formatos daqui

    por_dim = {
        s: {"dim": s, "nome": NOMES_DIM[s], "curto": CURTO[s], "ear": _ear(s), "ena": _ena(s), "carga": _carga(s),
            "cmo": _cmo(s), "pld": _pld(s)}
        for s in ("SIN", *SUBSISTEMAS)
    }
    bandeira, roni, limites = _bandeira(), _roni(), limites_pld()
    mes_da_carga = por_dim["SIN"]["carga"]["data"][:7]
    return {
        "linhas": list(por_dim.values()), "carga_fora": [d.isoformat() for d in dias_sem_mmgd() if d.isoformat()[:7] >= mes_da_carga], "bandeira": bandeira, "roni": roni, "limites_pld": limites, "temperatura": temperatura.do_painel(),
        "destaques": _destaques(por_dim, bandeira, roni, limites, [_se_der(previsao.destaque, pd.Timestamp(por_dim["SE"]["ena"]["data"])),
                                                                   *(_se_der(m.destaque) for m in (pld_estimado, forma, pmo, gsf, programa, liquida, carga_prevista, sobra, quinzena, temperatura))]),
    }


def _representa() -> tuple[str | None, dict[str, dict[str, float]]]:
    """Que parte da EAR máxima de cada subsistema cabe em cada reservatório, em %, e o dia do dado. A água que ainda passa por usinas de outro subsistema
    conta também nele: Três Marias, no SE, guarda 1% do SE/CO e 30% do NE. Por isso o total de cada subsistema é a soma das duas parcelas."""
    if not (arquivos := brutos("ear_usina")):
        return None, {}
    n = lambda c: f"try_cast({c} as double)"
    partes = linhas(f"""
        with t as (
          select trim(nom_reservatorio) nome, cast(ear_data as date) dia, trim(id_subsistema) proprio, trim(id_subsistema_jusante) jusante,
                 {n('earmax_reservatorio_subsistema_proprio_mwmes')} do_proprio, {n('earmax_reservatorio_subsistema_jusante_mwmes')} do_jusante
          from {ler_parquet(arquivos[-2:])}),
        u as (select * from t where dia > (select max(dia) from t) - 30 qualify row_number() over (partition by nome order by dia desc) = 1),
        p as (select nome, dia, proprio dim, do_proprio mwmes from u union all select nome, dia, jusante, do_jusante from u)
        select nome, dim, dia, round(100 * mwmes / sum(mwmes) over (partition by dim), 3) pct from p where mwmes > 0 and dim is not null""")
    saida: dict[str, dict[str, float]] = {}
    for p in partes:
        saida.setdefault(p["nome"], {})[p["dim"]] = p["pct"]
    return max((p["dia"] for p in partes), default=None), saida


def reservatorios() -> dict:
    """Situação de cada reservatório com volume útil relevante e quanto ele representa do armazenamento."""
    arq = str(arquivo("reservatorio.diario")).replace("\\", "/").replace("'", "''")
    sql = f"""
        with s as (select * from read_parquet('{arq}')),
        cad as (
          select trim(nom_reservatorio) dim, any_value(trim(id_subsistema)) subsistema, any_value(trim(nom_bacia)) bacia,
                 any_value(trim(nom_ree)) ree, any_value(trim(nom_rio)) rio, max(try_cast(val_volutiltot as double)) util
          from {ler_parquet(brutos('reservatorios'))} where tip_reservatorio not ilike 'fio%' group by 1),
        u as (select dim, max(data) data from s where volume is not null group by 1)
        select u.dim nome, cad.subsistema, cad.bacia, cad.ree, cad.rio, round(cad.util) util_hm3, u.data,
               round(h.volume, 1) volume, round(h.volume - s7.volume, 1) delta7, round(h.volume - s30.volume, 1) delta30,
               round(h.volume - sa.volume, 1) delta_ano, round(h.nivel, 2) nivel,
               (select round(avg(afluente)) from s x where x.dim = u.dim and x.data > u.data - 7 and x.data <= u.data) afluente,
               (select round(avg(defluente)) from s x where x.dim = u.dim and x.data > u.data - 7 and x.data <= u.data) defluente
        from u join cad using (dim) join s h on h.dim = u.dim and h.data = u.data
        left join s s7 on s7.dim = u.dim and s7.data = u.data - 7
        left join s s30 on s30.dim = u.dim and s30.data = u.data - 30
        left join s sa on sa.dim = u.dim and sa.data = cast(u.data - interval 1 year as date)
        where cad.util >= 300 and u.data >= (select max(data) from s) - 30
        order by cad.util desc"""
    itens, (dia, representa) = linhas(sql), _representa()
    return {"data": max((i["data"] for i in itens), default=None), "representa_em": dia, "itens": [i | {"representa": representa.get(i["nome"], {})} for i in itens]}


def merito() -> dict:
    """Pilha térmica: CVU da última semana e disponibilidade programada do último dia."""
    n = lambda c: f"try_cast({c} as double)"
    itens = linhas(f"""
        with cvu as (select * from {ler_parquet(brutos('cvu'))}),
        v as (select cod_usinaplanejamento cod, any_value(trim(nom_usina)) usina, any_value(trim(id_subsistema)) subsistema,
                     max({n('val_cvu')}) cvu, max(dat_fimsemana) semana
              from cvu where dat_fimsemana = (select max(dat_fimsemana) from cvu) group by 1),
        g as (select * from {ler_parquet(brutos('despacho')[-2:])}),
        u as (select * from g where cast(din_instante as date) = (select max(cast(din_instante as date)) from g)),
        h as (select count(distinct din_instante) n from u),  -- o último dia pode ter vindo sem todas as horas
        d as (select cod_usinaplanejamento cod, any_value(nom_combustivel) combustivel, sum({n('val_progdisponibilidade')}) / any_value(h.n) disp,
                     sum({n('val_verifgeracao')}) / any_value(h.n) geracao, sum({n('val_verifinflexibilidade')}) / any_value(h.n) inflex,
                     max(cast(din_instante as date)) dia
              from u, h group by 1)
        select v.usina, v.subsistema, d.combustivel, round(v.cvu, 2) cvu, round(d.disp) disponivel, round(d.geracao) geracao,
               round(d.inflex) inflexivel, cast(v.semana as date) semana, d.dia
        from v left join d using (cod) order by v.cvu, v.usina""")
    return {
        "semana": max((i.pop("semana") for i in itens), default=None),
        "dia": max((d for i in itens if (d := i.pop("dia"))), default=None),
        "itens": itens,
    }


def perfil(dim: str) -> dict:
    """Dia médio, hora a hora: últimos sete dias completos contra os mesmos dias do ano anterior."""
    campos = ("carga", "hidraulica", "termica", "eolica", "solar", "intercambio")
    fim = ler("balanco.diario", dim).index[-1]
    saida = {}
    for nome, ultimo in (("atual", fim), ("ano_anterior", fim - pd.Timedelta(days=364))):  # 364: mesmo dia da semana
        ini = ultimo - pd.Timedelta(days=6)
        d = ler("balanco.horario", dim, ini.date(), ultimo.date())
        if d.empty:
            continue
        g = d.groupby(d.index.hour)[list(campos)].mean()
        saida[nome] = {"de": ini.date().isoformat(), "ate": ultimo.date().isoformat(), "horas": [int(h) for h in g.index],
                       **{c: [_num(v, 0) for v in g[c]] for c in campos}}
    return saida
