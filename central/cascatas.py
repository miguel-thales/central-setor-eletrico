"""Os diagramas das usinas: quem despeja em quem, quanta água chega, quanta passa pelas turbinas e quanta sai pelo vertedouro.

A ordem das usinas em cada rio está em referencias/cascata.csv. As vazões vêm de dois arquivos do ONS: o diário, já conferido por ele, que fecha a véspera à
tarde; e o horário, como cada agente informou, até a última hora. Do horário a central mostra a média das últimas 24 horas: a usina enche e esvazia dentro do
dia, e a média de meia manhã não se compara com a de um dia inteiro. A média das 24 horas de 28/12/2026 deu os números do IPDO daquele dia.

A vazão que chega é a exceção: hora a hora ela traz valores absurdos (77 mil m³/s em Furnas). Nas últimas 24 horas ela sai do balanço de água, o que saiu
mais o que o reservatório guardou. Em 25 dias de dezembro de 2026, o erro típico contra o arquivo diário foi de 0,3%; em uma usina a cada quinze passou de 25%.

A geração e a energia da água vertida de cada usina vêm de um terceiro arquivo, que chega depois do das vazões. Nos dias que ainda faltam, a conta é a vazão vezes o que cada
m³/s rendeu na própria usina no último mês.

A mesma água passa por todas as usinas de uma cascata. Somar a vazão vertida de várias diz quanta geração ficou de fora, e não quanta água havia.
"""
from __future__ import annotations

import csv
from datetime import timedelta

import pandas as pd

from . import config, painel, series
from .deposito import brutos, con, guardado, ler_parquet
from .ena import nome_da_bacia
from .grades import BACIAS
from .painel import _dia, _lista, _num, pt
from .series import fatia, vertida_inteira

TABELA = config.RAIZ / "referencias" / "cascata.csv"
DIAS = 120                   # do histórico em cada diagrama
HORAS = 72                   # das curvas por hora
METADE = 0.5                 # um dia, ou uma hora, vale quando pelo menos esta parte das usinas informou
VERTE = 1.0                  # m³/s: abaixo disso é arredondamento, e não vertimento
TIPOS = {"RCU": "reservatorio", "FIO": "fio", "FIC": "fio", "RES": "represa", "RBB": "represa"}  # represa: guarda, desvia ou bombeia, e não gera
MEDIDAS = {"nivel": "val_nivelmontante", "volume": "val_volumeutilcon", "afluente": "val_vazaoafluente", "turbinada": "val_vazaoturbinada", "vertida": "val_vazaovertida",
           "outras": "val_vazaooutrasestruturas", "defluente": "val_vazaodefluente", "transferida": "val_vazaotransferida"}
VAZOES = [k for k in MEDIDAS if k not in ("nivel", "volume")]
FALTA = 0.2                  # em algumas usinas, como as do Paranapanema, o ONS deixa zerada a energia da água vertida: abaixo desta parte da conta, é falta de dado
# Os rios que o cadastro do ONS conta como bacia própria e que correm dentro de uma das que têm contorno no mapa.
DENTRO_DE = {"ANTAS": "JACUI", "ARIPUANA": "MADEIRA", "COMEMORACAO": "MADEIRA", "GUAPORE": "MADEIRA", "JAMARI": "MADEIRA", "IJUI": "URUGUAI"}
ENERGIA = ("geracao", "perdida", "cabia")  # MWmed: o que gerou, o que a água vertida teria gerado e quanto disso caberia nas turbinas


@guardado
def tabela() -> list[dict]:
    """diagrama, id, nome, rio, jusante, desvio e fim (para onde vai a água depois da última usina)."""
    with open(TABELA, encoding="utf-8") as f:
        linhas = list(csv.DictReader(l for l in f if not l.startswith("#")))
    ids = {l["id"] for l in linhas}
    for l in linhas:
        l["fim"] = None if l["jusante"] in ids else l["jusante"] or None
        l["jusante"], l["desvio"] = l["jusante"] if l["jusante"] in ids else None, l["desvio"] or None
    return linhas


