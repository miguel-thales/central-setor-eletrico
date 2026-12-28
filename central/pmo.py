"""O que o PMO projeta: CMO, PLD esperado e armazenamento na simulação final do NEWAVE, edição a edição.

O ONS publica a simulação resumida em média, mínimo, máximo e percentis de 5 em 5 dos cenários, por mês e subsistema. O CMO é saída do
modelo e não tem piso nem teto. O PLD esperado é conta da central: a média dos cenários depois de trazer cada um para dentro do piso e
do teto estrutural do ano. Não é curva forward nem previsão da central: é o que o modelo oficial enxerga com as premissas daquele mês. E o
modelo é mensal: não vê a forma do dia, que faz o PLD horário ficar no piso de manhã e subir à noite no mesmo mês.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .deposito import brutos, con, gravar_tabela, guardado, ler_json, ler_parquet, salvar_json
from .painel import CURTO, MESES, _lista, _num, pt
from .regulatorio import limites_pld
from .series import SUBSISTEMAS, arquivo, ler

VERSAO = "1"                                     # mude ao alterar o que derivar() grava
PERCENTIS = [f"p{k}" for k in range(0, 101, 5)]
ANTES, DEPOIS = 11, 12                           # meses da matriz de edições, contados da edição mais nova
FAIXAS = ((0, 0, "No próprio mês"), (1, 3, "1 a 3 meses antes"), (4, 6, "4 a 6 meses antes"), (7, 12, "7 a 12 meses antes"))
MUDOU = 5                                        # R$/MWh: diferença entre edições que vale comentar


# ---------------------------------------------------------------- as contas

def _acima(a: np.ndarray, b: np.ndarray, k: np.ndarray) -> np.ndarray:
    """Quanto um valor sorteado entre a e b passa de k, em média."""
    with np.errstate(invalid="ignore", divide="ignore"):
        no_meio = (b - k) ** 2 / (2 * (b - a))
    return np.where(b <= k, 0, np.where(a >= k, (a + b) / 2 - k, no_meio))


def pld_esperado(q: np.ndarray, media: np.ndarray, piso: np.ndarray, teto: np.ndarray) -> np.ndarray:
    """Média dos cenários de CMO, cada um limitado ao piso e ao teto. q: [caso, 21 percentis de 0 a 100].

    Até o 95º percentil, os cenários se distribuem por igual entre um percentil e o seguinte. Nos 5% de cima isso exageraria a cauda, porque
    o máximo é um cenário só: ali vale a média que falta para fechar com a do modelo."""
    a, b, l, t = q[:, :19], q[:, 1:20], piso[:, None], teto[:, None]
    faixas = l + _acima(a, b, l) - _acima(a, b, t)
    topo = np.clip((media - 0.05 * ((a + b) / 2).sum(axis=1)) / 0.05, q[:, 19], q[:, 20])
    return 0.05 * (faixas.sum(axis=1) + np.clip(topo, piso, teto))


def ate(q: np.ndarray, k: np.ndarray) -> np.ndarray:
    """% dos cenários que não passam de k."""
    saida = []
    for linha, x in zip(q, k):
        i = int((linha <= x).sum())  # percentis que não passam de k
        saida.append(0.0 if i == 0 else 100.0 if i == len(linha) else 5 * (i - 1 + (x - linha[i - 1]) / (linha[i] - linha[i - 1])))
    return np.array(saida)


def _limites(anos) -> dict[int, tuple[float, float]]:
    """ano -> piso e teto estrutural do PLD. Para os anos que a ANEEL ainda não fixou, vale o último."""
    tem = {l["ano"]: (l["minimo"], l["maximo_estrutural"]) for l in limites_pld()}
    return {a: tem[min(max(a, min(tem)), max(tem))] for a in anos}


def _tudo() -> pd.DataFrame:
    if not brutos("pmo"):
        raise FileNotFoundError("Ainda sem dados da simulação do PMO. Atualize a central para baixar.")
    with con() as c:
        t = c.execute(f"select * from {ler_parquet(brutos('pmo'))} order by pmo, dim, mes").df()
    t["mes"] = pd.PeriodIndex(t["mes"], freq="M")
    return t


def precos(t: pd.DataFrame) -> pd.DataFrame:
    """Um registro por edição, submercado e mês: CMO, PLD esperado e chance de o mês ficar no piso."""
    c = t[t["variavel"] == "CMO"].reset_index(drop=True)
    anos = c["mes"].dt.year
    lim = _limites(anos.unique())
    piso, teto = (np.array([lim[a][k] for a in anos]) for k in (0, 1))
    q = c[PERCENTIS].to_numpy(float)
    return c.assign(pld=pld_esperado(q, c["media"].to_numpy(float), piso, teto), no_piso=ate(q, piso), ano=anos)


def _realizado() -> pd.DataFrame:
    """[mês x submercado]: PLD médio."""
    if not arquivo("pld.diario").exists():
        return pd.DataFrame(columns=SUBSISTEMAS)
    d = pd.DataFrame({s: ler("pld.diario", s)["medio"] for s in SUBSISTEMAS})
    return d.groupby(d.index.to_period("M")).mean()


# ---------------------------------------------------------------- em palavras

def _nome(p: str) -> str:
    return f"{MESES[int(p[5:7]) - 1]} de {p[:4]}"


def _premissas(t: pd.DataFrame, edicoes: list[str], ano: int) -> list[dict]:
    """Do que a projeção de `ano` depende, na edição atual, na anterior e em três atrás. Só o SIN."""
    quais = [edicoes[-1], *edicoes[-2:-1], *edicoes[-4:-3]]
    g = t[(t["dim"] == "SIN") & (t["mes"].dt.year == ano)].pivot_table(index=["pmo", "mes"], columns="variavel", values="media")
    meses = lambda a, b: [pd.Period(year=ano, month=m, freq="M") for m in range(a, b + 1)]

    def valor(p: str, soma: tuple[str, ...], quando: list) -> float | None:
        if p not in g.index.get_level_values(0) or not set(quando) <= set(g.loc[p].index):
            return None
        return float(g.loc[p].loc[quando, list(soma)].sum(axis=1).mean())

    linhas = [("EAR no começo do ano", "%", 1, ("EARPI",), meses(1, 1)), ("ENA de janeiro a abril", "MWmed", 0, ("ENAA",), meses(1, 4)), ("ENA de maio a novembro", "MWmed", 0, ("ENAA",), meses(5, 11)),
              ("Carga total", "MWmed", 0, ("MERL", "GUNS"), meses(1, 12)), ("Usinas não simuladas (eólica, solar, biomassa e PCH)", "MWmed", 0, ("GUNS",), meses(1, 12)), ("Geração térmica", "MWmed", 0, ("GTER",), meses(1, 12))]
    return [{"nome": nome, "unidade": un, "casas": casas, "valores": {p: _num(valor(p, soma, quando), casas) for p in quais}} for nome, un, casas, soma, quando in linhas]


def _porque(premissas: list[dict], a: str, b: str) -> str:
    """As premissas que mudaram de `b` para `a`, a maior diferença primeiro."""
    mudou = []
    for p in premissas:
        x, y = p["valores"].get(a), p["valores"].get(b)
        if x is None or not y:
            continue
        nome = p["nome"].split(" (")[0]
        nome = nome if nome.startswith(("EAR", "ENA")) else nome[0].lower() + nome[1:]
        dif = x - y if p["unidade"] == "%" else 100 * (x / y - 1)
        if abs(round(dif, 1)) >= 1:
            mudou.append((abs(dif), f"{nome} {pt(dif, 1, True)}{' p.p.' if p['unidade'] == '%' else '%'}"))
    return _lista([m for _, m in sorted(mudou, reverse=True)[:4]]) if mudou else ""


def _erros(p: pd.DataFrame, real: pd.DataFrame) -> list[dict]:
    """A projeção para o SE/CO contra o PLD que veio, só em meses fechados, conforme a antecedência."""
    fechados = real.index[:-1] if len(real) else []  # o último mês ainda corre
    v = p[(p["dim"] == "SE") & p["mes"].isin(fechados)].copy()
    if v.empty:
        return []
    v["real"] = [real.at[m, "SE"] for m in v["mes"]]
    v["antes"] = [(m - pd.Period(e, "M")).n for m, e in zip(v["mes"], v["pmo"])]
    lim = _limites(v["ano"].unique())
    dentro = lambda col: np.clip(v[col], [lim[a][0] for a in v["ano"]], [lim[a][1] for a in v["ano"]])
    v["acima"], v["erro"] = v["real"] > dentro("p90") + 0.01, v["pld"] - v["real"]
    saida = []
    for a, b, nome in FAIXAS:
        x = v[v["antes"].between(a, b)]
        if len(x) >= 3:
            saida.append({"nome": nome, "casos": len(x), "erro": _num(x["erro"].abs().mean(), 0), "vies": _num(x["erro"].mean(), 0), "acima": _num(100 * x["acima"].mean(), 0)})
    return saida


# ---------------------------------------------------------------- a página

def _ear(t: pd.DataFrame, atual: str, anterior: str | None) -> dict:
    """EAR do SIN no fim de cada mês: o que aconteceu nos últimos 12 meses e o que a edição projeta para os próximos 24."""
    e = t[(t["dim"] == "SIN") & (t["variavel"] == "EARPF")]
    a = e[e["pmo"] == atual].set_index("mes")
    eixo = pd.period_range(pd.Period(atual, "M") - 12, pd.Period(atual, "M") + 24, freq="M")
    obs = ler("ear.subsistema", "SIN")["pct"].dropna() if arquivo("ear.subsistema").exists() else pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    obs = obs.groupby(obs.index.to_period("M")).last()
    antes = e[e["pmo"] == anterior].set_index("mes")["media"] if anterior else pd.Series(dtype=float)
    col = lambda s: [_num(x, 1) for x in s.reindex(eixo)]
    return {"meses": [str(m) for m in eixo], "observado": col(obs), "media": col(a["media"]), "p10": col(a["p10"]), "p90": col(a["p90"]), "anterior": col(antes)}


@guardado
def resumo() -> dict:
    t = _tudo()
    p, real = precos(t), _realizado()
    edicoes = sorted(p["pmo"].unique())
    atual, anterior = edicoes[-1], edicoes[-2] if len(edicoes) > 1 else None
    inicio = pd.Period(atual, "M")
    a, eixo = p[p["pmo"] == atual], [m for m in sorted(p["mes"].unique()) if inicio <= m <= inicio + 24]
    quadro = {}
    for s in SUBSISTEMAS:
        x = a[a["dim"] == s].set_index("mes").reindex(eixo)
        ant = p[(p["pmo"] == anterior) & (p["dim"] == s)].set_index("mes")["pld"].reindex(eixo)
        quadro[s] = {"cmo": [_num(v, 1) for v in x["media"]], **{k: [_num(v, 1) for v in x[k]] for k in ("p10", "p25", "p50", "p75", "p90")}, "pld": [_num(v, 1) for v in x["pld"]],
                     "no_piso": [_num(v, 0) for v in x["no_piso"]], "anterior": [_num(v, 1) for v in ant]}
    # A média de cada ano usa, em todas as edições, os meses que a mais nova cobre: assim se compara a mesma coisa.
    cobre = a[a["dim"] == "SE"].groupby("ano")["mes"].apply(set).to_dict()
    anos = {s: [{"edicao": e, **{str(ano): _num(x["pld"].mean(), 0) if set(x["mes"]) >= cobre[ano] else None
                                 for ano in cobre for x in [q[(q["ano"] == ano) & q["mes"].isin(cobre[ano])]]}} for e in edicoes for q in [p[(p["pmo"] == e) & (p["dim"] == s)]]] for s in SUBSISTEMAS}
    alvo = pd.period_range(inicio - ANTES, inicio + DEPOIS, freq="M")
    matriz = {s: [[_num(v, 0) for v in p[(p["pmo"] == e) & (p["dim"] == s)].set_index("mes")["pld"].reindex(alvo)] for e in edicoes] for s in SUBSISTEMAS}
    seguinte, lim = inicio.year + (inicio.month > 1), _limites(sorted(cobre))  # o primeiro ano que a edição cobre inteiro: na de janeiro, o próprio ano
    fixados = {l["ano"] for l in limites_pld()}
    premissas = _premissas(t, edicoes, seguinte)
    saida = {
        "edicao": atual, "anterior": anterior, "edicoes": edicoes, "meses": [str(m) for m in eixo], "limites": {str(k): list(v) for k, v in lim.items()}, "repetidos": [k for k in lim if k not in fixados],
        "quadro": quadro, "anos": anos, "resto": inicio.year if inicio.month > 1 else None,
        "matriz": {"meses": [str(m) for m in alvo], "valores": matriz, "realizado": {s: [_num(v, 0) for v in real[s].reindex(alvo)] for s in SUBSISTEMAS} if len(real) else None, "corrente": str(real.index[-1]) if len(real) else None},
        "seguinte": seguinte, "premissas": premissas, "ear": _ear(t, atual, anterior), "erro": _erros(p, real),
    }
    return saida | {"fatos": _fatos(saida)}


def _fatos(r: dict) -> list[dict]:
    y, lim, mes = r["seguinte"], r["limites"][str(r["seguinte"])], int(r["edicao"][5:7])
    linha = lambda s, e: next(x for x in r["anos"][s] if x["edicao"] == e)
    no_ano = lambda s, e: linha(s, e).get(str(y))
    # De fevereiro a novembro, o que falta do ano corrente vem antes do ano seguinte. Em dezembro só falta um mês, que o PLD do dia já conta.
    anos = [r["resto"], y] if r["resto"] and mes < 12 else [y]
    valores = lambda s, e: [linha(s, e).get(str(a)) for a in anos]
    v, antes = {s: valores(s, r["edicao"]) for s in SUBSISTEMAS}, valores("SE", r["anterior"]) if r["anterior"] else [None]
    longe = lambda a, b: any(abs(p - q) >= 1 for p, q in zip(a, b))
    reais = lambda l: " e ".join(f"R$ {pt(x)}" for x in l)
    outros = [f"{CURTO[s]} ({reais(v[s])})" for s in SUBSISTEMAS[1:] if longe(v[s], v["SE"])]
    texto = f"Na simulação do PMO de {_nome(r['edicao'])}, o PLD esperado " + (
        f"de {y} em SE/CO é R$ {pt(v['SE'][0])}/MWh" if len(anos) == 1 else f"em SE/CO é R$ {pt(v['SE'][0])}/MWh de {MESES[mes - 1]} a dezembro e R$ {pt(v['SE'][1])}/MWh em {y}") + f", com o piso em R$ {pt(lim[0], 2)}"
    if None not in antes:
        texto += f"; na edição anterior {'era' if len(anos) == 1 else 'eram'} {reais(antes)}" if longe(v["SE"], antes) else "; não mudou desde a edição anterior"
    saida = [{"tema": "PLD esperado" if len(anos) > 1 else f"PLD esperado de {y}", "texto": texto + (f". Os outros submercados: {_lista(outros)}." if outros else ". Os quatro submercados estão no mesmo preço.")}]
    tres = r["edicoes"][-4] if len(r["edicoes"]) > 3 else None
    for ref, quando in ((r["anterior"], "desde a edição anterior"), (tres, f"desde a de {_nome(tres)}" if tres else "")):
        porque = _porque(r["premissas"], r["edicao"], ref) if ref else ""
        if ref and no_ano("SE", ref) is not None and abs(no_ano("SE", r["edicao"]) - no_ano("SE", ref)) >= MUDOU:
            premissas = f"Nas premissas de {y}: {porque.removesuffix('.')}." if porque else "As premissas de carga, ENA e armazenamento mudaram menos de 1%."  # “p.p.” já termina em ponto
            saida.append({"tema": f"O que mudou desde {MESES[int(ref[5:7]) - 1]}", "texto": f"PLD esperado de {y} {pt(no_ano('SE', r['edicao']) - no_ano('SE', ref), 0, True)} R$/MWh {quando}. {premissas}"})
    q = r["quadro"]["SE"]
    preso = [m for m, x in zip(r["meses"], q["no_piso"]) if x >= 90 and int(m[:4]) <= y]
    if preso:
        faixa = f"{_nome(preso[0])} a {_nome(preso[-1])}" if len(preso) > 1 else _nome(preso[0])
        seguidos = pd.period_range(preso[0], preso[-1], freq="M")
        saida.append({"tema": "Chance de piso", "texto": f"De {faixa}, {'em todos os meses' if len(seguidos) == len(preso) else f'em {len(preso)} dos {len(seguidos)} meses'}, ao menos 90% dos cenários têm CMO médio até o piso em SE/CO."})
    k = max((i for i, m in enumerate(r["meses"]) if int(m[:4]) <= y), key=lambda i: q["pld"][i])
    saida.append({"tema": "Mês mais caro", "texto": f"Até o fim de {y}, o maior PLD esperado em SE/CO é o de {_nome(r['meses'][k])}, R$ {pt(q['pld'][k])}. Um em cada dez cenários passa de R$ {pt(q['p90'][k])} de CMO nesse mês; metade fica até R$ {pt(q['p50'][k])}."})
    return saida


def destaque() -> dict | None:
    """A linha da Mesa."""
    try:
        return {"tema": "Projeção do PMO", "texto": resumo()["fatos"][0]["texto"]}
    except FileNotFoundError:
        return None


def derivar(aviso=lambda _: None) -> dict[str, str]:
    """Para as séries: o PLD esperado de cada edição, na média do resto do ano dela e dos dois anos seguintes."""
    if not brutos("pmo"):
        return {}
    guarda = config.ESTADO / "pmo.json"
    agora = f"{VERSAO}:{[(a.name, a.stat().st_mtime_ns) for a in brutos('pmo')]}:{limites_pld()}"
    if ler_json(guarda) == agora:
        return {}
    aviso("PLD esperado de cada PMO")
    try:
        p = precos(_tudo())
        p["k"] = p["ano"] - p["pmo"].str[:4].astype(int)
        g = p[p["k"] <= 2].pivot_table(index=["pmo", "dim"], columns="k", values="pld", aggfunc="mean").reindex(columns=[0, 1, 2]).rename(columns={0: "corrente", 1: "seguinte", 2: "segundo"}).reset_index()
        g.insert(0, "data", pd.PeriodIndex(g.pop("pmo"), freq="M").to_timestamp())
        gravar_tabela(g, config.BRUTO / "pmo_esperado" / "atual.parquet")
    except Exception as e:  # como nas séries: um problema aqui não derruba o resto
        return {"pmo.pld": f"{type(e).__name__}: {e}"[:300]}
    salvar_json(guarda, agora)
    return {}
