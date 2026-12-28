"""Anos de similaridade: quais períodos do histórico mais se aproximam do atual.

Compara os últimos meses publicados de cada fator com os mesmos meses de cada ano desde 1970. A diferença é dividida
pelo desvio-padrão do próprio mês (dezembro com dezembro), para ENA e índices climáticos pesarem na mesma escala.

    distância = raiz da média ponderada de ((atual - candidato) / desvio)²

Distância 1 quer dizer: em média, um desvio-padrão de diferença. O mês corrente é incompleto; para os outros anos,
usa-se o mesmo corte de dias. Índice que sai com atraso entra com os seus últimos meses publicados: o RONI de agosto
a outubro contra o RONI de agosto a outubro dos outros anos.

A prova repete a conta para cada mês desde 1970, como se ele fosse o atual, e mede se os anos similares acertaram a
ENA dos três meses seguintes melhor que a mediana de todos os anos. Sem ela, qualquer ranking parece convincente.

Podem ser fator as séries com `fator` preenchido em series.py ou marcadas com "fator": true na pasta externos/. O padrão do mar é um
caso à parte: compara o mapa de temperatura do Pacífico e do Atlântico tropicais, mês a mês, pela correlação entre os dois mapas.
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache

import numpy as np
import pandas as pd

from . import grades
from .series import SUBSISTEMAS, Serie, arquivo, ler, registro

PRIMEIRO_ANO = 1970
MESES = 3           # janela padrão
VIZINHOS = 10       # quantos anos similares entram no resumo e na prova
ATRASO_MAXIMO = 4   # meses sem valor novo: o fator sai da conta
SEGUINTES = 3       # meses à frente no resumo e na prova
ENA, EAR, MAR = "ena.longa", "ear.subsistema", "mar.padrao"

# Pesos por série. O que não está na lista fica de fora, e os fatores da pasta externos/ entram na primeira com peso 1.
# O padrão do mar entrou em dezembro de 2026 no lugar de RONI e Atlântico: com metade do peso da ENA, o erro na prova caiu em todos os
# subsistemas, com janela de 3 ou de 6 meses. RONI, Atlântico, Niño 3, PDO e AAO ficam como opção em Pesos próprios.
PADRAO = "hidrologia-e-clima"
RECEITAS = {PADRAO: {ENA: 1, MAR: 0.5}, "hidrologia": {ENA: 1}, "clima": {MAR: 1}}
SEM_O_MAR = {"clima.roni": 1, "clima.atlantico": 1}  # no lugar dele enquanto o monitor não chega

ANO0 = PRIMEIRO_ANO - 2  # a janela de 24 meses de 1970 começa em 1969


# ---------------------------------------------------------------- quadros: anos nas linhas, meses nas colunas

def quadro(s: pd.Series, ultimo: int) -> np.ndarray:
    """Série mensal em quadro de ANO0 até `ultimo`."""
    q = np.full((ultimo - ANO0 + 1, 12), np.nan)
    s = s[(s.index.year >= ANO0) & (s.index.year <= ultimo)]
    q[s.index.year - ANO0, s.index.month - 1] = s.to_numpy(float)
    return q


def coluna(q: np.ndarray, mes: int, passo: int = 0) -> np.ndarray:
    """O mês que fica a `passo` meses de `mes` (negativo: antes), alinhado ao ano de `mes`."""
    anos, m = divmod(mes - 1 + passo, 12)
    i = np.arange(len(q)) + anos
    dentro = (i >= 0) & (i < len(q))
    c = np.full(len(q), np.nan)
    c[dentro] = q[i[dentro], m]
    return c


def mensal(s: Serie, dim: str, campo: str, corte: date | None = None) -> pd.Series:
    """Valor por mês. Com `corte`, o mês dele usa em todos os anos só os dias até o corte."""
    d = ler(s.id, dim)
    if corte and s.frequencia != "M":
        d = d[(d.index.month != corte.month) | (d.index.day <= corte.day)]
    grupo = d.groupby(d.index.to_period("M"))
    if s.id.startswith("ena."):  # razão das somas, não média de percentuais
        return 100 * grupo["mwmed"].sum() / grupo["mlt"].sum()
    return {"ultimo": grupo[campo].last, "soma": grupo[campo].sum, "media": grupo[campo].mean}[s.campos[campo].agrega]()


@lru_cache(maxsize=2)
def _padrao_do_mar(ultimo: int, _versao: tuple) -> dict | None:
    """Diferença entre os mapas de temperatura do mar de cada par de anos, em cada mês do ano.

    Pacífico e Atlântico de 30°S a 30°N, sem a tendência de cada ponto, para o aquecimento não aproximar os anos recentes entre si.
    Diferença = 2 (1 − r), com r a correlação entre os mapas: 0 para mapas iguais e 2 para mapas sem relação, a mesma média que
    tem a diferença ao quadrado de um índice em desvios-padrão.
    """
    if not (g := grades.abrir()):
        return None
    c = g.mar
    q = (abs(c.lat) <= 30) & ((c.lon >= 120) | (c.lon <= 20))
    peso, anos, pares = np.sqrt(c.peso[q] / c.peso[q].sum()), np.arange(ANO0, ultimo + 1), []
    for mes in range(1, 13):
        y = np.full((len(anos), int(q.sum())), np.nan)
        linhas = np.flatnonzero((c.meses.month == mes) & (c.meses.year >= ANO0) & (c.meses.year <= ultimo))
        y[c.meses.year[linhas] - ANO0] = c.v[np.ix_(linhas, np.flatnonzero(q))]
        tem = np.isfinite(y).mean(axis=1) > 0.9  # um ano entra inteiro ou não entra
        x, t = np.where(np.isfinite(y), y, 0)[tem], anos[tem] - anos[tem].mean()
        x = x - x.mean(axis=0) - np.outer(t, t @ x / (t @ t))
        x = (x - (x * peso**2).sum(axis=1, keepdims=True)) * peso
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        d = np.full((len(anos), len(anos)), np.nan)
        d[np.ix_(tem, tem)] = 2 * (1 - x @ x.T)
        pares.append(d)
    return {"pares": pares, "fim": c.meses[-1]}


@lru_cache(maxsize=16)
def ena_seguinte(dim: str, ultimo: int, _versao: tuple) -> np.ndarray:
    """ENA dos três meses depois de cada mês, em % da MLT."""
    d = ler(ENA, dim)
    fim = d.index[-1]
    if fim.day != fim.days_in_month:
        d = d[d.index < fim.replace(day=1)]  # o mês corrente ainda não serve de resultado
    g = d.groupby(d.index.to_period("M"))[["mwmed", "mlt"]].sum()
    e, m = quadro(g["mwmed"], ultimo), quadro(g["mlt"], ultimo)
    soma = lambda q, mes: sum(coluna(q, mes, k) for k in range(1, SEGUINTES + 1))
    return np.column_stack([100 * soma(e, mes) / soma(m, mes) for mes in range(1, 13)])


# ---------------------------------------------------------------- distância

def marca() -> tuple:
    """Muda quando uma série que é fator muda. Entra na chave dos resultados guardados."""
    mar = ((MAR, grades.arquivo().stat().st_mtime),) if grades.arquivo().exists() else ()
    return mar + tuple((s.id, arquivo(s.id).stat().st_mtime) for s in registro().values() if s.fator and arquivo(s.id).exists())


@lru_cache(maxsize=4)
def _tabela(corte: date, _versao: tuple) -> dict[str, dict]:
    """Por série: os quadros de cada local, o desvio-padrão de cada mês e há quantos meses saiu o último valor."""
    saida, fim = {}, pd.Period(corte, "M")
    for s in registro().values():
        if not s.fator or not arquivo(s.id).exists():
            continue
        dims = s.locais_fator or tuple(sorted(ler(s.id)["dim"].unique()))
        valores = {d: v[v.index <= fim].dropna() for d in dims if len(v := mensal(s, d, s.fator, corte))}
        if valores := {d: v for d, v in valores.items() if len(v)}:
            quadros = {d: quadro(v, corte.year) for d, v in valores.items()}
            saida[s.id] = {"quadros": quadros, "inicio": max(v.index[0].year for v in valores.values()), "desvios": {d: pd.DataFrame(q[PRIMEIRO_ANO - ANO0 :]).std().to_numpy() for d, q in quadros.items()},
                           "atraso": max((fim - v.index[-1]).n for v in valores.values())}
    if mar := _padrao_do_mar(corte.year, _versao):
        saida[MAR] = {"pares": mar["pares"], "quadros": {"Pacífico e Atlântico, 30°S a 30°N": None}, "inicio": ANO0, "atraso": max(0, (fim - mar["fim"]).n)}
    return saida


def _comparar(tab: dict[str, dict], pesos: dict[str, float], meses: int, mes: int):
    """Distância entre todos os pares de anos, partindo do mesmo mês: linha é o ano analisado, coluna o candidato.

    Devolve distância, cobertura (parte do peso com dado nos dois anos) e a distância de cada série.
    """
    n = next(len(t["pares"][0] if "pares" in t else next(iter(t["quadros"].values()))) for t in tab.values())
    soma, total, previsto, partes = np.zeros((n, n)), np.zeros((n, n)), np.zeros((n, 1)), {}
    with np.errstate(invalid="ignore", divide="ignore"):
        for id, w in pesos.items():
            quadros, atraso = tab[id]["quadros"], tab[id]["atraso"]
            s_soma, s_total = np.zeros((n, n)), np.zeros((n, n))
            if "pares" in tab[id]:  # o padrão do mar já vem como diferença entre anos: falta só alinhar os meses
                for i in range(meses):
                    anos, m = divmod(mes - 1 - atraso - i, 12)
                    k = np.arange(n) + anos
                    dentro, z2 = (k >= 0) & (k < n), np.full((n, n), np.nan)
                    z2[np.ix_(dentro, dentro)] = tab[id]["pares"][m][np.ix_(k[dentro], k[dentro])]
                    tem = np.isfinite(z2)
                    s_soma += np.where(tem, z2, 0)
                    s_total += tem
                    previsto[:, 0] += w * np.isfinite(np.diag(z2))
                quadros = {}
            for d, q in quadros.items():
                desvio = tab[id]["desvios"][d]
                for i in range(meses):
                    v = coluna(q, mes, -atraso - i)
                    z2 = ((v[:, None] - v[None, :]) / desvio[(mes - 1 - atraso - i) % 12]) ** 2
                    tem = np.isfinite(z2)
                    s_soma += np.where(tem, z2, 0)
                    s_total += tem
                    previsto[:, 0] += w / len(quadros) * np.isfinite(v)
            # O peso da série se divide entre os seus locais: quatro subsistemas não valem quatro vezes um índice único.
            soma += w / max(1, len(quadros)) * s_soma
            total += w / max(1, len(quadros)) * s_total
            partes[id] = np.sqrt(s_soma / s_total)
        cobertura = total / previsto
        distancia = np.where(cobertura >= 0.6, np.sqrt(soma / total), np.nan)  # ano com muitos buracos fica fora
    antes = PRIMEIRO_ANO - ANO0  # anos que só completam a janela dos primeiros
    distancia[:antes], distancia[:, :antes] = np.nan, np.nan
    return distancia, cobertura, partes


# ---------------------------------------------------------------- prova

@lru_cache(maxsize=64)
def _prova(corte: date, meses: int, pesos: tuple, versao: tuple) -> dict:
    """Erro médio, em pontos da MLT: anos similares contra a mediana de todos os outros anos."""
    tab, saida = _tabela(corte, versao), {}
    distancias = [_comparar(tab, dict(pesos), meses, mes)[0] for mes in range(1, 13)]
    sorteio = np.random.default_rng(1).integers(0, len(distancias[0]), (1000, len(distancias[0])))
    for dim in ("SIN", *SUBSISTEMAS):
        alvo, erros = ena_seguinte(dim, corte.year, versao), []
        for mes, dist in enumerate(distancias, 1):
            y = alvo[:, mes - 1]
            d = np.where(np.isfinite(y)[None, :], dist, np.nan)
            np.fill_diagonal(d, np.nan)
            vale = np.isfinite(y) & (np.isfinite(d).sum(axis=1) >= 2 * VIZINHOS)
            perto = np.argsort(np.where(np.isfinite(d), d, np.inf), axis=1)[:, :VIZINHOS]
            todos = np.where(np.isfinite(d[vale]), y[None, :], np.nan)
            e = np.zeros((len(y), 2))
            e[vale, 0] = abs(np.median(y[perto[vale]], axis=1) - y[vale])
            e[vale, 1] = abs(np.nanmedian(todos, axis=1) - y[vale]) if vale.any() else 0
            erros.append(np.column_stack([e, vale]))
        por_ano = sum(erros)
        if not (casos := por_ano[:, 2].sum()):
            continue
        parecidos, todos, _ = por_ano.sum(axis=0) / casos
        # Os doze meses de um ano andam juntos: a margem sai de sortear anos inteiros, com reposição.
        a, b, _ = np.moveaxis(por_ano[sorteio].sum(axis=1), 1, 0)
        de, ate = np.percentile(100 * (1 - a / b), [5, 95])
        # Casas de sobra: quem arredonda é a tela, uma vez só.
        saida[dim] = {k: round(float(v), 3) for k, v in (("erro", parecidos), ("erro_todos", todos), ("ganho", 100 * (1 - parecidos / todos)),
                                                         ("de", de), ("ate", ate))} | {"casos": int(casos), "anos": int((por_ano[:, 2] > 0).sum())}
    return saida


# ---------------------------------------------------------------- resultado

def _nomes(id: str) -> tuple[str, str]:
    """Nome e nome de coluna: “ENA desde 1970” vira “ENA”; série com um local só leva o nome do local, como “Niño 3”."""
    if id == MAR:
        return "Padrão do mar: Pacífico e Atlântico tropicais", "Padrão do mar"
    s = registro()[id]
    return s.nome, s.locais_fator[0] if len(s.locais_fator) == 1 else re.split(r":| por | desde ", s.nome)[0]


def _receitas(tab: dict) -> dict[str, dict[str, float]]:
    """As receitas com o que há de dados e, na primeira, os fatores da pasta externos/."""
    saida = {}
    for nome, pesos in RECEITAS.items():
        saida[nome] = {k: w for k, w in pesos.items() if k != MAR or MAR in tab}
        if MAR in pesos and MAR not in tab:
            saida[nome] |= {k: w * pesos[MAR] for k, w in SEM_O_MAR.items()}
    saida[PADRAO] |= {k: 1 for k in tab if k.startswith("ext.")}
    return saida


def calcular(meses: int = MESES, pesos: dict[str, float] | None = None, receita: str = PADRAO, depois: int = 6,
             ref: date | None = None, externos: bool = True) -> dict:
    """`pesos` usa o id da série e vale no lugar da receita. `externos=False` deixa a pasta externos/ de fora."""
    if not 1 <= meses <= 24:
        raise ValueError("meses deve ficar entre 1 e 24")
    if receita not in RECEITAS:
        raise ValueError(f"receita desconhecida: {receita}")
    # O corte é o último dia com ENA e EAR, para as duas falarem do mesmo período.
    ref = ref or min(ler(ENA, "SE").index[-1], ler(EAR, "SE").index[-1]).date()
    versao = marca()
    tab = {k: v for k, v in _tabela(ref, versao).items() if externos or not k.startswith("ext.")}

    def completar(p: dict) -> dict[str, float]:
        return {k: float(p.get(k, 0)) for k in tab}

    def validos(p: dict) -> dict[str, float]:
        return {k: w for k, w in completar(p).items() if w > 0 and tab[k]["atraso"] <= ATRASO_MAXIMO}

    def provar(p: dict) -> dict:
        return _prova(ref, meses, tuple(sorted(p.items())), versao)

    receitas = _receitas(tab)
    propria = bool(pesos)
    pesos = completar(pesos or receitas[receita])
    valem = validos(pesos)
    if not valem:
        raise ValueError("escolha ao menos um fator com dado recente e peso maior que zero")

    fim = pd.Period(ref, "M")
    distancia, cobertura, partes = _comparar(tab, valem, meses, ref.month)
    ordem = [int(i) for i in np.argsort(distancia[-1]) if np.isfinite(distancia[-1, i])]  # a do próprio ano com ele mesmo sai logo abaixo
    anos = [{"ano": ANO0 + i, "distancia": round(float(distancia[-1, i]), 4), "cobertura": round(float(cobertura[-1, i]), 2),
             "partes": {k: round(float(p[-1, i]), 2) for k, p in partes.items() if np.isfinite(p[-1, i])}}
            for i in ordem if ANO0 + i != ref.year]
    return {
        "referencia": ref.isoformat(), "meses": meses, "depois": depois, "desde": PRIMEIRO_ANO, "vizinhos": VIZINHOS,
        "janela": [str(fim - i) for i in range(meses - 1, -1, -1)], "pesos": pesos,
        "fatores": [{"serie": k, "nome": _nomes(k)[0], "curto": _nomes(k)[1], "locais": list(t["quadros"]),
                     "de": str(fim - t["atraso"] - meses + 1), "ate": str(fim - t["atraso"]), "velho": t["atraso"] > ATRASO_MAXIMO, "inicio": t["inicio"]}
                    for k, t in tab.items()],
        "anos": anos,
        "trajetorias": _trajetorias([a["ano"] for a in anos], ref, meses, depois, versao), "chuva": _chuva_seguinte([a["ano"] for a in anos], ref),
        "receita": None if propria else receita, "prova": provar(valem),
        "provas": {k: provar(v) for k, r in receitas.items() if (v := validos(r))},
    }


def _chuva_seguinte(anos: list[int], ref: date) -> dict:
    """Chuva em cada bacia nos três meses depois do de referência, em % da média: ano -> valores na ordem de `bacias`."""
    bacias = [{"id": b, "nome": nome, "subsistema": sub} for b, (nome, sub) in grades.BACIAS.items()]
    if not arquivo("chuva.bacia").exists():
        return {"bacias": bacias, "anos": {}}
    t, por_ano = ler("chuva.bacia"), []
    for b in bacias:
        d = t[t["dim"] == b["id"]]
        mm, normal = (quadro(d[k].set_axis(d.index.to_period("M")), ref.year) for k in ("mm", "normal"))
        soma = lambda q: sum(coluna(q, ref.month, k) for k in range(1, SEGUINTES + 1))
        por_ano.append(100 * soma(mm) / soma(normal))
    v = np.column_stack(por_ano)
    return {"bacias": bacias, "anos": {str(a): [round(float(x), 1) for x in v[a - ANO0]] for a in anos if np.isfinite(v[a - ANO0]).all()}}


@lru_cache(maxsize=16)
def _curvas(dim: str, ref: date, _versao: tuple) -> dict[str, np.ndarray]:
    """ENA do mês e EAR no fim do mês. O ano corrente para no mês de referência."""
    reg, saida = registro(), {}
    for nome, id in (("ena", ENA), ("ear", EAR)):
        saida[nome] = quadro(mensal(reg[id], dim, "pct"), ref.year)
        saida[nome][-1, ref.month :] = np.nan
    return saida


def _trajetorias(anos: list[int], ref: date, meses: int, depois: int, versao: tuple) -> dict:
    """ENA mensal e EAR no fim do mês, da janela até `depois` meses à frente.

    `seguinte` resume os três meses depois do de referência: ENA em % da MLT e variação da EAR em pontos percentuais.
    É o que aconteceu, não uma previsão. A EAR só existe desde 2000.
    """
    fim, passos, saida, medianas = pd.Period(ref, "M"), range(-meses + 1, depois + 1), {}, {}
    limpo = lambda v: None if v is None or np.isnan(v) else round(float(v), 2)
    for dim in ("SIN", *SUBSISTEMAS):
        curvas = _curvas(dim, ref, versao)
        linhas = {k: np.column_stack([coluna(q, ref.month, p) for p in passos]) for k, q in curvas.items()}
        depois3 = ena_seguinte(dim, ref.year, versao)[:, ref.month - 1]
        medianas[dim] = limpo(np.nanmedian(depois3))  # ENA de todos os anos: a referência do resumo
        ear3 = coluna(curvas["ear"], ref.month, SEGUINTES) - coluna(curvas["ear"], ref.month)
        saida[dim] = {
            str(a): {**{k: [limpo(v) for v in l[a - ANO0]] for k, l in linhas.items()},
                     "seguinte": None if np.isnan(depois3[a - ANO0]) else {"ena": limpo(depois3[a - ANO0]), "ear": limpo(ear3[a - ANO0])}}
            for a in [ref.year, *anos]}
    return {"eixo": [str(fim + p) for p in passos], "dims": saida, "medianas": medianas}