def posicoes(linhas: list[dict]) -> dict[str, tuple[int, int]]:
    """id -> (linha, coluna), com a nascente no alto. Cada usina fica logo acima da que recebe a água dela, e o ramo mais comprido segue reto."""
    por = {l["id"]: l for l in linhas}

    def abaixo(l: dict) -> str | None:
        j, d = l["jusante"], por.get(l["desvio"])
        if d and (j is None or d["jusante"] == j or j not in por and d["jusante"] in por):  # o desvio que volta ao mesmo rio fica entre as duas
            return d["id"]
        return j if j in por else None

    filhos: dict[str | None, list[str]] = {}
    for l in linhas:
        filhos.setdefault(abaixo(l), []).append(l["id"])
    fundo = {}

    def altura(i: str) -> int:
        fundo[i] = 1 + max((altura(f) for f in filhos.get(i, [])), default=0)
        return fundo[i]

    def ramo(i: str, linha: int) -> dict[str, tuple[int, int]]:
        ordem, celas = sorted(filhos.get(i, []), key=lambda f: -fundo[f]), {i: (linha, 0)}
        for n, f in enumerate(ordem):
            novo = ramo(f, linha + 1)
            for passo in [0] if n == 0 else [s * k for k in range(1, 40) for s in ((1, -1) if n % 2 else (-1, 1))]:
                if not {(l, c + passo) for l, c in novo.values()} & set(celas.values()):
                    celas |= {k: (l, c + passo) for k, (l, c) in novo.items()}
                    break
        return celas

    saida, largura = {}, 0
    for raiz in sorted(filhos.get(None, []), key=lambda i: -altura(i)):
        celas = ramo(raiz, 0)
        menor = min(c for _, c in celas.values())
        saida |= {k: (l, c - menor + largura) for k, (l, c) in celas.items()}
        largura = 1 + max(c for _, c in saida.values())
    alto = max(l for l, _ in saida.values())
    return {k: (alto - l, c) for k, (l, c) in saida.items()}


def _certas(t: pd.DataFrame) -> pd.DataFrame:
    """Tira das leituras o que não pode ser. Nível zero, volume útil muito fora da faixa e água que não chega em usina que solta são falta de dado. A defluente
    menor do que a turbinada mais a vertida é erro de quem informou, e vale a soma das duas."""
    partes, nada = t[["turbinada", "vertida", "outras"]].fillna(0).sum(axis=1), float("nan")
    t.loc[t["defluente"] < 0.8 * partes, "defluente"] = partes
    t.loc[t["nivel"] <= 0, "nivel"] = nada
    t.loc[~t["volume"].between(-20, 250), "volume"] = nada
    t.loc[(t["afluente"] <= 0) & (t["defluente"] > 5), "afluente"] = nada
    return t


def _ler(chave: str, volume: str, desde: str) -> pd.DataFrame:
    if not (arquivos := brutos(chave)[-2:]):  # o período nunca passa de dois arquivos
        raise FileNotFoundError("Ainda sem dados das vazões das usinas, do ONS. Atualize a central para baixar.")
    colunas = ", ".join(f"try_cast({volume if k == 'volume' else c} as double) {k}" for k, c in MEDIDAS.items())
    with con() as c:
        t = c.execute(f"""select cast(din_instante as timestamp) quando, trim(id_reservatorio) id, trim(nom_reservatorio) ons, trim(tip_reservatorio) tipo, trim(id_subsistema) sub, {colunas}
                          from {ler_parquet(arquivos)} qualify quando >= max(quando) over () - interval '{desde}'""").df()
    return t.sort_values(["quando", "id"]).reset_index(drop=True)


def _ultimo(t: pd.DataFrame) -> pd.Timestamp:
    n = t.dropna(subset=["defluente"]).groupby("quando")["id"].nunique()
    return n[n >= METADE * n.max()].index.max()


@guardado
def _energia() -> pd.DataFrame:
    """A geração e a água vertida de cada usina e dia, em MWmed, como o ONS mediu. As usinas têm o mesmo nome do arquivo das vazões."""
    if not brutos("vertida"):
        return pd.DataFrame({"quando": pd.Series(dtype="datetime64[us]"), "ons": pd.Series(dtype=str), **{k: pd.Series(dtype=float) for k in ENERGIA}})
    with con() as c:
        return c.execute(f"""select cast(dia as timestamp) quando, usina ons, sum(geracao) / 24 geracao, sum(vertida) / 24 perdida, sum(turbinavel) / 24 cabia from {vertida_inteira()}
                             where usina is not null and dia > (select max(dia) from {ler_parquet(brutos("vertida"))}) - {DIAS + 10} group by all""").df()


