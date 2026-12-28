"""Carga líquida: a carga global menos a geração eólica e a solar, que é o que sobra para hidrelétricas e térmicas atenderem.

São duas réguas, e a página não as mistura. O que se mediu vem do balanço do ONS, hora a hora e por subsistema, com uns três dias de atraso;
ali a eólica e a solar já perderam o que foi cortado. O que vem pela frente fica na régua do programa do ONS para o SIN: a carga programada
menos a eólica e a solar previstas antes dos cortes. Entre as réguas testadas, é a que melhor acompanha o PLD hora a hora. O programa vai até
hoje ou amanhã; daí até o 14º dia a central estima cada parte:

carga    a previsão diária da central (carga_prevista.py), levada ao nível do programa, com a forma dos últimos dias iguais;
eólica   a conta do vento (vento.py);
solar    a média dos últimos dias que o ONS informou: ela muda pouco de um dia para o outro perto das outras duas.

Até a sexta-feira da semana operativa, as três se misturam com a previsão oficial que vem no deck do DESSEM, quando ele é recente (dessem.py).

Desde 29/04/2023 o ONS soma a geração distribuída à carga e à solar. Na carga líquida ela entra dos dois lados e se cancela.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date

import numpy as np
import pandas as pd

from . import carga_prevista, dessem, vento
from .deposito import brutos, con, guardado, ler_parquet
from .fontes import acervo
from .fontes import carga as api
from .fontes import vento as fonte
from .painel import CURTO, MESES, _dia, _lista, _maiuscula, _num, pt
from .series import SUBSISTEMAS, arquivo, ler

DESDE = "2022-01-01"             # das curvas do dia médio e das rampas
DIMS = ("SIN", *SUBSISTEMAS)
PARTES = dessem.PARTES
NOMES = {"carga": "a carga", "eolica": "a eólica", "solar": "a solar"}
NA_TELA, HORAS = 120, 35         # dias medidos no gráfico diário, e quantos deles também hora a hora
PASSADOS = 30                    # dias do programa antes dos estimados
IGUAIS = 3                       # dias do mesmo tipo que dão a forma da carga
_DIA = pd.Timedelta(days=1)


# ---------------------------------------------------------------- o que se mediu

def _medida(dim: str) -> pd.DataFrame:
    """[hora]: carga, eolica, solar e liquida, em MW, só dos dias inteiros."""
    if not arquivo("balanco.horario").exists():
        raise FileNotFoundError("Ainda sem dados do balanço de energia. Atualize a central para baixar.")
    t = ler("balanco.horario", dim, DESDE)[list(PARTES)].dropna()
    t = t[t.groupby(t.index.normalize())["carga"].transform("size") >= 23]
    return t.assign(liquida=t["carga"] - t["eolica"] - t["solar"])


def _por_dia(t: pd.DataFrame) -> pd.DataFrame:
    """Médias do dia, extremos da carga líquida com a hora deles, a maior subida em três horas e se ela terminou entre 16h e 21h, com o sol se pondo."""
    l, dia = t["liquida"], t.index.normalize()
    subida = (l - l.shift(3)).where(t.index.to_series().diff(3) == pd.Timedelta(hours=3))
    g, r = l.groupby(dia), subida.groupby(dia)
    return t.groupby(dia).mean().assign(minimo=g.min(), hora_minimo=g.idxmin().dt.hour, maximo=g.max(), hora_maximo=g.idxmax().dt.hour, rampa=r.max(), tarde=r.idxmax().dt.hour.between(16, 21))


def _semana(d: pd.DataFrame, *atras: int) -> pd.DataFrame:
    """Os sete dias até o último medido, ou os mesmos dias da semana `atras` dias antes. O dia que o ONS ainda não publicou fica fora dos dois lados."""
    semana = pd.date_range(d.index[-1] - 6 * _DIA, d.index[-1])
    return pd.concat([d.reindex(semana[semana.isin(d.index)] - k * _DIA) for k in atras or (0,)])


def _mudou(nome: str, agora: pd.DataFrame, antes: pd.DataFrame) -> dict | None:
    """De quanto e por que a carga líquida mudou, em MWmed. Mais eólica e mais solar entram com sinal de menos: tiram carga líquida."""
    if antes["carga"].notna().mean() < 0.7:
        return None
    d = agora[[*PARTES, "liquida"]].mean() - antes[[*PARTES, "liquida"]].mean()
    return {"nome": nome, "carga": _num(d["carga"], 0), "eolica": _num(-d["eolica"], 0), "solar": _num(-d["solar"], 0), "liquida": _num(d["liquida"], 0), "de": _num(antes["liquida"].mean(), 0)}


def _comparacoes(d: pd.DataFrame) -> list[dict]:
    semana = _semana(d)
    lista = [_mudou("Contra a semana anterior", semana, _semana(d, 7)), _mudou("Contra a média das quatro semanas anteriores", semana, _semana(d, 7, 14, 21, 28)),
             _mudou(f"Contra a mesma semana de {(d.index[-1] - 364 * _DIA).year}", semana, _semana(d, 364))]
    return [x for x in lista if x]


def _por_mes(t: pd.DataFrame, d: pd.DataFrame) -> dict:
    """O dia médio dos últimos 30 dias contra a mesma época dos outros anos, e a evolução dos extremos e da rampa."""
    fim, perfis = d.index[-1], {}
    for ano in range(d.index[0].year, fim.year + 1):
        ate = fim - pd.DateOffset(years=fim.year - ano)
        q = t["liquida"][ate - 29 * _DIA : ate + pd.Timedelta(hours=23)]
        if len(q) >= 24 * 25:
            perfis[str(ano)] = [_num(v, 0) for v in q.groupby(q.index.hour).mean()]
    m = d.assign(renovavel=d["eolica"] + d["solar"]).groupby(d.index.strftime("%Y-%m")).agg(
        minimo=("minimo", "mean"), maximo=("maximo", "mean"), rampa=("rampa", "mean"), rampa_maxima=("rampa", "max"), tarde=("tarde", "mean"), liquida=("liquida", "mean"), carga=("carga", "mean"), renovavel=("renovavel", "mean"), dias=("carga", "size"))
    m = m[m["dias"] >= 5]
    return {"perfis": perfis, "meses": list(m.index), **{c: [_num(v, 0) for v in m[c]] for c in ("liquida", "minimo", "maximo", "rampa", "rampa_maxima")}, "parte": [_num(v, 1) for v in 100 * m["renovavel"] / m["carga"]],
            "no_por_do_sol": bool(m["tarde"].iloc[-1] >= 0.8) if len(m) else False}


@guardado
def medida(dim: str) -> dict:
    """O que a página mostra de um subsistema ou do SIN."""
    t = _medida(dim)
    d = _por_dia(t)
    fim, fora, semana = d.index[-1], d.iloc[-NA_TELA:], _semana(d)
    horas = t[t.index >= fim - (HORAS - 1) * _DIA].reindex(pd.date_range(fim - (HORAS - 1) * _DIA, periods=24 * HORAS, freq="h"))
    saida = {"dim": dim, "ate": fim.date().isoformat(), "dias": [x.date().isoformat() for x in fora.index],
             **{c: [_num(v, 0) for v in fora[c]] for c in (*PARTES, "minimo", "maximo", "rampa")}, "hora_minimo": [int(v) for v in fora["hora_minimo"]], "hora_maximo": [int(v) for v in fora["hora_maximo"]],
             "horas": {"inicio": horas.index[0].date().isoformat(), **{c: [_num(v, 0) for v in horas[c]] for c in PARTES}},
             "mudou": _comparacoes(d), "mes": _por_mes(t, d),
             "semana": {"inicio": (fim - 6 * _DIA).date().isoformat(), "faltam": [x.date().isoformat() for x in pd.date_range(fim - 6 * _DIA, fim) if x not in d.index], **{c: _num(semana[c].mean(), 0) for c in (*PARTES, "liquida", "minimo", "maximo")}}}
    if dim == "SIN":
        saida["subsistemas"] = [_linha(x, d if x == "SIN" else _por_dia(_medida(x))) for x in DIMS]
    return saida | {"fatos": _fatos_medidos(saida)}


def _linha(dim: str, d: pd.DataFrame) -> dict:
    """A última semana medida de um subsistema."""
    s, antes, ano = (_semana(d, k) for k in (0, 7, 364))
    return {"dim": dim, "ate": d.index[-1].date().isoformat(), **{c: _num(s[c].mean(), 0) for c in (*PARTES, "liquida", "minimo", "maximo", "rampa")}, "parte": _num(100 * (s["eolica"] + s["solar"]).mean() / s["carga"].mean(), 1),
            "semana": _num(s["liquida"].mean() - antes["liquida"].mean(), 0), "ano": _num(s["liquida"].mean() - ano["liquida"].mean(), 0)}


# ---------------------------------------------------------------- o programa do ONS

def _por_hora(s: pd.Series) -> pd.DataFrame:
    """[dia x hora] de uma série por hora, só dos dias inteiros."""
    return s.groupby([s.index.normalize(), s.index.hour]).mean().unstack().reindex(columns=range(24)).dropna()


def programado(carga: pd.DataFrame | None = None, programa: list | None = None, previsto: list | None = None) -> dict[str, pd.DataFrame]:
    """carga, eolica e solar do SIN no programa do ONS, [dia x hora] em MW. A eólica e a solar são as previstas, antes dos cortes já programados.

    A previsão por usina não traz a geração distribuída: ela sai da diferença entre a solar do programa, que a inclui, e a das usinas.
    Os argumentos trocam os dados da central pelos do período que prova.py baixa.
    """
    carga, programa, previsto = api.meia_hora("programada") if carga is None else carga, programa or brutos("programa"), previsto or brutos("previsto")
    if not (len(carga) and programa and previsto):
        raise FileNotFoundError("Ainda sem dados do programa do ONS. Atualize a central para baixar.")
    c = carga.groupby("data")["mw"].agg(["sum", "count"])
    with con() as k:
        q = k.execute(f"""
            with v as (select dia, (patamar - 1) // 2 hora, avg(previsto) filter (fonte = 'eolica') eolica, avg(previsto) filter (fonte = 'solar') usinas, avg(programado) filter (fonte = 'solar') no_programa
                       from {ler_parquet(previsto)} group by all),
            s as (select dia, (patamar - 1) // 2 hora, sum(programado) / count(distinct patamar) solar from {ler_parquet(programa)} where usina is null and fonte = 'solar' group by all)
            select dia + to_hours(cast(hora as integer)) as data, eolica, coalesce(usinas, 0) + greatest(solar - coalesce(no_programa, 0), 0) solar from v join s using (dia, hora) order by 1""").df().set_index("data")
    saida = {"carga": _por_hora(c["sum"][c["count"] == len(SUBSISTEMAS)]), "eolica": _por_hora(q["eolica"]), "solar": _por_hora(q["solar"])}
    if any(x.empty for x in saida.values()):
        raise FileNotFoundError("Ainda sem dados do programa do ONS. Atualize a central para baixar.")
    return saida


def conhecida(p: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    """A carga líquida dos dias com o programa completo, [dia x hora]."""
    dias = p["carga"].index.intersection(p["eolica"].index).intersection(p["solar"].index)
    return p["carga"].loc[dias] - p["eolica"].loc[dias] - p["solar"].loc[dias]


# ---------------------------------------------------------------- o que vem pela frente

def _tipo(dias: pd.DatetimeIndex) -> np.ndarray:
    """O dia da semana, de 0 a 6, que empresta a forma. Feriado anda como domingo; véspera de Natal e de Ano Novo, como sábado."""
    todos = set().union(*(carga_prevista.feriados(a) for a in {d.year for d in dias}))
    return np.array([6 if d.date() in todos else 5 if (d.month, d.day) in ((12, 24), (12, 31)) and d.day_of_week < 5 else d.day_of_week for d in dias])


def forma(carga: pd.DataFrame, dia: pd.Timestamp) -> np.ndarray:
    """[hora], com média 1: a das últimas vezes em que o ONS programou um dia assim. Os feriados não emprestam a forma deles."""
    comuns = carga[_tipo(carga.index) == carga.index.day_of_week]
    iguais = comuns[comuns.index.day_of_week == _tipo(pd.DatetimeIndex([dia]))[0]].iloc[-IGUAIS:]
    if iguais.empty:
        iguais = comuns.iloc[-7:]
    return iguais.div(iguais.mean(axis=1), axis=0).mean().to_numpy()


def _sol(solar: pd.DataFrame, k: int) -> np.ndarray:
    """[hora]: quanto mais longe o dia, mais dias entram na média."""
    return solar.iloc[-(1 if k <= 1 else 2 if k == 2 else 5 if k <= 5 else 7) :].mean().to_numpy()


def estimar(p: Mapping[str, pd.DataFrame], carga_do_dia: pd.Series, rodadas: Mapping[str, Mapping[date, np.ndarray]], dias: pd.DatetimeIndex, z: Mapping | None = None, deck: dessem.Deck | None = None) -> dict:
    """carga, eolica, solar e liquida de cada dia pedido, [dia x hora] em MW, e o que cada modelo de vento deu.

    p: o programa já publicado. carga_do_dia: MWmed, na régua do programa. deck: a previsão oficial, que se mistura à da central; `sem_deck` é a carga
    líquida só com a da central. A parte que o programa já traz fica como ele traz. Um dia que falte em qualquer das partes sai em NaN. prova.py chama
    esta mesma conta com o que se sabia em cada dia passado.
    """
    eolica, cada = vento.previsto(p["eolica"], rodadas, dias, z)
    fim = p["solar"].index[-1]
    t = {"carga": pd.DataFrame(np.stack([forma(p["carga"], d) for d in dias]) * carga_do_dia.reindex(dias).to_numpy()[:, None], index=dias, columns=range(24)), "eolica": eolica,
         "solar": pd.DataFrame(np.stack([_sol(p["solar"], (d - fim).days) for d in dias]), index=dias, columns=range(24))}
    misturadas = t if deck is None else {c: deck.misturar(c, x, p[c].index[-1]) for c, x in t.items()}
    for quais in (t, misturadas):
        for c, x in quais.items():
            tem = dias.intersection(p[c].index)
            x.loc[tem] = p[c].loc[tem].to_numpy()
    liquida = lambda q: q["carga"] - q["eolica"] - q["solar"]
    return misturadas | {"liquida": liquida(misturadas), "sem_deck": liquida(t), "vento": cada}


def _carga_do_dia() -> pd.Series:
    """MWmed do SIN: a previsão da central, no nível em que o ONS costuma programar."""
    return carga_prevista.na_regua_do_programa().sum(axis=1, skipna=False)


@guardado
def prever() -> dict:
    """Os dias depois do último programa completo, até onde o vento e a carga alcançam."""
    p, rodadas, deck = programado(), {m: fonte.rodadas(m) for m in vento.MODELOS}, dessem.abrir()
    do_ons = conhecida(p).index[-1]
    if deck:  # o primeiro dia do deck é o programa do ONS, que nos dados abertos sai umas horas depois
        p = {c: pd.concat([t, deck.partes[c].loc[[deck.dia]]]) if t.index[-1] + _DIA == deck.dia else t for c, t in p.items()}
    ja = conhecida(p)
    if deck and not deck.frescor(ja.index[-1]):
        deck = None
    dias, carga = pd.date_range(ja.index[-1] + _DIA, periods=vento.DIAS + 1), _carga_do_dia()
    e = estimar(p, carga, rodadas, dias, deck=deck)
    bons = dias[np.isfinite(e["liquida"]).all(axis=1)]
    if not len(bons):
        raise FileNotFoundError("Ainda sem dados do vento e da carga previstos para os próximos dias. Atualize a central para baixar.")
    # O trecho sem buraco que passa de hoje. Com o programa do ONS atrasado, pode faltar um dia que já passou.
    hoje, fins = pd.Timestamp(max(r for t in rodadas.values() for r in t)), [d for d in bons if d + _DIA not in bons]
    ate = next((d for d in fins if d > hoje), fins[-1])
    de = max(d for d in bons if d <= ate and d - _DIA not in bons)
    e = {k: {m: {**x, "mw": x["mw"][dias.slice_indexer(de, ate)]} for m, x in v.items()} if k == "vento" else v.loc[de:ate] for k, v in e.items()}
    antes, dias = {m: {r: x for r, x in t.items() if r != max(t)} for m, t in rodadas.items() if len(t) > 1}, e["liquida"].index
    do_vento_antes = vento.previsto(p["eolica"], antes, dias)[0] if antes else None
    if deck and antes:
        do_vento_antes = deck.misturar("eolica", do_vento_antes, p["eolica"].index[-1])
    return e | {"programa": p, "conhecida": ja, "dias": dias, "rodadas": {m: max(t) for m, t in rodadas.items() if t}, "eolica_antes": do_vento_antes,
                "deck": deck, "com_deck": dias.intersection(deck.dias) if deck else dias[:0], "programa_do_deck": bool(ja.index[-1] > do_ons)}


def desvio(k: int, qual: str, vale: float = 0.0, j: int = 1) -> float:
    """MW: o quanto a conta costuma se afastar, `k` dias depois do último programa, na média do dia ou em cada hora. Não diminui com a distância.

    No dia que o deck do DESSEM cobre, `j` dias depois do primeiro dele, o desvio encolhe na proporção em que o teste o viu encolher. vale: de 0 a 1,
    quanto o deck ainda conta.
    """
    z = vento.abrir()
    i = z["colunas_liquida"].tolist().index(f"desvio_{qual}")
    geral = float(np.interp(k, z["antecedencias"], np.maximum.accumulate(z["erro_liquida"][:, i])))
    if not vale or "erro_liquida_deck" not in z:
        return geral
    return geral * (1 - vale * max(1 - float(np.interp(j, z["antecedencias_deck"], z["erro_liquida_deck"][:, i] / z["erro_liquida_sem_deck"][:, i])), 0))


@guardado
def prevista() -> dict:
    """O que a página mostra dos próximos dias. Só o SIN: o ONS não abre por subsistema a previsão de eólica e solar."""
    e = prever()
    p, ja, dias, deck = e["programa"], e["conhecida"], e["dias"], e["deck"]
    antes = ja.iloc[-PASSADOS:]
    tudo = pd.concat([ja, e["liquida"]])
    media = lambda t: [_num(v, 0) for v in t.mean(axis=1)]
    linhas = []
    for d in dias:
        k, l = (d - ja.index[-1]).days, e["liquida"].loc[d]
        ha7 = tudo.mean(axis=1).get(d - 7 * _DIA)
        com = (deck.frescor(ja.index[-1]), (d - deck.dia).days) if d in e["com_deck"] else ()
        linhas.append({"dia": d.date().isoformat(), "a_frente": k, "feriado": d.date() in carga_prevista.feriados(d.year), **{c: _num(e[c].loc[d].mean(), 0) for c in (*PARTES, "liquida")}, "folga": _num(1.28 * desvio(k, "dia", *com), 0), "folga_hora": _num(1.28 * desvio(k, "hora", *com), 0),
                       "minimo": _num(l.min(), 0), "hora_minimo": int(l.idxmin()), "maximo": _num(l.max(), 0), "hora_maximo": int(l.idxmax()), "rampa": _num((l.shift(-3) - l).max(), 0),
                       "semana": None if ha7 is None else _num(l.mean() - ha7, 0), "do_ons": [c for c in PARTES if d in p[c].index], "sem_deck": _num(e["sem_deck"].loc[d].mean(), 0) if com else None, "vento_antes": None if e["eolica_antes"] is None else _num(e["eolica_antes"].loc[d].mean(), 0)})
    horas = [d for d in ja.index[-7:]]
    saida = {"rodadas": {m: r.isoformat() for m, r in e["rodadas"].items()}, "programa": ja.index[-1].date().isoformat(), "dias": linhas,
             "antes": {"dias": [d.date().isoformat() for d in antes.index], **{c: media(p[c].loc[antes.index]) for c in PARTES}, "liquida": media(antes)},
             "horas": {"dias": [d.date().isoformat() for d in [*horas, *dias]], **{c: [[_num(v, 0) for v in (p[c] if d in ja.index else e[c]).loc[d]] for d in [*horas, *dias]] for c in PARTES}},
             "modelos": {m: {"nivel": _num(v["nivel"], 0), "mw": [_num(x, 0) for x in v["mw"].mean(axis=1)]} for m, v in e["vento"].items()}, "erro": _erros(),
             "deck": deck.carimbo() | {"no_programa": e["programa_do_deck"]} if len(e["com_deck"]) or e["programa_do_deck"] else None, "usa_deck": acervo.ligado(), "erro_deck": _erros_do_deck()}
    return saida | {"fatos": _fatos_previstos(saida)}


def _erros() -> dict:
    """O quanto a conta errou em dias passados, por antecedência, contra repetir o que já se sabia."""
    z = vento.abrir()
    return {"antecedencias": z["antecedencias"].tolist(), "casos": z["casos"].tolist(), "de": str(z["periodo"][0]), "ate": str(z["periodo"][1]),
            **{c: [_num(v, 0) for v in z["erro_liquida"][:, i]] for i, c in enumerate(z["colunas_liquida"].tolist())}}


def _erros_do_deck() -> dict | None:
    """O mesmo teste nos dias em que há deck guardado, com ele e sem ele."""
    if not (t := dessem.teste()):
        return None
    z, colunas = vento.abrir(), ("hora", "dia")
    return t | {quem: {c: [_num(v, 0) for v in z[f"erro_liquida_{nome}"][:, z["colunas_liquida"].tolist().index(c)]] for c in colunas} for quem, nome in (("com", "deck"), ("sem", "sem_deck"))}


# ---------------------------------------------------------------- os textos

_gw = lambda v, casas=1, sinal=False: pt(v / 1000, casas, sinal)
_onde = lambda dim: "do SIN" if dim == "SIN" else f"do {CURTO[dim]}"


def _porque(m: dict) -> str:
    """As partes que mais explicam a mudança, na ordem do tamanho. A unidade vai só na primeira. Vazio: nenhuma mudou 100 MWmed."""
    fala = {"carga": ("a carga subiu {}", "a carga caiu {}"), "eolica": ("a eólica gerou {} a menos", "a eólica gerou {} a mais"), "solar": ("a solar gerou {} a menos", "a solar gerou {} a mais")}
    partes = sorted((c for c in PARTES if abs(m[c]) >= 100), key=lambda c: -abs(m[c]))
    return _lista([fala[c][m[c] < 0].format(_gw(abs(m[c])) + (" GWmed" if i == 0 else "")) for i, c in enumerate(partes)]) if partes else ""


def _fatos_medidos(r: dict) -> list[dict]:
    s, fatos = r["semana"], []
    parte = 100 * (s["eolica"] + s["solar"]) / s["carga"]
    falta = f", ainda sem {_lista([_dia(x) for x in s['faltam']])}," if s["faltam"] else ""
    texto = f"Na semana de {_dia(s['inicio'])} a {_dia(r['ate'])}{falta} a carga global {_onde(r['dim'])} foi de {_gw(s['carga'])} GWmed. "
    texto += f"Eólica e solar atenderam {pt(parte)}% dela, e sobraram {_gw(s['liquida'])} GWmed de carga líquida." if s["liquida"] >= 0 else \
        f"Eólica e solar geraram {pt(parte)}% dela: a carga líquida ficou em {_gw(s['liquida'])} GWmed, energia que segue para os outros subsistemas."
    fatos.append({"tema": "Última semana medida", "texto": texto})
    for tema, m in zip(("Contra a semana anterior", "Contra um ano antes"), (r["mudou"][0], r["mudou"][-1]) if len(r["mudou"]) > 1 else r["mudou"]):
        porque = _porque(m)
        if abs(m["liquida"]) < 300:
            texto = "A carga líquida ficou no mesmo nível" + (f": {porque}." if porque else ".")
        else:
            texto = f"A carga líquida {'subiu' if m['liquida'] > 0 else 'caiu'} {_gw(abs(m['liquida']))} GWmed" + (f": {porque}." if porque else ".")
        fatos.append({"tema": tema, "texto": texto})
    m = r["mes"]
    if m["meses"]:
        i, ate = len(m["meses"]) - 1, pd.Timestamp(r["ate"])
        nome = lambda k: f"{MESES[int(m['meses'][k][5:7]) - 1]} de {m['meses'][k][:4]}"
        parcial = f", até o dia {ate.day}," if i == len(m["meses"]) - 1 and ate.days_in_month != ate.day else ""
        antes = m["meses"].index(a) if (a := f"{int(m['meses'][i][:4]) - 1}{m['meses'][i][4:]}") in m["meses"] else None
        amplitude = lambda k: _gw(m["maximo"][k] - m["minimo"][k])
        texto = f"Em {nome(i)}{parcial} a carga líquida {_onde(r['dim'])} variou em média {amplitude(i)} GW dentro do dia, de {_gw(m['minimo'][i])} a {_gw(m['maximo'][i])} GW" + (f"; um ano antes, {amplitude(antes)} GW." if antes is not None else ".")
        texto += f" A maior subida em três horas foi de {_gw(m['rampa'][i])} GW na média dos dias e de {_gw(m['rampa_maxima'][i])} GW no pior deles"
        quem = "hidrelétricas e térmicas" if r["dim"] == "SIN" else "hidrelétricas, térmicas e intercâmbio"
        fatos.append({"tema": "Dentro do dia", "texto": texto + (f", quase sempre no fim da tarde: é o que {quem} entregam quando o sol se põe." if m["no_por_do_sol"] else f": é o que {quem} precisam entregar nesse tempo.")})
    return fatos


def _fatos_previstos(r: dict) -> list[dict]:
    l = [x for x in r["dias"] if x["dia"] > max(r["rodadas"].values())] or r["dias"]  # com o programa do ONS atrasado, a conta começa em dias que já passaram
    a, semana = l[0], l[:7]
    alto, baixo = max(semana, key=lambda x: x["liquida"]), min(semana, key=lambda x: x["liquida"])
    com = "já com o programa do ONS" if len(a["do_ons"]) == 3 else f"estimada pela central{' com o deck do DESSEM' if a['sem_deck'] is not None else ''}, com folga de {_gw(a['folga'])} GWmed para cada lado"
    texto = f"Carga líquida do SIN em {_dia(a['dia'])}: {_gw(a['liquida'])} GWmed, {com}, contra {_gw(r['antes']['liquida'][-1])} GWmed no programa de {_dia(r['programa'])}. Vai de {_gw(a['minimo'])} GW às {a['hora_minimo']}h a {_gw(a['maximo'])} GW às {a['hora_maximo']}h."
    fatos = [{"tema": "Próximo dia", "texto": texto}]
    if len(semana) > 2:
        por = lambda x: f"carga de {_gw(x['carga'])}, eólica de {_gw(x['eolica'])} e solar de {_gw(x['solar'])} GWmed"
        quanto = "" if alto is a else f", com {_gw(alto['liquida'])} GWmed de carga líquida"
        fatos.append({"tema": "Próximos sete dias", "texto": f"O dia mais pesado deve ser {'o próprio dia ' if alto is a else ''}{_dia(alto['dia'])}{quanto} ({por(alto)}), e o mais leve {_dia(baixo['dia'])}, com {_gw(baixo['liquida'])} GWmed ({por(baixo)})."})
    if len(depois := l[7:]) > 2:
        media, c = lambda q: _gw(np.mean([x["liquida"] for x in q])), max(depois, key=lambda x: x["liquida"])
        fatos.append({"tema": "Segunda semana", "texto": f"De {_dia(depois[0]['dia'])} a {_dia(depois[-1]['dia'])} a média estimada é de {media(depois)} GWmed, contra {media(semana)} nos sete dias antes. O dia mais pesado deve ser {_dia(c['dia'])}, com {_gw(c['liquida'])} GWmed e folga de {_gw(c['folga'])} para cada lado."})
    if com_deck := [x for x in r["dias"] if x["sem_deck"] is not None]:
        ate, mudou = _dia(r["deck"]["ate"]), lambda x: x["liquida"] - x["sem_deck"]
        texto = f"O deck de {_dia(r['deck']['dia'])} traz a carga, a eólica e a solar que o ONS previu até {ate}, e a conta da central se mistura com elas. "
        if abs(mudou(m := max(com_deck, key=lambda x: abs(mudou(x))))) < 300:
            texto += "As duas previsões dão quase a mesma carga líquida."
        else:
            texto += f"A maior diferença é a de {_dia(m['dia'])}: a central sozinha daria {_gw(m['sem_deck'])} GWmed de carga líquida, e a mistura dá {_gw(m['liquida'])}."
        fatos.append({"tema": "O que o DESSEM traz", "texto": texto})
    muda = [(x["dia"], x["eolica"] - x["vento_antes"]) for x in semana if x["vento_antes"] is not None and "eolica" not in x["do_ons"]]
    if muda and abs((m := max(muda, key=lambda x: abs(x[1])))[1]) >= 1000:
        fatos.append({"tema": "O que mudou desde a rodada anterior", "texto": f"A maior revisão do vento foi a de {_dia(m[0])}: {_gw(abs(m[1]))} GWmed de eólica a {'mais' if m[1] > 0 else 'menos'}, o que {'tira' if m[1] > 0 else 'põe'} a mesma quantidade na carga líquida."})
    e = r["erro"]
    fatos.append({"tema": "Quanto a conta erra", "texto": f"Em dias passados, a carga líquida do dia seguinte errou em média {_gw(e['dia'][0])} GWmed, contra {_gw(e['repetir_dia'][0])} de repetir a do dia; a de seis dias à frente, {_gw(np.interp(6, e['antecedencias'], e['dia']))}, "
                                                               f"contra {_gw(np.interp(6, e['antecedencias'], e['semana_dia']))} de repetir a da semana anterior." + _com_o_deck(r)})
    return fatos


def _com_o_deck(r: dict) -> str:
    """O quanto o erro caiu com o deck, nos dias do teste. Vazio quando ele não entrou na conta."""
    e = r["erro_deck"]
    if not e or not r["deck"]:
        return ""
    media = lambda quem, quais: np.average([e[quem]["hora"][i] for i in quais], weights=[e["casos"][i] for i in quais])
    perto, longe = ([i for i, k in enumerate(e["antecedencias"]) if (k <= 3) == p] for p in (True, False))
    caiu = lambda quais: pt(100 * (1 - media("com", quais) / media("sem", quais)))
    return f" Com o deck do dia, em {e['testados']} de teste, o erro de cada hora caiu {caiu(perto)}% até o terceiro dia e {caiu(longe)}% do quarto ao sexto."


def destaque() -> dict | None:
    """A linha da Mesa: o próximo dia e para onde vai a segunda semana. Sem a previsão, a última semana medida."""
    try:
        r = prevista()
        f = {x["tema"]: x["texto"] for x in r["fatos"]}
        return {"tema": "Carga líquida", "texto": " ".join(f[k] for k in ("Próximo dia", "Segunda semana" if "Segunda semana" in f else "Próximos sete dias") if k in f), "deck": r["deck"]}
    except FileNotFoundError:
        try:
            return {"tema": "Carga líquida", "texto": medida("SIN")["fatos"][0]["texto"]}
        except FileNotFoundError:
            return None
