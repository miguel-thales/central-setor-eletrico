"""O programa que o ONS fecha na véspera: quanto cada fonte gera em cada meia hora, quais térmicas entram e por quê, e quanto de eólica
e solar já sai cortado antes de o dia começar.

O PLD de cada dia nasce do mesmo quadro: carga, oferta de eólica e solar e térmica que roda de qualquer jeito. O arquivo separa a térmica
por motivo; as que o ONS não despacha (biomassa e usinas pequenas) vêm sem motivo nenhum e aparecem à parte.

A API de carga do ONS mostra depois quanto o consumo se afastou do programado, meia hora a meia hora, até o próprio dia.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

import pandas as pd

from .deposito import brutos, con, guardado, ler_parquet
from .fontes import carga as api
from .painel import CURTO, _dia, _lista, _num, pt
from .series import SUBSISTEMAS, arquivo, ler

FONTES = {"hidraulica": "hidráulica", "solar": "solar", "eolica": "eólica", "termica": "térmica"}
MOTIVOS = {"inflexibilidade": "Inflexibilidade", "merito": "Ordem de mérito", "eletrica": "Razão elétrica", "energetica": "Garantia energética", "unit": "Unit commitment", "exportacao": "Exportação",
           "outras": "Biomassa e outras que o ONS não despacha"}
DIAS = 30                    # do histórico na página
CURVAS = 3                   # dias de carga por meia hora na página
MINIMO = 30                  # MWmed: diferença de uma térmica que vale citar
DESVIO = 2.0                 # %: carga longe do programado que vale citar na Mesa
SEMANA = "segunda-feira terça-feira quarta-feira quinta-feira sexta-feira sábado domingo".split()

_PREFIXO = re.compile(r"^(?:(?:UTE|UT|US|U)\b[.\s]*)+(?:NT\s)?")
_POR_EXTENSO = {"JLACERDA": "J. LACERDA", "B.FLUMINENSE": "BAIXADA FLUMINENSE", "NO.FLUMINENSE": "NORTE FLUMINENSE", "NOV.PIRATININGA": "NOVA PIRATININGA", "PERNAMB.3": "PERNAMBUCO 3", "TERMOPERNAMBU": "TERMOPERNAMBUCO",
                "CONJUNTO TERMELETRICO": "CONJ.", "C.S.TUBARAO": "SIDERURGICA DE TUBARAO", "M.CRISTO": "MONTE CRISTO", "POR.AGUAS": "PORTO DAS AGUAS"}
_sem_acento = lambda t: "".join(ch for ch in unicodedata.normalize("NFKD", t) if not unicodedata.combining(ch))
_ESCRITA = {_sem_acento(p).lower(): p for p in ("Águas Angélica Antônio Araucária Atlântico Açu Azulão Baía Caeté Camaçari Cerradão Cubatão Cuiabá Goiânia Ibirité Iguaçu Jataí José João Macaé Maranhão Maracaí Mauá Parnaíba Pecém "
                                               "Poraquê Quirinópolis São Seropédica Siderúrgica Termomacaé Três Tubarão Tucunaré Uruguaiana Venécia II III IV VI GNA LD de da do das dos e").split()}


def nome_de_usina(t: str) -> str:
    """O arquivo traz “UTE UT.IBIRITE P0” e “U.JLACERDA C”; aqui, “Ibirité” e “J. Lacerda C”."""
    t = re.sub(r"\s*-\s*\d{4,}$|\sP0$", "", " ".join(t.split()))
    t = _PREFIXO.sub("", t) or t
    for de, para in _POR_EXTENSO.items():
        t = t.replace(de, para)
    t = re.sub(r"[^\W_]+", lambda m: _ESCRITA.get(m[0].lower(), m[0].capitalize()), t)
    return t[:1].upper() + t[1:]


def _abrir():
    if not brutos("programa"):
        raise FileNotFoundError("Ainda sem dados do programa do dia, do ONS. Atualize a central para baixar.")
    c = con()
    c.execute(f"create view g as select * from {ler_parquet(brutos('programa'))}")
    if brutos("previsto"):
        c.execute(f"create view v as select * from {ler_parquet(brutos('previsto'))}")
    return c


def _curvas(c, dia: date) -> dict:
    """subsistema -> fonte -> 48 meias horas, em MW."""
    q = c.execute("select coalesce(dim, 'SIN') dim, patamar, fonte, sum(programado) v from g where usina is null and dia = ? group by grouping sets ((dim, patamar, fonte), (patamar, fonte))", [dia]).df()
    v = q.set_index(["dim", "fonte", "patamar"])["v"].to_dict()
    return {d: {f: [_num(v.get((d, f, p), 0.0), 0) for p in range(1, 49)] for f in FONTES} for d in ("SIN", *SUBSISTEMAS)}


def _termicas(c, dias: dict[str, date]) -> list[dict]:
    """Uma linha por usina: o programado do dia, o da véspera e o de uma semana antes, e por que ela roda."""
    motivos = [m for m in MOTIVOS if m != "outras"]
    q = c.execute(f"select dia, dim, usina, sum(programado) / 48 mw, {', '.join(f'sum({m}) / 48 {m}' for m in motivos)} from g where usina is not null and dia in ({', '.join('?' * len(dias))}) group by all", list(dias.values())).df()
    q["usina"], q["dia"] = q["usina"].map(nome_de_usina), pd.to_datetime(q["dia"]).dt.date
    q = q.groupby(["dia", "dim", "usina"]).sum()
    tem, linhas = set(q.index.get_level_values(0)), []
    for dim, usina in sorted({(d, u) for _, d, u in q.index}):
        valor = {k: (float(q["mw"].get((d, dim, usina), 0.0)) if d in tem else None) for k, d in dias.items()}
        if max(x or 0 for x in valor.values()) < 1:
            continue
        l = q.loc[(dias["dia"], dim, usina)] if (dias["dia"], dim, usina) in q.index else None
        partes = {m: float(l[m]) for m in motivos if l is not None and l[m] >= 0.5}
        sobra = valor["dia"] - sum(partes.values())
        if sobra >= 0.5:
            partes["outras"] = sobra
        linhas.append({"usina": usina, "dim": dim, **{k: _num(v, 0) for k, v in valor.items()}, "motivo": max(partes, key=partes.get) if partes else None, "partes": {m: _num(x, 0) for m, x in partes.items()}})
    return sorted(linhas, key=lambda l: (-(l["dia"] or 0), -(l["vespera"] or 0)))


def _cortes(c) -> list[dict]:
    """Um registro por dia: o que se previu para eólica e solar e o que o programa já tirou, em MWmed."""
    if not brutos("previsto"):
        return []
    q = c.execute("select dia, fonte, sum(previsto) / 48 previsto, sum(corte) / 48 corte from v group by all").df()
    q = q.pivot(index="dia", columns="fonte", values=["previsto", "corte"]).fillna(0.0)
    q = q.reindex(columns=pd.MultiIndex.from_product([["previsto", "corte"], ["eolica", "solar"]]), fill_value=0.0).sort_index().iloc[-DIAS:]
    total = lambda k: q[k].sum(axis=1)
    pct = 100 * total("corte") / total("previsto").where(total("previsto") > 0)
    return [{"dia": d.date().isoformat() if hasattr(d, "date") else d.isoformat(), "eolica": _num(q[("corte", "eolica")][d], 0), "solar": _num(q[("corte", "solar")][d], 0), "previsto": _num(total("previsto")[d], 0), "pct": _num(pct[d], 1)} for d in q.index]


def _contra_o_medido() -> dict:
    """Programado e medido por dia no SIN, e o erro médio de cada fonte."""
    if not (arquivo("programa.diario").exists() and arquivo("balanco.diario").exists()):
        return {}
    p = ler("programa.diario", "SIN")[list(FONTES)].iloc[-60:]
    r = ler("balanco.diario", "SIN", p.index[0].date().isoformat())[list(FONTES)]
    dias = p.index.intersection(r.index)
    if len(dias) < 5:
        return {}
    erro = {f: _num((p.loc[dias, f] - r.loc[dias, f]).abs().mean(), 0) for f in FONTES}
    vies = {f: _num((p.loc[dias, f] - r.loc[dias, f]).mean(), 0) for f in FONTES}
    eixo = p.index[-DIAS:]
    return {"dias": [d.date().isoformat() for d in eixo], "programado": {f: [_num(x, 0) for x in p[f].reindex(eixo)] for f in FONTES}, "medido": {f: [_num(x, 0) for x in r[f].reindex(eixo)] for f in FONTES},
            "erro": erro, "vies": vies, "media": {f: _num(r.loc[dias, f].mean(), 0) for f in FONTES}, "n": len(dias)}


def _carga() -> dict | None:
    """A carga verificada contra a programada, as duas na medida da API: o desvio de cada dia inteiro e as curvas dos últimos dias."""
    if not arquivo("carga.programada").exists():
        return None
    dims = ("SIN", *SUBSISTEMAS)
    v, p = (pd.DataFrame({d: ler("carga.programada", d)[q] for d in dims}) for q in ("verificada", "programada"))
    desvio = (100 * (v / p - 1)).dropna().iloc[-DIAS:]
    if len(desvio) < 2:
        return None
    dias = desvio.index
    curvas = {q: api.meia_hora(q).pivot(index="data", columns="dim", values="mw").reindex(columns=list(SUBSISTEMAS)) for q in api.CAMPOS}
    curvas = {q: t.assign(SIN=t.sum(axis=1, skipna=False)) for q, t in curvas.items()}
    eixo = pd.date_range(dias[-1] - pd.Timedelta(days=CURVAS - 2), periods=48 * CURVAS, freq="30min")
    return {"dias": [d.date().isoformat() for d in dias], "desvio": {d: [_num(x, 1) for x in desvio[d]] for d in dims}, "ate": curvas["verificada"]["SIN"].last_valid_index().isoformat(timespec="minutes"),
            "inicio": eixo[0].date().isoformat(), "curva": {d: {q: [_num(x, 0) for x in t[d].reindex(eixo)] for q, t in curvas.items()} for d in dims}}


@guardado
def resumo() -> dict:
    with _abrir() as c:
        dia = c.execute("select max(dia) from g").fetchone()[0]
        tem = {l[0] for l in c.execute("select distinct dia from g").fetchall()}
        dias = {"dia": dia, "vespera": dia - timedelta(days=1), "semana": dia - timedelta(days=7)}
        curvas = {k: _curvas(c, d) if d in tem else None for k, d in dias.items()}
        termicas, cortes = _termicas(c, dias), _cortes(c)
        meia_hora = {}
        if brutos("previsto"):
            q = c.execute("select patamar, fonte, sum(corte) corte from v where dia = ? group by all", [dia]).df().set_index(["fonte", "patamar"])["corte"].to_dict()
            meia_hora = {f: [_num(q.get((f, p), 0.0), 0) for p in range(1, 49)] for f in ("eolica", "solar")} if q else {}
    media = {k: {d: {f: _num(sum(x) / 48, 0) for f, x in q[d].items()} for d in q} if q else None for k, q in curvas.items()}
    motivos = {d: {m: _num(sum(t["partes"].get(m, 0) for t in termicas if d in ("SIN", t["dim"])), 0) for m in MOTIVOS} for d in ("SIN", *SUBSISTEMAS)}
    saida = {"dia": dia.isoformat(), "vespera": dias["vespera"].isoformat(), "semana": dias["semana"].isoformat(), "fontes": FONTES, "motivos": {"nomes": MOTIVOS, "valores": motivos}, "curva": curvas["dia"],
             "curva_semana": {d: [_num(sum(x), 0) for x in zip(*q.values())] for d, q in curvas["semana"].items()} if curvas["semana"] else None, "media": media,
             "termicas": [{k: v for k, v in t.items() if k != "partes"} for t in termicas], "cortes": cortes, "corte_do_dia": meia_hora, "medido": _contra_o_medido(), "carga": _carga()}
    return saida | {"fatos": _fatos(saida)}


def _fatos(r: dict) -> list[dict]:
    d, m = date.fromisoformat(r["dia"]), r["media"]
    total = lambda k, s="SIN": sum(m[k][s].values()) if m[k] else None
    gw = lambda v, sinal=False: pt(v / 1000, 1, sinal)
    hoje = total("dia")
    partes = [f"{nome} {pt(100 * m['dia']['SIN'][f] / hoje)}%" for f, nome in FONTES.items()]
    texto = f"Para {SEMANA[d.weekday()]}, {_dia(r['dia'])}, o ONS programou {gw(hoje)} GW médios no SIN: {_lista(partes)}."
    contra = [f"{gw(abs(hoje - x))} GW {'a mais' if hoje >= x else 'a menos'} que {quando}" for k, quando in (("vespera", "na véspera"), ("semana", "no mesmo dia da semana anterior")) if (x := total(k))]
    fatos = [{"tema": "Programa do dia", "texto": texto + (f" São {_lista(contra)}." if contra else "")}]
    v = r["motivos"]["valores"]["SIN"]
    ordem = sorted((x for x in v if v[x] >= 50), key=v.get, reverse=True)
    texto = f"São {gw(m['dia']['SIN']['termica'])} GW de térmicas: {_lista([f'{gw(v[x])} GW ' + _MOTIVO_NA_FRASE[x] for x in ordem])}."
    antes = "semana" if m["semana"] else "vespera" if m["vespera"] else None
    if antes:
        mudou = sorted((t for t in r["termicas"] if abs(t["dia"] - (t[antes] or 0)) >= MINIMO), key=lambda t: -abs(t["dia"] - (t[antes] or 0)))
        lado = lambda s: [f"{t['usina']} ({pt(t['dia'] - (t[antes] or 0), 0, True)})" for t in mudou if s * (t["dia"] - (t[antes] or 0)) > 0][:4]
        sobe, desce = lado(1), lado(-1)
        quando = "Contra uma semana antes" if antes == "semana" else "Contra a véspera"
        texto += f" {quando}, em MWmed, {' e '.join(p for p in ((f'sobem {_lista(sobe)}' if sobe else ''), (f'descem {_lista(desce)}' if desce else '')) if p)}." if sobe or desce else f" {quando}, nenhuma mudou {MINIMO} MWmed ou mais."
    fatos.append({"tema": "Térmicas", "texto": texto})
    if r["cortes"] and r["cortes"][-1]["dia"] == r["dia"]:
        c = r["cortes"]
        corte = lambda x: x["eolica"] + x["solar"]
        maior = max(c, key=corte)
        curto = f"O programa de {_dia(r['dia'])} já tira {pt(corte(c[-1]))} MWmed do que eólicas e solares podiam gerar, {pt(c[-1]['pct'], 1)}% do previsto."
        texto = curto + (" É o maior corte programado em 30 dias." if maior is c[-1] else f" O maior corte em 30 dias foi o de {_dia(maior['dia'])}, {SEMANA[date.fromisoformat(maior['dia']).weekday()]}: {pt(corte(maior))} MWmed, {pt(maior['pct'], 1)}%.")
        fatos.append({"tema": "Corte já programado", "curto": curto, "texto": texto})
    if q := r["carga"]:
        v = {s: x[-1] for s, x in q["desvio"].items()}
        lado = lambda x: f"{pt(abs(x), 1)}% {'acima' if x > 0 else 'abaixo'}"
        longe = [s for s in sorted(SUBSISTEMAS, key=lambda s: -abs(v[s])) if abs(v[s]) >= DESVIO]
        media = sum(q["desvio"]["SIN"][-14:]) / len(q["desvio"]["SIN"][-14:])
        texto = f"Em {_dia(q['dias'][-1])}, a carga do SIN ficou {lado(v['SIN'])} da programada" + (f": {_lista([f'{pt(v[s], 1, True)}% em {CURTO[s]}' for s in longe])}." if longe else ".")
        fatos.append({"tema": "Carga contra o programa", "curto": texto, "texto": texto + f" Na média de {len(q['desvio']['SIN'][-14:])} dias, ficou {lado(media)}."})
    if q := r["medido"]:
        erro = [f"{pt(100 * q['erro'][f] / q['media'][f], 1)}% na {nome}" for f, nome in FONTES.items() if q["media"][f]]
        fatos.append({"tema": "Quanto o programa acerta", "texto": f"Nos {q['n']} dias que já têm medição, a diferença média entre programado e medido foi de {_lista(erro)}."})
    return fatos


_MOTIVO_NA_FRASE = {"inflexibilidade": "por inflexibilidade", "merito": "por ordem de mérito", "eletrica": "por razão elétrica", "energetica": "por garantia energética", "unit": "por unit commitment", "exportacao": "para exportação",
                    "outras": "de biomassa e outras que o ONS não despacha"}


def destaque() -> dict | None:
    """A linha da Mesa. A carga do último dia só entra quando se afastou do programa."""
    try:
        r = resumo()
    except FileNotFoundError:
        return None
    f, longe = {x["tema"]: x.get("curto", x["texto"]) for x in r["fatos"]}, r["carga"] and abs(r["carga"]["desvio"]["SIN"][-1]) >= DESVIO
    return {"tema": "Programa do dia", "texto": " ".join(f[k] for k in ("Programa do dia", "Corte já programado", *(("Carga contra o programa",) if longe else ())) if k in f)}
