"""A forma do preço: quanto vale a energia conforme a hora, a fonte e o submercado, e o que faz o PLD cair no piso.

O preço médio do mês esconde o que a mesa negocia: solar entrega quando o PLD está baixo, eólica entrega à noite, e a diferença entre as
horas caras e as baratas é o que paga bateria e resposta da demanda. A causa está na carga líquida, que é a carga menos eólica e solar.
Desde 29/04/2023 o ONS soma a geração distribuída à carga e à solar; na carga líquida ela entra dos dois lados e se cancela.
"""
from __future__ import annotations

import pandas as pd

from .deposito import con, guardado
from .painel import CURTO, MESES, _lista, _num, pt
from .regulatorio import limites_pld
from .series import SUBSISTEMAS, arquivo

DESDE = 2021                     # começo do PLD horário
FONTES = ("solar", "eolica", "hidraulica", "termica", "carga")
MESES_DO_MAPA = 24
FAIXAS = tuple(range(15, 60, 5))  # % da carga atendida por eólica e solar: onde começa cada faixa
DESCOLOU = 1                      # R$/MWh: diferença mínima para dizer que o submercado se separou do SE/CO
LIQUIDA_DESDE = "2022-01-01"
POUCOS_DIAS = 90                  # do ano que começa: antes disso o preço que cada fonte recebeu ainda é o do ano anterior


def _de(id: str) -> str:
    return "read_parquet('" + str(arquivo(id)).replace("\\", "/").replace("'", "''") + "')"


def _falta(*ids: str) -> None:
    if not all(arquivo(i).exists() for i in ids):
        raise FileNotFoundError("Ainda sem dados do PLD horário ou do balanço de energia. Atualize a central para baixar.")


def _abrir():
    c = con()
    c.execute(f"create view p as select data, dim, pld, strftime(data, '%Y-%m') mes, cast(data as date) dia, hour(data) hora from {_de('pld.horario')}")
    c.execute(f"create view b as select * from {_de('balanco.horario')} where data >= '{DESDE}-01-01'")
    c.execute(f"create view piso as select * from (values {', '.join(f'({l['ano']}, {l['minimo']})' for l in limites_pld())}) f(ano, piso)")
    return c


def _mapa(c, meses: list[str]) -> dict:
    """submercado -> [mês][hora] em R$/MWh."""
    q = c.execute(f"select dim, mes, hora, avg(pld) v from p where mes >= '{meses[0]}' group by all").df()
    v = q.set_index(["dim", "mes", "hora"])["v"].to_dict()
    return {s: [[_num(v.get((s, m, h)), 0) for h in range(24)] for m in meses] for s in SUBSISTEMAS}


def _captura(c, por: str) -> pd.DataFrame:
    """Preço médio simples e, por fonte, o preço ponderado pela geração dela, em % do simples. Usa só as horas que têm os dois."""
    pesos = ", ".join(f"100 * (sum(pld * {f}) / nullif(sum({f}), 0)) / avg(pld) {f}, avg({f}) {f}_mw" for f in FONTES)
    return c.execute(f"select {por} quando, dim, count(distinct dia) dias, avg(pld) simples, {pesos} from p join b using (data, dim) group by all order by quando").df()


def _por_dia(c) -> pd.DataFrame:
    """[mês, submercado]: média das 4 horas mais caras e das 4 mais baratas de cada dia, e parte das horas no piso."""
    return c.execute(f"""
        with r as (select dim, mes, dia, pld, pld <= piso + 0.01 no_piso, row_number() over (partition by dim, dia order by pld) k, count(*) over (partition by dim, dia) n from p left join piso on ano = year(dia)),
        d as (select dim, mes, dia, avg(pld) filter (k <= 4) barato, avg(pld) filter (k > n - 4) caro, 100 * avg(cast(no_piso as integer)) no_piso from r where n >= 23 group by all)
        select mes, dim, avg(barato) barato, avg(caro) caro, avg(no_piso) no_piso, count(*) dias from d group by all order by mes""").df()


def _submercados(c) -> pd.DataFrame:
    """[mês, submercado]: diferença média para o SE/CO e parte das horas em que ela passa de R$ 1."""
    return c.execute(f"""select x.mes, x.dim, avg(x.pld - se.pld) dif, 100 * avg(cast(abs(x.pld - se.pld) > {DESCOLOU} as integer)) horas
                         from p x join p se on se.data = x.data and se.dim = 'SE' where x.dim <> 'SE' group by all order by mes""").df()


