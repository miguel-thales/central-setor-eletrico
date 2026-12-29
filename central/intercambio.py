"""Quanto cada troca de energia entre submercados usou do limite, hora a hora.

O fluxo medido e o programado são do ONS. O limite não está nos dados abertos: é o do DESSEM que a CCEE usou no preço do dia (fontes/acervo.py), e só há o dos
dias que a central leu. Vários mudam ao longo do dia, porque dependem de outras coisas: o do Nordeste para o Sudeste cai com a solar de Minas Gerais e com o
que Belo Monte manda pelas linhas de corrente contínua; o que o Sul pode receber sobe com Itaipu e com as usinas do Paranapanema. Por isso, em dia sem deck a
central repete só o limite que não mudou no deck mais próximo.

Cada corredor tem dois sentidos. Entre o Norte e o Sudeste há dois caminhos, o tronco Norte–Sul e as linhas de Belo Monte, com um limite cada; o ONS mede a soma, e
o limite aqui também é a soma. No mesmo caminho, vale a restrição mais apertada na meia hora. Algumas somam a geração de usinas ligadas ao tronco: o limite já vem com
ela descontada, para se comparar com o fluxo.

Fluxo no limite é o que separa o preço: o lado que sobra não consegue mandar mais, e o lado que falta acende uma usina mais cara.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import dessem, series
from .deposito import con, guardado, ler_parquet
from .fontes import acervo
from .painel import CURTO, _dia, _lista, _maiuscula, _num, pt

DIAS = 10                    # de curva por hora na página
PERTO = 90                   # % do limite: daqui em diante o corredor está perto dele
PRENDE = 0.01                # R$/MWh por MW: abaixo disso o limite não pesou no custo
SEPARA = 1.0                 # R$/MWh: diferença de preço que conta como separação
VIZINHO = 21                 # dias: mais longe que isso, a rede já pode ser outra
# medido e modelo: o que soma do ONS e do DESSEM, com o sinal que põe o fluxo no sentido da ida. limites: por sentido, os caminhos que se somam e, em cada um, as restrições que competem.
CORREDORES = [
    {"id": "ne", "curto": "NE, total", "nome": "Nordeste, no total", "ida": "Nordeste manda", "volta": "Nordeste recebe", "siglas": ("EXPNE", "RNE"), "de": "NE", "para": "", "medido": {"N-NE": -1, "NE-SE": 1}, "modelo": {902: 1}, "limites": (((902,),), ((901,),))},
    {"id": "ne-se", "curto": "NE e SE", "nome": "Nordeste e Sudeste", "ida": "Nordeste para o Sudeste", "volta": "Sudeste para o Nordeste", "siglas": ("FNESE", "FSENE"), "de": "NE", "para": "SE", "medido": {"NE-SE": 1}, "modelo": {982: 1}, "limites": (((982, 986),), ((961,),))},
    {"id": "n-se", "curto": "N e SE", "nome": "Norte e Sudeste", "ida": "Norte para o Sudeste", "volta": "Sudeste para o Norte", "siglas": ("FNS e Belo Monte", "FMCCO e Belo Monte"), "de": "N", "para": "SE", "medido": {"N-SE": 1}, "modelo": {962: -1, 942: 1}, "limites": (((907,), (942,)), ((962,), (960,)))},
    {"id": "nne-se", "curto": "N + NE para SE", "nome": "Norte e Nordeste para o Sudeste", "ida": "Norte e Nordeste para o Sudeste", "volta": "Sudeste para o Norte e o Nordeste", "siglas": ("FNS + FNESE e Belo Monte", ""), "de": "N e NE", "para": "SE", "medido": {"N-SE": 1, "NE-SE": 1}, "modelo": {982: 1, 962: -1, 942: 1}, "limites": (((981, 985), (942,)), ())},
    {"id": "ne-n", "curto": "NE e N", "nome": "Nordeste e Norte", "ida": "Nordeste para o Norte", "volta": "Norte para o Nordeste", "siglas": ("FNEN", "FNNE"), "de": "NE", "para": "N", "medido": {"N-NE": -1}, "modelo": {977: 1}, "limites": (((977,),), ((941,),))},
    {"id": "n", "curto": "N, total", "nome": "Norte, no total", "ida": "Norte manda", "volta": "Norte recebe", "siglas": ("EXPN e Belo Monte", ""), "de": "N", "para": "", "medido": {"N-NE": 1, "N-SE": 1}, "modelo": {905: 1, 942: 1}, "limites": (((905,), (942,)), ())},
    {"id": "s-se", "curto": "S e SE", "nome": "Sul e Sudeste", "ida": "Sul para o Sudeste", "volta": "Sudeste para o Sul", "siglas": ("FSUL", "RSUL"), "de": "S", "para": "SE", "medido": {"SE-S": -1}, "modelo": {987: 1}, "limites": (((987,),), ((959,),))},
]
LIMITE = {901: "do que o Nordeste recebe", 902: "do que o Nordeste manda", 905: "do que o Norte manda", 907: "do tronco Norte–Sul", 941: "do Norte para o Nordeste", 942: "das linhas de Belo Monte", 959: "do que o Sul recebe",
          960: "das linhas de Belo Monte no sentido do Norte", 961: "do Sudeste para o Nordeste", 962: "do Sudeste para o Norte", 977: "do Nordeste para o Norte", 981: "do Norte e do Nordeste para o Sudeste", 982: "do Nordeste para o Sudeste",
          985: "do Norte e do Nordeste para o Sudeste", 986: "do Nordeste para o Sudeste", 987: "do que o Sul manda"}
PARES_DE_PRECO = (("NE", "SE"), ("S", "SE"), ("N", "SE"))


@guardado
def por_hora() -> pd.DataFrame:
    """Os quatro pares do ONS, uma linha por hora: (verificado ou programado, par)."""
    if not series.arquivo("intercambio.diario").exists():
        raise FileNotFoundError("Ainda sem dados do intercâmbio, do ONS. Atualize a central para baixar.")
    with con() as c:
        t = c.execute(f"select * from ({series._intercambio(True)}) where data >= (select max(data) - interval '{max(DIAS, 45)} days' from ({series._intercambio(True)}))").df()
    return t.pivot(index="data", columns="dim", values=["verificado", "programado"]).asfreq("h")


def guardados() -> list[date]:
    return sorted(date.fromisoformat(a.stem) for a in acervo.arquivo_limites(date.today()).parent.glob("????-??-??.parquet"))


@guardado
def _restricoes(dia: date) -> pd.DataFrame | None:
    if not (a := acervo.arquivo_limites(dia)).exists():
        return None
    with con() as c:
        t = c.execute(f"select * from {ler_parquet([a])}").df()
    return t.pivot(index="meia", columns="restricao", values=["fluxo", "limite", "preso"])


@guardado
def do_modelo(dia: date) -> dict[str, dict] | None:
    """corredor -> o fluxo do modelo e o limite de cada sentido, nas 48 meias horas do dia."""
    if (t := _restricoes(dia)) is None:
        return None
    tem, saida = set(t["fluxo"].columns), {}
    for c in CORREDORES:
        if not set(c["modelo"]) <= tem:
            continue
        fluxo = sum(k * t["fluxo", r] for r, k in c["modelo"].items())
        l = {"fluxo": fluxo.to_numpy()}
        for lado, sinal, caminhos in (("ida", 1, c["limites"][0]), ("volta", -1, c["limites"][1])):
            if caminhos and all(tem & set(q) for q in caminhos):  # a folga já desconta o que a restrição soma além do fluxo
                l[lado] = (sinal * fluxo + sum(pd.concat([t["limite", r] - t["fluxo", r] for r in q if r in tem], axis=1).min(axis=1) for q in caminhos)).to_numpy()
        saida[c["id"]] = l
    return saida


def limites_em(horas: pd.DatetimeIndex) -> tuple[dict[str, dict[str, np.ndarray]], dict[str, str]]:
    """O limite de cada hora, corredor e sentido, e de que deck veio o de cada dia."""
    saida = {c["id"]: {k: np.full(len(horas), np.nan) for k in ("ida", "volta")} for c in CORREDORES}
    decks, veio = guardados(), {}
    if not decks:
        return saida, veio
    for d in sorted(set(horas.date)):
        perto = min(decks, key=lambda x: (abs((x - d).days), x < d))
        if abs((perto - d).days) > VIZINHO or not (m := do_modelo(perto)):
            continue
        veio[d.isoformat()], onde = perto.isoformat(), np.flatnonzero(horas.date == d)
        for i, l in m.items():
            for k in ("ida", "volta"):
                if k in l and (perto == d or np.ptp(l[k]) < 1):
                    saida[i][k][onde] = np.fmin(l[k][0::2], l[k][1::2])[horas.hour[onde]]  # a meia hora mais apertada
    return saida, veio


def medidos(coluna: str = "verificado") -> dict[str, pd.Series]:
    t = por_hora()[coluna]
    return {c["id"]: sum(k * t[p] for p, k in c["medido"].items()) for c in CORREDORES}


def _uso(fluxo: np.ndarray, ida: np.ndarray, volta: np.ndarray) -> np.ndarray:
    """Do limite do sentido em que a energia vai, quanto foi usado, em %."""
    with np.errstate(invalid="ignore", divide="ignore"):
        return 100 * np.abs(fluxo) / np.where(fluxo >= 0, ida, volta)


def _aperto(c: dict, quando: list[str], fluxo: np.ndarray, ida: np.ndarray, volta: np.ndarray) -> dict | None:
    """A hora em que o corredor chegou mais perto do limite."""
    u = _uso(fluxo, ida, volta)
    if not np.isfinite(u).any():
        return None
    i = int(np.nanargmax(u))
    vai = fluxo[i] >= 0
    limite = float((ida if vai else volta)[i])
    return {"sentido": c["ida" if vai else "volta"], "maior": _num(u[i], 0), "quando": quando[i], "fluxo": _num(abs(fluxo[i]), 0), "limite": _num(limite, 0), "folga": _num(limite - abs(fluxo[i]), 0),
            "perto": int((u >= PERTO).sum()), "com_limite": int(np.isfinite(u).sum()), "de": len(u)}


@guardado
def _pld() -> pd.DataFrame | None:
    """O PLD de cada hora, uma coluna por submercado."""
    if not series.arquivo("pld.horario").exists():
        return None
    p = series.ler("pld.horario")
    return p.pivot_table(index=p.index, columns="dim", values="pld")


@guardado
def separacao() -> dict:
    """Em quantas horas de cada mês o preço de um submercado foi diferente do Sudeste, e de quanto foi a diferença nessas horas."""
    if (w := _pld()) is None:
        return {}
    w = w[w.index >= (w.index.max() - pd.DateOffset(months=23)).replace(day=1, hour=0)]
    meses = w.index.to_period("M")
    saida = {"meses": [str(m) for m in meses.unique()], "horas": [int(x) for x in w["SE"].groupby(meses).count()], "pares": {}}
    for a, b in PARES_DE_PRECO:
        d = (w[a] - w[b]).round(2)
        fora = d.abs() >= SEPARA
        saida["pares"][f"{a}-{b}"] = {"horas": [int(x) for x in fora.groupby(meses).sum()], "media": [_num(x, 1) for x in d.where(fora).groupby(meses).mean()], "abaixo": [int(x) for x in (fora & (d < 0)).groupby(meses).sum()]}
    return saida


def _presos(dia: date | None) -> list[dict]:
    """As meias horas em que um limite pesou no custo do modelo."""
    if dia is None or (t := _restricoes(dia)) is None:
        return []
    peso = pd.DataFrame({LIMITE[r]: t["preso"][r] for r in LIMITE if r in t["preso"]})
    peso = peso.T.groupby(level=0).max().T
    return sorted(({"limite": k, "meias": [int(i) for i in np.flatnonzero(v > PRENDE)], "peso": _num(v.max(), 1)} for k, v in peso.items() if (v > PRENDE).any()), key=lambda x: -x["peso"])


def _trechos(meias: list[int]) -> str:
    """[36, 37, 38] vira “das 18h às 19h30”."""
    hora, partes, i = lambda m: f"{m // 2}h{'30' if m % 2 else ''}", [], 0
    while i < len(meias):
        j = i
        while j + 1 < len(meias) and meias[j + 1] == meias[j] + 1:
            j += 1
        partes.append(f"das {hora(meias[i])} às {hora(meias[j] + 1)}")
        i = j + 1
    return _lista(partes[:3]) + (" e em outras horas" if len(partes) > 3 else "")


def _fatos(uso: list[dict], fluxos: dict, horas, deck: date | None, presos: list[dict], preco: dict | None, sep: dict) -> list[dict]:
    ultimo = horas.date == horas[-1].date()
    media = {i: float(np.nanmean(f[ultimo])) for i, f in fluxos.items()}
    verbo = lambda v, quem: f"{quem} {'mandou' if v >= 0 else 'recebeu'} {pt(abs(v))}"
    recebe = fluxos["nne-se"] + fluxos["s-se"]
    r, antes = float(np.nanmean(recebe[ultimo])), float(np.nanmean(recebe[~ultimo][-168:]))
    fluxo = f"Em {_dia(horas[-1].date().isoformat())}, " + _lista([verbo(media["ne"], "o Nordeste"), verbo(media["n"], "o Norte"), verbo(media["s-se"], "o Sul")]) + f" MW médios. O Sudeste {'recebeu' if r >= 0 else 'mandou'} {pt(abs(r))}" + (f", contra {pt(abs(antes))} nos sete dias antes." if r * antes > 0 else f"; nos sete dias antes, {'recebia' if antes >= 0 else 'mandava'} {pt(abs(antes))}.")
    saida = [{"tema": "Quem mandou e quem recebeu", "texto": fluxo}]
    if deck and (cheio := max((u for u in uso if u["modelo"]), key=lambda u: u["modelo"]["maior"], default=None)):
        m, d = cheio["modelo"], _dia(deck.isoformat())
        q = pd.Timestamp(m["quando"])
        sentido = m["sentido"] if " para " in m["sentido"] else f"total que o {m['sentido']}"  # o de um submercado inteiro se chama “Nordeste manda”
        texto = f"O caminho mais cheio é o do {sentido}, às {q.hour}h{'30' if q.minute else ''}: {pt(m['fluxo'])} MW, {pt(m['maior'])}% do limite de {pt(m['limite'])}. "
        if presos:
            texto += _maiuscula("; ".join(f"o limite {p['limite']} prendeu {_trechos(p['meias'])}" for p in presos[:2])) + "."
        else:
            iguais = preco and all(abs(a - b) < SEPARA for x in preco.values() for a, b in zip(x, preco["SE"]))
            texto += ("Mesmo assim, nenhum" if m["maior"] >= PERTO else "Nenhum") + " limite pesou no custo" + (", e o preço saiu igual nos quatro submercados." if iguais else ".")
        saida.append({"tema": f"No DESSEM de {d}", "texto": texto})
    if sep:
        ano = sep["meses"][-1][:4]
        onde = [i for i, m in enumerate(sep["meses"]) if m[:4] == ano]
        t = sum(sep["horas"][i] for i in onde)
        a, b = (sum(sep["pares"][k]["horas"][i] for i in onde) for k in ("NE-SE", "S-SE"))
        saida.append({"tema": "Preço separado", "texto": f"Em {ano}, o preço do Nordeste foi diferente do preço do Sudeste em {pt(a)} de {pt(t)} horas, e o do Sul, em {pt(b)}."})
    return saida


def resumo() -> dict:
    t = por_hora()
    horas = t.index[t.index >= t.index.max().normalize() - timedelta(days=DIAS - 1)]
    corpo = {q: {i: s.reindex(horas).to_numpy(float) for i, s in medidos(q).items()} for q in ("verificado", "programado")}
    (lim, veio), quando, ultimo = limites_em(horas), [x.isoformat() for x in horas], horas.date == horas[-1].date()
    decks = guardados()
    deck = decks[-1] if decks else None
    m, d = do_modelo(deck) if deck else None, dessem.ler(deck) if deck and acervo.arquivo(deck).exists() else None
    preco, presos, sep = {s: [_num(v, 2) for v in d.pld[s]] for s in series.SUBSISTEMAS if s in d.pld} if d else None, _presos(deck), separacao()
    meias, uso = [(pd.Timestamp(deck) + timedelta(minutes=30 * i)).isoformat() for i in range(48)] if m else [], []
    for c in CORREDORES:
        f, l, nada = corpo["verificado"][c["id"]], lim[c["id"]], np.full(48, np.nan)
        o = (m or {}).get(c["id"])
        uso.append({"id": c["id"], "nome": c["nome"], "dia": _aperto(c, quando[-int(ultimo.sum()):], f[ultimo], l["ida"][ultimo], l["volta"][ultimo]), "periodo": _aperto(c, quando, f, l["ida"], l["volta"]),
                    "modelo": _aperto(c, meias, o["fluxo"], o.get("ida", nada), o.get("volta", nada)) if o else None})
    lista = lambda v, casas=0: [_num(x, casas) if np.isfinite(x) else None for x in v]
    p = _pld()
    return {"pld": {s: lista(p[s].reindex(horas), 2) for s in series.SUBSISTEMAS} if p is not None else {}, "horas": quando, "dia": horas[-1].date().isoformat(), "limite_de": veio,
            "corredores": [{**{k: c[k] for k in ("id", "nome", "curto", "ida", "volta", "siglas", "de", "para")}, "medido": lista(corpo["verificado"][c["id"]]), "programado": lista(corpo["programado"][c["id"]]),
                            "limite_ida": lista(lim[c["id"]]["ida"]), "limite_volta": lista(lim[c["id"]]["volta"])} for c in CORREDORES],
            "uso": uso, "deck": {"dia": deck.isoformat(), "rodou": d.rodou.isoformat() if d else None, "pld": preco, "presos": presos, "horas": meias,
                                 "corredores": {i: {k: lista(v) for k, v in l.items()} for i, l in m.items()}} if m else None,
            "faltam": [c["nome"] for c in CORREDORES if m and c["id"] not in m], "separacao": sep, "submercados": {k: v for k, v in CURTO.items() if k != "SIN"},
            "fatos": _fatos(uso, corpo["verificado"], horas, deck if m else None, presos, preco, sep)}
