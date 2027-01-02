"""Campos meteorológicos: os sistemas do tempo que o GFS e o ECMWF põem na América do Sul nos próximos 14 dias, e a chuva que cada um leva às bacias.

As regras que acham os sistemas estão em sinotica.py, e de onde vêm os campos, em fontes/campos.py. A conta de uma rodada leva uns cinco segundos: é feita
quando a rodada chega e fica guardada ao lado dela, e a página só lê.

Cada rodada vira 18 quadros: o estado das 00Z do dia dela e dos 14 seguintes e, no fim, as médias dos dias 1 a 5, 6 a 10 e 11 a 14.
O dia da chuva vai das 12Z da véspera às 12Z dele, como no resto da central, e o estado das 00Z é o do meio dele. O primeiro quadro não tem chuva.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from . import config, grades, sinotica
from .deposito import guardado, ler_json, manifesto, salvar_json
from .fontes import campos as coleta
from .painel import _dia, _lista, _num, pt
from .quinzena import _sem_repetir
from .sinotica import CLASSES, DIAS, GRADE, JANELA, LIMITES, NOMES, PASSOS, PERIODOS

MODELOS = {"gfs": "GFS", "ecmwf": "ECMWF"}
SISTEMA = {"frente": "as frentes", "ciclone": "os ciclones", "corredor": "o corredor de umidade", "vcan": "o VCAN", "bolivia": "a Alta da Bolívia", "jato": "o jato em altitude"}
# A janela dos mapas dentro de GRADE: os campos vão em células de 1° e a chuva, em 0,5°.
_LINHAS, _COLUNAS = (slice(round((a - c0) / GRADE[1]), round((b - c0) / GRADE[1]) + 1) for a, b, c0 in ((JANELA[0], JANELA[1], GRADE[0]), (JANELA[2], JANELA[3], GRADE[3] - 360)))
GRADE_CAMPOS, GRADE_CHUVA = ((JANELA[0], p, int((JANELA[1] - JANELA[0]) / p) + 1, JANELA[2], p, int((JANELA[3] - JANELA[2]) / p) + 1) for p in (1.0, 0.5))
# O que cada mapa pede, e o passo em que cada campo vai: m/s, m, %, hPa.
GRUPOS = {"250": {"u250": 0.5, "v250": 0.5}, "500": {"z500": 1.0, "desvio500": 1.0}, "850": {"u850": 0.25, "v850": 0.25, "rh850": 1.0}, "superficie": {"msl": 0.1}}
# Até onde um sistema conta para o calendário: a frente e o ciclone que já mexem com a chuva do Brasil, e o trecho do jato que passa por ele.
PERTO = {"frente": (-62, -34, -36), "ciclone": (-66, -28, -42), "jato": (-75, -35, LIMITES["subtropical"])}
BRASIL_SUL = -34                   # a frente que não passa disso não chegou ao Brasil
NA_ALTURA = ((-29.5, "do Rio Grande do Sul"), (-26, "de Santa Catarina"), (-24.7, "do Paraná"), (-22.5, "de São Paulo"), (-21, "do Rio de Janeiro"), (-18, "do Espírito Santo"), (90, "da Bahia"))
DISCORDA = 30                      # mm em 14 dias que os dois modelos precisam diferir em uma bacia para entrar na frase
CITADAS = 3


# ---------------------------------------------------------------- a conta, feita uma vez por rodada

def _arquivo(modelo: str) -> Path:
    return coleta.pasta(modelo) / "sistemas.npz"


def _marca(rodada: date) -> str:
    """Muda quando muda a rodada ou alguma regra."""
    return f"{rodada}:{hashlib.sha1(b''.join(Path(m).read_bytes() for m in (__file__, sinotica.__file__, grades.__file__))).hexdigest()[:12]}"


@guardado
def _areas() -> np.ndarray:
    """Área de cada bacia no contorno do mapa, para somar as 13 sem contar duas vezes as que o Paraná recebe."""
    def anel(a: list[float]) -> float:
        x, y = np.array(a[::2]) * np.cos(np.radians(np.mean(a[1::2]))), np.array(a[1::2])
        return abs(float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))) / 2
    return np.array([sum(anel(a) for a in grades.contornos()["bacias"][b]) for b in grades.BACIAS])


def _nas_bacias(mm: np.ndarray, pesos: np.ndarray | None = None) -> np.ndarray:
    """[..., GRADE] em [..., bacia]. A grade das contas por bacia é um pedaço desta."""
    i, j = (round((d0 - g0) / GRADE[1]) for d0, g0 in ((grades.DIARIA[0], GRADE[0]), (grades.DIARIA[3], GRADE[3])))
    return grades.media_bacias(mm[..., i : i + grades.DIARIA[2], j : j + grades.DIARIA[5]].reshape(*mm.shape[:-2], -1), pesos)


def _no_calendario(c: dict, s: dict, persiste: bool) -> dict:
    """Um número por sistema em um instante, ou None se ele não está ali: latitude em °S, longitude em °O, hPa ou km/h."""
    oeste, leste, sul = PERTO["frente"]
    frente = max(((lat, f["tipo"]) for f in s["frentes"] for lon, lat in f["linha"] if oeste <= lon <= leste and lat >= sul), default=None)
    oeste, leste, sul = PERTO["ciclone"]
    ciclones = [b["hpa"] for b in s["baixas"] if b["nome"] == "ciclone" and oeste <= b["lon"] <= leste and b["lat"] >= sul]
    oeste, leste, sul = PERTO["jato"]  # o eixo de um jato polar também passa pelo Sul do Brasil, antes de descer
    trecho = [c["vento250"][sinotica._celula(x, y)] for j in s["jatos"] for x, y in j["linha"] if oeste <= x <= leste and y >= sul]
    return {
        "frente": frente and [round(-frente[0]), frente[1]], "ciclone": min(ciclones, default=None),
        "corredor": [round(-sinotica.no_meridiano(s["corredor"])), persiste] if s["corredor"] else None,
        "bolivia": s["bolivia"] and round(-s["bolivia"][0]), "vcan": s["vcan"] and round(-s["vcan"][0]),
        "jato": round(3.6 * max(trecho)) if trecho else None, "jbn": s["jbn"] and round(3.6 * s["jbn"]["max"]),
    }


def _calcular(modelo: str, rodada: date) -> dict[str, np.ndarray]:
    bruto, mm = coleta.abrir(modelo, rodada)
    r = sinotica.analisar(lambda h: {n: bruto[n][PASSOS.index(h)] for n in NOMES}, mm)
    quadros = r["dias"] + r["medias"]
    zcas = {d for a, b in r["zcas"] for d in range(a, b + 1)}
    por_classe = np.concatenate([r["por_classe"], [r["por_classe"][de - 1 : ate].sum(axis=0) for de, ate in PERIODOS]])  # [quadro, classe, GRADE], a partir do segundo quadro
    total, contorno = por_classe.sum(axis=1), _nas_bacias(por_classe, grades.pesos_contorno())
    soma = contorno @ _areas()
    resumo = {
        "sistemas": [s for _, s in quadros], "zcas": r["zcas"], "calendario": [_no_calendario(c, s, d in zcas) for d, (c, s) in enumerate(r["dias"])],
        "bacias": np.round(_nas_bacias(por_classe), 2).tolist(), "numeros": np.round(contorno.sum(axis=1), 1).tolist(),
        "partes": np.round(100 * soma / np.maximum(soma.sum(axis=1, keepdims=True), 1e-9), 1).tolist(),
    }
    na_tela = lambda n: np.array([c[n][_LINHAS, _COLUNAS][::2, ::2] for c, _ in quadros], np.float32)
    return {n: na_tela(n) for g in GRUPOS.values() for n in g} | {
        "chao": np.mean([c["sp"][_LINHAS, _COLUNAS] for c, _ in r["dias"]], axis=0, dtype=np.float32)[None], "mm": total[:, _LINHAS, _COLUNAS],
        "classe": por_classe[:, :, _LINHAS, _COLUNAS].argmax(axis=1).astype(np.uint8), "resumo": np.array(json.dumps(resumo, ensure_ascii=False)),
    }


def derivar(aviso=lambda _: None) -> dict[str, str]:
    """Acha os sistemas da rodada mais nova de cada modelo, se ainda não achou. Devolve os erros."""
    guarda, erros = config.ESTADO / "campos.json", {}
    marcas = ler_json(guarda) or {}
    for modelo, nome in MODELOS.items():
        if not (tem := coleta.guardadas(modelo)) or (marcas.get(modelo) == (agora := _marca(tem[-1])) and _arquivo(modelo).exists()):
            continue
        aviso(f"{nome}: sistemas do tempo na rodada de {tem[-1]:%d/%m}")
        try:
            feito = _calcular(modelo, tem[-1])
            parte = _arquivo(modelo).with_suffix(".parte.npz")
            np.savez_compressed(parte, rodada=np.array(tem[-1].isoformat()), **feito)
            parte.replace(_arquivo(modelo))
            marcas[modelo] = agora
        except Exception as e:  # como nas séries: um problema aqui não derruba o resto
            erros[f"campos_{modelo}"] = f"{type(e).__name__}: {e}"[:300]
    salvar_json(guarda, marcas)
    return erros


# ---------------------------------------------------------------- o que vai para a tela

_LETRAS = "".join(chr(x) for x in range(32, 127) if chr(x) not in '"\\')  # as 93 que o JSON não muda; a do meio é a diferença zero
_MEIO = len(_LETRAS) // 2


def _escrever(k: np.ndarray) -> str:
    return np.frombuffer(_LETRAS.encode(), np.uint8)[k].tobytes().decode()


def _em_letras(v: np.ndarray, q: float) -> dict:
    """[quadro, latitude, longitude] em uma letra por célula: de quantos passos de `q` ela difere da célula à esquerda e, na primeira coluna, da de baixo.

    Comprimido, fica com a metade do tamanho de um byte por célula, sem perder os detalhes onde o campo é liso. Se uma diferença não cabe nas letras, o passo cresce."""
    while True:
        k = np.rint(v / q).astype(int)
        d = np.diff(k, axis=2, prepend=0)
        d[:, 1:, 0], d[:, 0, 0] = np.diff(k[:, :, 0], axis=1), 0
        if np.abs(d).max() <= _MEIO:
            return {"q": q, "base": k[:, 0, 0].tolist(), "letras": _escrever(d + _MEIO)}
        q = round(1.25 * q, 4)


@guardado
def _abrir(modelo: str) -> dict:
    with np.load(_arquivo(modelo)) as z:
        return {n: z[n] for n in z.files}


def _tem() -> list[str]:
    if not (quais := [m for m in MODELOS if _arquivo(m).exists()]):
        raise FileNotFoundError("Ainda sem dados dos campos meteorológicos. Atualize a central para baixar.")
    return quais


def mapa(grupo: str) -> dict:
    """Os campos de um dos mapas, [quadro, latitude, longitude], em cada modelo. A chuva vai em raiz quadrada, com o sistema que mais trouxe chuva a cada célula."""
    modelos = {m: _abrir(m) for m in _tem()}
    if grupo == "chuva":
        return {"grade": GRADE_CHUVA, "modelos": {m: {"mm": _em_letras(np.sqrt(z["mm"]), 0.1), "classe": _escrever(z["classe"])} for m, z in modelos.items()}}
    saida = {"grade": GRADE_CAMPOS, "modelos": {m: {n: _em_letras(z[n], q) for n, q in GRUPOS[grupo].items()} for m, z in modelos.items()}}
    if grupo == "850":  # onde o chão passa deste nível, o campo não existe
        saida["chao"] = {"grade": GRADE_CHUVA, **_em_letras(next(iter(modelos.values()))["chao"], 4.0)}
    return saida


# ---------------------------------------------------------------- em palavras

def _ao_sul(lat: float) -> str:
    return f"{pt(-lat)}°S, na altura {next(nome for limite, nome in NA_ALTURA if lat < limite)}"


def _fato_corredor(quem: dict) -> dict:
    """Por quantos dias seguidos cada modelo mantém o corredor de umidade."""
    n = LIMITES["zcas_dias"]
    quando = lambda m, a, b: f"de {m['dia'](a)} " + ("até o fim da rodada" if b == DIAS else f"a {m['dia'](b)}")
    com = [f"{_lista([quando(m, a, b) for a, b in m['zcas']])} no {nome}" for nome, m in quem.items() if m["zcas"]]
    if com:
        texto = f"O corredor fica no mesmo lugar por {n} dias ou mais, o padrão da ZCAS, {_lista(com)}."
    else:
        texto = f"{'Nenhum dos dois modelos mantém' if len(quem) > 1 else 'O modelo não mantém'} o corredor no mesmo lugar por {n} dias, o que a ZCAS pede."
    for nome, m in quem.items():
        if not m["zcas"]:
            dias = sum(1 for d in m["calendario"] if d["corredor"])
            texto += f" No {nome}, ele aparece em {dias} {'dia' if dias == 1 else 'dias'}, sem persistir." if dias else f" No {nome}, ele não aparece."
    return {"tema": "Corredor de umidade", "texto": texto}


def _fato_frentes(quem: dict) -> dict:
    """A frente que mais avança em cada modelo."""
    partes, nenhuma = [], []
    for nome, m in quem.items():
        lat, d = max(((-x["frente"][0], -d) for d, x in enumerate(m["calendario"]) if d and x["frente"]), default=(-90, 0))
        if lat >= BRASIL_SUL:
            partes.append(f"a {_ao_sul(lat)}, em {m['dia'](-d)} no {nome}")
        else:
            nenhuma.append(nome)
    texto = f"A frente que mais avança chega {', e '.join(partes)}." if partes else f"{'Nos dois modelos, nenhuma' if len(quem) > 1 else 'Nenhuma'} frente chega ao Brasil em {DIAS} dias."
    if partes and nenhuma:
        texto += f" No {nenhuma[0]}, nenhuma chega ao Brasil."
    return {"tema": "Frentes", "texto": texto}


def _nos_dias(m: dict, chave: str) -> np.ndarray:
    """A soma dos 14 dias de uma conta por quadro."""
    return np.array(m[chave][:DIAS]).sum(axis=0)


def _fato_origem(quem: dict) -> dict:
    """De que sistemas vem a chuva dos 14 dias na área das 13 bacias."""
    partes = {}
    for nome, m in quem.items():
        por_classe = (np.array(m["partes"][:DIAS]) / 100 * (np.array(m["numeros"][:DIAS]) @ _areas())[:, None]).sum(axis=0)  # a parte de cada dia pesa pela chuva dele
        partes[nome] = dict(zip(CLASSES, 100 * por_classe / max(por_classe.sum(), 1e-9)))
    nomes, principal = list(quem), sorted(SISTEMA, key=lambda k: -sum(p[k] for p in partes.values()))[:2]
    em = lambda k: _lista([f"{pt(partes[n][k])}%" for n in nomes])
    trazem = "trazem" if SISTEMA[principal[0]].split()[0] in ("as", "os") else "traz"
    primeiro = _lista([f"{pt(partes[n][principal[0]])}%{'' if i else f' da chuva de {DIAS} dias'} no {n}" for i, n in enumerate(nomes)])
    return {"tema": "O que traz a chuva", "texto": f"Na área das {len(grades.BACIAS)} bacias, {SISTEMA[principal[0]]} {trazem} {primeiro}; {SISTEMA[principal[1]]}, {em(principal[1])}. Convecção local e outros, {em('outros')}."}


def _fato_diferenca(quem: dict) -> dict | None:
    """Onde a chuva dos dois modelos mais se afasta, e qual sistema explica."""
    if len(quem) < 2 or len({m["rodada"] for m in quem.values()}) > 1:
        return None
    (na, a), (nb, b) = ((nome, _nos_dias(m, "bacias")) for nome, m in quem.items())  # [classe, bacia]
    bacias, dif = list(grades.BACIAS), (b - a).sum(axis=0)
    quais = sorted(_sem_repetir([x for x, v in zip(bacias, dif) if abs(v) >= DISCORDA]), key=lambda x: -abs(dif[bacias.index(x)]))
    if not quais:
        return {"tema": "GFS e ECMWF", "texto": f"Em {DIAS} dias, os dois modelos diferem por menos de {DISCORDA} mm em todas as bacias."}
    partes = []
    for maior, menor, x, y, lado in ((nb, na, b, a, 1), (na, nb, a, b, -1)):
        k = [bacias.index(q) for q in quais if lado * dif[bacias.index(q)] > 0][:CITADAS]
        if k:
            partes.append(f"o {maior} prevê mais chuva que o {menor} em {_lista([f'{grades.BACIAS[bacias[i]][0]} ({pt(x[:, i].sum())} e {pt(y[:, i].sum())} mm)' for i in k])}")
    k = [bacias.index(q) for q in quais]
    lado = np.sign(dif[k].sum())
    explica = lado * (b - a)[:, k].sum(axis=1)
    i = int(explica.argmax())
    porque = f" Quase tudo vem {_DE[CLASSES[i]]}." if explica[i] >= 0.8 * abs(dif[k].sum()) else f" A maior parte vem {_DE[CLASSES[i]]}." if explica[i] >= 0.5 * abs(dif[k].sum()) else ""
    return {"tema": "GFS e ECMWF", "texto": f"Em {DIAS} dias, {'; '.join(partes)}.{porque if len(partes) == 1 else ''}"}


_DE = {"frente": "das frentes", "ciclone": "dos ciclones", "corredor": "do corredor de umidade", "vcan": "do VCAN", "bolivia": "da Alta da Bolívia", "jato": "do jato em altitude", "outros": "da convecção local e de outros sistemas"}


def resumo() -> dict:
    m, quem = manifesto(), {}
    for id in _tem():
        z = _abrir(id)
        rodada = date.fromisoformat(str(z["rodada"]))
        quem[MODELOS[id]] = json.loads(str(z["resumo"])) | {"id": id, "rodada": rodada.isoformat(), "dia": lambda d, r=rodada: _dia((r + timedelta(days=d)).isoformat())}
    fatos = [f for faz in (_fato_corredor, _fato_frentes, _fato_origem, _fato_diferenca) if (f := faz(quem))]
    return {
        "modelos": {x["id"]: {k: v for k, v in x.items() if k not in ("id", "dia")} | {
            "nome": nome, "ref": {"nome": nome, "rodada": f"{x['rodada']}T00:00Z", "lido": (m.get(f"campos_{x['id']}/{x['rodada']}.npz") or {}).get("baixado")}} for nome, x in quem.items()},
        "bacias": [{"id": b, "nome": nome, "subsistema": sub} for b, (nome, sub) in grades.BACIAS.items()], "classes": CLASSES, "periodos": PERIODOS,
        "limites": {k: _num(v, 6) for k, v in LIMITES.items()}, "alcance": sinotica.ALCANCE, "fatos": fatos,
    }