def _pela_participacao(c) -> list[dict]:
    """O PLD de SE/CO conforme a parte da carga do SIN que eólica e solar atendem na mesma hora, nos últimos 12 meses."""
    faixa = "case " + " ".join(f"when parte >= {f} then {i + 1}" for i, f in reversed([*enumerate(FAIXAS)])) + " else 0 end"
    linhas = c.execute(f"""
        with t as (select data, 100 * (eolica + solar) / carga parte from b where dim = 'SIN' and carga > 0),
        j as (select * from p join t using (data) left join piso on ano = year(data) where dim = 'SE' and data > (select max(data) from p) - interval 365 day)
        select {faixa} faixa, count(*) n, 100 * avg(cast(pld <= piso + 0.01 as integer)) no_piso, median(pld) mediana, quantile_cont(pld, 0.9) p90 from j group by 1 order by 1""").fetchall()
    nome = lambda i: f"Menos de {FAIXAS[0]}%" if i == 0 else f"{FAIXAS[i - 1]}% a {FAIXAS[i]}%" if i < len(FAIXAS) else f"{FAIXAS[-1]}% ou mais"
    return [{"faixa": nome(i), "horas": n, "no_piso": _num(a, 0), "mediana": _num(b, 0), "p90": _num(d, 0)} for i, n, a, b, d in linhas]


@guardado
def resumo() -> dict:
    _falta("pld.horario", "balanco.horario")
    with _abrir() as c:
        fim = c.execute("select max(dia) from p").fetchone()[0]
        todos = [str(m) for m in pd.period_range(f"{DESDE}-01", f"{fim:%Y-%m}", freq="M")]
        mapa, meses, anos = _mapa(c, todos[-MESES_DO_MAPA:]), _captura(c, "mes"), _captura(c, "cast(year(data) as varchar)")
        dia, sub, parte = _por_dia(c), _submercados(c), _pela_participacao(c)
    col = lambda t, s, campo, eixo, chave="mes", casas=0: [_num(v, casas) for v in t[t["dim"] == s].set_index(chave)[campo].reindex(eixo)]
    eixo_anos = [str(a) for a in range(DESDE, fim.year + 1)]
    # Fonte que quase não existe no submercado não tem preço que diga algo. Nos primeiros dias de janeiro só há geração do ano anterior.
    recentes = anos[anos["quando"].isin(eixo_anos[-2:])]
    tem = {s: [f for f in FONTES if (recentes[recentes["dim"] == s][f"{f}_mw"] >= 100).any()] for s in SUBSISTEMAS}
    dias = anos[anos["dim"] == "SE"].set_index("quando")["dias"]
    saida = {
        "ate": fim.isoformat(), "meses": todos, "mapa": {"meses": todos[-MESES_DO_MAPA:], "valores": mapa},
        "captura": {s: {"mes": {"simples": col(meses, s, "simples", todos, "quando"), **{f: col(meses, s, f, todos, "quando") for f in tem[s]}},
                        "ano": {"simples": col(anos, s, "simples", eixo_anos, "quando"), **{f: col(anos, s, f, eixo_anos, "quando") for f in tem[s]}}} for s in SUBSISTEMAS},
        "anos": eixo_anos, "ano": next((a for a in reversed(eixo_anos) if dias.get(a, 0) >= POUCOS_DIAS), eixo_anos[-1]), "dia": {s: {k: col(dia, s, k, todos) for k in ("barato", "caro", "no_piso")} for s in SUBSISTEMAS},
        "submercados": {s: {"dif": col(sub, s, "dif", todos, casas=1), "horas": col(sub, s, "horas", todos, casas=1)} for s in SUBSISTEMAS[1:]}, "participacao": parte,
    }
    return saida | {"fatos": _fatos(saida)}


def _nome(mes: str, ate: str | None = None) -> str:
    dia = f", até o dia {int(ate[8:10])}," if ate and ate[:7] == mes and pd.Timestamp(ate).days_in_month != int(ate[8:10]) else ""
    return f"{MESES[int(mes[5:7]) - 1]} de {mes[:4]}{dia}"


