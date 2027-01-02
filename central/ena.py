"""ENA por ano hidrológico, em submercado, bacia e usina: a ENA bruta dos dados abertos do ONS.

A usina é a menor parte que o ONS publica. A bacia daqui é a soma das usinas dela, que é o que separa a parte de cada submercado nas que ficam
em dois. O submercado vem do arquivo próprio, que chega um dia antes do das usinas. A tela recebe a série inteira de cada local e faz ela mesma
a conta dos meses e dos anos que a pessoa escolhe; aqui ficam os fatos do alto da página e a comparação entre as bacias.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from .deposito import brutos, con, guardado, ler_parquet
from .painel import CURTO, _dia, _lista, _num, pt
from .series import NOMES_DIM, SUBSISTEMAS, fatia, ler

DESDE = date(2000, 10, 1)  # onde começa o primeiro ano hidrológico inteiro no arquivo do ONS, o 00-01
TODOS = ("SIN", *SUBSISTEMAS)
ULTIMOS = 9                # dias da tabela por submercado
FALTA = 1.0                # % da MLT que precisa faltar no último dia para a tela avisar
_ACENTOS = {"ARIPUANA": "Aripuanã", "COMEMORACAO": "Comemoração", "CURUA UNA": "Curuá-Una", "GUAPORE": "Guaporé", "IGUACU": "Iguaçu", "IJUI": "Ijuí", "ITAJAI": "Itajaí", "JACUI": "Jacuí",
            "PARAGUACU": "Paraguaçu", "PARAIBA DO SUL": "Paraíba do Sul", "PARANA": "Paraná", "PARANAIBA": "Paranaíba", "PARNAIBA": "Parnaíba", "SANTA MARIA VIT": "Santa Maria da Vitória",
            "SAO FRANCISCO": "São Francisco", "TIETE": "Tietê", "UATUMA": "Uatumã"}


def nome_da_bacia(bacia: str) -> str:
    return _ACENTOS.get(bacia, bacia.title().replace(" Do ", " do "))


def ano_hidrologico(d) -> int:
    """O ano em que ele começa: de outubro de 2026 a setembro de 2027 é 2026, escrito 26-27."""
    return d.year - (d.month < 10)


def nome_do_ano(a: int) -> str:
    return f"{a % 100:02d}-{(a + 1) % 100:02d}"


def _lugar(datas: pd.DatetimeIndex) -> np.ndarray:
    """O dia dentro do ano hidrológico, com fevereiro de 29 dias: a mesma data cai no mesmo lugar em todos os anos."""
    return ((datas.month + 2) % 12) * 31 + datas.day


# ---------------------------------------------------------------- locais

@guardado
def _abrir() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, dict]]:
    """ENA e MLT de cada usina, um dia por linha; o cadastro, com a bacia e o submercado de cada uma; e os locais que saem dele."""
    d = ler("ena.usina", de=str(DESDE)).pivot(columns="dim", values=["mwmed", "mlt"])
    with con() as c:
        cadastro = c.execute(f"""select trim(nom_reservatorio) usina, arg_max(trim(nom_bacia), ena_data) bacia, arg_max(trim(id_subsistema), ena_data) sub
                                 from {ler_parquet(brutos('ena_usina'))} group by 1 order by 1""").df().set_index("usina")
    cadastro = cadastro.loc[d["mwmed"].columns]
    return d["mwmed"], d["mlt"], cadastro, _locais(cadastro)


def _locais(cadastro: pd.DataFrame) -> dict[str, dict]:
    """endereço -> o que ele é e as usinas que soma. O nível vai no endereço, porque há bacia e usina de mesmo nome."""
    saida = {fatia(s): {"nivel": "submercado", "nome": s, "sub": s} for s in TODOS}
    for bacia, g in cadastro.groupby("bacia"):
        nome, subs = nome_da_bacia(bacia), [s for s in SUBSISTEMAS if s in set(g["sub"])]
        saida[f"bacia-{fatia(bacia)}"] = {"nivel": "bacia", "nome": nome, "sub": subs[0] if len(subs) == 1 else None, "usinas": [*g.index]}
        if len(subs) > 1:
            saida |= {f"bacia-{fatia(bacia)}-{fatia(s)}": {"nivel": "bacia", "nome": nome, "sub": s, "parte": True, "toda": f"bacia-{fatia(bacia)}", "usinas": [*g.index[g["sub"] == s]]} for s in subs}
    return saida | {f"usina-{fatia(u)}": {"nivel": "usina", "nome": u, "sub": l["sub"], "bacia": f"bacia-{fatia(l['bacia'])}", "usinas": [u]} for u, l in cadastro.iterrows()}


def _serie(l: dict, usinas: pd.DataFrame, mlt: pd.DataFrame) -> pd.DataFrame:
    """ENA e MLT do local, dia a dia desde DESDE. A série só traz usina com ENA no dia, e por isso a MLT da soma também só conta essas, como faz o ONS."""
    if l["nivel"] == "submercado":
        d = ler("ena.subsistema", l["nome"], de=str(DESDE))[["mwmed", "mlt"]].dropna()
    else:
        d = pd.DataFrame({"mwmed": usinas[l["usinas"]].sum(axis=1, min_count=1), "mlt": mlt[l["usinas"]].sum(axis=1, min_count=1)}).dropna()
    return d.reindex(pd.date_range(pd.Timestamp(DESDE), d.index[-1]))


def _trechos(mlt: pd.Series) -> list[list]:
    """A MLT só muda na virada do mês ou quando entra usina: [posição, valor] de cada mudança."""
    saida, atual = [], None
    for i, x in enumerate(mlt.tolist()):
        x = None if x != x else x
        if not saida or (x is None) != (atual is None) or x is not None and abs(x - atual) > 5e-4 * atual:
            saida.append([i, _num(x, 3)])  # em usina pequena, uma casa só deslocava o % da MLT em quase um ponto
            atual = x
    return saida


def local(id: str) -> dict:
    """A série inteira de um local, para a tela. `v[0]` é o dia `desde`."""
    usinas, mlt, _, locais = _abrir()
    d = _serie(l := locais[id], usinas, mlt)
    v = d["mwmed"].round(1)  # com o dia arredondado para inteiro, a média do mês saía até 1 MWmed diferente da página de hidrologia
    return {"id": id, "nome": l["nome"], "desde": DESDE.isoformat(), "ate": d.index[-1].date().isoformat(), "v": [None if x != x else int(x) if x == int(x) else x for x in v.tolist()], "mlt": _trechos(d["mlt"])}


# ---------------------------------------------------------------- contas

def _temporada(d: pd.DataFrame) -> pd.DataFrame:
    """ano hidrológico -> MWmed e % da MLT de 1º de outubro até o mesmo dia do último dado. Ano sem MLT ou com menos de nove em cada dez dias fica fora."""
    lugar = _lugar(d.index)
    d = d[lugar <= lugar[-1]].dropna()
    g = d.groupby(ano_hidrologico(d.index))
    t = pd.DataFrame({"mwmed": g["mwmed"].mean(), "pct": 100 * g["mwmed"].sum() / g["mlt"].sum(), "dias": g.size()})
    return t[(t["dias"] >= 0.9 * t["dias"].max()) & np.isfinite(t["pct"])]


def _posicao(t: pd.DataFrame) -> dict:
    """Onde o último ano fica entre todos, em % da MLT. 1 = o maior."""
    return {"posicao": int((t["pct"] > t["pct"].iloc[-1]).sum()) + 1, "anos": len(t)}


def _pela_ponta(posicao: int, anos: int) -> tuple[int, str]:
    """A posição contada da ponta mais perto: a 24ª de 26 é a 3ª menor."""
    return (posicao, "maior") if posicao <= (anos + 1) / 2 else (anos - posicao + 1, "menor")


def _linha(id: str, l: dict, d: pd.DataFrame) -> dict:
    fim, t = d.index[-1], _temporada(d)
    antes = d["mwmed"].get(fim - pd.Timedelta(days=7)) if _faltando(d) < FALTA else None  # sem todas as usinas, a diferença não diria nada
    atual = t.index[-1] == ano_hidrologico(fim) if len(t) else False
    return {"id": id, **{k: v for k, v in l.items() if k != "usinas"}, "ate": fim.date().isoformat(), "mwmed": _num(d["mwmed"].iloc[-1], 1), "mlt": _num(d["mlt"].iloc[-1], 1), "antes": _num(antes, 1),
            **({"temporada": _num(t["pct"].iloc[-1], 1), **_posicao(t)} if atual else {})}


def _faltando(d: pd.DataFrame) -> float:
    """% da MLT que o último dia ainda não tem: o ONS às vezes solta o dia antes de receber todas as usinas. Dentro do mês a MLT é uma só; no dia 1º, vale a do ano anterior."""
    m = d["mlt"].iloc[-366:]
    mes = m[m.index.month == m.index[-1].month]
    corrente = mes[mes.index.year == mes.index[-1].year]
    return 100 * (1 - m.iloc[-1] / (corrente if len(corrente) > 1 else mes).max())


# ---------------------------------------------------------------- fatos

def _agora(s: dict[str, pd.DataFrame]) -> str:
    pct = {k: 100 * d["mwmed"].iloc[-1] / d["mlt"].iloc[-1] for k, d in s.items()}
    return (f"Em {_dia(s['SIN'].index[-1].date().isoformat())}, o SIN teve {pt(s['SIN']['mwmed'].iloc[-1])} MWmed, {pt(pct['SIN'])}% da MLT. "
            f"{_lista([f'{NOMES_DIM[k]} com {pt(pct[k])}%' for k in SUBSISTEMAS])}.")


def _semana(v: pd.DataFrame, cadastro: pd.DataFrame) -> str | None:
    """Quanto o SIN mudou em sete dias, em que submercados e em que bacias. Sai tudo do arquivo das usinas, para as datas baterem, e só conta a que tem os dois dias."""
    fim, antes = v.index[-1], v.index[-1] - pd.Timedelta(days=7)
    if antes not in v.index:
        return None
    muda = (v.loc[fim] - v.loc[antes]).dropna()
    total = muda.sum()
    parte = 100 * total / v.loc[antes, muda.index].sum()
    por_sub, por_bacia = (muda.groupby(cadastro[c].reindex(muda.index)).sum() for c in ("sub", "bacia"))
    como = f"{'subiu' if total > 0 else 'caiu'} {pt(abs(total))} MWmed, {pt(abs(parte))}%" if abs(parte) >= 1 else f"quase não mudou ({pt(total, sinal=True)} MWmed)"
    return (f"De {antes:%d/%m} a {fim:%d/%m}, a ENA do SIN {como}: {_lista([f'{CURTO[s]} {pt(por_sub[s], sinal=True)}' for s in SUBSISTEMAS if s in por_sub])}. "
            f"As bacias que mais mudaram: {_lista([f'{_ACENTOS.get(b, b.title())} ({pt(por_bacia[b], sinal=True)})' for b in por_bacia.abs().nlargest(3).index])}.")


def _na_temporada(s: dict[str, pd.DataFrame]) -> list[dict]:
    t = {k: _temporada(d) for k, d in s.items()}
    p, sin, fim = {k: _posicao(x) for k, x in t.items()}, t["SIN"], s["SIN"].index[-1]
    if len(sin) < 5 or sin.index[-1] != ano_hidrologico(fim) or sin["dias"].iloc[-1] < 7:  # menos de uma semana ainda não é temporada
        return []
    atual, (n, ponta) = sin.iloc[-1], _pela_ponta(**p["SIN"])
    lider = sin["pct"].idxmax() if ponta == "maior" else sin["pct"].idxmin()
    texto = f"De 01/10 a {fim:%d/%m}, o SIN teve {pt(atual['pct'], 1)}% da MLT, a {'' if n == 1 else f'{n}ª '}{ponta} em {p['SIN']['anos']} anos hidrológicos"
    texto += f"; a {ponta} é a de {nome_do_ano(lider)}, com {pt(sin.loc[lider, 'pct'], 1)}%" if n > 1 else ""
    lugares = _lista([f"{CURTO[k]} {p[k]['posicao']}ª" for k in SUBSISTEMAS])
    texto += f". Por submercado, contando da maior: {lugares}."
    saida = [{"tema": f"Temporada {nome_do_ano(sin.index[-1])}", "texto": texto}]
    if sin.index[-1] - 1 in sin.index:
        antes = sin.loc[sin.index[-1] - 1]
        saida.append({"tema": f"Contra {nome_do_ano(sin.index[-1] - 1)}", "texto": f"Nos mesmos dias de {nome_do_ano(sin.index[-1] - 1)}, o SIN teve {pt(antes['mwmed'])} MWmed, {pt(antes['pct'], 1)}% da MLT. "
                                                                                   f"Agora são {pt(atual['mwmed'])}, {pt(100 * (atual['mwmed'] / antes['mwmed'] - 1), sinal=True)}%."})
    return saida


@guardado
def resumo() -> dict:
    usinas, mlt, cadastro, locais = _abrir()
    series = {id: _serie(l, usinas, mlt) for id, l in locais.items()}
    subs = {s: series[fatia(s)] for s in TODOS}
    datas = subs["SIN"].index[-ULTIMOS:]
    semana = _semana(usinas, cadastro)
    return {
        "fatos": [{"tema": "Agora", "texto": _agora(subs)}, *([{"tema": "Em sete dias", "texto": semana}] if semana else []), *_na_temporada(subs)],
        "locais": [_linha(id, locais[id], d) for id, d in series.items()],
        "dias": {"datas": [d.date().isoformat() for d in datas], **{s: {"mwmed": [_num(x, 0) for x in d["mwmed"].reindex(datas)], "mlt": [_num(x, 0) for x in d["mlt"].reindex(datas)]} for s, d in subs.items()}},
        "incompleto": {s: _num(f, 1) for s, d in subs.items() if (f := _faltando(d)) >= FALTA},
    }