@guardado
def diarias() -> pd.DataFrame:
    t = _certas(_ler("hidro", MEDIDAS["volume"], f"{DIAS + 10} days"))
    ate = _ultimo(t)
    t = t[(t["quando"] <= ate) & (t["quando"] > ate - timedelta(days=DIAS))].merge(_energia(), on=["quando", "ons"], how="left")
    rende = t["id"].map(_rende(t))
    t.loc[(t["vertida"] >= VERTE) & (t["perdida"] < FALTA * t["vertida"] * rende), ["perdida", "cabia"]] = float("nan")
    return t.assign(medida=t["geracao"].notna(), geracao=t["geracao"].fillna(t["turbinada"] * rende), perdida=t["perdida"].fillna(t["vertida"] * rende))


def _rende(t: pd.DataFrame) -> dict[str, float]:
    """MW por m³/s que cada usina tirou da água nos últimos 30 dias medidos."""
    q = t[t["geracao"].notna() & (t["turbinada"] > 1)]
    q = q[q["quando"] > q["quando"].max() - timedelta(days=30)].groupby("id")[["geracao", "turbinada"]].sum()
    return (q["geracao"] / q["turbinada"])[lambda x: x > 0].to_dict()


def energia_ate() -> str | None:
    """O último dia com a geração medida; dali em diante ela é a conta."""
    d = diarias()
    return d.loc[d["medida"], "quando"].max().date().isoformat() if d["medida"].any() else None


def _da_conta(q: pd.DataFrame) -> pd.Series:
    """Os dias que o ONS já mediu, mas em que ele pulou esta usina: em dezembro de 2026, Nilo Peçanha, Fontes e Henry Borden. O número é a conta, e a ficha precisa dizer."""
    return (q.index <= pd.Timestamp(energia_ate() or "1900-01-01")) & q["geracao"].notna() & (q["medida"] != True)  # noqa: E712 (o dia sem leitura vem vazio)


@guardado
def _horario() -> pd.DataFrame | None:
    """As leituras de cada hora, menos as que são cópia: em dezembro de 2026, Santana mandava as de Santa Cecília, e Ilha dos Pombos punha na vertida o número da turbinada."""
    if not brutos("hidro_hora"):
        return None
    t = _ler("hidro_hora", "val_volumeutil", f"{HORAS + 48} hours").dropna(subset=["defluente"])
    igual = t.duplicated(["quando", "nivel", "defluente", "transferida"], keep=False) & t["nivel"].gt(0) & t["defluente"].gt(0) & ~t["volume"].between(-20, 250)
    dobrada = (t["defluente"] == 0) & (t["vertida"] > 0) & (t["vertida"] == t["turbinada"])
    return _certas(t[~igual & ~dobrada].copy())


@guardado
def horarias() -> pd.DataFrame | None:
    """As últimas horas informadas. A hora do arquivo é a do fim: 1h é o que passou da meia-noite à 1h."""
    if (t := _horario()) is None:
        return None
    ate = _ultimo(t)
    return t[(t["quando"] <= ate) & (t["quando"] > ate - timedelta(hours=HORAS))]


@guardado
def agora() -> pd.DataFrame | None:
    """Uma linha por usina: a média das vazões nas 24 horas até a última leitura dela, e o último nível. As do Sul mandam o dia de uma vez, e a janela delas termina
    antes; quem parou há mais de um dia, ou tem menos de 18 horas na janela, fica de fora."""
    if (t := _horario()) is None:
        return None
    ate = horarias()["quando"].max()
    t = t[t["quando"] <= ate]
    fim = t["id"].map(t.groupby("id")["quando"].max())
    t = t[fim > ate - timedelta(hours=24)]
    dentro = t["quando"] > fim.loc[t.index] - timedelta(hours=24)
    g, antes = t[dentro].groupby("id"), t[~dentro].groupby("id")["volume"].last()
    saida = pd.concat([g[VAZOES].mean(), g[["nivel", "volume"]].last(), g["quando"].max().rename("ate")], axis=1)
    sai, util = saida["defluente"] + saida["transferida"].fillna(0), pd.Series({i: c.get("util") for i, c in cadastro().items()}, dtype=float).reindex(saida.index)
    balanco = sai + (saida["volume"] - antes.reindex(saida.index)) / 100 * util * 1e6 / 86400
    saida["afluente"] = balanco.fillna(saida["afluente"].where(saida["afluente"].between(0, 3 * sai + 50)))
    saida.loc[saida["afluente"] < 0, "afluente"] = float("nan")
    return saida[g.size() >= 18]


