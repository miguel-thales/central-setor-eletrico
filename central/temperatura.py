"""Temperatura: 15 dias à frente e os próximos meses, nas cidades que a previsão de carga do DESSEM usa e nas 20 mais populosas.

As cidades e os pesos vêm do PrevCargaDESSEM 3.0, que ONS e CCEE aprovaram para o PMO de fevereiro de 2027. Ele prevê a carga de 24 áreas,
cada uma com a temperatura de um aeroporto; São Paulo é 60% Presidente Prudente, 30% Campinas e 10% Guarulhos. Como o modelo soma as
cargas das áreas, a média de cada subsistema pesa cada área pela carga dela. A versão em uso trabalha com uma temperatura só por
subsistema; os pesos dela para o SE/CO entram como uma linha à parte. De onde sai cada número está no README.

O que o modelo prevê passa pela conta de cada cidade (ajuste.py). Só entram as rodadas das 00Z.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd

from . import ajuste, config, grades, medias
from .ajuste import EM_USO, MEDIDAS, SUBS
from .deposito import con, gravar_tabela, ler_json, ler_parquet, salvar_json
from .fontes import temperatura as fonte
from .fontes.temperatura import DIAS, guardadas
from .painel import CURTO, _dia, _lista, _num, pt

VERSAO = "2"                      # mude ao alterar o que derivar() grava
HISTORIA = config.RAIZ / "referencias" / "temperatura_medida.parquet"  # por dia e estação, de 2021 a dezembro de 2026
MENSAL = config.RAIZ / "referencias" / "temperatura"  # daí em diante, um arquivo por mês: o serviço da NOAA só guarda 15 dias
NOMES = {"gefs": "GEFS", "ecmwf": "ECMWF"}
BASE = "2021 a 2026"              # anos da média da época
PASSADOS = 7                      # dias medidos antes dos previstos
HORAS = 20                        # boletins para o dia de uma cidade valer
COBRE = 0.8                       # parte do peso do subsistema que precisa ter dado
SINAL, MUDOU = 1.0, 0.5           # °C: desvio que os dois modelos precisam apontar juntos, e diferença entre rodadas que vale comentar
VELHA = 3                         # dias: previsão mais velha que isso não vai para a Mesa
_BRASILIA = pd.Timedelta(hours=3)


def locais() -> list[str]:
    """Subsistemas, SE/CO com os pesos em uso e cidades, na ordem das matrizes."""
    return [*SUBS, EM_USO, *(c.id for c in ajuste.cidades())]


def _pesos() -> np.ndarray:
    """[subsistema, cidade]"""
    ids = [c.id for c in ajuste.cidades()]
    return np.array([[ajuste.pesos(d).get(i, 0) for i in ids] for d in (*SUBS, EM_USO)])


def _com_subsistemas(v: np.ndarray) -> np.ndarray:
    """[..., cidade] em [..., local]."""
    return np.concatenate([v @ _pesos().T, v], axis=-1)


# ---------------------------------------------------------------- o que se mediu

def _marca_da_historia() -> tuple:
    return tuple((str(a), a.stat().st_mtime_ns) for a in (HISTORIA, *sorted(MENSAL.glob("????-??.csv"))) if a.exists())


@lru_cache(maxsize=2)
def _historia(marca: tuple) -> pd.DataFrame:
    """[dia, estação]: o que acompanha a central."""
    partes = [pd.DataFrame({"dia": pd.Series(dtype="datetime64[us]"), "estacao": pd.Series(dtype=str), **{m: pd.Series(dtype=float) for m in MEDIDAS}})]
    for nome, _ in marca:
        if nome.endswith(".csv"):
            partes.append(pd.read_csv(nome, sep=";", parse_dates=["dia"]))
        else:
            with con() as c:
                partes.append(c.execute(f"select cast(dia as timestamp) dia, estacao, media, max, min from {ler_parquet([nome])}").df())
    return pd.concat([p for p in partes if len(p)] or partes, ignore_index=True).drop_duplicates(["dia", "estacao"], keep="last").set_index(["dia", "estacao"])[list(MEDIDAS)].astype(float)


def _dos_boletins() -> pd.DataFrame:
    """[dia, estação]: dias inteiros nos boletins que a central baixou."""
    h = fonte.horas()
    hora = h["hora"] - _BRASILIA
    g = h.assign(dia=hora.dt.normalize(), h=hora.dt.hour).groupby(["dia", "estacao"]).agg(media=("t", "mean"), max=("t", "max"), min=("t", "min"), n=("t", "size"), ate=("h", "max"))
    return g.loc[(g["n"] >= HORAS) & (g["ate"] >= 22), list(MEDIDAS)]  # o dia de hoje só entra depois de acabar


def por_estacao() -> pd.DataFrame:
    """[dia, estação]: a série que acompanha a central e os boletins que ela baixou."""
    antes, g = _historia(_marca_da_historia()), _dos_boletins()
    if g.empty or antes.empty:
        return antes if g.empty else g
    return pd.concat([antes[~antes.index.isin(g.index)], g]).sort_index()


def arquivar(hoje: date | None = None) -> list[str]:
    """Guarda no repositório os meses que já fecharam, um arquivo por mês. Devolve quais entraram."""
    g, tem, novos = _dos_boletins().reset_index(), _historia(_marca_da_historia()), []
    fechado = pd.Timestamp((hoje or date.today()) - timedelta(days=1)).replace(day=1)  # no dia 1º ainda chega boletim da véspera
    g = g[g["dia"] < fechado]
    for mes, q in g.groupby(g["dia"].dt.strftime("%Y-%m")):
        destino, q = MENSAL / f"{mes}.csv", q[~q.set_index(["dia", "estacao"]).index.isin(tem.index)]
        if destino.exists() or q.empty:
            continue
        MENSAL.mkdir(parents=True, exist_ok=True)
        destino.write_text(q.assign(media=q["media"].round(1)).sort_values(["dia", "estacao"]).to_csv(sep=";", index=False, date_format="%Y-%m-%d", lineterminator="\n"), "utf-8", newline="\n")
        novos.append(f"temperatura de {mes}")
    return novos


def medida(desde: str | None = None) -> dict[str, pd.DataFrame]:
    """medida -> [dia x local], em dias inteiros de Brasília. O subsistema sem uma cidade usa o peso das outras, se elas somam 80%."""
    g = por_estacao()
    if desde:
        g = g[g.index.get_level_values("dia") >= pd.Timestamp(desde)]
    p, saida = _pesos(), {}
    for m in MEDIDAS:
        q = g[m].unstack("estacao")
        v = np.column_stack([q[c.estacao or c.id] if (c.estacao or c.id) in q else np.full(len(q), np.nan) for c in ajuste.cidades()]) if len(q) else np.empty((0, len(ajuste.cidades())))
        tem = np.isfinite(v)
        parte = tem @ p.T
        with np.errstate(invalid="ignore", divide="ignore"):
            subs = np.where(parte >= COBRE, np.where(tem, v, 0) @ p.T / parte, np.nan)
        saida[m] = pd.DataFrame(np.concatenate([subs, v], axis=1), index=q.index, columns=locais())
    return saida


# ---------------------------------------------------------------- o que se prevê

@dataclass(frozen=True)
class Rodada:
    modelo: str
    data: date
    dias: pd.DatetimeIndex
    v: np.ndarray                # [medida, dia, local]
    faixa: np.ndarray | None     # [10% e 90%, dia, local] da média do dia, só com os cenários do ECMWF


def _npz(modelo: str, r: date) -> dict[str, np.ndarray]:
    with np.load(fonte.pasta(modelo) / f"{r}.npz") as z:
        return {k: z[k] for k in z.files}


def abrir(modelo: str, r: date) -> Rodada:
    z, dias = _npz(modelo, r), pd.date_range(r, periods=DIAS)
    if modelo == "gefs":
        lat, lon = ajuste.celulas("gefs")
        g = grades.DIARIA
        k = np.rint((lat - g[0]) / g[1]).astype(int) * g[5] + np.rint((lon - g[3]) / g[4]).astype(int)
        return Rodada(modelo, r, dias, _com_subsistemas(ajuste.nas_cidades("gefs", z["max"][:, k].astype(float), z["min"][:, k].astype(float), dias)), None)
    c = z["cidades"].astype(float)  # [dia, máxima e mínima, cenário, cidade]
    y = _com_subsistemas(ajuste.nas_cidades("ecmwf", np.moveaxis(c[:, 0], 0, 1), np.moveaxis(c[:, 1], 0, 1), dias))  # [medida, cenário, dia, local]
    return Rodada(modelo, r, dias, y.mean(axis=1), np.percentile(y[0], [10, 90], axis=0))


class _Situacao:
    """As rodadas de cada modelo, da mais nova para a mais velha."""

    def __init__(self):
        self.rodadas = {m: [abrir(m, r) for r in reversed(guardadas(m)[-2:])] for m in NOMES if guardadas(m)}
        if not self.rodadas:
            raise FileNotFoundError("Ainda sem dados da previsão de temperatura. Atualize a central para baixar.")
        self.rodada = max(r[0].data for r in self.rodadas.values())
        for m in [m for m, r in self.rodadas.items() if r[0].data < self.rodada - timedelta(days=1)]:
            del self.rodadas[m]  # comparar rodadas de dias distantes engana
        fins = [0, *(n for n in range(1, DIAS + 1) if n == DIAS or (self.rodada + timedelta(days=n - 1)).weekday() == 4)]
        self.semanas = [(pd.Timestamp(self.rodada) + pd.Timedelta(days=a), pd.Timestamp(self.rodada) + pd.Timedelta(days=b - 1)) for a, b in zip(fins, fins[1:])]
        self.principal = next((i for i, (a, b) in enumerate(self.semanas) if (b - a).days == 6), 0)

    def desvio(self, r: Rodada, semana: tuple) -> dict[str, float] | None:
        """subsistema -> °C em relação à média da época, na semana inteira, já com a casa que vai para a tela. None se a rodada não a cobre."""
        q = (r.dias >= semana[0]) & (r.dias <= semana[1])
        if q.sum() != (semana[1] - semana[0]).days + 1:
            return None
        epoca = _com_subsistemas(ajuste.normal(r.dias[q]))[0]
        d = (r.v[0][q] - epoca).mean(axis=0)
        return {s: round(float(x), 1) for s, x in zip((*SUBS, EM_USO), d)}


# ---------------------------------------------------------------- em palavras

def _periodo(semana: tuple) -> str:
    return " a ".join(_dia(d.date().isoformat()) for d in semana)


def _frase(s: _Situacao, i: int) -> str | None:
    d = {m: x for m, r in s.rodadas.items() if (x := s.desvio(r[0], s.semanas[i]))}
    if not d:
        return None
    inteira = (s.semanas[i][1] - s.semanas[i][0]).days == 6
    quem = "GEFS e ECMWF preveem" if len(d) == 2 else f"o {NOMES[next(iter(d))]} prevê"
    lado = lambda q: [x for x in SUBS[1:] if all(q * v[x] >= SINAL for v in d.values())]
    cita = lambda quais: _lista([f"{CURTO[x]} ({' e '.join(pt(v[x], 1, True) for v in d.values())} °C)" for x in quais])
    acima, abaixo = lado(1), lado(-1)
    partes = [f"{nome} da média em {cita(q)}" for nome, q in (("acima", acima), ("abaixo", abaixo)) if q]
    resto = [CURTO[x] for x in SUBS[1:] if x not in acima + abaixo]
    quando = f"Na semana operativa de {_periodo(s.semanas[i])}" if inteira else f"De {_periodo(s.semanas[i])}"
    if not partes:
        return f"{quando}, {quem} temperatura perto da média nos quatro subsistemas."
    fim = f". {'Sem sinal comum' if len(d) == 2 else 'Perto da média'} em {_lista(resto)}." if resto else "."
    return f"{quando}, {quem} temperatura {' e '.join(partes)}{fim}"


def _mudanca(s: _Situacao) -> str | None:
    partes = []
    for m, r in s.rodadas.items():
        if len(r) < 2 or not (a := s.desvio(r[0], s.semanas[s.principal])) or not (b := s.desvio(r[1], s.semanas[s.principal])):
            continue
        dif = {x: v for x in SUBS[1:] if abs(v := round(a[x] - b[x], 1)) >= MUDOU}
        texto = _lista([f"{CURTO[x]} {pt(v, 1, True)} °C" for x, v in dif.items()]) if dif else f"menos de {pt(MUDOU, 1)} °C de diferença nos quatro subsistemas"
        partes.append(f"{NOMES[m]}, desde a rodada de {_dia(r[1].data.isoformat())}: {texto}.")
    return f"Para {_periodo(s.semanas[s.principal])}. {' '.join(partes)}" if partes else None


def destaque() -> dict | None:
    """A linha da Mesa. None enquanto não houver previsão, ou se a que há já ficou velha."""
    try:
        s = _Situacao()
    except FileNotFoundError:
        return None
    if date.today() - s.rodada > timedelta(days=VELHA) or not (texto := _frase(s, s.principal)):
        return None
    return {"tema": "Temperatura", "texto": texto}


def do_painel() -> dict | None:
    """Para o quadro da Mesa: a temperatura do SE/CO no último dia medido, a da época, a evolução e a semana operativa que vem."""
    med = medida(f"{date.today() - timedelta(days=90)}")["media"]["SE"].dropna()
    if not len(med):
        return None
    k = locais().index("SE")
    saida = {"data": med.index[-1].date().isoformat(), "media": _num(med.iloc[-1], 1), "normal": _num(_com_subsistemas(ajuste.normal(med.index[-1:]))[0, 0, k], 1), "tendencia": [_num(v, 1) for v in med.iloc[-60:]]}
    try:
        s = _Situacao()
    except FileNotFoundError:
        return saida
    semana = s.semanas[s.principal]
    if date.today() - s.rodada <= timedelta(days=VELHA):
        saida["semana"] = {"periodo": _periodo(semana), "desvio": {NOMES[m]: _num(d["SE"], 1) for m, r in s.rodadas.items() if (d := s.desvio(r[0], semana))}}
    return saida


# ---------------------------------------------------------------- a página de 15 dias

def _lista_de_locais() -> list[dict]:
    dentro = {s: ajuste.pesos(s) for s in SUBS[1:]}
    return [{"id": c.id, "nome": c.nome, "uf": c.uf, "subsistema": c.subsistema, "area": c.area, "peso_area": c.peso_area, "peso": _num(100 * dentro[c.subsistema].get(c.id, 0), 1),
             "peso_uso": _num(100 * ajuste.pesos(EM_USO).get(c.id, 0), 1), "estacao": c.estacao, "populacao": c.populacao, "posicao": c.posicao} for c in ajuste.cidades()]


def resumo() -> dict:
    s = _Situacao()
    dias = pd.date_range(pd.Timestamp(s.rodada) - pd.Timedelta(days=PASSADOS), periods=PASSADOS + DIAS)
    nomes, med = locais(), medida((dias[0] - pd.Timedelta(days=30)).date().isoformat())
    coluna = lambda v: [_num(x, 1) for x in v]

    def por_local(quadros: dict[str, np.ndarray]) -> dict:
        """medida -> [dia, local] em local -> medida -> lista."""
        return {l: {m: coluna(v[:, k]) for m, v in quadros.items()} for k, l in enumerate(nomes)}

    def no_eixo(r: Rodada, v: np.ndarray) -> np.ndarray:
        return pd.DataFrame(v, index=r.dias).reindex(dias).to_numpy()

    previsto = {m: por_local({x: no_eixo(r[0], r[0].v[i]) for i, x in enumerate(MEDIDAS)} | ({"p10": no_eixo(r[0], r[0].faixa[0]), "p90": no_eixo(r[0], r[0].faixa[1])} if r[0].faixa is not None else {}))
                for m, r in s.rodadas.items()}
    antes = {m: por_local({x: no_eixo(r[1], r[1].v[i]) for i, x in enumerate(MEDIDAS)}) for m, r in s.rodadas.items() if len(r) > 1}
    epoca = _com_subsistemas(ajuste.normal(dias))
    tem = med["media"]["SIN"].dropna().index  # o último dia com quase todas as cidades
    return {
        "rodada": s.rodada.isoformat(), "rodadas": {m: [x.data.isoformat() for x in r] for m, r in s.rodadas.items()}, "base": BASE, "dias": [d.date().isoformat() for d in dias],
        "medido_ate": tem.max().date().isoformat() if len(tem) else None, "locais": _lista_de_locais(), "medido": por_local({m: v.reindex(dias).to_numpy() for m, v in med.items()}),
        "normal": por_local({m: epoca[i] for i, m in enumerate(MEDIDAS)}), "previsto": previsto, "antes": antes, "principal": s.principal,
        "semanas": [{"inicio": a.date().isoformat(), "fim": b.date().isoformat(), "dias": (b - a).days + 1, "desvio": {m: s.desvio(r[0], (a, b)) for m, r in s.rodadas.items()}} for a, b in s.semanas],
        "erro": {n: coluna(l) for n, l in zip(SUBS, ajuste.abrir()["erro"])},
        "fatos": [{"tema": _periodo(w), "texto": t} for i, w in enumerate(s.semanas) if (w[1] - w[0]).days >= 2 and (t := _frase(s, i))] + ([{"tema": "O que mudou", "texto": t}] if (t := _mudanca(s)) else []),
    }


# ---------------------------------------------------------------- mapas de 15 dias

def mapa() -> dict:
    """Máxima, mínima e desvio da média do dia em cada célula e dia, um inteiro de 8 bits cada. Valor = base + inteiro x q.

    A temperatura é a que o modelo publica; o desvio é contra a média do próprio modelo para a época, que já desconta o viés dele."""
    terra = np.flatnonzero(np.isfinite(sum(medias.do_modelo(m, date(2026, 1, 1), 1)[0] for m in NOMES)))
    saida: dict = {"modelos": {}, "escala": {"max": [20, 0.25], "min": [20, 0.25], "dif": [0, 0.1]}}
    for m in NOMES:
        if not (tem := guardadas(m)):
            continue
        z, dias = _npz(m, tem[-1]), pd.date_range(tem[-1], periods=DIAS)
        maxima, minima = (z[k][:, terra].astype(float) for k in ("max", "min"))
        dif = (maxima + minima) / 2 - ajuste.normal_do_mapa(m, dias)[:, :, terra].mean(axis=0)
        campos = {}
        for nome, v in (("max", maxima), ("min", minima), ("dif", dif)):
            base, q = saida["escala"][nome]
            t = grades.Campo(grades.DIARIA, terra, pd.period_range("2000-01", periods=DIAS, freq="M"), np.rint((v - base) / q).clip(-127, 127).astype(np.int8), 1.0).tela()
            campos[nome] = t.pop("b64")
            saida["grade"] = t
        saida["modelos"][m] = {"rodada": tem[-1].isoformat(), "dias": [d.date().isoformat() for d in dias], **campos}
    if not saida["modelos"]:
        raise FileNotFoundError("Ainda sem dados da previsão de temperatura. Atualize a central para baixar.")
    return saida


# ---------------------------------------------------------------- próximos meses

def meses() -> dict:
    """Desvio previsto para cada mês, em °C, por subsistema e por cidade: NMME contra a média de 1991 a 2020, europeus contra a de 1993 a 2016."""
    from . import previsao

    g = grades.abrir()
    t = previsao._rodadas()
    t = t[t["variavel"] == "temperatura"]
    atuais = {c: r for c in previsao.CONJUNTOS if (r := previsao._rodada(t, c)) is not None}
    if not g or not atuais:
        raise FileNotFoundError("Ainda sem a temperatura prevista para os próximos meses. Atualize a central para baixar.")
    ids = [c.id for c in ajuste.cidades()]
    eixo = pd.period_range(min(r["mes"].min() for r in atuais.values()), max(r["mes"].max() for r in atuais.values()), freq="M")
    quadro = lambda r: _com_subsistemas(r.pivot(index="mes", columns="dim", values="valor").reindex(index=eixo, columns=ids).to_numpy())
    por_local = lambda r: {l: [_num(x, 2) for x in v] for l, v in zip(locais(), quadro(r).T)}
    antes = {c: r for c in atuais if (r := previsao._rodada(t, c, 1)) is not None}
    return {"gerado": g.indices["meta"]["generated"], "eixo": [str(m) for m in eixo], "locais": _lista_de_locais(), "rodadas": {c: str(r["rodada"].iloc[0]) for c, r in atuais.items()},
            "rodadas_antes": {c: str(r["rodada"].iloc[0]) for c, r in antes.items()}, "previsto": {c: por_local(r) for c, r in atuais.items()},
            "antes": {c: por_local(r) for c, r in antes.items()}, "fatos": _fatos_dos_meses({c: quadro(r) for c, r in atuais.items()}, eixo)}


def _fatos_dos_meses(q: dict[str, np.ndarray], eixo: pd.PeriodIndex) -> list[dict]:
    """Onde NMME e europeus apontam juntos calor ou frio nos três primeiros meses completos."""
    from .painel import MESES

    hoje = pd.Period(date.today(), "M")
    tri = [m for m in eixo if m > hoje][:3]
    if len(q) < 2 or len(tri) < 3:
        return []
    onde = [eixo.get_loc(m) for m in tri]
    d = {c: v[onde].mean(axis=0) for c, v in q.items()}
    if any(np.isnan(v[: len(SUBS)]).any() for v in d.values()):
        return []
    lado = lambda s: [x for i, x in enumerate(SUBS) if i and all(s * v[i] >= 0.5 for v in d.values())]
    cita = lambda quais: _lista([f"{CURTO[x]} ({' e '.join(pt(v[SUBS.index(x)], 1, True) for v in d.values())} °C)" for x in quais])
    partes = [f"{nome} da média em {cita(x)}" for nome, x in (("acima", lado(1)), ("abaixo", lado(-1))) if x]
    quando = f"De {MESES[tri[0].month - 1]} a {MESES[tri[-1].month - 1]}"
    texto = f"{quando}, NMME e modelos europeus preveem temperatura {' e '.join(partes)}. Primeiro o NMME, contra a média de 1991–2020; depois os europeus, contra a de 1993–2016." if partes else f"{quando}, NMME e modelos europeus não apontam juntos temperatura 0,5 °C ou mais fora da média em nenhum subsistema."
    return [{"tema": "Próximos meses", "texto": texto}]


# ---------------------------------------------------------------- para as séries

def nome_do_local(id: str) -> str:
    return {**{s: s for s in SUBS}, EM_USO: "SE/CO, pesos em uso", **{c.id: f"{c.nome} ({c.uf})" for c in ajuste.cidades()}}[id]


def derivar(aviso=lambda _: None) -> dict[str, str]:
    """Tabelas que as séries leem: o que se mediu por dia e a previsão mais nova de cada modelo. Devolve os erros."""
    guarda, destino = config.ESTADO / "temperatura.json", config.BRUTO / "temperatura"
    marca = lambda a: a.stat().st_mtime_ns if a.exists() else 0
    try:
        ultimas = {m: guardadas(m)[-1] for m in NOMES if guardadas(m)}
        agora = f"{VERSAO}:{marca(ajuste.ARQUIVO)}:{marca(ajuste.CIDADES)}:{_marca_da_historia()}:{marca(fonte._arquivo_horas())}:{[(m, str(r), marca(fonte.pasta(m) / f'{r}.npz')) for m, r in ultimas.items()]}"
        if ler_json(guarda) == agora:
            return {}
        aviso("Temperatura por cidade e subsistema")
        longo = lambda q, nome: q.rename(columns=nome_do_local).rename_axis(index="data", columns="dim").stack().rename(nome)
        if len((med := medida())["media"]):
            gravar_tabela(pd.concat([longo(med[x], x) for x in MEDIDAS], axis=1).reset_index(), destino / "medida.parquet")
        if ultimas:
            abertas = {m: abrir(m, r) for m, r in ultimas.items()}
            partes = [longo(pd.DataFrame(r.v[i], index=r.dias, columns=locais()), f"{m}_{x}") for m, r in abertas.items() for i, x in enumerate(MEDIDAS)]
            t = pd.concat(partes, axis=1).reset_index()
            for m in NOMES:
                for x in MEDIDAS:
                    if f"{m}_{x}" not in t:
                        t[f"{m}_{x}"] = np.nan
            gravar_tabela(t, destino / "prevista.parquet")
    except Exception as e:  # como nas séries: um problema aqui não derruba o resto
        return {"temperatura": f"{type(e).__name__}: {e}"[:300]}
    salvar_json(guarda, agora)
    return {}
