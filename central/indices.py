"""Página Clima: estado dos índices, o episódio atual contra os do passado e a relação de cada índice com a ENA.

São muitos índices, subsistemas e meses, então muitas correlações passam do limite de 5% por sorte. Por isso cada célula tem dois graus:
`passa`, sozinha, do limite de 5%; e `firme`, que resiste ao controle de falsas descobertas feito com todas as células de uma vez.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import atanh, erfc, sqrt
from typing import Callable

import numpy as np
import pandas as pd

from .painel import MESES, _dia, _lista, _maiuscula, _num, _ordinal, _posicao, fase, pt
from .series import SUBSISTEMAS, arquivo, ler, registro
from .similaridade import ANO0, ENA, PRIMEIRO_ANO, SEGUINTES, coluna, ena_seguinte, marca, mensal, quadro

LOCAIS = ("SIN", *SUBSISTEMAS)
_NOME = {"SE": "SE/CO", "S": "Sul", "NE": "Nordeste", "N": "Norte"}
FORTE = 1.0           # RONI a partir do qual um episódio entra na comparação: moderado ou mais forte
FALSAS = 0.10         # parte das células firmes que se aceita estar ali por acaso


def _faixa(limite: float, acima: str, abaixo: str, meio: str) -> Callable[[float], str]:
    return lambda v: acima if v >= limite else abaixo if v <= -limite else meio


_quente = _faixa(0.5, "mais quente que a média dos trópicos", "mais frio que a média dos trópicos", "perto da média dos trópicos")


@dataclass(frozen=True)
class Indice:
    id: str
    nome: str
    serie: str
    local: str
    campo: str
    grupo: str
    leitura: Callable[[float], str] | None = None  # None: fica fora do quadro de situação
    atraso: int = 1        # meses entre o fim do mês e o último valor que costuma estar publicado
    relacao: bool = True   # entra na matriz de relação com a ENA


_calor = _faixa(0.5, "mais quente que o normal", "mais frio que o normal", "perto do normal")
_P, _A, _I, _V = "Pacífico", "Atlântico", "Índico e global", "Atmosfera"
_mar = lambda id, nome, local, grupo, leitura: Indice(id, nome, "clima.mar", local, "anomalia", grupo, leitura)
_longo = lambda id, regiao: Indice(id, f"{regiao} desde 1950", "clima.nino_longo", regiao, "relativa", _P)

INDICES = [
    Indice("roni", "RONI", "clima.roni", "Niño 3.4", "anomalia", _P, lambda v: fase(v), 2),
    Indice("oni", "ONI (oficial até jan/2026)", "clima.oni", "Niño 3.4", "anomalia", _P, lambda v: f"{fase(v)}, sem descontar o aquecimento dos trópicos", 2, False),
    Indice("mei", "MEI, mar e atmosfera juntos", "clima.padroes", "MEI", "indice", _P, _faixa(0.5, "como em El Niño", "como em La Niña", "neutro")),
    Indice("nino12", "Niño 1+2, costa do Peru", "clima.nino", "Niño 1+2", "relativa", _P, _quente, relacao=False),
    Indice("nino3", "Niño 3, leste do Pacífico", "clima.nino", "Niño 3", "relativa", _P, _quente, relacao=False),
    Indice("nino4", "Niño 4, oeste do Pacífico", "clima.nino", "Niño 4", "relativa", _P, _quente, relacao=False),
    _longo("n12", "Niño 1+2"), _longo("n3", "Niño 3"), _longo("n4", "Niño 4"),
    Indice("tni", "TNI, leste contra oeste", "clima.padroes", "TNI", "indice", _P,
           _faixa(1, "calor concentrado no leste", "calor concentrado no oeste", "sem lado definido")),
    _mar("hc", "Calor do Pacífico até 300 m", "Calor do Pacífico até 300 m", _P, _faixa(0.5, "mais calor guardado que o normal", "menos calor guardado que o normal", "perto do normal")),
    Indice("soi", "SOI, pressão Taiti − Darwin", "clima.soi", "Taiti − Darwin", "indice", _P,
           _faixa(0.5, "positivo, como em La Niña", "negativo, como em El Niño", "perto de zero")),
    Indice("pdo", "PDO, Pacífico Norte", "clima.pdo", "Pacífico Norte", "indice", _P, _faixa(0.5, "fase positiva", "fase negativa", "neutra")),
    Indice("dipolo", "Dipolo do Atlântico", "clima.atlantico", "Dipolo do Atlântico", "anomalia", _A,
           _faixa(0.2, "norte mais quente que o sul", "sul mais quente que o norte", "norte e sul sem contraste"), 2),
    Indice("tna", "TNA, Atlântico tropical norte", "clima.atlantico", "Norte (TNA)", "anomalia", _A, atraso=2),
    Indice("tsa", "TSA, Atlântico tropical sul", "clima.atlantico", "Sul (TSA)", "anomalia", _A, atraso=2),
    _mar("atl3", "Atl3, Atlântico equatorial", "Atlântico equatorial (Atl3)", _A, _calor),
    _mar("saodi", "SAODI, dipolo do Atlântico Sul", "Dipolo do Atlântico Sul (SAODI)", _A, _faixa(0.5, "nordeste mais quente que o sudoeste", "sudoeste mais quente que o nordeste", "sem contraste")),
    Indice("sasdi", "SASDI, dipolo subtropical", "clima.atlantico_sul", "Dipolo subtropical (SASDI)", "anomalia", _A,
           _faixa(0.5, "nordeste mais quente que o sudoeste", "sudoeste mais quente que o nordeste", "sem contraste")),
    _mar("swatl", "Atlântico Sudoeste, costa do Sul e Sudeste", "Atlântico Sudoeste", _A, _calor),
    Indice("rg2", "RG2, mar entre Uruguai e Sul do Brasil", "clima.atlantico_sul", "Uruguai e Sul do Brasil (RG2)", "anomalia", _A, _calor),
    Indice("iasas", "IASAS, anticiclone do Atlântico Sul", "clima.anticiclone", "Atlântico Sul", "indice", _A,
           _faixa(60, "mais forte que o normal", "mais fraco que o normal", "perto do normal"), 2),
    _mar("amo", "AMO, Atlântico Norte", "Atlântico Norte (AMO)", _A, _faixa(0.1, "mais quente que o resto do oceano", "mais frio que o resto do oceano", "perto da média do oceano")),
    _mar("dmi", "DMI, dipolo do Índico", "Dipolo do Índico (DMI)", _I, _faixa(0.4, "oeste mais quente que o leste", "leste mais quente que o oeste", "neutro")),
    _mar("siod", "SIOD, dipolo subtropical do Índico", "Dipolo subtropical do Índico (SIOD)", _I, _faixa(0.5, "sudoeste mais quente que o nordeste", "nordeste mais quente que o sudoeste", "sem contraste")),
    _mar("gsst", "Oceano global, 60°S a 60°N", "Oceano global", _I, _faixa(0.1, "mais quente que a média de 1991–2020", "mais frio que a média de 1991–2020", "perto da média de 1991–2020")),
    Indice("aao", "AAO, Oscilação Antártica", "clima.aao", "Hemisfério Sul", "indice", _V, _faixa(0.5, "fase positiva", "fase negativa", "neutra")),
    Indice("qbo", "QBO, vento equatorial a 30 hPa", "clima.qbo", "30 hPa", "indice", _V, _faixa(5, "fase de oeste", "fase de leste", "em transição")),
    # Hemisfério Norte: só na relação com a ENA, para que a conta de quantos passam por acaso inclua tudo o que se olhou.
    *(Indice(d.lower(), f"{d}, Hemisfério Norte", "clima.padroes", d, "indice", _V) for d in ("AO", "NAO", "PNA", "WP", "EP-NP", "EA", "EA/WR", "SCA", "POL")),
]


@lru_cache(maxsize=16)
def _serie(id: str, _marca: int) -> pd.DataFrame:
    return ler(id)


def _valores(i: Indice) -> pd.Series:
    """O índice por mês; vazio se a série ainda não existe."""
    if not arquivo(i.serie).exists():
        return pd.Series(dtype=float)
    t = _serie(i.serie, arquivo(i.serie).stat().st_mtime_ns)
    return t.loc[t["dim"] == i.local, i.campo].dropna()


def _estado(i: Indice) -> dict | None:
    s = _valores(i)
    if not len(s):
        return None  # a fonte ainda não respondeu, ou tirou a região do arquivo: o resto da página segue
    fim, v, campo = s.index[-1], float(s.iloc[-1]), registro()[i.serie].campos[i.campo]
    em = lambda meses: _num(s.get(fim - pd.DateOffset(months=meses)), campo.casas)
    return {"id": i.id, "nome": i.nome, "grupo": i.grupo, "serie": i.serie, "local": i.local, "campo": i.campo, "mes": fim.date().isoformat(), "valor": _num(v, campo.casas),
            "casas": campo.casas, "unidade": campo.unidade, "anterior": em(1), "ano_antes": em(12), "leitura": i.leitura(v),
            **_posicao({d.year: float(x) for d, x in s.items() if d.month == fim.month}, fim.year)}


# ---------------------------------------------------------------- episódios

def _trimestre(mes: int) -> str:
    """Três meses a partir de `mes`: “jan a mar”."""
    return f"{MESES[(mes - 1) % 12][:3]} a {MESES[(mes + 1) % 12][:3]}"


def _episodios(roni: pd.Series, ref: pd.Timestamp, ena: dict[str, np.ndarray]) -> dict:
    """RONI de janeiro do ano em que o episódio cresce a junho do seguinte, e a ENA nos mesmos meses de cada episódio."""
    lado = -1 if roni.iloc[-1] <= -0.5 else 1  # La Niña se compara com La Niña; no resto do tempo, com El Niño
    atual = ref.year if ref.month >= 4 else ref.year - 1
    curva = lambda ano: roni.reindex(pd.date_range(f"{ano}-01-01", periods=18, freq="MS"))
    voltas = ref.year - atual

    def ena3(dim: str, ano: int, passo: int) -> float | None:
        """ENA dos três meses que começam `passo` + 1 meses depois do mês de referência, contado no episódio de `ano`."""
        a, m = divmod(12 * (ano + voltas) + ref.month - 1 + passo, 12)
        return _num(ena[dim][a - ANO0, m], 3) if 0 <= a - ANO0 < len(ena[dim]) else None

    linhas = []
    for ano in range(roni.index[0].year, atual + 1):
        c = lado * curva(ano).iloc[6:15].dropna()  # julho a março, quando os episódios chegam ao máximo
        if ano == atual or len(c) and c.max() >= FORTE:
            topo = c.idxmax() if len(c) else None
            linhas.append({"ano": ano, "pico": _num(lado * c.max()) if len(c) else None, "mes_pico": topo.date().isoformat() if len(c) else None,
                           "roni": [_num(v) for v in curva(ano)],
                           "antes": {d: ena3(d, ano, -SEGUINTES - 1) for d in LOCAIS}, "depois": {d: ena3(d, ano, 0) for d in LOCAIS}})
    anteriores = [l for l in linhas if l["ano"] != atual and l["depois"]["SE"] is not None]
    mediana = {k: {d: _num(np.median([l[k][d] for l in anteriores if l[k][d] is not None] or [np.nan]), 3) for d in LOCAIS} for k in ("antes", "depois")}
    # Referência: os mesmos três meses em todos os anos.
    todos = {k: {d: _num(np.nanmedian(coluna(ena[d], ref.month, p)), 3) for d in LOCAIS} for k, p in (("antes", -SEGUINTES - 1), ("depois", 0))}
    return {"tipo": "El Niño" if lado > 0 else "La Niña", "atual": atual, "minimo": FORTE, "antes": _trimestre((ref.month - 4) % 12 + 1),
            "depois": _trimestre(ref.month % 12 + 1), "linhas": linhas, "todos": todos, "mediana": mediana}


# ---------------------------------------------------------------- relação com a ENA

def _limite(n: int) -> float:
    """Correlação que só 5% dos sorteios passariam com n anos, já descontada a tendência."""
    gl, z = n - 3, 1.959964
    t = z + (z**3 + z) / (4 * gl) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * gl**2)  # t de Student
    return t / np.sqrt(gl + t * t)


def _sem_tendencia(v: np.ndarray, t: np.ndarray) -> np.ndarray:
    v, t = v - v.mean(), t - t.mean()
    return v - t * (t @ v) / (t @ t)


def _relacao(x: np.ndarray, y: np.ndarray) -> dict | None:
    """Correlação entre anos, sem a tendência linear das duas partes, contra o limite de 5%."""
    vale = np.isfinite(x) & np.isfinite(y)
    n = int(vale.sum())
    if n < 20 or not np.ptp(x[vale]) or not np.ptp(y[vale]):
        return None
    t = np.flatnonzero(vale).astype(float)
    a, b = _sem_tendencia(x[vale], t), _sem_tendencia(y[vale], t)
    r, limite = float(a @ b / np.sqrt((a @ a) * (b @ b))), float(_limite(n))
    return {"r": round(r, 2), "limite": round(limite, 2), "anos": n, "passa": abs(r) > limite, "firme": False,
            "p": erfc(atanh(min(abs(r), 0.999999)) * sqrt((n - 4) / 2))}


def _marcar_firmes(celulas: list[dict]) -> None:
    """Benjamini e Hochberg: das células que ficam, no máximo FALSAS são acaso, em média."""
    ordem = sorted(celulas, key=lambda c: c["p"])
    corte = max((k for k, c in enumerate(ordem, 1) if c["p"] <= FALSAS * k / len(ordem)), default=0)
    for k, c in enumerate(ordem, 1):
        c["firme"] = k <= corte and c["passa"]
        del c["p"]


def _relacoes(ref: pd.Timestamp, ena: dict[str, np.ndarray], linhas: list[Indice]) -> dict:
    """Em cada mês, o índice já publicado contra a ENA dos três meses seguintes."""
    reg, dims = registro(), {}
    quadros = {i.id: quadro((v := _valores(i)).set_axis(v.index.to_period("M")), ref.year) for i in linhas}
    for d in LOCAIS:
        propria = quadro(mensal(reg[ENA], d, "pct"), ref.year)
        dims[d] = [[_relacao(coluna(q, m, -a), ena[d][:, m - 1]) for m in range(1, 13)]
                   for q, a in [(propria, 0), *((quadros[i.id], i.atraso) for i in linhas)]]
    celulas = [c for l in dims.values() for linha in l[1:] for c in linha if c]
    if celulas:
        _marcar_firmes(celulas)
    for l in dims.values():
        for c in l[0]:
            if c:  # a ENA do próprio mês é a referência, não um índice em teste
                c["firme"] = c["passa"]
                del c["p"]
    return {"linhas": [{"id": "ena", "nome": "ENA do mês", "grupo": ""}, *({"id": i.id, "nome": i.nome.split(",")[0].removesuffix(" desde 1950"), "grupo": i.grupo} for i in linhas)],
            "mes": ref.month, "desde": PRIMEIRO_ANO, "dims": dims, "falsas": FALSAS,
            "contagem": {"celulas": len(celulas), "passam": sum(c["passa"] for c in celulas), "firmes": sum(c["firme"] for c in celulas)}}


# ---------------------------------------------------------------- texto

def _fatos(estados: dict[str, dict], roni: pd.Series, ep: dict, rel: dict) -> list[dict]:
    r, saida = estados["roni"], []
    m, lado = int(r["mes"][5:7]), 1 if r["valor"] > 0 else -1
    seguidos = next((k for k, v in enumerate(reversed(roni.tolist())) if lado * v < 0.5), len(roni))
    trecho = f" Está há {seguidos} trimestres móveis seguidos {'acima de +0,5' if lado > 0 else 'abaixo de −0,5'}." if seguidos > 1 else ""
    saida.append({"tema": "Pacífico", "texto": f"RONI em {pt(r['valor'], 2, True)} °C de {_trimestre((m - 2) % 12 + 1)}: {r['leitura']}, "
                                               f"{_ordinal(r)} valor para a época desde {r['desde']}.{trecho}"})
    if arquivo("clima.nino_semanal").exists():
        s = ler("clima.nino_semanal").reset_index().pivot(index="data", columns="dim", values="relativa").dropna()
        v, dia = s.iloc[-1], _dia(s.index[-1].date().isoformat())
        leste, oeste = float(v["Niño 1+2"]), float(v["Niño 4"])
        onde = ("concentrado no leste, junto à costa do Peru" if leste - oeste >= 1 and leste >= 0.5 else
                "concentrado no centro do Pacífico" if oeste - leste >= 1 and oeste >= 0.5 else None)
        texto = "; ".join(f"{k} em {pt(float(v[k]), 1, True)}" for k in ("Niño 1+2", "Niño 3", "Niño 3.4", "Niño 4"))
        saida.append({"tema": "Onde", "texto": f"Na semana de {dia}, em °C contra a média dos trópicos: {texto}." + (f" Aquecimento {onde}." if onde else "")})
    if d := estados.get("dipolo"):
        saida.append({"tema": "Atlântico", "texto": f"Dipolo em {pt(d['valor'], 2, True)} °C em {MESES[int(d['mes'][5:7]) - 1]}: {d['leitura']}."})
    # Só a relação firme vira texto: com tantos índices, sempre há alguns acima do limite de 5% por sorte.
    nomes, frases, nada, outras = [x["nome"] for x in rel["linhas"]], [], [], []
    for dim in SUBSISTEMAS:
        firmes = [(nomes[i], m, c["r"]) for i, l in enumerate(rel["dims"][dim]) if i for m, c in enumerate(l, 1) if c and c["firme"]]
        if agora := sorted(((n, v) for n, m, v in firmes if m == rel["mes"]), key=lambda x: -abs(x[1])):
            frases.append(f"no {_NOME[dim]}, com {_lista([f'{n} ({pt(v, 2, True)})' for n, v in agora[:3]])}")
        else:
            nada.append(f"no {_NOME[dim]}")
            if firmes:
                n, m, v = max(firmes, key=lambda x: abs(x[2]))
                outras.append(f"no {_NOME[dim]}, {n} em {MESES[m - 1]} para a ENA de {_trimestre(m % 12 + 1)} ({pt(v, 2, True)})")
    texto = f"A ENA de {ep['depois']} tem relação com os índices " + "; ".join(frases) + "." if frases else ""
    if nada and len(nomes) > 1:
        fim = (f"nenhum dos {len(nomes) - 1} índices" if len(nomes) > 2 else f"o {nomes[1]} não") + " se distingue do acaso."
        texto += f" {_maiuscula(_lista(nada))}, {fim}" if frases else f"Para a ENA de {ep['depois']}, {fim}"
    if outras:
        texto += f" Em outras épocas, a relação mais forte: {'; '.join(outras)}."
    if texto:
        saida.append({"tema": "Relação", "texto": texto.strip()})
    casos = [l for l in ep["linhas"] if l["ano"] != ep["atual"] and l["depois"]["SE"] is not None]
    if len(casos) >= 5:
        partes = [f"{_NOME[d]} {pt(ep['mediana']['depois'][d])}% (todos os anos: {pt(ep['todos']['depois'][d])}%)" for d in SUBSISTEMAS]
        saida.append({"tema": "Episódios", "texto": f"Mediana da ENA de {ep['depois']} nos {len(casos)} casos de {ep['tipo']} moderad{'o' if lado > 0 else 'a'} ou mais forte "
                                                    f"desde {PRIMEIRO_ANO}: {'; '.join(partes)}. Um caso difere muito do outro: veja a tabela."})
    return saida


def resumo() -> dict:
    roni = ler("clima.roni", "Niño 3.4")["anomalia"].dropna()
    ref, versao = ler(ENA, "SE").index[-1], marca()
    ena = {d: ena_seguinte(d, ref.year, versao) for d in LOCAIS}
    estados = {i.id: e for i in INDICES if i.leitura and (e := _estado(i))}
    ep, rel = _episodios(roni, ref, ena), _relacoes(ref, ena, [i for i in INDICES if i.relacao and len(_valores(i))])
    return {"referencia": ref.date().isoformat(), "indices": list(estados.values()), "episodios": ep, "relacoes": rel,
            "fatos": _fatos(estados, roni, ep, rel)}