@guardado
def _turbinas() -> dict[str, float]:
    """Quanto as turbinas de cada usina já passaram em um dia, nos últimos dez anos, em m³/s. Os dados abertos não trazem o engolimento máximo; o percentil 99,9 deixa a leitura errada de fora."""
    with con() as c:
        t = ler_parquet(brutos("hidro")[-10:])
        return dict(c.execute(f"""select trim(id_reservatorio), quantile_cont(try_cast(val_vazaoturbinada as double), 0.999) from {t} where try_cast(val_vazaoturbinada as double) > 0 group by 1""").fetchall())


@guardado
def cadastro() -> dict[str, dict]:
    """O que o cadastro do ONS diz de cada usina: lugar, cotas e volume útil total. `produz` é o que cada m³/s rendeu nela no último mês e, sem medida, o do cadastro.
    `turbinas` é o máximo que elas já passaram em um dia."""
    if not brutos("reservatorios"):
        return {}
    with con() as c:
        r = c.execute(f"""select trim(res_id) id, any_value(val_latitude) lat, any_value(val_longitude) lon, max(try_cast(val_cotamaxima as double)) maximo, min(try_cast(val_cotaminima as double)) minimo,
                                 max(try_cast(val_volutiltot as double)) util, any_value(val_produtividade65volutil) produz from {ler_parquet(brutos('reservatorios'))} group by 1""").df()
    d = diarias()
    r["produz"], r["turbinas"] = r["id"].map(_rende(d[d["medida"]])).fillna(r["produz"]), r["id"].map(_turbinas())
    return {l.pop("id"): {k: None if pd.isna(v) else v for k, v in l.items()} for l in r.to_dict("records")}


def _vazao(v) -> float | None:
    return _num(v, 1 if v is not None and abs(v) < 10 else 0)


_CASAS = {"nivel": lambda v: _num(v, 2), "volume": lambda v: _num(v, 1)}
_limpo = lambda k, v: None if pd.isna(v) else _CASAS.get(k, _vazao)(float(v))


def _da_vez(a: pd.DataFrame, i: str) -> dict:
    """As últimas 24 horas de uma usina; `ate` só vai junto quando ela parou antes das outras. A energia sai da vazão, com o rendimento da usina: a medida só existe no dia fechado."""
    l, rende = a.loc[i], cadastro().get(i, {}).get("produz") or float("nan")
    energia = {"geracao": l["turbinada"] * rende, "perdida": l["vertida"] * rende}
    return {k: _limpo(k, l[k]) for k in MEDIDAS if pd.notna(l[k])} | {k: _limpo(k, v) for k, v in energia.items() if pd.notna(v)} | ({"ate": l["ate"].isoformat()} if l["ate"] < a["ate"].max() - timedelta(hours=1) else {})


def parte_vertida(l) -> float | None:
    """Do que saiu da usina, quanto foi pelo vertedouro, em %."""
    return 100 * l["vertida"] / l["defluente"] if l["defluente"] and l["defluente"] > 0 and pd.notna(l["vertida"]) else None


