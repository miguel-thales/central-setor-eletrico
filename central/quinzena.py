"""Próximos 15 dias: chuva prevista por bacia, pelo GEFS dia a dia e pelo ECMWF por semana operativa.

Cada modelo é comparado com a média dele mesmo para a época (medias.py), não com a chuva observada: os dois chovem mais do que os
pluviômetros medem, e contra a média observada quase tudo pareceria acima do normal. Os mm são os que o modelo publica.

derivar() passa as grades guardadas para tabelas por bacia, que as séries também leem. resumo() monta a página e mapa(), os mapas.
As semanas operativas são datas fixas, então a mesma semana se compara de uma rodada para outra.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import config, grades, medias
from .deposito import con, gravar_tabela, ler_json, salvar_json
from .fontes.chuva import DIAS_ECMWF, DIAS_GEFS, fins_de_semana_operativa, guardadas, pasta
from .painel import _dia, _lista, _num, pt

VERSAO = "1"                      # mude ao alterar o que derivar() grava
NOMES = {"gefs": "GEFS", "ecmwf": "ECMWF"}
PASSADOS = 7                      # dias antes dos previstos na tela
RODADAS = 8                       # rodadas mostradas na evolução da previsão
SINAL = 20                        # % de desvio a partir do qual um modelo aponta chuva acima ou abaixo da média
SECA_DIA = 1.0                    # mm por dia: com média abaixo disso, a % diz pouco
MUDOU = 10                        # mm: diferença entre rodadas que vale comentar
VELHA = 3                         # dias: previsão mais velha que isso não vai para a Mesa


# ---------------------------------------------------------------- das grades para as tabelas

def _abrir(fonte: str, dia: date) -> dict[str, np.ndarray]:
    with np.load(pasta(fonte) / f"{dia}.npz") as z:
        return {k: z[k] for k in z.files}


def _tabela_observada(fonte: str = "observada") -> pd.DataFrame:
    dias = guardadas(fonte)
    return grades.linhas(dias, mm=grades.media_bacias(np.array([_abrir(fonte, d)["mm"] for d in dias], float))).dropna(subset="mm")


def _tabela_gefs() -> pd.DataFrame:
    partes = []
    for r in guardadas("gefs"):
        dias = pd.date_range(r + timedelta(days=1), periods=DIAS_GEFS)
        media = grades.media_bacias(medias.do_modelo("gefs", r, DIAS_GEFS))
        partes.append(grades.linhas(dias, mm=grades.media_bacias(_abrir("gefs", r)["mm"].astype(float)), media=media).assign(rodada=pd.Timestamp(r)))
    return pd.concat(partes, ignore_index=True)


def _tabela_ecmwf() -> pd.DataFrame:
    """Uma linha por janela e bacia. A última janela de cada rodada é a soma de todas, feita cenário a cenário."""
    partes = []
    for r in guardadas("ecmwf"):
        z = _abrir("ecmwf", r)
        dias, cenarios = z["dias"].tolist(), np.concatenate([z["cenarios"], z["cenarios"].sum(axis=0, keepdims=True)])
        media = grades.media_bacias(medias.do_modelo("ecmwf", r, dias[-1]))
        for (a, b), c in zip([*zip(dias, dias[1:]), (dias[0], dias[-1])], cenarios):
            p10, p90 = np.percentile(c, [10, 90], axis=0)
            partes.append(pd.DataFrame({"rodada": pd.Timestamp(r), "inicio": pd.Timestamp(r + timedelta(days=a + 1)), "fim": pd.Timestamp(r + timedelta(days=b)),
                                        "dim": list(grades.BACIAS), "mm": c.mean(axis=0), "p10": p10, "p90": p90, "media": media[a:b].sum(axis=0)}))
    return pd.concat(partes, ignore_index=True)


TABELAS = {"observada": _tabela_observada, "merge": lambda: _tabela_observada("merge"), "gefs": _tabela_gefs, "ecmwf": _tabela_ecmwf}


def derivar(aviso=lambda _: None) -> dict[str, str]:
    """Refaz as tabelas por bacia de quem recebeu arquivo novo. Devolve os erros."""
    guarda, erros = config.ESTADO / "quinzena.json", {}
    marcas, avisou = ler_json(guarda) or {}, False
    quando = lambda arquivos: max((a.stat().st_mtime_ns for a in arquivos if a.exists()), default=0)
    for fonte, montar in TABELAS.items():
        arquivos = [pasta(fonte) / f"{d}.npz" for d in guardadas(fonte)]
        if not arquivos:
            continue
        agora = f"{VERSAO}:{quando([grades.CONTORNOS])}:{quando([medias.ARQUIVO])}:{len(arquivos)}:{arquivos[-1].stem}:{quando(arquivos)}"
        if marcas.get(fonte) == agora:
            continue
        if not avisou:
            aviso("Chuva dos próximos 15 dias por bacia")
            avisou = True
        try:
            gravar_tabela(montar(), pasta(fonte) / "bacias.parquet")
            marcas[fonte] = agora
        except Exception as e:  # como nas séries: um problema aqui não derruba o resto
            erros[f"chuva_{fonte}"] = f"{type(e).__name__}: {e}"[:300]
    salvar_json(guarda, marcas)
    return erros


def _tabela(fonte: str) -> pd.DataFrame | None:
    a = pasta(fonte) / "bacias.parquet"
    if not a.exists():
        return None
    with con() as c:
        return c.execute(f"select * from read_parquet('{str(a).replace(chr(92), '/')}')").df()


# ---------------------------------------------------------------- a previsão em janelas

def _janelas(rodada: pd.Timestamp) -> list[dict]:
    """Semanas operativas que a rodada alcança, inteiras ou não, e no fim o período todo."""
    fins = [0, *fins_de_semana_operativa(rodada.date())]
    return [{"inicio": rodada + pd.Timedelta(days=a + 1), "fim": rodada + pd.Timedelta(days=b), "dias": b - a} for a, b in [*zip(fins, fins[1:]), (0, DIAS_ECMWF)]]


class _Situacao:
    """As rodadas guardadas, da mais nova para a mais velha, e as janelas da mais nova do GEFS."""

    def __init__(self):
        self.tabelas = {m: t for m in NOMES if (t := _tabela(m)) is not None}
        if "gefs" not in self.tabelas:
            raise FileNotFoundError("Ainda sem dados da previsão de 15 dias. Atualize a central para baixar.")
        self.rodadas = {m: [pd.Timestamp(r) for r in sorted(t["rodada"].unique(), reverse=True)[:RODADAS]] for m, t in self.tabelas.items()}
        self.rodada = self.rodadas["gefs"][0]
        # O ECMWF sai duas horas depois do GEFS: vale o de hoje ou o da véspera. Mais velho que isso, comparar os dois engana.
        if "ecmwf" in self.rodadas and self.rodadas["ecmwf"][0] < self.rodada - pd.Timedelta(days=1):
            del self.rodadas["ecmwf"]
        self.janelas = _janelas(self.rodada)
        # A mesa discute a primeira semana operativa inteira que a previsão alcança.
        self.principal = next((i for i, j in enumerate(self.janelas) if j["dias"] == 7), 0)
        self.valores = [{m: self._recentes(m, j) for m in self.rodadas} for j in self.janelas]

    def na_janela(self, modelo: str, rodada: pd.Timestamp, j: dict) -> pd.DataFrame | None:
        """Por bacia: mm e média do modelo, e a faixa do ECMWF. None se a rodada não cobre a janela inteira.

        Já com as duas casas que vão para a tela, para frase e tabela partirem do mesmo número."""
        q = self.tabelas[modelo]
        q = q[q["rodada"] == rodada]
        if modelo == "gefs":
            q = q[(q["data"] >= j["inicio"]) & (q["data"] <= j["fim"])]
            return q.groupby("dim")[["mm", "media"]].sum().round(2) if q["data"].nunique() == j["dias"] else None
        q = q[(q["inicio"] == j["inicio"]) & (q["fim"] == j["fim"])]
        return q.set_index("dim")[["mm", "media", "p10", "p90"]].round(2) if len(q) else None

    def _recentes(self, modelo: str, j: dict) -> list[tuple[pd.Timestamp, pd.DataFrame]]:
        """Da mais nova para a mais velha, só com as que cobrem a janela. Vazia se a mais nova não cobre."""
        saida = [(r, self.na_janela(modelo, r, j)) for r in self.rodadas[modelo]]
        return [] if saida[0][1] is None else [(r, t) for r, t in saida if t is not None]

    def pct(self, i: int) -> dict[str, dict[str, float]]:
        """bacia -> modelo -> % da média, na janela i. Fica fora a bacia que está na seca."""
        saida: dict[str, dict[str, float]] = {}
        for m, r in self.valores[i].items():
            if r:
                for b, l in r[0][1].iterrows():
                    if l["media"] >= SECA_DIA * self.janelas[i]["dias"]:
                        saida.setdefault(b, {})[m] = 100 * l["mm"] / l["media"]
        return saida


# ---------------------------------------------------------------- em palavras

def _periodo(j: dict) -> str:
    return f"{_dia(_iso(j['inicio']))} a {_dia(_iso(j['fim']))}"


def _sem_repetir(bacias: list[str]) -> list[str]:
    """Bacias a citar sem repetir água: Paraná até Itaipu já soma as quatro de cima."""
    de_cima = [b for b in grades.A_MONTANTE["PARANA"] if b != "PARANA"]
    if "PARANA" in bacias and all(b in bacias for b in de_cima):
        return [b for b in bacias if b not in de_cima]
    return [b for b in bacias if b != "PARANA"] if any(b in bacias for b in de_cima) else bacias


def _frase(s: _Situacao, i: int) -> str | None:
    """Onde os modelos concordam que a chuva da janela foge da média."""
    j, pct = s.janelas[i], s.pct(i)
    if not pct:
        return None
    modelos = [m for m in NOMES if s.valores[i].get(m)]
    dois = len(modelos) == 2
    quem = "GEFS e ECMWF" if dois else f"o {NOMES[modelos[0]]}"
    quando = f"Na semana operativa de {_periodo(j)}" if j["dias"] == 7 else f"De {_periodo(j)}"
    partes = []
    for nome, lado in (("abaixo", -1), ("acima", 1)):
        quais = _sem_repetir([b for b in grades.BACIAS if len(v := pct.get(b, {})) == len(modelos) and all(lado * (x - 100) >= SINAL for x in v.values())])
        if quais:
            valores = [x for b in quais for x in pct[b].values()]  # a faixa é a das bacias citadas, para bater com a tabela
            menor, maior = min(valores), max(valores)
            partes.append(f"{nome} da média em {_lista([grades.BACIAS[b][0] for b in quais])} ({pt(menor)}%" + (f" a {pt(maior)}%)" if round(maior) > round(menor) else ")"))
    if partes:
        return f"{quando}, {quem} {'preveem' if dois else 'prevê'} chuva {' e '.join(partes)}."
    return f"{quando}, {quem} não {'apontam juntos' if dois else 'aponta'} chuva {SINAL}% ou mais fora da média em nenhuma bacia."


def _mudanca(s: _Situacao) -> str | None:
    """O que mudou na semana principal desde a rodada anterior de cada modelo."""
    partes = []
    for m, r in s.valores[s.principal].items():
        if len(r) < 2:
            continue
        dif = np.floor(r[0][1]["mm"] + 0.5) - np.floor(r[1][1]["mm"] + 0.5)  # dos números mostrados, como na tabela

        def lado(q: int) -> str:
            quais = sorted((b for b in dif.index if q * dif[b] >= MUDOU), key=lambda b: -q * dif[b])[:4]
            return _lista([f"{grades.BACIAS[b][0]} ({pt(dif[b], sinal=True)} mm)" for b in quais]) if quais else ""

        mais, menos = lado(1), lado(-1)
        texto = f"mais chuva em {mais} e menos em {menos}" if mais and menos else f"mais chuva em {mais}" if mais else f"menos chuva em {menos}" if menos else f"menos de {MUDOU} mm de diferença em todas as bacias"
        partes.append(f"{NOMES[m]}, desde a rodada de {_dia(_iso(r[1][0]))}: {texto}.")
    return f"Para {_periodo(s.janelas[s.principal])}. {' '.join(partes)}" if partes else None


def _fatos(s: _Situacao) -> list[dict]:
    """Uma frase por semana operativa. Um ou dois dias soltos não dizem nada em % da média e ficam fora."""
    saida = [{"tema": _periodo(j), "texto": texto} for i, j in enumerate(s.janelas[:-1]) if j["dias"] >= 3 and (texto := _frase(s, i))]
    if texto := _mudanca(s):
        saida.append({"tema": "O que mudou", "texto": texto})
    return saida


def destaque() -> dict | None:
    """A linha da Mesa. None enquanto não houver previsão, ou se a que há já ficou velha."""
    try:
        s = _Situacao()
    except FileNotFoundError:
        return None
    if pd.Timestamp(date.today()) - s.rodada > pd.Timedelta(days=VELHA) or not (texto := _frase(s, s.principal)):
        return None
    return {"tema": "Chuva em 15 dias", "texto": texto}


# ---------------------------------------------------------------- a página

def _iso(d) -> str | None:
    return None if d is None else pd.Timestamp(d).date().isoformat()


def _dia_a_dia(s: _Situacao) -> dict:
    """Os últimos dias e os 15 da rodada. Cada dia sai do observado ou, enquanto ele não chega, da rodada mais nova que o previu."""
    dias, bacias = pd.date_range(s.rodada - pd.Timedelta(days=PASSADOS - 1), s.rodada + pd.Timedelta(days=DIAS_GEFS)), list(grades.BACIAS)
    o, g = _tabela("observada"), s.tabelas["gefs"]
    obs = {} if o is None else {d: q.set_index("dim")["mm"] for d, q in o[o["data"].isin(dias)].groupby("data")}
    ate = max(obs, default=None)
    prev = {(r, d): q.set_index("dim") for (r, d), q in g[g["rodada"].isin(s.rodadas["gefs"]) & g["data"].isin(dias)].groupby(["rodada", "data"])}
    origem, mm, media, falta = [], [], [], pd.Series(np.nan, bacias)
    for d in dias:
        r = None if ate is not None and d <= ate else next((r for r in s.rodadas["gefs"] if (r, d) in prev), None)
        origem.append(_iso(r))
        mm.append(obs.get(d, falta) if r is None else prev[r, d]["mm"])
        media.append(falta if r is None else prev[r, d]["media"])
    por_bacia = lambda v: {b: [_num(x.get(b), 2) for x in v] for b in bacias}
    return {"dias": [_iso(d) for d in dias], "observado_ate": _iso(ate), "origem": origem, "mm": por_bacia(mm), "media": por_bacia(media)}


def resumo() -> dict:
    s = _Situacao()

    def por_modelo(m: str, r: list[tuple]) -> dict:
        """Das rodadas que cobrem a janela, da mais velha para a mais nova."""
        campos = ("mm", "media", "p10", "p90") if m == "ecmwf" else ("mm", "media")
        return {"rodadas": [_iso(x) for x, _ in reversed(r)], **{k: {b: [_num(t.loc[b, k], 2) for _, t in reversed(r)] for b in grades.BACIAS} for k in campos}}

    return {
        "rodada": _iso(s.rodada), "rodadas": {m: [_iso(r) for r in v] for m, v in s.rodadas.items()}, "seca_dia": SECA_DIA, "sinal": SINAL, "principal": s.principal,
        "bacias": [{"id": b, "nome": nome, "subsistema": sub} for b, (nome, sub) in grades.BACIAS.items()],
        "janelas": [{"inicio": _iso(j["inicio"]), "fim": _iso(j["fim"]), "dias": j["dias"], "modelos": {m: por_modelo(m, r) for m, r in v.items() if r}} for j, v in zip(s.janelas, s.valores)],
        "diario": _dia_a_dia(s), "fatos": _fatos(s),
    }


def mapa() -> dict:
    """Chuva de cada janela na grade, em mm, e a média de cada modelo. Só em terra firme, onde a média existe.

    O formato é o dos mapas do monitor, um inteiro de 8 bits por mês e célula: aqui cada "mês" é uma janela, e `escala` diz quantos mm vale
    um passo em cada uma, para o período curto não perder detalhe por causa do longo.
    """
    if not (tem := guardadas("gefs")):
        raise FileNotFoundError("Ainda sem dados da previsão de 15 dias. Atualize a central para baixar.")
    r = tem[-1]
    janelas = [((j["inicio"].date() - r).days - 1, (j["fim"].date() - r).days) for j in _janelas(pd.Timestamp(r))]
    somas = lambda v: np.array([v[a:b].sum(axis=0) for a, b in janelas])
    terra = np.flatnonzero(np.isfinite(sum(medias.do_modelo(m, r, 1)[0] for m in NOMES)))

    def tela(v: np.ndarray) -> tuple[dict, dict]:
        escala = np.maximum(v[:, terra].max(axis=1) / 127, 0.01)
        t = grades.Campo(grades.DIARIA, terra, pd.period_range("2000-01", periods=len(v), freq="M"), np.rint(v[:, terra] / escala[:, None]).astype(np.int8), 1.0).tela()
        return {"b64": t.pop("b64"), "escala": [float(f"{x:.4g}") for x in escala]}, t

    saida: dict = {"rodada": r.isoformat(), "modelos": {}}
    for m in NOMES:
        if r not in guardadas(m):
            continue
        z, media = _abrir(m, r), somas(medias.do_modelo(m, r, DIAS_ECMWF))
        mm = somas(z["mm"].astype(float)) if m == "gefs" else np.concatenate([z["media"], z["media"].sum(axis=0, keepdims=True, dtype=np.float32)]).astype(float)
        saida["modelos"][m] = {}
        for nome, v in (("mm", mm), ("media", media)):
            saida["modelos"][m][nome], saida["grade"] = tela(v)
    return saida
