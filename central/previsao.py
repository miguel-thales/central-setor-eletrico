"""Previsões sazonais: das grades do monitor de teleconexões para a conta da mesa.

derivar() grava o que as séries leem: os índices e cada rodada de previsão. O monitor só mantém a rodada mais
nova; aqui elas ficam guardadas por mês, para mostrar o que mudou de uma para outra e, com o tempo, medir o acerto.
arquivar() as copia para referencias/previsoes/, que o robô do site guarda no repositório: nenhuma fonte as traz de volta.

resumo() monta a página: chuva por bacia mês a mês, o El Niño na escala do RONI e a ENA que combina com a chuva prevista.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd

from . import ajuste, chuva_mensal, config, grades
from .deposito import brutos, con, gravar_tabela, ler_json, ler_parquet, salvar_json
from .painel import CURTO, MESES, _dia, _lista, _maiuscula, _num, pt
from .series import SUBSISTEMAS, arquivo, ler, registro
from .similaridade import ANO0, ENA, PRIMEIRO_ANO, SEGUINTES, coluna, ena_seguinte, mensal, quadro

VERSAO = "5"           # mude ao alterar o que derivar() grava
ARQUIVO = config.RAIZ / "referencias" / "previsoes"
CONJUNTOS = {"nmme": "NMME", "europeus": "europeus"}
MODELOS = {"nmme": "NMME", "europeus": "Média dos europeus", "ecmwf": "ECMWF", "ukmo": "Met Office", "meteo_france": "Météo-France",
           "dwd": "DWD", "cmcc": "CMCC"}
OBSERVADOS = 3         # meses de chuva observada antes dos previstos
SECA = 30              # mm no mês: abaixo disso, % da média diz pouco
SINAL = 10             # % de desvio a partir do qual um conjunto aponta chuva acima ou abaixo da média
MINIMO_ANOS = 30


# ---------------------------------------------------------------- do pacote do monitor para bruto/

def _tropicos(g: grades.Grades) -> pd.Series:
    """Anomalia média do mar de 20°S a 20°N: o que a NOAA desconta na anomalia relativa."""
    return pd.Series(grades.caixa(g.mar, -20, 20), index=g.mar.meses)


def _tabela_indices(g: grades.Grades) -> pd.DataFrame:
    """Os índices do monitor e, com o final _rel, as regiões Niño sem a média dos trópicos."""
    v = {id: grades.indice(g, id) for id in g.indices["idx"]}
    v |= {f"{id}_rel": v[id] - _tropicos(g) for id in ("n12", "n3", "n34", "n4") if id in v}
    t = pd.concat([s.dropna().rename("valor").rename_axis("data").reset_index().assign(id=id) for id, s in v.items()])
    return t.assign(data=t["data"].dt.to_timestamp())[["data", "id", "valor"]]


def _tabela_previsao(g: grades.Grades, conjunto: str) -> pd.DataFrame:
    """Uma rodada: chuva em cada bacia, temperatura em cada cidade e Niño 3.4 em cada modelo, comum e relativo à média dos trópicos."""
    partes, chuva = [], g.previstos[conjunto, "prate"]
    for b in grades.BACIAS:
        partes.append(pd.DataFrame({"variavel": "chuva", "modelo": conjunto, "dim": b, "data": chuva.meses.to_timestamp(),
                                    "valor": chuva.media(grades.pesos_bacia(chuva, b)) * grades.dias(chuva.meses)}))
    if calor := g.previstos.get((conjunto, "tmp2m")):  # o Copernicus às vezes atrasa uma das variáveis
        cidades = [c.id for c in ajuste.cidades()]
        partes.append(pd.DataFrame({"variavel": "temperatura", "modelo": conjunto, "dim": np.tile(cidades, len(calor.meses)), "data": np.repeat(calor.meses.to_timestamp(), len(cidades)),
                                    "valor": grades.nas_cidades(calor, [(c.lat, c.lon) for c in ajuste.cidades()]).ravel()}))
    if conjunto == "nmme":
        f = g.indices["idx"]["n34"]["fc"]
        curvas = {"nmme": (f["start"], f["v"])}
    else:
        f = g.indices["c3s"]["idx"]["n34"]
        curvas = {"europeus": (f["start"], f["mean"]), **{m: (f["start"], v) for m, v in f["members"].items()}}
    for modelo, (inicio, valores) in curvas.items():
        v = pd.Series(valores, index=pd.period_range(inicio, periods=len(valores), freq="M"), dtype=float)
        mar = g.previstos[modelo, "tmpsfc"]
        tropicos = pd.Series(grades.caixa(mar, -20, 20, mar=g.oceano), index=mar.meses)
        for variavel, x in (("nino34", v), ("nino34_relativo", v - tropicos)):
            partes.append(pd.DataFrame({"variavel": variavel, "modelo": modelo, "dim": "Niño 3.4", "data": x.index.to_timestamp(), "valor": x.to_numpy()}))
    t = pd.concat(partes).dropna()
    return t.assign(rodada=pd.Timestamp(g.rodada(conjunto)), conjunto=conjunto)[["rodada", "conjunto", "modelo", "variavel", "dim", "data", "valor"]]


def _restaurar() -> None:
    """Traz do repositório as rodadas que faltam aqui."""
    for a in sorted(ARQUIVO.glob("*.csv")):
        if not (destino := config.BRUTO / "previsao" / f"{a.stem}.parquet").exists():
            gravar_tabela(pd.read_csv(a, sep=";", parse_dates=["rodada", "data"]), destino)


def arquivar() -> list[str]:
    """Copia para o repositório as rodadas novas ou refeitas, uma por arquivo. Devolve quais mudaram."""
    novas = []
    for a in brutos("previsao"):
        with con() as c:
            t = c.execute(f"select * replace (round(valor, 3) as valor) from {ler_parquet([a])} order by all").df()
        texto, destino = t.to_csv(sep=";", index=False, date_format="%Y-%m-%d", lineterminator="\n"), ARQUIVO / f"{a.stem}.csv"
        if not destino.exists() or destino.read_text("utf-8") != texto:
            ARQUIVO.mkdir(parents=True, exist_ok=True)
            destino.write_text(texto, "utf-8", newline="\n")
            novas.append(a.stem)
    return novas


def derivar(aviso=lambda _: None) -> dict[str, str]:
    """Refaz os arquivos que vêm das grades, se o pacote do monitor ou os contornos mudaram. Devolve os erros."""
    _restaurar()
    if not grades.arquivo().exists():
        return {}
    guarda = config.ESTADO / "derivados.json"
    agora = f"{VERSAO}:{grades.arquivo().stat().st_mtime_ns}:{grades.CONTORNOS.stat().st_mtime_ns}"
    if (ler_json(guarda) or {}).get("marca") == agora:
        return {}
    aviso("Índices e previsões do monitor")
    try:
        g = grades.abrir()
        for nome, t in {"monitor/indices": _tabela_indices(g), **{f"previsao/{c}_{g.rodada(c)}": _tabela_previsao(g, c) for c in CONJUNTOS if g.rodada(c)}}.items():
            gravar_tabela(t, config.BRUTO / f"{nome}.parquet")
    except Exception as e:  # como nas séries: um problema aqui não derruba o resto
        return {"monitor": f"{type(e).__name__}: {e}"[:300]}
    salvar_json(guarda, {"marca": agora})
    return {}


# ---------------------------------------------------------------- rodadas guardadas

def _rodadas() -> pd.DataFrame:
    if not (arquivos := brutos("previsao")):
        raise FileNotFoundError("Ainda sem previsões do monitor de teleconexões. Atualize a central para baixar.")
    with con() as c:
        t = c.execute(f"select * from {ler_parquet(arquivos)}").df()
    return t.assign(mes=t["data"].dt.to_period("M"), rodada=t["rodada"].dt.to_period("M"))


def _rodada(t: pd.DataFrame, conjunto: str, atras: int = 0) -> pd.DataFrame | None:
    """A rodada mais nova do conjunto ou, com `atras`, uma anterior."""
    t = t[t["conjunto"] == conjunto]
    rodadas = sorted(t["rodada"].unique(), reverse=True)
    return t[t["rodada"] == rodadas[atras]] if len(rodadas) > atras else None


# ---------------------------------------------------------------- El Niño na escala do RONI

def _escala(g: grades.Grades, roni: pd.Series) -> tuple[pd.Series, pd.Series, float, float]:
    """Como o RONI sai do Niño 3.4 menos a média dos trópicos: um fator por mês do ano, porque a NOAA iguala a variância à do ONI.

    Devolve o Niño 3.4 relativo por mês, os fatores, o erro médio da conta e a diferença no último RONI publicado.
    """
    relativo = grades.indice(g, "n34") - _tropicos(g)
    j = pd.concat([relativo.rolling(3, center=True).mean(), roni], axis=1, keys=["a", "b"]).dropna()
    fator = (j["a"] * j["b"]).groupby(j.index.month).sum() / (j["a"] ** 2).groupby(j.index.month).sum()
    erro = j["b"] - j["a"] * fator.reindex(j.index.month).to_numpy()
    return relativo, fator, float(erro.abs().mean()), float(erro.iloc[-1])


def _roni_previsto(previsto: pd.Series, relativo: pd.Series, fator: pd.Series, fim: pd.Period, folga: float) -> dict[str, float]:
    """A previsão do Niño 3.4 relativo, emendada no observado, em trimestre móvel.

    No fim de um episódio que cresce, o RONI anda abaixo desta conta; no começo do seguinte a diferença some, como em 1997 e 2015.
    Por isso a folga do último mês publicado se desfaz em três meses.
    """
    junto = pd.concat([relativo, previsto[previsto.index > relativo.index[-1]]]).rolling(3, center=True).mean().dropna()
    return {str(m): round(float(v * fator[m.month] + folga * max(0.0, 1 - (m - fim).n / 3)), 2) for m, v in junto.items() if m > fim}


def nino() -> dict | None:
    """Previsão do RONI por modelo. None enquanto faltar o monitor ou o RONI."""
    if not (g := grades.abrir()) or not brutos("previsao"):
        return None
    roni = ler("clima.roni", "Niño 3.4")["anomalia"].dropna()
    roni.index = roni.index.to_period("M")
    relativo, fator, erro, folga = _escala(g, roni)
    t, curvas = _rodadas(), {}
    for conjunto in CONJUNTOS:
        if (r := _rodada(t, conjunto)) is None:
            continue
        r = r[r["variavel"] == "nino34_relativo"]
        for modelo in r["modelo"].unique():
            v = r[r["modelo"] == modelo].set_index("mes")["valor"].sort_index()
            curvas[modelo] = {"nome": MODELOS.get(modelo, modelo), "rodada": str(r["rodada"].iloc[0]), "v": _roni_previsto(v, relativo, fator, roni.index[-1], folga)}
    return {"ate": str(roni.index[-1]), "erro": _num(erro), "curvas": curvas}


# ---------------------------------------------------------------- chuva por bacia

def trimestre_previsto(ref: pd.Timestamp) -> dict[str, dict[str, float]]:
    """Chuva prevista para os três meses depois do de `ref`, em % da média: conjunto -> bacia -> %. Conjunto que não cobre os três fica fora."""
    t, m = ler("chuva.prevista"), pd.Period(ref, "M")
    t = t[t.index.to_period("M").isin([m + k for k in range(1, SEGUINTES + 1)])]
    soma = t.groupby("dim")[[*CONJUNTOS, "normal"]].sum(min_count=SEGUINTES)
    return {c: {b: float(v) for b, v in (100 * soma[c] / soma["normal"]).dropna().items()} for c in CONJUNTOS if soma[c].notna().any()}


def _frase_da_chuva(previsto: dict[str, dict[str, float]], ref: pd.Timestamp) -> tuple[str, list[str]] | None:
    """Onde os dois conjuntos concordam que a chuva foge da média, e as bacias em que não concordam."""
    if len(previsto) < len(CONJUNTOS):
        return None
    com_dois = [b for b in grades.BACIAS if all(b in v for v in previsto.values())]
    lado = lambda s: sorted((b for b in com_dois if all(s * (v[b] - 100) >= SINAL for v in previsto.values())), key=lambda b: -s * sum(v[b] for v in previsto.values()))
    frase = lambda bs: _lista([f"{grades.BACIAS[b][0]} ({pt(previsto['nmme'][b])}% e {pt(previsto['europeus'][b])}%)" for b in bs])
    acima, abaixo = lado(1), lado(-1)
    partes = [f"{nome} da média em {frase(bs)}" for nome, bs in (("acima", acima), ("abaixo", abaixo)) if bs]
    periodo = f"{MESES[ref.month % 12]} a {MESES[(ref.month + SEGUINTES - 1) % 12]}"
    texto = f"De {periodo}, NMME e modelos europeus preveem chuva {'; '.join(partes)}." if partes else f"De {periodo}, NMME e modelos europeus não apontam juntos chuva fora da média em nenhuma bacia."
    return texto, [grades.BACIAS[b][0] for b in com_dois if b not in acima and b not in abaixo] if partes else []


def destaque(ref: pd.Timestamp) -> dict | None:
    """A linha da Mesa. None enquanto não houver previsão dos dois conjuntos."""
    if not arquivo("chuva.prevista").exists() or not (f := _frase_da_chuva(trimestre_previsto(ref), ref)):
        return None
    return {"tema": "Chuva em 3 meses", "texto": f"{f[0]} Primeiro o NMME, em % da média de 1991–2020; depois os europeus, em % da média de 1993–2016."}


def _versao() -> tuple:
    """Muda quando muda uma série que entra na conta da ENA."""
    return tuple(arquivo(id).stat().st_mtime_ns for id in (ENA, "ena.bacia", "chuva.bacia"))


@lru_cache(maxsize=2)
def _pesos_mlt(_marca: int) -> pd.DataFrame:
    """MLT da ENA de cada bacia por mês do ano, em MWmed: o peso da bacia na conta do subsistema."""
    m = ler("ena.bacia")
    m = m[m["dim"].isin(grades.BACIAS)]
    return m.groupby(["dim", m.index.month])["mlt"].last().unstack(0)


def _mlt(dim: str) -> pd.DataFrame:
    """Só as bacias do subsistema. SIN: todas."""
    return _pesos_mlt(arquivo("ena.bacia").stat().st_mtime_ns)[[b for b, (_, s) in grades.BACIAS.items() if dim in ("SIN", s)]]


def _chuva_do_subsistema(pct: pd.DataFrame, dim: str) -> pd.Series:
    """Chuva em % da média, das bacias do subsistema, cada uma com o peso da sua MLT no mês. `pct` tem um mês por linha."""
    mlt = _mlt(dim)
    v, pesos = pct[mlt.columns].to_numpy(), mlt.reindex(pct.index.month).to_numpy()
    return pd.Series(np.nansum(v * pesos, axis=1) / np.where(np.isfinite(v), pesos, 0).sum(axis=1), index=pct.index)


@lru_cache(maxsize=8)
def _relacao_com_ena(mes: int, ultimo: int, versao: tuple) -> dict[str, dict]:
    """Por subsistema: ENA dos três meses depois de `mes`, explicada pela ENA de `mes` e pela chuva daqueles três meses.

    Regressão linear entre os anos. O erro é o de prever cada ano com a conta feita sem ele, já com a chuva observada: a previsão
    de chuva também erra, então o erro de verdade é maior.
    """
    chuva = ler("chuva.bacia")
    pct = (100 * chuva["mm"] / chuva["normal"]).to_frame("v").assign(dim=chuva["dim"]).pivot(columns="dim", values="v")
    pct.index, saida = pct.index.to_period("M"), {}
    for dim in ("SIN", *SUBSISTEMAS):
        q = quadro(_chuva_do_subsistema(pct, dim), ultimo)
        meses = [(mes + k - 1) % 12 + 1 for k in range(1, SEGUINTES + 1)]
        mlt = _mlt(dim).sum(axis=1)
        tri = sum(coluna(q, mes, k) * mlt[m] for k, m in enumerate(meses, 1)) / sum(mlt[m] for m in meses)
        antes = coluna(quadro(mensal(registro()[ENA], dim, "pct"), ultimo), mes)
        depois = ena_seguinte(dim, ultimo, versao)[:, mes - 1]
        anos = np.arange(len(tri)) + ANO0
        vale = np.isfinite(tri) & np.isfinite(antes) & np.isfinite(depois) & (anos >= PRIMEIRO_ANO)
        if vale.sum() < MINIMO_ANOS:
            continue
        x, real = np.column_stack([np.ones(vale.sum()), antes[vale], tri[vale]]), depois[vale]
        b = np.linalg.lstsq(x, real, rcond=None)[0]
        # Erro deixando um ano de fora, pela matriz de projeção: é igual a refazer a conta uma vez por ano.
        fora = (real - x @ b) / (1 - np.einsum("ij,jk,ik->i", x, np.linalg.inv(x.T @ x), x))
        medianas = np.array([np.median(np.delete(real, i)) for i in range(len(real))])
        historia = pd.Series(depois, index=anos + (mes == 12)).dropna()  # todos os trimestres desde 1970, pelo ano em que começam
        extremo = lambda ano: {"valor": _num(historia[ano], 3), "ano": int(ano)}
        saida[dim] = {"b": b, "erro": float(np.abs(fora).mean()), "erro_mediana": float(np.abs(medianas - real).mean()),
                      "mediana": float(historia.median()), "anos": int(vale.sum()), "agora": float(antes[-1]),
                      "minimo": extremo(historia.idxmin()), "maximo": extremo(historia.idxmax())}
    return saida


def _ena_que_combina(previsto: dict[str, pd.DataFrame], ref: pd.Timestamp) -> dict[str, dict]:
    """A ENA do próximo trimestre se a chuva vier igual à prevista, com o erro da conta."""
    fim = pd.Period(ref, "M")
    meses, saida = pd.period_range(fim + 1, periods=SEGUINTES, freq="M"), {}
    for dim, r in _relacao_com_ena(ref.month, ref.year, _versao()).items():
        linha = {k: _num(r[k], 3) for k in ("erro", "erro_mediana", "mediana")} | {k: r[k] for k in ("anos", "minimo", "maximo")} | {"chuva": {}, "ena": {}}
        for conjunto, pct in previsto.items():
            if not set(meses) <= set(pct.index):
                continue
            mlt = _mlt(dim).sum(axis=1).reindex(meses.month).to_numpy()
            chuva = float((_chuva_do_subsistema(pct.loc[meses], dim).to_numpy() * mlt).sum() / mlt.sum())
            linha["chuva"][conjunto] = _num(chuva, 3)
            linha["ena"][conjunto] = _num(max(0.0, r["b"] @ [1, r["agora"], chuva]), 3)
        saida[dim] = linha
    return saida


def _fora_do_visto(ena: dict) -> str:
    """Aviso quando a conta passa do menor ou do maior valor da história: ali ela extrapola."""
    partes = []
    for d in SUBSISTEMAS:
        if d not in ena or not (v := [round(x) for x in ena[d]["ena"].values()]):
            continue
        baixo, alto = ena[d]["minimo"], ena[d]["maximo"]
        if min(v) < round(baixo["valor"]):
            partes.append(f"em {CURTO[d]} ficaria abaixo do menor valor desde {PRIMEIRO_ANO} ({pt(baixo['valor'])}%, em {baixo['ano']})")
        elif max(v) > round(alto["valor"]):
            partes.append(f"em {CURTO[d]} ficaria acima do maior valor desde {PRIMEIRO_ANO} ({pt(alto['valor'])}%, em {alto['ano']})")
    return f" {_maiuscula('; '.join(partes))}: ali a conta sai do que já foi visto e só a direção vale." if partes else ""


def _fatos(previsto: dict, ref: pd.Timestamp, curvas: dict | None, ena: dict, curto: dict | None) -> list[dict]:
    periodo, saida = f"{MESES[ref.month % 12]} a {MESES[(ref.month + SEGUINTES - 1) % 12]}", []
    unico = "NMME" if "nmme" in previsto else "Copernicus"  # quando só um conjunto cobre o trimestre
    if f := _frase_da_chuva(previsto, ref):
        saida.append({"tema": "Chuva", "texto": f[0] + (f" Sem sinal comum em {_lista(f[1])}." if f[1] else "")})
    elif previsto:
        saida.append({"tema": "Chuva", "texto": f"De {periodo}, só há previsão do {unico}. Sem o outro conjunto para comparar, a central não aponta sinal."})
    if ena:
        partes = [f"{CURTO[d]} {pt(min(v))}%" + (f" a {pt(max(v))}%" if round(max(v)) > round(min(v)) else "") + f" (erro típico de {pt(ena[d]['erro'])} pontos)"
                  for d in SUBSISTEMAS if d in ena and (v := list(ena[d]["ena"].values()))]
        if partes:
            saida.append({"tema": "ENA", "texto": f"Se {'essa chuva' if f else f'a chuva prevista pelo {unico}'} se confirmar, a ENA de {periodo} que combina com ela e com a ENA de agora fica em {'; '.join(partes)}, em % da MLT.{_fora_do_visto(ena)}"})
    if curvas:
        partes = []
        for id in CONJUNTOS:
            if v := (curvas["curvas"].get(id) or {}).get("v"):
                pico = max(v, key=lambda k: abs(v[k]))
                volta = next((k for k in sorted(v) if k > pico and abs(v[k]) < 0.5), None)
                partes.append(f"{'NMME' if id == 'nmme' else 'os europeus'}, {pt(v[pico], 1, True)} °C em {MESES[int(pico[5:]) - 1]}" + (
                    f" e de volta à faixa neutra em {MESES[int(volta[5:]) - 1]}" if volta else f", ainda em {pt(v[max(v)], 1, True)} °C em {MESES[int(max(v)[5:]) - 1]}, último mês previsto"))
        if partes:
            saida.append({"tema": "Previsão", "texto": f"Extremo do RONI previsto: {'; '.join(partes)}. Conversão da central, com erro típico de {pt(curvas['erro'], 2)} °C sem contar o da previsão."})
    if curto:
        a, j = curto["aao"], curto["mjo"]
        saida.append({"tema": "Duas semanas", "texto": f"Oscilação Antártica em {pt(a['obs'][-1], 1, True)} em {_dia(a['obs_dias'][-1])}; o GEFS leva a média de {_dia(a['dias'][0])} a {_dia(a['dias'][-1])} para "
                                                       f"{pt(float(np.mean(a['media'])), 1, True)}. MJO {'na fase ' + str(j['fase']) if j['ativa'] else 'fraca, sem fase definida'}, amplitude {pt(j['amp'][-1], 1)} em {_dia(j['dias'][-1])}."})
    return saida


def fase_mjo(x: float, y: float) -> int:
    """Fase de 1 a 8 no diagrama: 1 e 2 na África e no Índico, 8 de volta ao Atlântico."""
    return int(np.floor((np.degrees(np.arctan2(y, x)) + 180) / 45)) % 8 + 1


def _curto_prazo(g: grades.Grades) -> dict | None:
    """Próximas duas semanas: AAO pelo GEFS e os últimos 40 dias da MJO."""
    a, j = (g.indices.get("gefs") or {}).get("aao"), g.indices.get("mjo")
    if not a or not j or not a.get("fc_mean") or not j.get("dates"):
        return None
    n = 40
    x, y, amp = (j[k][-n:] for k in ("x", "y", "amp"))
    return {"aao": {"rodada": a["init"], "obs_dias": a["obs_dates"], "obs": a["obs"], "dias": a["fc_dates"], "media": a["fc_mean"], "p10": a["fc_p10"], "p90": a["fc_p90"]},
            "mjo": {"dias": j["dates"][-n:], "x": x, "y": y, "amp": amp, "fase": fase_mjo(x[-1], y[-1]), "ativa": amp[-1] >= 1}}


def resumo() -> dict:
    g = grades.abrir()
    if not g:
        raise FileNotFoundError("Ainda sem dados do monitor de teleconexões. Atualize a central para baixar.")
    t, ref = _rodadas(), ler(ENA, "SE").index[-1]
    observada = ler("chuva.bacia")
    observada = observada.assign(mes=observada.index.to_period("M"))
    ate = observada["mes"].max()
    atuais = {c: r for c in CONJUNTOS if (r := _rodada(t, c)) is not None}
    antes = {c: r for c in CONJUNTOS if (r := _rodada(t, c, 1)) is not None}
    fim = max(r["mes"].max() for r in atuais.values())
    eixo = pd.period_range(ate - OBSERVADOS + 1, fim, freq="M")
    mensal_ = chuva_mensal.abrir()
    normais = pd.DataFrame(grades.media_bacias(mensal_.normal)[eixo.month - 1] * grades.dias(eixo)[:, None], eixo, list(grades.BACIAS))
    chuva = lambda r: r[r["variavel"] == "chuva"].pivot(index="mes", columns="dim", values="valor")  # diferença para a média, em mm
    mm = {c: chuva(r) for c, r in atuais.items()}
    mm_antes = {c: chuva(r) for c, r in antes.items()}
    pct = {c: 100 * (1 + (v / normais.reindex(v.index)).clip(lower=-1)) for c, v in mm.items()}
    tri = pd.period_range(pd.Period(ref, "M") + 1, periods=SEGUINTES, freq="M")
    obs = observada.pivot(index="mes", columns="dim", values="mm").reindex(eixo)
    coluna_de = lambda v, b: [_num(x, 1) for x in v[b].reindex(eixo)]
    bacias, no_trimestre = [], trimestre_previsto(ref)
    for b, (nome, sub) in grades.BACIAS.items():
        bacias.append({"id": b, "nome": nome, "subsistema": sub, "normal": coluna_de(normais, b), "observado": coluna_de(obs, b),
                       "previsto": {c: coluna_de(v, b) for c, v in mm.items()}, "antes": {c: coluna_de(v, b) for c, v in mm_antes.items()},
                       "trimestre": {c: _num(v.get(b), 3) for c, v in no_trimestre.items()},
                       "trimestre_antes": {c: _num(100 * (1 + v[b].reindex(tri).sum(min_count=SEGUINTES) / normais[b].reindex(tri).sum()), 3) for c, v in mm_antes.items()}})
    curvas, ena, curto = nino(), _ena_que_combina(pct, ref), _curto_prazo(g)
    trimestre = [str(m) for m in tri]
    return {
        "gerado": g.indices["meta"]["generated"], "referencia": ref.date().isoformat(), "observada_ate": str(ate), "preliminares": list(mensal_.preliminares), "eixo": [str(m) for m in eixo], "trimestre": trimestre,
        "rodadas": {c: str(r["rodada"].iloc[0]) for c, r in atuais.items()}, "rodadas_antes": {c: str(r["rodada"].iloc[0]) for c, r in antes.items()},
        "seca": SECA, "bacias": bacias, "ena": ena, "nino": curvas, "curto": curto, "fatos": _fatos(no_trimestre, ref, curvas, ena, curto),
    }