def diagrama(qual: str) -> dict:
    linhas = [l for l in tabela() if fatia(l["diagrama"]) == qual]
    if not linhas:
        raise KeyError(f"não há diagrama “{qual}”")
    d, h, a, cad, onde = diarias(), horarias(), agora(), cadastro(), posicoes(linhas)
    dias, ids = sorted(d["quando"].unique()), {l["id"] for l in linhas}
    ultimo = d[d["id"].isin(ids)].groupby("id").last()
    nos, valores, por_hora = [], {}, {}
    horas = sorted(h["quando"].unique()) if h is not None else []
    do_dia, da_hora = {i: g.set_index("quando") for i, g in d.groupby("id")}, {i: g.set_index("quando") for i, g in h.groupby("id")} if h is not None else {}
    for l in linhas:
        i = l["id"]
        if i not in ultimo.index:  # o ONS não informou a usina no período
            continue
        nos.append({**{k: l[k] for k in ("id", "nome", "rio", "jusante", "desvio", "fim")}, "linha": onde[i][0], "coluna": onde[i][1], "tipo": TIPOS.get(ultimo.at[i, "tipo"], "fio"), "sub": ultimo.at[i, "sub"],
                    **{k: _num(cad.get(i, {}).get(k), c) for k, c in (("maximo", 2), ("minimo", 2), ("util", 0), ("produz", 3), ("turbinas", 0))}})
        q = do_dia[i].reindex(dias)
        valores[i] = {k: [_limpo(k, v) for v in q[k]] for k in (*MEDIDAS, *ENERGIA) if q[k].notna().any() and (k in MEDIDAS or q["geracao" if k == "geracao" else "perdida"].any())}
        if (conta := _da_conta(q)).any():
            valores[i]["conta"] = conta.astype(int).tolist()
        if i in da_hora:
            q = da_hora[i].reindex(horas)
            por_hora[i] = {k: [_limpo(k, v) for v in q[k]] for k in ("nivel", "turbinada", "vertida", "defluente") if q[k].notna().any()}
    por = {l["id"]: l for l in tabela()}
    # O que chega de outro rio, com a vazão que ele entrega.
    chegam = [{"id": l["id"], "nome": l["nome"], "diagrama": fatia(l["diagrama"]), "rio": l["diagrama"], "para": alvo, "desvio": desvio, "vazao": [_limpo("defluente", v) for v in do_dia[l["id"]].reindex(dias)[campo]],
               **({} if desvio else {"vertida": [_limpo("vertida", v) for v in do_dia[l["id"]].reindex(dias)["vertida"]]}),
               "agora": {"vazao": _limpo("defluente", a.at[l["id"], campo]), "vertida": None if desvio else _limpo("vertida", a.at[l["id"], "vertida"])} if a is not None and l["id"] in a.index else None}
              for l in tabela() if l["id"] not in ids and l["id"] in do_dia for alvo, desvio, campo in ((l["jusante"], False, "defluente"), (l["desvio"], True, "transferida")) if alvo in ids]
    # E para onde vai a água que deixa este diagrama e entra em outro.
    seguem = [{"de": l["id"], "id": alvo, "nome": por[alvo]["nome"], "diagrama": fatia(por[alvo]["diagrama"]), "rio": por[alvo]["diagrama"], "desvio": desvio} for l in linhas for alvo, desvio in ((l["jusante"], False), (l["desvio"], True)) if alvo and alvo not in ids]
    return {"id": qual, "nome": linhas[0]["diagrama"], "dias": [pd.Timestamp(x).date().isoformat() for x in dias], "nos": nos, "valores": valores, "chegam": chegam, "seguem": seguem, "energia_ate": energia_ate(),
            "agora": {"ate": pd.Timestamp(horas[-1]).isoformat(), "horas": [pd.Timestamp(x).isoformat() for x in horas], "por_hora": por_hora,
                      "usinas": {i: _da_vez(a, i) for i in a.index if i in ids}} if horas else None}


# ---------------------------------------------------------------- o que se passa no país

@guardado
def vertendo() -> list[dict]:
    """As usinas que verteram no último dia fechado, da maior para a menor, com a véspera, uma semana antes e as últimas 24 horas."""
    d, a = diarias(), agora()
    ate = d["quando"].max()
    v = {k: d[d["quando"] == ate - timedelta(days=n)].set_index("id") for k, n in (("dia", 0), ("vespera", 1), ("semana", 7))}
    saida = []
    for l in tabela():
        i = l["id"]
        if i not in v["dia"].index or TIPOS.get(v["dia"].at[i, "tipo"]) == "represa":
            continue
        q = v["dia"].loc[i]
        antes = {k: float(t.at[i, "vertida"]) if i in t.index and pd.notna(t.at[i, "vertida"]) else None for k, t in v.items()} | {"agora": float(a.at[i, "vertida"]) if a is not None and i in a.index and pd.notna(a.at[i, "vertida"]) else None}
        if max(x or 0 for x in antes.values()) < VERTE:
            continue
        saida.append({"id": i, "nome": l["nome"], "diagrama": fatia(l["diagrama"]), "rio": l["diagrama"], "sub": q["sub"], **{k: _vazao(x) if x is not None else None for k, x in antes.items()},
                      "turbinada": _limpo("turbinada", q["turbinada"]), "defluente": _limpo("defluente", q["defluente"]), "parte": _num(parte_vertida(q), 0),
                      "perdida": _num(q["perdida"], 0)})
    return sorted(saida, key=lambda x: -(x["dia"] or 0))