def _fatos(r: dict) -> list[dict]:
    mes, horas, d = r["meses"][-1], r["mapa"]["valores"]["SE"][-1], r["dia"]["SE"]
    com = [h for h in range(24) if horas[h] is not None]
    cara, barata = max(com, key=lambda h: horas[h]), min(com, key=lambda h: horas[h])
    iguais = sum(horas[h] == horas[barata] for h in com)  # no piso, muitas horas têm o mesmo preço
    dif = [None if a is None or b is None else a - b for a, b in zip(d["caro"], d["barato"])]
    janela = range(max(0, len(dif) - 13), len(dif) - 1)
    pico = max((i for i in janela if dif[i] is not None), key=lambda i: dif[i], default=None)
    if horas[cara] == horas[barata]:  # acontece no começo do mês, com tudo no piso
        texto = f"Em {_nome(mes, r['ate'])} o PLD de SE/CO {'ficou no piso em todas as horas' if d['no_piso'][-1] == 100 else 'teve quase a mesma média em todas as horas do dia'}, R$ {pt(horas[cara])}/MWh."
        texto += f" Em 12 meses, a maior diferença entre as 4 horas mais caras e as 4 mais baratas do dia foi de R$ {pt(dif[pico])}, em {_nome(r['meses'][pico])}." if pico is not None else ""
    else:
        texto = f"Em {_nome(mes, r['ate'])} a hora mais cara em SE/CO foi a das {cara}h, com R$ {pt(horas[cara])} na média" + (f"; em {iguais} das 24 horas a média não passou de R$ {pt(horas[barata])}." if iguais >= 3 else f", e a mais barata a das {barata}h, com R$ {pt(horas[barata])}.")
        if dif[-1] is not None:
            texto += f" As 4 horas mais caras do dia custaram em média R$ {pt(dif[-1])} a mais que as 4 mais baratas"
            texto += f"; o maior valor em 12 meses foi R$ {pt(dif[pico])}, em {_nome(r['meses'][pico])}." if pico is not None else "."
    fatos = [{"tema": "Dentro do dia", "texto": texto}]
    k = r["anos"].index(r["ano"])
    ano, antes = r["ano"], r["anos"][k - 1] if k else None
    c = {s: r["captura"][s]["ano"] for s in SUBSISTEMAS}
    partes = [f"{nome} em {CURTO[s]}, {pt(c[s][f][k])}%" + (f" ({pt(c[s][f][k - 1])}% em {antes})" if antes and c[s][f][k - 1] is not None else "")
              for s, f, nome in (("SE", "solar", "a solar"), ("NE", "solar", "a solar"), ("NE", "eolica", "a eólica")) if f in c[s] and c[s][f][k] is not None]
    if partes:
        fatos.append({"tema": "Quanto cada fonte recebe", "texto": f"Preço médio que a geração encontrou em {ano}, em relação ao preço médio do ano: {_lista(partes)}."})
    p = [x for x in r["participacao"] if x["horas"] >= 24 and x["no_piso"] is not None]
    if len(p) > 2:
        meio = min(p[1:-1], key=lambda x: abs(x["no_piso"] - 50))
        com = lambda x: f"com {x['faixa'][0].lower()}{x['faixa'][1:]}" if x["faixa"].startswith("Menos") else f"com {x['faixa']}" if x["faixa"].endswith("mais") else f"de {x['faixa']}"
        fatos.append({"tema": "O que leva ao piso", "texto": f"Nos últimos 12 meses, quando eólica e solar atendiam {p[-1]['faixa']} da carga do SIN, o PLD de SE/CO ficou no piso em {pt(p[-1]['no_piso'])}% das horas; "
                                                               f"{com(meio)}, em {pt(meio['no_piso'])}%; {com(p[0])}, em {pt(p[0]['no_piso'])}%."})
    s12 = {s: [(m, a, b) for m, a, b in zip(r["meses"], r["submercados"][s]["dif"], r["submercados"][s]["horas"])][-12:] for s in SUBSISTEMAS[1:]}
    pior = max(((s, m, a, b) for s, l in s12.items() for m, a, b in l if a is not None), key=lambda x: abs(x[2]), default=None)
    if pior:
        ultimos = max(b or 0 for l in s12.values() for _, _, b in l[-3:])
        juntos = "todas as horas" if not ultimos else "quase todas as horas" if ultimos <= 0.5 else f"{pt(100 - ultimos)}% das horas ou mais"
        agora = f"Nos últimos três meses eles andaram juntos em {juntos}." if ultimos <= 10 else \
            f"Nos últimos três meses, houve preço diferente do SE/CO em até {pt(ultimos)}% das horas."
        fatos.append({"tema": "Entre submercados", "texto": f"{agora} A maior diferença média dos últimos 12 meses foi a do {CURTO[pior[0]]} em {_nome(pior[1])}: {pt(pior[2], 0, True)} R$/MWh contra o SE/CO, com {pt(pior[3])}% das horas em preço diferente."})
    return fatos


