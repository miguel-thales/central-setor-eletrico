"""O fechamento de cada dia do sistema, no molde do IPDO, o informativo diário do ONS: de onde veio a energia, por onde passou, o que ficou longe do programa e o que os
reservatórios fizeram. O IPDO sai em PDF; aqui os números vêm dos dados abertos, que o ONS publica por partes: o balanço por fonte costuma chegar um dia depois do intercâmbio.
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from . import cascatas, series
from .deposito import con, guardado
from .painel import CURTO, _dia, _lista, _maiuscula, _num, pt
from .programa import FONTES
from .series import SUBSISTEMAS

DIAS = 14
CAMPOS = (*FONTES, "carga", "intercambio")
PARES = ("N-NE", "N-SE", "NE-SE", "SE-S")
TOPO = 25                    # usinas vertendo por dia na página


@guardado
def _balanco() -> pd.DataFrame:
    """Geração, carga e intercâmbio de cada hora, uma coluna por (campo, submercado)."""
    if not series.arquivo("balanco.diario").exists():
        raise FileNotFoundError("Ainda sem dados do balanço de energia, do ONS. Atualize a central para baixar.")
    ate = series.ler("balanco.diario", "SIN").index.max()
    with con() as c:
        t = c.execute(f"select * from ({series._balanco_horario()}) where data >= ? and data < ?", [ate - timedelta(days=DIAS + 6), ate + timedelta(days=1)]).df()
    return t.pivot(index="data", columns="dim", values=list(CAMPOS)).asfreq("h")


@guardado
def _fluxos() -> pd.DataFrame:
    with con() as c:
        t = c.execute(f"select * from ({series._intercambio(True)}) where data >= ?", [_balanco().index.min()]).df()
    return t.pivot(index="data", columns="dim", values=["verificado", "programado"]).asfreq("h")


def _dias() -> pd.DatetimeIndex:
    ate = max(_balanco().index.max(), _fluxos().index.max()).normalize()
    return pd.date_range(ate - timedelta(days=DIAS - 1), ate)


def _por_dia(serie: str, campos: tuple[str, ...], dias: pd.DatetimeIndex, casas: int = 0) -> dict:
    """{submercado: {campo: [um valor por dia]}} de uma série diária da central; vazio se ela ainda não existe."""
    if not series.arquivo(serie).exists():
        return {}
    t = series.ler(serie)
    return {d: {c: [_num(x, casas) for x in t[t["dim"] == d][c].reindex(dias)] for c in campos} for d in ("SIN", *SUBSISTEMAS)}


def _vertendo(dias: pd.DatetimeIndex) -> list[dict | None]:
    """Por dia: quantas usinas verteram, quanto essa água teria gerado, quanto disso caberia nas turbinas e as maiores."""
    t, info = cascatas.diarias(), {l["id"]: l for l in cascatas.tabela()}
    t = t[(t["vertida"] >= cascatas.VERTE) & t["id"].isin(info) & (t["tipo"].map(cascatas.TIPOS) != "represa")]
    saida = []
    for d in dias:
        if (q := t[t["quando"] == d].sort_values("vertida", ascending=False)).empty:
            saida.append(None)
            continue
        saida.append({"usinas": len(q), "perdida": _num(q["perdida"].sum(), 0), "cabia": _num(q["cabia"].sum(), 0) if q["medida"].mean() >= 0.5 else None,
                      "maiores": [{"id": l.id, "nome": info[l.id]["nome"], "rio": info[l.id]["diagrama"], "diagrama": series.fatia(info[l.id]["diagrama"]), "vertida": _num(l.vertida, 0),
                                   "parte": _num(100 * l.vertida / l.defluente, 0) if l.defluente else None, "geracao": _num(l.geracao, 0), "perdida": _num(l.perdida, 0), "cabia": _num(l.cabia, 0)} for l in q.head(TOPO).itertuples()]})
    return saida


def _fatos(r: dict) -> list[dict]:
    """A leitura do último dia com o balanço completo."""
    i = max(k for k, v in enumerate(r["diario"]["SIN"]["carga"]) if v is not None)
    v, p = ({d: {k: x[k][i] for k in x} for d, x in r[q].items()} for q in ("diario", "programado"))
    s, saida, dia = v["SIN"], [], _dia(r["dias"][i])
    diz = lambda tema, texto: saida.append({"tema": tema, "texto": texto})
    gera = sum(s[f] for f in FONTES)
    contra = lambda a, b: f", {pt(abs(100 * (a / b - 1)), 1)}% {'acima' if a >= b else 'abaixo'} do programado" if b else ""
    diz("Carga e geração", f"Em {dia}, o SIN consumiu {pt(s['carga'])} MW médios{contra(s['carga'], p.get('SIN', {}).get('carga'))}. " + _maiuscula(_lista([f"{nome} {pt(100 * s[f] / gera)}%" for f, nome in sorted(FONTES.items(), key=lambda x: -s[x[0]])])) + " da geração.")
    if (q := p.get("SIN")) and all(q.get(f) for f in FONTES):
        d = {f: s[f] - q[f] for f in FONTES}
        f = max(d, key=lambda k: abs(d[k]))
        lado = [g for g in FONTES if d[g] * d[f] < 0]
        outro = max(lado, key=lambda k: abs(d[k]), default=None)
        diz("Contra o programa", f"Em {dia}, o que mais se afastou do programa foi a {FONTES[f]}: {pt(d[f], 0, True)} MW médios" + (f". Do outro lado, a {FONTES[outro]} ficou em {pt(d[outro], 0, True)}." if outro and abs(d[outro]) >= 200 else "."))
    recebe = -v["SE"]["intercambio"]
    diz("Trocas", f"Em {dia}, o Sudeste {'recebeu' if recebe >= 0 else 'mandou'} {pt(abs(recebe))} MW médios dos vizinhos, {pt(100 * abs(recebe) / v['SE']['carga'])}% da carga dele. O Nordeste {'mandou' if v['NE']['intercambio'] >= 0 else 'recebeu'} {pt(abs(v['NE']['intercambio']))}."
        + (f" {'Para' if s['intercambio'] > 0 else 'De'} outros países {'saíram' if s['intercambio'] > 0 else 'entraram'} {pt(abs(s['intercambio']))}." if abs(s["intercambio"] or 0) >= 50 else ""))
    if (ear := r["ear"]) and (j := max((k for k, x in enumerate(ear["SIN"]) if x is not None), default=0)) >= 7:
        muda = {d: ear[d][j] - ear[d][j - 7] for d in SUBSISTEMAS if ear[d][j] is not None and ear[d][j - 7] is not None}
        partes = _lista([f"{CURTO[d]} em {pt(ear[d][j], 1)}% ({pt(muda[d], 1, True)})" for d in muda])
        diz("Reservatórios", f"Em {_dia(r['dias'][j])}, com a mudança em sete dias: {partes}.")
    if (j := max((k for k, x in enumerate(r["vertendo"]) if x), default=None)) is not None:
        x = max((q for q in range(j + 1) if r["vertendo"][q] and r["vertendo"][q]["cabia"] is not None), default=j)
        w = r["vertendo"][x]
        diz("Água vertida", f"Em {_dia(r['dias'][x])}, {w['usinas']} usina{'s verteram' if w['usinas'] > 1 else ' verteu'}. Essa água daria {pt(w['perdida'] / 1000, 1)} GW médios" + (f"; pelo menos {pt(w['cabia'] / 1000, 1)} GW cabiam em turbinas que estavam paradas." if w["cabia"] is not None else "."))
    return saida


@guardado
def resumo() -> dict:
    b, f, dias = _balanco(), _fluxos(), _dias()
    horas = pd.date_range(dias[0], dias[-1] + timedelta(hours=23), freq="h")
    b, f = b.reindex(horas), f.reindex(horas)
    lista = lambda v: [_num(x, 0) for x in v]
    dims = ("SIN", *SUBSISTEMAS)
    por_dia = lambda s: s.groupby(horas.normalize()).agg(lambda x: x.mean() if x.notna().sum() >= 23 else np.nan)
    programado, carga = _por_dia("programa.diario", tuple(FONTES), dias), _por_dia("carga.programada", ("programada", "verificada"), dias)
    r = {"dias": [d.date().isoformat() for d in dias], "horas": len(horas), "nomes": CURTO, "fontes": FONTES,
         "hora": {d: {k: lista(b[k, d]) for k in CAMPOS} for d in dims}, "fluxo": {p: {k: lista(f[k, p]) for k in ("verificado", "programado")} for p in PARES},
         "diario": {d: {k: lista(por_dia(b[k, d])) for k in CAMPOS} for d in dims}, "fluxo_diario": {p: {k: lista(por_dia(f[k, p])) for k in ("verificado", "programado")} for p in PARES},
         "programado": {d: programado[d] | {"carga": carga[d]["programada"] if carga else [None] * len(dias)} for d in dims} if programado else {}, "carga_medida": {d: carga[d]["verificada"] for d in dims} if carga else {},
         "ear": {d: x["pct"] for d, x in _por_dia("ear.subsistema", ("pct",), dias, 2).items()}, "ena": _por_dia("ena.subsistema", ("mwmed", "pct"), dias), "vertendo": _vertendo(dias), "energia_ate": cascatas.energia_ate()}
    ate = lambda s: next((r["dias"][i] for i in range(len(dias) - 1, -1, -1) if s[i] is not None), None)
    r["ate"] = {"balanco": ate(r["diario"]["SIN"]["carga"]), "fluxo": ate(r["fluxo_diario"]["NE-SE"]["verificado"]), "carga": ate(r["carga_medida"]["SIN"]) if carga else None,
                "ear": ate(r["ear"]["SIN"]) if r["ear"] else None, "vazao": ate(r["vertendo"])}
    return r | {"fatos": _fatos(r)}
