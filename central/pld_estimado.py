"""PLD hora a hora, estimado da carga líquida do SIN.

Enquanto a carga líquida é baixa, sobram água, vento e sol e o PLD fica no piso; de certo ponto em diante ele sobe depressa. Esse ponto e a
subida mudam de uma semana para a outra, com a chuva, os reservatórios e as térmicas. Por isso a curva não é fixa: ela sai sempre dos últimos
45 dias. Para cada hora à frente, contam as horas passadas com carga líquida parecida (3 GW de distância já reduzem o peso) e recentes (o peso
cai à metade a cada 3 dias). Os preços delas dão a mediana, a faixa de 80% e a chance de a hora sair do piso. O último dia com preço acerta o
nível: a curva leva 70% do que errou nele. O PLD de cada submercado tem a própria curva, sempre contra a carga líquida do SIN.

Quanto mais longe o dia, menos se sabe da carga líquida dele e de onde a curva vai estar. Por isso a conta olha também cargas líquidas acima e
abaixo da estimada, até 6,5 GW de distância no 14º dia. Sem isso a faixa e a chance de sair do piso ficavam seguras demais.

A mediana é o melhor palpite para uma hora; o valor esperado é a média de tudo o que pode acontecer, e fica acima dela quando a hora pode sair
do piso e o preço, disparar.

Até a sexta-feira, o DESSEM já calculou o custo marginal (CMO) de cada hora, com o que a carga líquida não mostra: a rede, as usinas em manutenção e
o valor da água. Quando a central tem o deck do dia (dessem.py), as horas dele entram na mesma conta, ao lado das passadas: cada uma com a carga
líquida que o modelo atendeu e o CMO entre o piso e o teto. As do próprio dia estimado valem quatro vezes uma hora de hoje; as dos outros dias,
metade de uma. O PLD do primeiro dia do deck vem pronto no resultado dele.

Sem o deck, e depois da sexta-feira, é só a curva: ela não enxerga restrição de transmissão, manutenção nem o custo da água que uma revisão do PMO
ainda vai trazer. Um valor novo da água só entra quando aparece no preço. O erro de cada antecedência vem de prova.py, que refez a conta em dias
passados só com o que se sabia neles. Dali em diante, a central guarda o que estimou para cada dia antes de a CCEE publicar o preço, e a página
mostra os dois lado a lado.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import config, dessem, liquida, vento
from .deposito import guardado
from .fontes import acervo
from .painel import CURTO, _dia, _lista, _num, pt
from .regulatorio import limites_pld
from .series import SUBSISTEMAS, arquivo, ler

JANELA, MINIMO = 45, 10          # dias que fazem a curva, e com menos que isso não há curva
MEIA_VIDA = 3.0                  # dias em que o peso cai à metade
LARGURA = 3.0                    # GW
ABRE = 2.0                       # GW²: a variância que cada dia mais longe soma à carga líquida estimada
ACERTO, LARGURA_DO_ACERTO = 0.7, 2.5  # parte do erro do último dia que se leva, e com que largura ele se mede
SOLTA = 0.02                     # por dia à frente: o quanto o nível do preço pode andar
FORA = 1.0                       # R$/MWh acima do piso para dizer que a hora saiu dele
MUDA = 3.0                       # R$/MWh na média do dia: menos que isso, o deck só confirma a conta
QUANTIS = (0.1, 0.5, 0.9)
COLUNAS = ("p10", "p50", "p90", "esperado")  # o que a conta dá para cada hora
_NOS = np.array([-1.28, -0.52, 0.0, 0.52, 1.28])  # cinco pontos de uma normal, de mesmo peso
PUBLICA = 16                     # hora em que a CCEE costuma publicar o preço do dia seguinte: depois disso já não é estimativa
ARQUIVO = config.RAIZ / "referencias" / "pld_estimado"  # o que a central estimou, um arquivo por mês
JUNTAR = 7                       # dias que se acumulam antes de ir para o repositório
CONFERIR = 30                    # dias passados refeitos com o programa do ONS
_DIA = pd.Timedelta(days=1)
SEMANA = "segunda terça quarta quinta sexta sábado domingo".split()


# ---------------------------------------------------------------- a conta

def _quantis(v: np.ndarray, w: np.ndarray, qs) -> np.ndarray:
    """[caso, quantil] dos valores `v`, com os pesos de cada caso nas linhas de `w`."""
    o = np.argsort(v)
    v, w = v[o], w[:, o]
    c = np.cumsum(w, axis=1)
    c = (c - 0.5 * w) / c[:, -1:]
    return np.stack([v[np.minimum((c < q).sum(axis=1), len(v) - 1)] for q in qs], axis=1)


def _pesos(alvo: np.ndarray, x: np.ndarray, idade: np.ndarray, largura: float) -> np.ndarray:
    """[alvo, hora passada]: quanto cada hora conta, somando 1 em cada linha."""
    a = -np.log(2) * idade / MEIA_VIDA - 0.5 * ((alvo[:, None] - x[None]) / largura) ** 2
    w = np.exp(a - a.max(axis=1, keepdims=True))
    return w / w.sum(axis=1, keepdims=True)


def estimar(alvo: np.ndarray, piso: float, teto: float, x: np.ndarray, y: np.ndarray, pisos: np.ndarray, idade: np.ndarray, a_frente: int, deck: tuple | None = None) -> tuple[np.ndarray, np.ndarray]:
    """[hora, COLUNAS] em R$/MWh, e a chance de cada hora sair do piso, para as cargas líquidas em `alvo`, em GW.

    x, y: carga líquida e PLD dos dias passados, [dia, hora], do mais antigo ao mais novo; pisos e idade: por dia. a_frente: dias do último preço
    conhecido até o dia estimado. A hora que ficou no piso vale o piso do dia estimado: em janeiro ele muda. deck: as horas que o DESSEM já calculou
    para os dias à frente, de do_deck(); entram ao lado das passadas.
    """
    v, idades, chao = y.ravel(), np.repeat(idade, 24), np.repeat(pisos, 24)
    solta, nivel = v > chao + FORA, 1.0
    if len(x) > 1:  # o que a curva dos dias anteriores teria dito para o último, só nas horas em que os dois saíram do piso
        antes = _quantis(v[:-24], _pesos(x[-1], x[:-1].ravel(), idades[:-24], LARGURA_DO_ACERTO), (0.5,))[:, 0]
        as_duas = (antes > pisos[-1] + FORA) & (y[-1] > pisos[-1] + FORA)
        if as_duas.sum() >= 6:
            nivel = float(np.exp(ACERTO * np.median(np.log(y[-1][as_duas] / antes[as_duas]))))
    alvo, longe = np.asarray(alvo, float), np.sqrt(ABRE * max(a_frente - 1, 0))
    horas, v = x.ravel(), v * nivel
    if deck is not None:
        xd, yd, pisos_d, valem = deck
        horas, v, solta = np.r_[horas, xd.ravel()], np.r_[v, yd.ravel()], np.r_[solta, yd.ravel() > np.repeat(pisos_d, 24) + FORA]
        idades = np.r_[idades, np.repeat(-MEIA_VIDA * np.log2(valem), 24)]  # o que cada hora vale, na forma da idade que daria esse peso
    w = np.mean([_pesos(alvo + n * longe, horas, idades, LARGURA) for n in (_NOS if longe else (0.0,))], axis=0)
    valores = np.stack([np.where(solta, np.clip(v * np.exp(SOLTA * a_frente * n), piso, teto), piso) for n in _NOS])
    return np.column_stack([_quantis(valores.ravel(), np.tile(w, len(_NOS)), QUANTIS), w @ valores.mean(axis=0)]), w @ solta


def limiar(x: np.ndarray, y: np.ndarray, pisos: np.ndarray, idade: np.ndarray) -> float | None:
    """GW de carga líquida a partir dos quais a hora tem mais chance de sair do piso do que de ficar nele. None: nem as mais pesadas costumam sair."""
    eixo = np.arange(np.floor(x.min()), np.ceil(x.max()) + 0.25, 0.25)
    chance = _pesos(eixo, x.ravel(), np.repeat(idade, 24), LARGURA) @ (y.ravel() > np.repeat(pisos, 24) + FORA)
    abaixo = np.flatnonzero(chance < 0.5)
    return float(eixo[0]) if not len(abaixo) else None if abaixo[-1] == len(eixo) - 1 else float(eixo[abaixo[-1] + 1])


# ---------------------------------------------------------------- os dados

def _limites(dias) -> tuple[np.ndarray, np.ndarray]:
    """Piso e teto horário de cada dia. Ano que a ANEEL ainda não definiu fica com os do último."""
    por_ano = {l["ano"]: l for l in limites_pld()}
    do = lambda d: por_ano.get(d.year) or por_ano[max(por_ano)]
    return tuple(np.array([do(d)[c] for d in dias], float) for c in ("minimo", "maximo_horario"))


def do_deck(deck: dessem.Deck | None, s: str, ultimo: pd.Timestamp, alvo: pd.Timestamp) -> tuple | None:
    """Os dias do deck depois do último com preço, como estimar() os recebe: a carga líquida que o modelo atendeu, em GW, e o CMO entre o piso e o teto,
    [dia, hora], e, por dia, o piso e quanto vale cada hora dele. As do dia estimado valem mais. None: não há deck que sirva."""
    vale = deck.frescor(ultimo) if deck else 0
    dias = deck.dias[deck.dias > ultimo] if vale else ()
    if not len(dias):
        return None
    piso, teto = _limites(dias)
    return (deck.liquida().loc[dias].to_numpy() / 1000, np.clip(deck.cmo[s].loc[dias].to_numpy(), piso[:, None], teto[:, None]), piso,
            vale * np.where(dias == alvo, dessem.NO_DIA, dessem.NOS_OUTROS))


def precos(desde: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """submercado -> [dia x hora] do PLD publicado, só dos dias inteiros."""
    if not arquivo("pld.horario").exists():
        raise FileNotFoundError("Ainda sem dados do PLD horário. Atualize a central para baixar.")
    saida = {s: liquida._por_hora(ler("pld.horario", s, desde.date().isoformat())["pld"]) for s in SUBSISTEMAS}
    dias = saida["SE"].index
    for t in saida.values():
        dias = dias.intersection(t.index)
    return {s: t.loc[dias] for s, t in saida.items()}


class Passado:
    """Os dias que já têm carga líquida programada, [dia x hora] em GW, e preço."""

    def __init__(self, conhecida: pd.DataFrame, do_pld: dict[str, pd.DataFrame]):
        self.dias = conhecida.index.intersection(do_pld["SE"].index)
        self.x, self.pisos = conhecida.loc[self.dias].to_numpy(), _limites(self.dias)[0]
        self.y = {s: do_pld[s].loc[self.dias].to_numpy() for s in SUBSISTEMAS}

    def ate(self, i: int, s: str) -> tuple:
        """O que a conta usa para estimar depois do dia de posição `i`: carga líquida, preço, pisos e idade."""
        q = np.arange(max(0, i - JANELA + 1), i + 1)
        idade = (self.dias[i] - self.dias[q]).days.to_numpy()
        q, idade = q[idade < JANELA], idade[idade < JANELA]
        return self.x[q], self.y[s][q], self.pisos[q], idade


class _Base(Passado):
    """O passado, a previsão da carga líquida e o que ela diz dos dias que ainda não têm preço."""

    def __init__(self):
        e = liquida.prever()
        ja, deck = e["conhecida"] / 1000, e["deck"]
        self.previsao, self.precos, self.deck = e, precos(ja.index[0]), deck
        self.pld_do_deck = bool(deck and deck.dia == self.precos["SE"].index[-1] + _DIA)
        if self.pld_do_deck:  # o portal de dados abertos ainda não o trouxe
            self.precos = {s: pd.concat([t, pd.DataFrame([deck.pld[s]], [deck.dia], t.columns)]) for s, t in self.precos.items()}
        super().__init__(ja, self.precos)
        if len(self.dias) < MINIMO:
            raise FileNotFoundError("Ainda sem dados bastantes de PLD e de programa do ONS para estimar o preço.")
        self.ultimo = self.precos["SE"].index[-1]
        self.alvo, self.sem_deck = (pd.concat([ja[ja.index > self.ultimo], e[c][e[c].index > self.ultimo] / 1000]) for c in ("liquida", "sem_deck"))


@guardado
def prever() -> dict:
    """dias, e por submercado: precos [dia, hora, COLUNAS] e chance [dia, hora]. sem_deck: os precos que a central daria sozinha; vazio quando não há deck que mude a conta."""
    b = _Base()
    dias = b.alvo.index
    if not len(dias):
        raise FileNotFoundError("Ainda sem dados da carga líquida depois do último dia com PLD.")
    piso, teto = _limites(dias)
    saida = {"base": b, "dias": dias, "piso": piso, "teto": teto, "precos": {}, "chance": {}, "sem_deck": {}}
    for s in SUBSISTEMAS:
        passado, pares = b.ate(len(b.dias) - 1, s), [do_deck(b.deck, s, b.dias[-1], d) for d in dias]
        conta = lambda alvo, quais: [estimar(alvo.loc[d].to_numpy(), piso[i], teto[i], *passado, (d - b.dias[-1]).days, quais[i]) for i, d in enumerate(dias)]
        saida["precos"][s], saida["chance"][s] = (np.stack(x) for x in zip(*conta(b.alvo, pares)))
        if any(x is not None for x in pares) or not b.alvo.equals(b.sem_deck):
            saida["sem_deck"][s] = np.stack([q for q, _ in conta(b.sem_deck, [None] * len(dias))])
    return saida


# ---------------------------------------------------------------- o que já se estimou

def _aberto():
    return config.ESTADO / "pld_estimado.csv"


_COLUNAS = ["dia", "hora", "feita", "deck", "liquida", *(f"{s}_{c}" for s in SUBSISTEMAS for c in COLUNAS)]  # deck: o dia do que entrou na conta, ou nada


def _ler_csv(a) -> pd.DataFrame:
    t = pd.read_csv(a, sep=";", parse_dates=["dia", "feita"], dtype={"deck": str})
    return t.assign(deck=t["deck"].fillna("") if "deck" in t else "")


def estimado() -> pd.DataFrame:
    """Uma linha por dia e hora, do que foi para o repositório e do que ainda está só no disco."""
    partes = [_ler_csv(a) for a in [*sorted(ARQUIVO.glob("????-??.csv")), _aberto()] if a.exists()]
    if not partes:
        return pd.DataFrame(columns=_COLUNAS).astype({"dia": "datetime64[ns]", "feita": "datetime64[ns]"})
    return pd.concat(partes, ignore_index=True).drop_duplicates(["dia", "hora"], keep="first").sort_values(["dia", "hora"], ignore_index=True)


def guardar(agora: datetime | None = None) -> bool:
    """Anota a estimativa do dia seguinte enquanto a CCEE não publica o preço dele. Vale a última antes das 16h; `feita` é desde quando ela é esta."""
    agora = agora or datetime.now()
    try:
        p = prever()
    except FileNotFoundError:
        return False
    alvo = pd.Timestamp(agora.date() + timedelta(days=1))
    if agora.hour >= PUBLICA or alvo not in p["dias"]:
        return False
    i = p["dias"].get_loc(alvo)
    t = pd.DataFrame({"dia": alvo, "hora": range(24), "feita": pd.Timestamp(agora).floor("min"), "deck": f"{p['base'].deck.dia:%Y-%m-%d}" if p["sem_deck"] else "", "liquida": (p["base"].alvo.loc[alvo].to_numpy() * 1000).round(0),
                      **{f"{s}_{c}": p["precos"][s][i, :, n].round(2) for s in SUBSISTEMAS for n, c in enumerate(COLUNAS)}})
    if _aberto().exists():
        antes = _ler_csv(_aberto())
        ja, numeros = antes[antes["dia"] == alvo], [c for c in _COLUNAS if c != "feita"]
        if len(ja) and ja[numeros].reset_index(drop=True).astype({"liquida": float}).equals(t[numeros].astype({"hora": ja["hora"].dtype, "dia": ja["dia"].dtype})):
            return False
        t = pd.concat([antes[(antes["dia"] != alvo) & (antes["dia"] >= alvo - 40 * _DIA)], t], ignore_index=True)
    _gravar_csv(t, _aberto())
    return True


def derivar(aviso=lambda _: None) -> dict[str, str]:
    """Roda a cada atualização, depois das séries. Falta de dado não é erro."""
    aviso("Estimando o PLD de amanhã")
    try:
        guardar()
    except Exception as e:
        return {"pld.estimado": f"{type(e).__name__}: {e}"}
    return {}


def _gravar_csv(t: pd.DataFrame, destino) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    texto = t[_COLUNAS].assign(dia=pd.to_datetime(t["dia"]).dt.strftime("%Y-%m-%d"), feita=pd.to_datetime(t["feita"]).dt.strftime("%Y-%m-%dT%H:%M")).to_csv(sep=";", index=False, lineterminator="\n")
    if not destino.exists() or destino.read_text("utf-8") != texto:
        destino.write_text(texto, "utf-8", newline="\n")


def arquivar(hoje: date | None = None) -> list[str]:
    """Leva para o repositório as estimativas dos dias que já passaram, de sete em sete: nenhuma fonte as traz de volta. Devolve os meses que mudaram."""
    if not _aberto().exists():
        return []
    t, hoje = _ler_csv(_aberto()), pd.Timestamp(hoje or date.today())
    ja = {d for a in ARQUIVO.glob("????-??.csv") for d in _ler_csv(a)["dia"].unique()}
    novas = t[(t["dia"] < hoje) & ~t["dia"].isin(ja)]
    if novas["dia"].nunique() < JUNTAR:
        return []
    mudaram = []
    for mes, q in novas.groupby(novas["dia"].dt.strftime("%Y-%m")):
        destino = ARQUIVO / f"{mes}.csv"
        _gravar_csv(pd.concat([_ler_csv(destino), q]).sort_values(["dia", "hora"]) if destino.exists() else q, destino)
        mudaram.append(f"PLD estimado de {mes}")
    return mudaram


def _placar(b: _Base) -> dict:
    """O que a central estimou antes de o preço sair, contra o que saiu e contra repetir o preço da véspera."""
    t = estimado()
    dias = [d for d in t["dia"].drop_duplicates() if d in b.precos["SE"].index]
    anotado = lambda c: [t.loc[t["dia"] == d, c].iloc[0] for d in dias]
    saida = {"dias": [d.date().isoformat() for d in dias], "feita": [pd.Timestamp(x).isoformat(timespec="minutes") for x in anotado("feita")], "deck": anotado("deck"), "submercados": {}}
    for s in SUBSISTEMAS:
        col = {k: [] for k in (*COLUNAS, "real", "erro", "repetir")}
        for d in dias:
            q, real = t[t["dia"] == d], b.precos[s].loc[d].to_numpy()
            for k in COLUNAS:
                col[k].append(_num(q[f"{s}_{k}"].mean(), 1))
            col["real"].append(_num(real.mean(), 1))
            col["erro"].append(_num(np.abs(q[f"{s}_p50"].to_numpy() - real).mean(), 1))
            vespera = b.precos[s].reindex([d - _DIA]).to_numpy()[0]
            col["repetir"].append(_num(np.abs(vespera - real).mean(), 1))
        saida["submercados"][s] = col
    return saida


def _conferencia(b: _Base) -> dict:
    """Os últimos dias refeitos com a carga líquida que o ONS programou: mostra a curva sozinha, sem o erro de prever carga, vento e sol. E o limiar de cada dia."""
    quais = [i for i in range(MINIMO, len(b.dias)) if b.dias[i] > b.dias[-1] - CONFERIR * _DIA]
    piso, teto = _limites(b.dias)
    saida = {"dias": [b.dias[i].date().isoformat() for i in quais], "submercados": {}}
    for s in SUBSISTEMAS:
        col = {k: [] for k in ("p50", "real", "erro", "repetir", "limiar")}
        for i in quais:
            q, _ = estimar(b.x[i], piso[i], teto[i], *b.ate(i - 1, s), (b.dias[i] - b.dias[i - 1]).days)
            real = b.y[s][i]
            col["p50"].append(_num(q[:, 1].mean(), 1))
            col["real"].append(_num(real.mean(), 1))
            col["erro"].append(_num(np.abs(q[:, 1] - real).mean(), 1))
            col["repetir"].append(_num(np.abs(b.y[s][i - 1] - real).mean(), 1))
            col["limiar"].append(_num(limiar(*b.ate(i, s)), 2))
        saida["submercados"][s] = col
    return saida


# ---------------------------------------------------------------- a página

def _curva(b: _Base, s: str) -> dict:
    """A curva de agora: quantis e chance em cada GW, para o dia seguinte ao último preço."""
    seguinte = b.dias[-1] + _DIA
    passado, (piso, teto) = b.ate(len(b.dias) - 1, s), _limites([seguinte])
    eixo = np.arange(np.floor(passado[0].min()), np.ceil(passado[0].max()) + 1)
    q, chance = estimar(eixo, piso[0], teto[0], *passado, 1, do_deck(b.deck, s, b.dias[-1], seguinte))
    return {"gw": [int(v) for v in eixo], **{k: [_num(v, 1) for v in q[:, i]] for i, k in enumerate(COLUNAS)}, "chance": [_num(100 * v, 0) for v in chance]}


def _linhas(p: dict, s: str) -> list[dict]:
    """Um registro por dia estimado."""
    saida = []
    for i, d in enumerate(p["dias"]):
        q, c, l, so = p["precos"][s][i], p["chance"][s][i], p["base"].alvo.loc[d], p["sem_deck"][s][i] if p["sem_deck"] else None
        caras = np.argsort(-(q[:, 1] + 1e-3 * l.to_numpy()), kind="stable")[:4]
        saida.append({"dia": d.date().isoformat(), "media": _num(q[:, 1].mean(), 1), "p10": _num(q[:, 0].mean(), 1), "p90": _num(q[:, 2].mean(), 1), "esperado": _num(q[:, 3].mean(), 1),
                      "caras": _num(q[caras, 1].mean(), 1), "caras_esperado": _num(q[caras, 3].mean(), 1), "maximo": _num(q[:, 1].max(), 1),
                      "hora_maximo": int(caras[0]), "fora": _num(c.sum(), 1), "chance": _num(100 * c.max(), 0), "hora_chance": int(c.argmax()), "liquida": _num(1000 * l.mean(), 0), "pico": _num(1000 * l.max(), 0), "sem_deck": None if so is None else _num(so[:, 1].mean(), 1), "sem_deck_esperado": None if so is None else _num(so[:, 3].mean(), 1)})
    return saida


def _erros_do_deck() -> dict | None:
    """O mesmo teste nos dias em que há deck guardado, com ele e sem ele."""
    if not (t := dessem.teste()):
        return None
    z = vento.abrir()
    col, subs, quais = z["colunas_pld"].tolist(), z["submercados"].tolist(), ("hora", "dia", "piso", "cobre", "vies", "vies_esperado")
    return t | {"submercados": {s: {quem: {c: [_num(v, 1) for v in z[f"erro_pld_{nome}"][:, subs.index(s), col.index(c)]] for c in quais} for quem, nome in (("com", "deck"), ("sem", "sem_deck"))} for s in SUBSISTEMAS}}


def _erros() -> dict:
    z = vento.abrir()
    col, subs = z["colunas_pld"].tolist(), z["submercados"].tolist()
    return {"antecedencias": z["antecedencias"].tolist(), "casos": z["casos"].tolist(), "de": str(z["periodo"][0]), "ate": str(z["periodo"][1]),
            "submercados": {s: {c: [_num(v, 1) for v in z["erro_pld"][:, subs.index(s), i]] for i, c in enumerate(col)} for s in SUBSISTEMAS},
            # Das horas a que a conta deu cada chance de sair do piso, quantas saíram: [antecedência][faixa] = [horas, chance dada, saíram], em %.
            "chances": {s: [[[int(n), _num(dada, 0), _num(saiu, 0)] for n, dada, saiu in faixas] for faixas in z["chances"][:, subs.index(s)]] for s in SUBSISTEMAS}}


@guardado
def resumo() -> dict:
    p = prever()
    b, dias, deck = p["base"], p["dias"], p["base"].deck
    recentes = b.precos["SE"].index[-10:]
    programa = b.previsao["conhecida"].index
    saida = {
        "ultimo": b.ultimo.date().isoformat(), "curva_ate": b.dias[-1].date().isoformat(), "rodadas": {m: r.isoformat() for m, r in b.previsao["rodadas"].items()}, "programa": programa[-1].date().isoformat(),
        "dias": [{"dia": d.date().isoformat(), "piso": float(a), "teto": float(c), "do_ons": d in programa, "do_deck": bool(deck) and d in deck.dias} for d, a, c in zip(dias, p["piso"], p["teto"])],
        "liquida": [[_num(1000 * v, 0) for v in b.alvo.loc[d]] for d in dias],
        "real": {"dias": [d.date().isoformat() for d in recentes], "pisos": [float(v) for v in _limites(recentes)[0]], "medias": {s: [_num(b.precos[s].loc[d].mean(), 2) for d in recentes] for s in SUBSISTEMAS},
                 "submercados": {s: [[_num(v, 1) for v in b.precos[s].loc[d]] for d in recentes] for s in SUBSISTEMAS}},
        "submercados": {s: {"tabela": _linhas(p, s), "curva": _curva(b, s), **{k: [[_num(v, 1) for v in h[:, n]] for h in p["precos"][s]] for n, k in enumerate(COLUNAS)},
                            "chance": [[_num(100 * v, 0) for v in h] for h in p["chance"][s]]} for s in SUBSISTEMAS},
        "passado": {"dias": [d.date().isoformat() for d in b.dias[-JANELA:]], "liquida": [[_num(v, 1) for v in h] for h in b.x[-JANELA:]], "submercados": {s: [[_num(v, 0) for v in h] for h in b.y[s][-JANELA:]] for s in SUBSISTEMAS}},
        "conferencia": _conferencia(b), "placar": _placar(b), "erro": _erros(), "erro_deck": _erros_do_deck(), "usa_deck": acervo.ligado(),
        "deck": deck.carimbo() | {"pld": b.pld_do_deck} if p["sem_deck"] or b.pld_do_deck or b.previsao["programa_do_deck"] else None,
    }
    return saida | {"fatos": _fatos(saida)}


# ---------------------------------------------------------------- os textos

def _nome(iso: str, antes: str = "") -> str:
    """'terça, 29/12'. Com `antes`, no gênero do dia: 'na' vira 'na terça, 29/12' e 'no sábado, 02/01'."""
    d = date.fromisoformat(iso).weekday()
    if antes:
        antes = f"{antes[:-1]}o " if d > 4 else f"{antes} "
    return f"{antes}{SEMANA[d]}, {_dia(iso)}"


def _janela_de(horas: list[int]) -> str:
    """Horas em trechos: “das 17h às 22h e às 7h”."""
    trechos, inicio = [], None
    for h in range(25):
        if h in horas and inicio is None:
            inicio = h
        elif h not in horas and inicio is not None:
            trechos.append(f"às {inicio}h" if h - 1 == inicio else f"das {inicio}h às {h - 1}h")
            inicio = None
    return _lista(trechos)


def _do_dia(r: dict, i: int, s: str = "SE") -> str:
    """O que se espera de um dia, em uma frase."""
    l, piso, x = r["submercados"][s]["tabela"][i], r["dias"][i]["piso"], r["submercados"][s]
    fora = [h for h in range(24) if x["p50"][i][h] > piso + FORA]
    if not fora:
        texto = f"o PLD de {CURTO[s]} deve ficar no piso, R$ {pt(piso, 2)}/MWh, em todas as horas"
        if l["chance"] < 5:
            return texto + "; em nenhuma delas a chance de sair dele chega a 5%"
        texto += f"; a maior chance de sair dele é de {pt(l['chance'])}%, às {l['hora_chance']}h"
        return texto + (f". Contando essa chance, o valor esperado do dia é de R$ {pt(l['esperado'])}/MWh" if l["esperado"] >= piso + FORA else "")
    texto = f"o PLD de {CURTO[s]} deve ficar em R$ {pt(l['media'])}/MWh na média do dia, com faixa de R$ {pt(l['p10'])} a {pt(l['p90'])} e valor esperado de R$ {pt(l['esperado'])}"
    onde = "em todas as horas" if len(fora) == 24 else _janela_de(fora)
    return texto + f". A mediana sai do piso {onde}, e a hora mais cara é a das {l['hora_maximo']}h, com R$ {pt(l['maximo'])}"


def _fatos(r: dict) -> list[dict]:
    se, dias, k = r["submercados"]["SE"], r["dias"], min(7, len(r["dias"]))
    base = ("com o programa do ONS" if dias[0]["do_ons"] else "com a carga líquida que a central estima") + (" e o CMO do DESSEM" if dias[0]["do_deck"] else "")
    fatos = [{"tema": "Próximo dia sem preço", "texto": f"{_nome(dias[0]['dia'], 'Na')}, {base}, {_do_dia(r, 0)}."}]
    t = se["tabela"][:k]
    if k > 2:
        alto = max(t, key=lambda x: (x["media"], x["chance"]))
        if alto["maximo"] <= dias[t.index(alto)]["piso"] + FORA:
            c = max(t[1:], key=lambda x: x["chance"])  # o primeiro dia já tem a frase dele
            texto = f"Até {_nome(t[-1]['dia'])}, a mediana de SE/CO fica no piso em todas as horas. Depois do primeiro dia, a maior chance de sair dele é de {pt(c['chance'])}%, {_nome(c['dia'], 'na')}, às {c['hora_chance']}h, com {pt(c['pico'] / 1000, 1)} GW de carga líquida no pico."
        else:
            texto = f"Até {_nome(t[-1]['dia'])}, o dia mais caro de SE/CO deve ser {_nome(alto['dia'], 'a')}: média de R$ {pt(alto['media'])}/MWh, com faixa de R$ {pt(alto['p10'])} a {pt(alto['p90'])}, e pico de {pt(alto['pico'] / 1000, 1)} GW de carga líquida."
            no_piso = [x["dia"] for i, x in enumerate(t) if x["maximo"] <= dias[i]["piso"] + FORA]
            if no_piso:
                texto += f" Em {len(no_piso)} dos {k} dias a mediana não sai do piso."
        fatos.append({"tema": "Sete dias", "texto": texto})
    if com_deck := [(l, l["media"] - l["sem_deck"]) for l, d in zip(se["tabela"], dias) if d["do_deck"]]:
        l, mudou = max(com_deck, key=lambda x: abs(x[1]))
        texto = f"O deck de {_dia(r['deck']['dia'])} já tem o custo marginal de cada hora até {_dia(r['deck']['ate'])}. "
        texto += f"Para esses dias ele confirma a estimativa de SE/CO: sem ele, a mediana mudaria menos de R$ {pt(MUDA)}/MWh na média do dia." if abs(mudou) < MUDA else \
            f"A maior diferença em SE/CO é a de {_nome(l['dia'])}: sem ele, a mediana do dia seria de R$ {pt(l['sem_deck'])}/MWh; com ele, é de R$ {pt(l['media'])}."
        fatos.append({"tema": "O que o DESSEM já calculou", "texto": texto})
    depois = se["tabela"][7:]
    if len(depois) > 2:
        c, e = max(depois, key=lambda x: (x["esperado"], x["chance"])), r["erro"]
        texto = f"De {_dia(depois[0]['dia'])} a {_dia(depois[-1]['dia'])}, o dia de maior risco em SE/CO é {_nome(c['dia'], 'a')}: {pt(c['chance'])}% de chance de sair do piso às {c['hora_chance']}h, com {pt(c['pico'] / 1000, 1)} GW de carga líquida no pico, e valor esperado de R$ {pt(c['esperado'])}/MWh na média do dia."
        longe = (date.fromisoformat(c["dia"]) - date.fromisoformat(r["curva_ate"])).days
        fatos.append({"tema": "Segunda semana", "texto": texto + f" A essa distância a estimativa costuma errar R$ {pt(np.interp(longe, e['antecedencias'], e['submercados']['SE']['hora']))}/MWh em cada hora."})
    lim = r["conferencia"]["submercados"]["SE"]["limiar"]
    if lim:
        agora, antes = lim[-1], next((v for v in lim if v is not None), None)
        if agora is None:
            texto = "Nos últimos dias, nem as horas de maior carga líquida saíram do piso em SE/CO na maioria das vezes."
        else:
            texto = f"O PLD de SE/CO vem saindo do piso quando a carga líquida do SIN passa de {pt(agora, 0)} GW."
            if antes is not None and abs(agora - antes) >= 1:
                texto += f" Em {_dia(r['conferencia']['dias'][lim.index(antes)])} esse ponto estava em {pt(antes, 0)} GW: quanto {'mais alto, mais carga o sistema atende com o preço no piso' if agora > antes else 'mais baixo, mais cedo o preço sobe'}."
        fatos.append({"tema": "Onde o preço sai do piso", "texto": texto})
    afasta = [(s, max(range(k), key=lambda i: abs(r["submercados"][s]["tabela"][i]["media"] - se["tabela"][i]["media"]))) for s in SUBSISTEMAS[1:]]
    afasta = [(s, i, r["submercados"][s]["tabela"][i]["media"] - se["tabela"][i]["media"]) for s, i in afasta]
    longe = [x for x in afasta if abs(x[2]) >= 5]
    fatos.append({"tema": "Submercados", "texto": "Nos próximos sete dias, as medianas dos quatro submercados andam juntas, a menos de R$ 5/MWh na média do dia." if not longe else
                  "A maior diferença para o SE/CO na média do dia: " + _lista([f"{CURTO[s]}, {pt(d, 0, True)} R$/MWh {_nome(dias[i]['dia'], 'na')}" for s, i, d in longe]) + "."})
    e = r["erro"]["submercados"]["SE"]
    texto = f"Em {r['erro']['casos'][0]} dias passados, a estimativa do dia seguinte para SE/CO errou em média R$ {pt(e['hora'][0])}/MWh por hora, contra R$ {pt(e['repetir_hora'][0])} de repetir o preço da véspera, e acertou se a hora ficava ou não no piso em {pt(e['piso'][0])}% das vezes."
    if r["deck"] and (x := r["erro_deck"]):
        media = lambda quem: pt(np.average(x["submercados"]["SE"][quem]["hora"], weights=x["casos"]))
        texto += f" Com o deck do dia, em {x['testados']} de teste, o erro por hora de um a seis dias à frente caiu de R$ {media('sem')} para R$ {media('com')}."
    c = r["placar"]["submercados"]["SE"]
    if len(c["erro"]) >= 5:
        n = min(30, len(c["erro"]))
        com = [(a, b) for a, b in zip(c["erro"][-n:], c["repetir"][-n:]) if b is not None]
        texto += f" Nos últimos {n} dias em que a central anotou a estimativa antes de o preço sair, o erro foi de R$ {pt(np.mean([a for a, _ in com]))}, contra R$ {pt(np.mean([b for _, b in com]))}."
    return fatos + [{"tema": "Quanto a conta erra", "texto": texto}]


def destaque() -> dict | None:
    """A linha da Mesa: o próximo dia e a semana em que está o dia de maior valor esperado."""
    try:
        r = resumo()
    except FileNotFoundError:
        return None
    f, t = {x["tema"]: x["texto"] for x in r["fatos"]}, r["submercados"]["SE"]["tabela"]
    longe = max(range(len(t)), key=lambda i: t[i]["esperado"]) >= 7
    return {"tema": "PLD estimado", "texto": " ".join(f[k] for k in ("Próximo dia sem preço", "Segunda semana" if longe and "Segunda semana" in f else "Sete dias") if k in f), "deck": r["deck"]}