def destaque() -> dict | None:
    """A linha da Mesa."""
    try:
        return {"tema": "Preço por hora", "texto": resumo()["fatos"][0]["texto"]}
    except FileNotFoundError:
        return None


# ---------------------------------------------------------------- carga líquida

def liquida(dim: str) -> dict:
    """Carga menos eólica e solar: o dia médio dos últimos 30 dias contra a mesma época dos outros anos, e a evolução por mês."""
    _falta("balanco.horario")
    with con() as c:
        t = c.execute(f"select data, carga, eolica + solar renovavel, carga - eolica - solar liquida from {_de('balanco.horario')} where dim = ? and data >= '{LIQUIDA_DESDE}' order by data", [dim]).df().set_index("data")
    t = t.dropna()
    inteiros = t.groupby(t.index.normalize())["liquida"].transform("size") >= 23
    t = t[inteiros]
    fim = t.index[-1].normalize()
    perfis = {}
    for ano in range(t.index[0].year, fim.year + 1):
        ate = fim - pd.DateOffset(years=fim.year - ano)
        q = t[ate - pd.Timedelta(days=29) : ate + pd.Timedelta(hours=23)]
        if len(q) >= 24 * 25:
            perfis[str(ano)] = [_num(v, 0) for v in q["liquida"].groupby(q.index.hour).mean()]
    rampa = (t["liquida"] - t["liquida"].shift(3)).where(t.index.to_series().diff(3) == pd.Timedelta(hours=3))
    d = pd.DataFrame({"minimo": t["liquida"], "maximo": t["liquida"], "rampa": rampa, "carga": t["carga"], "renovavel": t["renovavel"]}).groupby(t.index.normalize()).agg(
        {"minimo": "min", "maximo": "max", "rampa": "max", "carga": "sum", "renovavel": "sum"})
    horas = t["liquida"].groupby(t.index.normalize()).agg(lambda x: x.idxmin().hour)
    g = d.groupby(d.index.strftime("%Y-%m"))
    m = g.agg(minimo=("minimo", "mean"), maximo=("maximo", "mean"), rampa=("rampa", "mean"), rampa_maxima=("rampa", "max"), carga=("carga", "sum"), renovavel=("renovavel", "sum"), dias=("carga", "size"))
    m = m[m["dias"] >= 5]
    col = lambda v, casas=0: [_num(x, casas) for x in v]
    saida = {"dim": dim, "ate": fim.date().isoformat(), "perfis": perfis, "meses": list(m.index), "minimo": col(m["minimo"]), "maximo": col(m["maximo"]), "rampa": col(m["rampa"]), "rampa_maxima": col(m["rampa_maxima"]),
             "parte": col(100 * m["renovavel"] / m["carga"], 1), "hora_do_minimo": int(horas.iloc[-30:].mode().iloc[0])}
    return saida | {"fatos": _fatos_da_liquida(saida)}


def _fatos_da_liquida(r: dict) -> list[dict]:
    quando = {m: i for i, m in enumerate(r["meses"])}
    i = len(r["meses"]) - 1
    antes = quando.get(f"{int(r['meses'][i][:4]) - 1}{r['meses'][i][4:]}")
    onde = f"do {CURTO[r['dim']]}" if r["dim"] in ("SIN", "S", "NE", "N") else "do SE/CO"
    amplitude = lambda k: r["maximo"][k] - r["minimo"][k]
    gw = lambda v: pt(v / 1000, 1)
    texto = f"Em {_nome(r['meses'][i], r['ate'])} a carga líquida {onde} variou em média {gw(amplitude(i))} GW dentro do dia, de {gw(r['minimo'][i])} a {gw(r['maximo'][i])} GW, com o mínimo às {r['hora_do_minimo']}h."
    if antes is not None:
        texto += f" Um ano antes a variação era de {gw(amplitude(antes))} GW."
    return [{"tema": "Carga líquida", "texto": texto},
            {"tema": "Rampa da tarde", "texto": f"A maior subida em três horas foi de {gw(r['rampa'][i])} GW na média dos dias e de {gw(r['rampa_maxima'][i])} GW no pior dia: é o que hidrelétricas e térmicas precisam entregar quando o sol se põe."}]