def fatos() -> list[dict]:
    d, v = diarias(), vertendo()
    ate, saida = d["quando"].max().date().isoformat(), []
    diz = lambda tema, texto: saida.append({"tema": tema, "texto": texto})
    if hoje := [x for x in v if (x["dia"] or 0) >= VERTE]:
        maiores = _lista([f"{x['nome']} {pt(x['dia'])} ({pt(x['parte'])}%{' do que saiu dela' if n == 0 else ''})" for n, x in enumerate(hoje[:3])])
        diz("Vertendo", f"Em {_dia(ate)}, {len(hoje)} usina{'s verteram' if len(hoje) > 1 else ' verteu'}. As maiores, em m³/s: {maiores}.")
    else:
        diz("Vertendo", f"Em {_dia(ate)}, nenhuma usina verteu.")
    if a := horarias() is not None and [x for x in v if x["agora"] is not None]:
        comecou = [x["nome"] for x in sorted(a, key=lambda x: -x["agora"]) if x["agora"] >= 10 and (x["dia"] or 0) < VERTE]
        parou = [x["nome"] for x in a if x["agora"] < VERTE and (x["dia"] or 0) >= 10]
        if comecou or parou:
            q = horarias()["quando"].max()
            diz("Últimas 24 horas", f"Até {q.hour or 24}h de {(q - timedelta(minutes=1)):%d/%m}, " + "; ".join(p for p in (f"começaram a verter {_lista(comecou[:5])}" if comecou else "", f"pararam de verter {_lista(parou[:5])}" if parou else "") if p) + ".")
    q = d[d["tipo"] == "RCU"].pivot(index="quando", columns="id", values="volume")
    nome, util = {l["id"]: l["nome"] for l in tabela()}, {i: c.get("util") or 0 for i, c in cadastro().items()}
    if len(q) > 7:
        muda = (q.iloc[-1] - q.iloc[-8]).dropna()
        muda = muda[[i for i in muda.index if i in nome and util.get(i, 0) >= 1000]].sort_values()  # os grandes; nos pequenos, 10 pontos são a rotina do dia
        if len(muda) > 2:
            frase = lambda i: f"{nome[i]} ({pt(muda[i], 1, True)} ponto{'s' if abs(muda[i]) >= 2 else ''}, para {pt(q[i].iloc[-1], 1)}%)"
            sobe, desce = [i for i in muda.index[::-1][:3] if muda[i] >= 0.5], [i for i in muda.index[:3] if muda[i] <= -0.5]
            if sobe or desce:
                diz("Reservatórios em sete dias", f"Nos sete dias até {_dia(ate)}, entre os grandes, " + "; ".join(p for p in (f"subiram mais {_lista([frase(i) for i in sobe])}" if sobe else "", f"desceram mais {_lista([frase(i) for i in desce])}" if desce else "") if p) + ".")
    return saida


def resumo() -> dict:
    d, h, v = diarias(), horarias(), vertendo()
    lista, conta = [], {}
    for x in v:
        if (x["dia"] or 0) >= VERTE:
            conta[x["diagrama"]] = conta.get(x["diagrama"], 0) + 1
    for l in tabela():
        if not lista or lista[-1]["nome"] != l["diagrama"]:
            lista.append({"id": fatia(l["diagrama"]), "nome": l["diagrama"], "usinas": [], "vertendo": conta.get(fatia(l["diagrama"]), 0)})
        lista[-1]["usinas"].append([l["id"], l["nome"]])
    conhecidas = {l["id"] for l in tabela()}
    novas = d[~d["id"].isin(conhecidas) & d["tipo"].isin(["RCU", "FIO"])].drop_duplicates("id")
    return {"dia": d["quando"].max().date().isoformat(), "agora": h["quando"].max().isoformat() if h is not None else None, "diagramas": lista, "fatos": fatos(), "vertendo": v, "fora": sorted(novas["ons"])}


