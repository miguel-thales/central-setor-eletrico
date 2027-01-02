"""Chuva observada: quanto caiu nas últimas 24 horas e nos últimos 3, 7 e 14 dias, pelo MERGE, e quanto GEFS e ECMWF erraram nos mesmos dias.

O erro, que a tela chama de anomalia, é sempre previsto menos observado. Cada período se compara com a rodada das 00Z de tantos dias antes quantos ele tem:
os últimos 7 dias, com o que se previa 7 dias atrás. Os mm são os que cada fonte publica. De onde vem cada dia está em fontes/merge.py.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import grades
from .deposito import guardado, manifesto
from .fontes import chuva, merge
from .fontes.merge import PERIODOS
from .painel import _dia, _lista, _num, pt
from .quinzena import NOMES, SECA_DIA, _sem_repetir

FORTE = {1: 5, 3: 10, 7: 20, 14: 20}  # mm a partir dos quais a chuva ou o erro entra na frase: onde o mapa do erro ganha cor
CITADAS = 4                           # bacias por frase
COMPARAVEIS = 5                       # dias com MERGE do dia e montado, no mínimo, para dizer quanto um difere do outro
_TEMA = {1: "Últimas 24 horas", 7: "Últimos 7 dias"}


def _por_bacia(v: np.ndarray | None, pesos: np.ndarray | None = None) -> dict | None:
    return None if v is None else {b: _num(x, 2) for b, x in zip(grades.BACIAS, grades.media_bacias(v, pesos))}


# ---------------------------------------------------------------- na grade

def _previsto(modelo: str, rodada: date, n: int) -> np.ndarray | None:
    """Chuva que a rodada previu para os `n` dias seguintes a ela, em mm por célula."""
    if modelo == "ecmwf":
        return merge.soma_ecmwf(rodada, n)
    a = chuva.pasta(modelo) / f"{rodada}.npz"
    if not a.exists():
        return None
    with np.load(a) as z:
        return z["mm"][:n].sum(axis=0, dtype=float)


@guardado
def _campos() -> dict:
    """O último dia observado e os períodos que acabam nele. Se falta um dia, falta o período que passa por ele."""
    if not (tem := merge.dias()):
        raise FileNotFoundError("Ainda sem dados da chuva observada do MERGE, do INPE. Atualize a central para baixar.")
    ate, periodos = tem[-1], []
    janela = [ate - timedelta(days=k) for k in reversed(range(max(PERIODOS)))]
    dias = {d: merge.abrir(d) for d in janela if d in tem}
    for n in PERIODOS:
        rodada, falta = ate - timedelta(days=n), [d for d in janela[-n:] if d not in dias]
        previstos = {m: v for m in NOMES if (v := _previsto(m, rodada, n)) is not None}
        periodos.append({"dias": n, "rodada": rodada, "falta": falta, "previstos": previstos, **{k: None if falta else sum(dias[d][k] for d in janela[-n:]) for k in ("mm", "fino")}})
    return {"ate": ate, "janela": janela, "dias": dias, "montados": [d for d, v in dias.items() if v["montado"]], "periodos": periodos}


def _tela(v: np.ndarray, grade: tuple) -> dict:
    """[período, célula] no formato dos mapas, só em terra firme: um inteiro de 8 bits por célula, e -128 é falta. Vai a raiz quadrada, com o sinal, e
    `escala` diz quanto vale um passo em cada período: a garoa não perde detalhe por causa do temporal."""
    celulas = grades.terra(grade)
    raiz = np.sign(v[:, celulas]) * np.sqrt(np.abs(v[:, celulas]))
    escala = np.maximum(np.abs(np.nan_to_num(raiz)).max(axis=1), 0.1) / 127
    bruto = np.where(np.isfinite(raiz), np.rint(np.nan_to_num(raiz) / escala[:, None]), -128).astype(np.int8)
    meses = pd.period_range("2000-01", periods=len(v), freq="M")  # o formato é por mês; aqui cada um é um período
    return grades.Campo(grade, celulas, meses, bruto, 1.0).tela() | {"escala": [float(f"{x:.5g}") for x in escala]}


def mapa() -> dict:
    """A chuva de cada período na grade fina e, na das contas, a mesma chuva e o erro de cada modelo."""
    periodos = _campos()["periodos"]
    vazio = lambda grade: np.full(grade[2] * grade[5], np.nan)
    juntos = lambda campos, grade: np.array([vazio(grade) if v is None else v for v in campos])
    observado, saida = juntos([p["mm"] for p in periodos], grades.DIARIA), {"desenho": _tela(juntos([p["fino"] for p in periodos], grades.FINA), grades.FINA), "modelos": {}}
    campos = {None: observado, **{m: juntos([p["previstos"].get(m) for p in periodos], grades.DIARIA) - observado for m in NOMES if any(m in p["previstos"] for p in periodos)}}
    for m, v in campos.items():
        t = _tela(v, grades.DIARIA)
        parte = {k: t.pop(k) for k in ("b64", "escala")}
        saida["grade"] = t
        if m is None:
            saida["observado"] = parte
        else:
            saida["modelos"][m] = parte
    # O número que o mapa escreve em cada bacia é a média da área em que ele está. No Paraná, é outro que o do resumo, que conta também as bacias de cima.
    escritos = lambda campos: [_por_bacia(v, grades.pesos_contorno()) for v in campos]
    saida["numeros"] = {"observado": escritos(p["mm"] for p in periodos), **{m: escritos(p["previstos"].get(m) for p in periodos) for m in saida["modelos"]}}
    return saida


# ---------------------------------------------------------------- por bacia e em palavras

_inteiro = lambda v: int(np.floor(v + 0.5))  # como a tela arredonda


def _caiu(p: dict) -> dict | None:
    """Onde mais choveu no período e onde quase não choveu."""
    mm, n = p["observado"], p["dias"]
    if mm is None:
        return None
    mais = sorted(_sem_repetir([b for b in grades.BACIAS if mm[b] >= FORTE[n]]), key=lambda b: -mm[b])[:CITADAS]
    secas = [b for b in grades.BACIAS if mm[b] < SECA_DIA * n]
    texto = f"Choveu mais em {_lista([f'{grades.BACIAS[b][0]} ({pt(_inteiro(mm[b]))} mm)' for b in mais])}." if mais else f"Nenhuma bacia chegou a {FORTE[n]} mm."
    if secas:
        onde = _lista([grades.BACIAS[b][0] for b in _sem_repetir(secas)]) if len(secas) <= CITADAS else f"{len(secas)} das {len(grades.BACIAS)} bacias"
        texto += f" Menos de 1 mm{'' if n == 1 else ' por dia'} em {onde}."
    return {"tema": _TEMA[n], "texto": texto}


def _contra(p: dict) -> dict | None:
    """Onde os modelos erraram para o mesmo lado."""
    modelos, n = [m for m in NOMES if m in p["modelos"]], p["dias"]
    if p["observado"] is None or not modelos:
        return None
    dif = {b: [_inteiro(p["modelos"][m]["mm"][b]) - _inteiro(p["observado"][b]) for m in modelos] for b in grades.BACIAS}  # dos números mostrados, como na tabela
    dois, partes = len(modelos) == 2, []
    for nome, lado in (("mais", 1), ("menos", -1)):
        quais = sorted(_sem_repetir([b for b in dif if all(lado * x >= FORTE[n] for x in dif[b])]), key=lambda b: -lado * sum(dif[b]))[:CITADAS]
        if quais:
            partes.append(f"{nome}{' chuva do que caiu' if not partes else ''} em {_lista([f'{grades.BACIAS[b][0]} ({_lista([pt(x, sinal=True) for x in dif[b]])} mm)' for b in quais])}")
    quem = "GEFS e ECMWF" if dois else f"O {NOMES[modelos[0]]}"
    texto = (f"{quem} {'previram' if dois else 'previu'} {', e '.join(partes)}." if partes
             else f"{quem} não {'erraram juntos' if dois else 'errou'} por {FORTE[n]} mm ou mais em nenhuma bacia.")
    return {"tema": f"Previsão para {'as últimas 24 horas' if n == 1 else f'os últimos {n} dias'}", "texto": texto}


def _montagem() -> dict | None:
    """Quanto o MERGE+GFS somou do MERGE do dia, na média das bacias, nos últimos dias que têm os dois."""
    ambos = sorted({*chuva.guardadas("merge")} & {*chuva.guardadas("montada")})[-merge.MONTADOS :]
    if len(ambos) < COMPARAVEIS:
        return None
    soma = {}
    for fonte in ("montada", "merge"):
        campos = []
        for d in ambos:
            with np.load(chuva.pasta(fonte) / f"{d}.npz") as z:
                campos.append(z["mm"].astype(float))
        soma[fonte] = float(grades.media_bacias(np.array(campos)).sum())
    return {"dias": len(ambos), "pct": _num(100 * soma["montada"] / soma["merge"], 0)} if soma["merge"] > 0 else None


def resumo() -> dict:
    c, m, bacias = _campos(), manifesto(), list(grades.BACIAS)
    iso = lambda d: d.isoformat()
    lido = lambda fonte, d: (m.get(f"chuva_{fonte}/{d}.npz") or {}).get("baixado")
    montado, diario = c["ate"] in c["montados"], {d: _por_bacia(v["mm"]) for d, v in c["dias"].items()}
    periodos = [{
        "dias": p["dias"], "inicio": iso(p["rodada"]), "fim": iso(c["ate"]), "falta": [iso(d) for d in p["falta"]], "observado": _por_bacia(p["mm"]),
        "modelos": {k: {"rodada": iso(p["rodada"]), "mm": _por_bacia(v), "ref": {"nome": NOMES[k], "rodada": f"{p['rodada']}T00:00Z", "lido": lido("ecmwf_somas" if k == "ecmwf" else k, p["rodada"])}} for k, v in p["previstos"].items()},
    } for p in c["periodos"]]
    return {
        "ate": iso(c["ate"]), "montados": [iso(d) for d in c["montados"]], "montagem": _montagem(),
        "ref": {"nome": "MERGE+GFS, INPE e NOAA" if montado else "MERGE, INPE", "ate": f"{c['ate']}T09:00", "lido": lido("montada" if montado else "merge", c["ate"])},
        "bacias": [{"id": b, "nome": nome, "subsistema": sub} for b, (nome, sub) in grades.BACIAS.items()], "periodos": periodos,
        "diario": {"dias": [iso(d) for d in c["janela"]], "mm": {b: [(diario.get(d) or {}).get(b) for d in c["janela"]] for b in bacias}},
        "fatos": [f for faz in (_caiu, _contra) for p in periodos if p["dias"] in _TEMA and (f := faz(p))],
    }
