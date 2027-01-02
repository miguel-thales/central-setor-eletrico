"""Sobra de energia: o que o sistema podia ter gerado e não gerou, por falta de consumo ou de rede para escoar.

São três parcelas, todas do ONS. A energia vertida turbinável é a água que passou pelo vertedouro com máquina disponível. Os cortes de
eólicas e de solares são a geração não realizada que o ONS apura (constrained-off). Eles cobrem as usinas que o ONS programa e supervisiona
(tipos I, II-B e II-C); a geração distribuída não entra. Quando as três crescem juntas, o preço está no piso.
"""
from __future__ import annotations

import pandas as pd

from .deposito import brutos, con, guardado, ler_parquet
from .painel import CURTO, MESES, _dia, _lista, _num, pt
from .regulatorio import limites_pld
from .series import SUBSISTEMAS, arquivo, vertida_inteira

FONTES = {"eolica": "cortes_eolica", "solar": "cortes_solar"}
RAZOES = {"ENE": "Sobra de energia no sistema", "CNF": "Confiabilidade da rede", "REL": "Linha ou equipamento fora de operação", "PAR": "Limite do parecer de acesso"}
DESDE = "2024-04"              # o primeiro mês com as três parcelas
JANELA = 30                    # dias das tabelas de estados e usinas
QUANTAS = 40                   # usinas na tabela
FAIXAS = (0, 1, 3, 6, 10, 15)  # GW: onde começa cada faixa de sobra na comparação com o preço
_NOME = {"eolica": "Eólica", "solar": "Solar"}


def _abrir():
    """Conexão com as três fontes, em MWh. Linha com usina: soma do dia. Linha sem usina: soma da hora."""
    if not all(brutos(c) for c in (*FONTES.values(), "vertida")):
        raise FileNotFoundError("Ainda sem dados de cortes e de energia vertida. Atualize a central para baixar.")
    c = con()
    for nome, de in {**{f: ler_parquet(brutos(chave)) for f, chave in FONTES.items()}, "vertida": vertida_inteira()}.items():
        c.execute(f"create view {nome} as select * from {de}")
    c.execute("create view cortes as select 'eolica' fonte, * from eolica union all select 'solar', * from solar")
    return c


def _mensal(c) -> pd.DataFrame:
    """mês -> MWmed de cada parcela e % do potencial cortado. Cada fonte divide pelas horas que ela tem."""
    parte = lambda fonte, campo: f"(select strftime(dia, '%Y-%m') mes, sum({campo}) / count(distinct (dia, hora)) {fonte}, {'100 * sum(corte) / nullif(sum(geracao + corte), 0)' if campo == 'corte' else 'null'} {fonte}_pct from {fonte} where usina is null group by 1)"
    return c.execute(f"""select mes, vertida, eolica, solar, eolica_pct, solar_pct from {parte('vertida', 'turbinavel')} full join {parte('eolica', 'corte')} using (mes) full join {parte('solar', 'corte')} using (mes)
                         where mes >= '{DESDE}' order by mes""").df().set_index("mes")


def _por_preco(c) -> list[dict]:
    """O PLD de SE/CO conforme o tamanho da sobra na mesma hora, nos últimos 12 meses."""
    if not arquivo("pld.horario").exists():
        return []
    pld = str(arquivo("pld.horario")).replace("\\", "/").replace("'", "''")
    pisos = ", ".join(f"({l['ano']}, {l['minimo']})" for l in limites_pld())
    faixa = "case " + " ".join(f"when sobra >= {f * 1000} then {i}" for i, f in reversed([*enumerate(FAIXAS)])) + " else 0 end"
    linhas = c.execute(f"""
        with p as (select data, pld, pld <= piso + 0.01 no_piso from read_parquet('{pld}') join (values {pisos}) f(ano, piso) on ano = year(data) where dim = 'SE'),
        h as (select dia + to_hours(cast(hora as bigint)) data, sum(mwh) sobra, count(distinct parte) n from (
                select dia, hora, 'v' parte, turbinavel mwh from vertida where usina is null union all select dia, hora, fonte, corte from cortes where usina is null) group by 1),
        j as (select * from h join p using (data) where n = 3 and data > (select max(data) from h) - interval 365 day)
        select {faixa} faixa, count(*) horas, 100 * avg(cast(no_piso as integer)) no_piso, median(pld) mediana from j group by 1 order by 1""").fetchall()
    nome = lambda i: "Menos de 1 GW" if i == 0 else f"{FAIXAS[i]} a {FAIXAS[i + 1]} GW" if i + 1 < len(FAIXAS) else f"{FAIXAS[i]} GW ou mais"
    return [{"faixa": nome(i), "horas": n, "no_piso": _num(p, 0), "mediana": _num(m, 0)} for i, n, p, m in linhas]