# ---------------------------------------------------------------- o mapa em três dimensões

@guardado
def _bacias() -> dict[str, str]:
    """A bacia de cada usina, pelo cadastro do ONS. Ele conta a usina Juruena no Teles Pires, que é outro rio: os dois só se juntam para formar o Tapajós."""
    with con() as c:
        do_ons = dict(c.execute(f"select trim(id_reservatorio), arg_max(trim(nom_bacia), din_instante) from {ler_parquet(brutos('hidro')[-2:])} where trim(nom_bacia) <> '' group by 1").fetchall())
    return {l["id"]: "JURUENA" if l["rio"] == "Juruena" else DENTRO_DE.get(b, b) for l in tabela() if (b := do_ons.get(l["id"]))}


def mapa() -> dict:
    """Cada usina no lugar dela, com o dia fechado e as últimas 24 horas. Só entra quem tem coordenada no cadastro do ONS. `guarda` é a energia que cabe no
    reservatório cheio, em MW médios por um mês, contando a que a água ainda gera nas usinas de baixo."""
    d, a, cad, bacias = diarias(), agora(), cadastro(), _bacias()
    ate = d["quando"].max()
    hoje = d[d["quando"] == ate].set_index("id")
    dia_ear, parte = painel._representa()
    cabe = series.ler("ear.subsistema").dropna(subset=["maximo"]).groupby("dim")["maximo"].last() if series.arquivo("ear.subsistema").exists() else {}
    saida, sem = [], []
    for l in tabela():
        i = l["id"]
        if i not in hoje.index:
            continue
        c = cad.get(i, {})
        if c.get("lat") is None:
            sem.append(l["nome"])
            continue
        q = hoje.loc[i]
        saida.append({"id": i, "nome": l["nome"], "lat": round(c["lat"], 4), "lon": round(c["lon"], 4), "tipo": TIPOS.get(q["tipo"], "fio"), "sub": q["sub"], "diagrama": fatia(l["diagrama"]), "grupo": l["diagrama"], "rio": l["rio"], "bacia": fatia(bacias.get(i, l["diagrama"])),
                      "jusante": l["jusante"], "desvio": l["desvio"], "util": _num(c["util"], 0), "maximo": _num(c["maximo"], 2), "minimo": _num(c["minimo"], 2), "produz": _num(c["produz"], 3), "turbinas": _num(c["turbinas"], 0),
                      **{k: _limpo(k, q[k]) for k in MEDIDAS if pd.notna(q[k])}, "parte": _num(parte_vertida(q), 0), "geracao": _num(q["geracao"], 0), "perdida": _num(q["perdida"], 0),
                      "ear": parte.get(q["ons"]), "guarda": _num(sum(p / 100 * cabe.get(s, 0) for s, p in parte.get(q["ons"], {}).items()) or None, 0), "agora": _da_vez(a, i) if a is not None and i in a.index else None, **({"conta": 1} if _da_conta(q.to_frame(ate).T).any() else {})})
    com, por = {x["id"] for x in saida}, {l["id"]: l for l in tabela()}
    # Primeiro as bacias com contorno, na ordem de sempre; depois as outras, em ordem alfabética.
    achadas = {bacias.get(x["id"], por[x["id"]]["diagrama"]) for x in saida}
    lista = [{"id": fatia(b), "nome": BACIAS[b][0], "contorno": True} for b in BACIAS if b in achadas] + sorted(({"id": fatia(b), "nome": nome_da_bacia(b)} for b in achadas if b not in BACIAS), key=lambda x: x["nome"])
    for x in saida:  # a ligação pula quem não tem lugar no mapa
        for k in ("jusante", "desvio"):
            while x[k] and x[k] not in com:
                x[k] = por[x[k]]["jusante"] or por[x[k]]["desvio"]
    return {"dia": ate.date().isoformat(), "agora": horarias()["quando"].max().isoformat() if a is not None else None, "dia_ear": dia_ear, "energia_ate": energia_ate(), "bacias": lista, "usinas": saida, "sem_lugar": sem}