@guardado
def resumo() -> dict:
    with _abrir() as c:
        m = _mensal(c)
        fim = {f: d for f, d in c.execute("select 'vertida', max(dia) from vertida union all select 'eolica', max(dia) from eolica union all select 'solar', max(dia) from solar").fetchall()}
        ate = min(fim.values())
        de = ate - pd.Timedelta(days=JANELA - 1)
        no_periodo = f"dia between date '{de:%Y-%m-%d}' and date '{ate}'"
        horas = {f: dict(c.execute(f"select hora, sum({'turbinavel' if f == 'vertida' else 'corte'}) / {JANELA} from {f} where usina is null and {no_periodo} group by 1").fetchall()) for f in fim}
        razoes = c.execute(f"""select fonte, strftime(dia, '%Y-%m') mes, razao, sum(corte) mwh from cortes where usina is null and razao is not null group by all""").df()
        n_horas = {f: dict(c.execute(f"select strftime(dia, '%Y-%m'), count(distinct (dia, hora)) from {f} where usina is null group by 1").fetchall()) for f in FONTES}
        por = lambda chave, extra="": c.execute(f"""
            select fonte, {chave}, sum(geracao) / {24 * JANELA} geracao, sum(corte) / {24 * JANELA} corte, 100 * sum(corte) / nullif(sum(geracao + corte), 0) pct from cortes
            where usina is not null and {no_periodo} group by all having sum(geracao + corte) > 0 order by corte desc {extra}""").df()
        estados, usinas = por("uf, dim"), por("usina, uf, dim", f"limit {QUANTAS}")
        vertedouros = c.execute(f"""select usina, dim, sum(turbinavel) / {24 * JANELA} turbinavel, sum(geracao) / {24 * JANELA} geracao from vertida where usina is not null and {no_periodo}
                                    group by all having sum(turbinavel) > 0 order by 3 desc limit 25""").df()
        preco = _por_preco(c)
    meses = [str(x) for x in pd.period_range(DESDE, m.index[-1], freq="M")]
    m = m.reindex(meses)
    quadro = {f: [_num(v, 0) for v in m[f]] for f in ("vertida", "eolica", "solar")} | {f"{f}_pct": [_num(v, 1) for v in m[f"{f}_pct"]] for f in FONTES}
    motivo = {f: {r: [0 if mes not in q else _num(q[mes] / n_horas[f][mes], 0) for mes in meses[-13:]] for r in RAZOES for q in [razoes[(razoes["fonte"] == f) & (razoes["razao"] == r)].set_index("mes")["mwh"].to_dict()]} for f in FONTES}
    itens = lambda t: [{k: _num(v, 1) if isinstance(v, float) else v for k, v in l.items()} for l in t.to_dict("records")]
    saida = {
        "ate": ate.isoformat(), "fins": {k: v.isoformat() for k, v in fim.items()}, "janela": {"de": de.date().isoformat() if hasattr(de, "date") else de.isoformat(), "ate": ate.isoformat(), "dias": JANELA},
        "meses": meses, "mensal": quadro, "horas": {f: [_num(q.get(h, 0), 0) for h in range(24)] for f, q in horas.items()}, "razoes": {"nomes": RAZOES, "meses": meses[-13:], "valores": motivo},
        "estados": itens(estados), "usinas": itens(usinas), "vertedouros": itens(vertedouros), "preco": preco,
    }
    return saida | {"fatos": _fatos(saida)}


def _quando(mes: str, ate: str) -> str:
    nome = f"{MESES[int(mes[5:7]) - 1]} de {mes[:4]}"
    return f"{nome}, até o dia {int(ate[8:10])}," if ate[:7] == mes and pd.Timestamp(ate).days_in_month != int(ate[8:10]) else nome


def _fatos(r: dict) -> list[dict]:
    q, i = r["mensal"], len(r["meses"]) - 1
    if any(q[f][i] is None for f in ("vertida", "eolica", "solar")):  # o mês novo ainda não tem as três
        i -= 1
    total = lambda k: sum(q[f][k] for f in ("vertida", "eolica", "solar"))
    corte = lambda k: q["eolica"][k] + q["solar"][k]
    antes = i - 12
    texto = (f"Em {_quando(r['meses'][i], r['ate'])} o sistema deixou de gerar {pt(total(i) / 1000, 1)} GW médios: {pt(q['vertida'][i] / 1000, 1)} GW de água vertida com máquina disponível e "
             f"{pt(corte(i) / 1000, 1)} GW de corte em eólicas e solares.")
    if antes >= 0 and total(antes):
        texto += f" Um ano antes eram {pt(total(antes) / 1000, 1)} GW."
    fatos = [{"tema": "Sobra do mês", "texto": texto}]
    fatos.append({"tema": "Quanto se cortou", "texto": f"No mesmo mês, o ONS cortou {pt(q['eolica_pct'][i], 1)}% do que as eólicas podiam gerar e {pt(q['solar_pct'][i], 1)}% das solares"
                                                    + (f", contra {pt(q['eolica_pct'][antes], 1)}% e {pt(q['solar_pct'][antes], 1)}% um ano antes." if antes >= 0 else ".")})
    piores = [e for e in r["estados"] if e["geracao"] + e["corte"] >= 200][:3]
    if piores:
        onde = _lista([f"{_NOME[e['fonte']].lower()} de {e['uf']} ({pt(e['corte'])} MWmed, {pt(e['pct'], 1)}% do potencial)" for e in piores])
        fatos.append({"tema": "Onde", "texto": f"De {_dia(r['janela']['de'])} a {_dia(r['janela']['ate'])}, os maiores cortes foram em {onde}."})
    h = {k: sum(r["horas"][f][k] for f in r["horas"]) for k in range(24)}
    pico = max(h, key=h.get)
    texto = f"No mesmo período a sobra chega a {pt(h[pico] / 1000, 1)} GW às {pico}h, na média dos dias, e cai a {pt(min(h.values()) / 1000, 1)} GW às {min(h, key=h.get)}h."
    if len(r["preco"]) > 2 and r["preco"][-1]["horas"] >= 24:
        a, b = r["preco"][0], r["preco"][-1]
        texto += f" Nos últimos 12 meses, com {b['faixa']} de sobra o PLD de SE/CO ficou no piso em {pt(b['no_piso'])}% das horas; com {a['faixa'][0].lower()}{a['faixa'][1:]}, em {pt(a['no_piso'])}%."
    return [*fatos, {"tema": "Hora e preço", "texto": texto}]


def destaque() -> dict | None:
    """A linha da Mesa."""
    try:
        return {"tema": "Sobra de energia", "texto": resumo()["fatos"][0]["texto"]}
    except FileNotFoundError:
        return None
