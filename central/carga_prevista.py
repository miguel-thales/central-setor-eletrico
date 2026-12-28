"""Carga para 15 dias: o que a temperatura prevista, o calendário e o nível recente pedem de energia em cada subsistema.

Cada subsistema tem uma regressão da carga média do dia sobre a temperatura do dia e dos dois anteriores, o dia da semana, feriados e festas
de fim de ano, a época e a tendência. Dias antigos pesam menos. O que a regressão errou nas últimas duas semanas corrige o nível. No dia que o
programa diário do ONS já cobre, vale a média entre ele e a regressão: um erra por motivos diferentes do outro. O SIN é a soma dos quatro.
Entram as temperaturas das rodadas das 00Z do GEFS e do ECMWF, já corrigidas por cidade e com os pesos do DESSEM.

É uma conta da central, não a previsão do ONS. O quanto ela erra vem de um teste em que cada previsão só viu o que se sabia na véspera, com a
temperatura prevista explicando do desvio medido só a parte que a previsão costuma acertar em cada antecedência.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd

from . import ajuste, temperatura
from .deposito import brutos, con, guardado, ler_parquet
from .painel import CURTO, MESES, _dia, _lista, _maiuscula, _num, pt
from .series import SUBSISTEMAS, arquivo, ler

DESDE = "2023-05-01"             # a geração distribuída entrou na carga do ONS em 29/04/2023
MEIA_VIDA, RIGIDEZ = 365, 1.0    # dias até um dia pesar a metade; penalidade da regressão
NIVEL, LEVA, SOBRA = 14, 0.9, 0.7  # dias que dão o nível, parte dele que se leva e quanto do desvio dos dois últimos dias resta a cada dia
JUNTOS = 28                      # dias que acertam o nível da carga provisória e do programa do ONS pelo da série diária
TESTE_DESDE, PASSO = "2025-01-01", 3
FAIXAS = ((1, 1), (2, 3), (4, 7), (8, 11), (12, 15))
ANTECEDENCIAS = (1, 6, 12)       # dias em que ajuste.py mediu o erro da temperatura
PASSADOS = 14
MINIMO = 0.3                     # GW: efeito da temperatura que vale citar
COBRE = 0.3                      # parte do peso do subsistema que basta para estimar o dia pelas outras cidades
DIMS = ("SIN", *SUBSISTEMAS)


# ---------------------------------------------------------------- calendário

def pascoa(ano: int) -> date:
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


def feriados(ano: int) -> set[date]:
    """Os nacionais, mais segunda e terça de Carnaval e Corpus Christi, em que o comércio e a indústria também param."""
    p = pascoa(ano)
    return {date(ano, m, d) for m, d in ((1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25))} | {p + timedelta(days=n) for n in (-48, -47, -2, 60)}


def _calendario(dias: pd.DatetimeIndex) -> np.ndarray:
    d, semana = [x.date() for x in dias], np.asarray(dias.day_of_week)
    todos = set().union(*(feriados(a) for a in range(dias[0].year - 1, dias[-1].year + 2)))
    e = lambda quais: np.array([(x.month, x.day) in quais for x in d])
    e_feriado = lambda n: np.array([x + timedelta(days=n) in todos for x in d])
    vespera, natal = e({(12, 24), (12, 31)}), e({(12, 25), (1, 1)})
    recesso = e({*((12, k) for k in range(26, 31)), (1, 2), (1, 3), (1, 4)}) & (semana < 6)
    feriado, util = e_feriado(0) & ~natal, semana < 5
    colunas = [(semana == k) & ~feriado & ~vespera & ~natal for k in range(6)]
    colunas += [feriado, feriado & util, e_feriado(-1) & ~e_feriado(0) & util & ~recesso, ((e_feriado(1) & (semana == 0)) | (e_feriado(-1) & (semana == 4))) & ~vespera & ~natal & ~recesso, recesso, vespera, natal]
    a = 2 * np.pi * np.asarray(dias.day_of_year) / 365.25
    return np.column_stack([*(np.asarray(c, float) for c in colunas), *(f(k * a) for k in (1, 2) for f in (np.sin, np.cos)), np.asarray((dias - pd.Timestamp("2024-01-01")).days) / 365.25, np.ones(len(dias))])


# ---------------------------------------------------------------- a regressão

def _clima(media: np.ndarray, amplitude: np.ndarray) -> np.ndarray:
    """media: [..., dias + 2], começando dois dias antes; amplitude: [..., dias]."""
    acima, m, m1, m2 = (lambda x, k: np.maximum(x - k, 0)), media[..., 2:], media[..., 1:-1], media[..., :-2]
    junto = 0.5 * m + 0.3 * m1 + 0.2 * m2
    return np.stack([acima(m, 20), acima(m, 24), np.maximum(16 - m, 0), m1, m2, acima(m1, 24), acima(m2, 24), amplitude, *(acima(junto, k) for k in (18, 22, 26))], axis=-1)


def _ajustar(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Coeficientes e o que a regressão errou nos dias mais novos. y: logaritmo da carga; o último dia é o mais novo."""
    bom = np.isfinite(x).all(axis=1) & np.isfinite(y)
    idade = (len(y) - 1 - np.flatnonzero(bom))
    x, y, w = x[bom], y[bom], 0.5 ** (idade / MEIA_VIDA)
    mu, sd = x.mean(axis=0), x.std(axis=0)
    sd[sd < 1e-9] = 1
    mu[-1], sd[-1] = 0, 1
    z = (x - mu) / sd
    pena = RIGIDEZ * np.eye(z.shape[1])
    pena[-1, -1] = 0
    b = np.linalg.solve(z.T @ (z * w[:, None]) + pena, z.T @ (w * y))
    resto = y - z @ b
    b = b / sd
    b[-1] -= (b[:-1] * mu[:-1]).sum()
    return b, resto[-NIVEL:]


def _correcao(resto: np.ndarray, programa: np.ndarray) -> np.ndarray:
    """O que somar ao logaritmo da regressão em cada dia à frente: o nível das duas semanas e, no começo, o desvio dos dois últimos dias.

    programa: quanto o programa do ONS fica acima da regressão; NaN no dia que ele não cobre. No dia coberto vale a média dos dois, e dali em
    diante o desvio que se apaga é a média do medido e do programado.
    """
    media, fim, k = resto.mean(), resto[-2:].mean(), np.arange(1, len(programa) + 1)
    c = LEVA * media + (fim - media) * SOBRA ** k
    if len(tem := np.flatnonzero(np.isfinite(programa))):
        u = tem[-1]
        c[u + 1 :] = LEVA * media + ((programa[tem].mean() + fim) / 2 - media) * SOBRA ** (k[u + 1 :] - k[u])
        c[tem] = (c[tem] + programa[tem]) / 2
    return c


# ---------------------------------------------------------------- os dados

def _pesos() -> np.ndarray:
    """[subsistema, cidade]"""
    return temperatura._pesos()[[ajuste.SUBS.index(s) for s in SUBSISTEMAS]]


def _normal(dias: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    """Média e amplitude da época: [subsistema, dia]."""
    v = ajuste.normal(dias) @ _pesos().T
    return v[0].T, (v[1] - v[2]).T


def _medida(dias: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    """Média e amplitude medidas: [subsistema, dia]. No dia em que falta o boletim de uma cidade, vale o desvio das outras em relação à época."""
    med, cidades = temperatura.medida(dias[0].date().isoformat()), [c.id for c in ajuste.cidades()]
    normal, w = ajuste.normal(dias), _pesos()
    desvio = np.stack([med[m].reindex(index=dias, columns=cidades).to_numpy(float) for m in ajuste.MEDIDAS]) - normal
    tem = np.isfinite(desvio)
    parte = tem @ w.T
    with np.errstate(invalid="ignore", divide="ignore"):
        v = normal @ w.T + np.where(parte >= COBRE, np.where(tem, desvio, 0) @ w.T / parte, np.nan)
    return v[0].T, (v[1] - v[2]).T


class _Base:
    """Carga e temperatura medidas, dia a dia, e as entradas da regressão.

    A série diária do ONS chega com alguns dias de atraso. A verificada da API, que vai até ontem, completa o fim, no nível que as duas tiveram
    nos últimos dias em comum. `provisoria`: quanto uma costuma se afastar da outra depois do acerto, por subsistema.
    """

    def __init__(self):
        if not arquivo("carga.diaria").exists() or not arquivo("temperatura.medida").exists():
            raise FileNotFoundError("Ainda sem dados de carga e de temperatura medidas para a previsão de carga. Atualize a central para baixar.")
        carga = pd.DataFrame({s: ler("carga.diaria", s, DESDE)["mwmed"] for s in SUBSISTEMAS}).asfreq("D")
        self.oficial = carga.dropna().index[-1]
        por_dia = lambda c: pd.DataFrame({s: ler("carga.programada", s)[c] for s in SUBSISTEMAS} if arquivo("carga.programada").exists() else {s: pd.Series(dtype=float, index=pd.DatetimeIndex([])) for s in SUBSISTEMAS})
        carga, verificada, self.provisoria = carga[: self.oficial], por_dia("verificada").dropna(), np.zeros(4)
        razao = np.log(carga / verificada.reindex(carga.index)).dropna().tail(JUNTOS)
        if len(razao) >= 7:
            self.provisoria = razao.std().to_numpy()
            carga = pd.concat([carga, verificada[verificada.index > self.oficial] * np.exp(razao.mean())]).asfreq("D")
        self.dias, self.carga = carga.index, carga.to_numpy(float)
        self.programa = np.log(por_dia("programada"))
        self.folga = np.log(self.carga) - self.programa.reindex(self.dias).to_numpy()  # quanto a carga ficou acima do programa
        self.eixo = pd.date_range(self.dias[0] - pd.Timedelta(days=2), self.dias[-1])
        self.media, self.amplitude = _medida(self.eixo)
        self.calendario = _calendario(self.dias)
        if len(self.dias) < 400:
            raise FileNotFoundError("Ainda sem dados bastantes: a previsão de carga precisa de mais de um ano de carga medida.")

    def entradas(self, i: int) -> np.ndarray:
        return np.column_stack([_clima(self.media[i], self.amplitude[i][2:]), self.calendario])

    def programado(self, origem: int, dias: pd.DatetimeIndex) -> np.ndarray:
        """[subsistema, dia]: logaritmo da carga programada pelo ONS, no nível dos dias medidos antes da origem. NaN no dia sem programa."""
        f = self.folga[max(0, origem - JUNTOS) : origem]
        n = np.isfinite(f).sum(axis=0)
        acerto = np.where(n >= 7, np.nansum(f, axis=0) / np.maximum(n, 1), np.nan)
        return (self.programa.reindex(dias).to_numpy() + acerto).T


# ---------------------------------------------------------------- quanto erra

def _marca() -> tuple:
    return tuple(arquivo(i).stat().st_mtime_ns if arquivo(i).exists() else 0 for i in ("carga.diaria", "carga.programada", "temperatura.medida"))


def _acerto_da_temperatura() -> tuple[np.ndarray, np.ndarray]:
    """[subsistema, dia]: parte da variação da temperatura que a previsão explica; [subsistema]: desvio padrão da temperatura em torno da época."""
    e, h = ajuste.abrir()["erro"][1:], np.arange(15)  # o primeiro dia da previsão de carga é o da rodada
    a, z = ANTECEDENCIAS[-2:]
    erro = np.stack([np.interp(h, ANTECEDENCIAS, l[:3]) + np.maximum(h - z, 0) * (l[2] - l[1]) / (z - a) for l in e])
    return 1 - np.minimum(erro / e[:, 3:], 1) ** 2, e[:, 3] * np.sqrt(np.pi / 2)  # de erro médio para desvio padrão


def _simular(b: _Base, origens: np.ndarray, com_programa: bool) -> dict[str, np.ndarray]:
    """[subsistema, origem, dia], em MWmed: o que se mediu (real) e o que cada conta teria dito em cada origem, só com o que se sabia nela."""
    sorte = np.random.default_rng(2026)  # sempre o mesmo sorteio: o erro não muda de uma atualização para a outra sem dado novo
    certo, desvio = _acerto_da_temperatura()
    epoca = _normal(b.eixo)
    padrao = (desvio, np.nanstd(b.amplitude - epoca[1], axis=1))

    def ruido() -> np.ndarray:
        """[subsistema, dia], desvio padrão 1: uma parte comum aos quatro, e cada dia parecido com o anterior."""
        e = np.sqrt(0.5) * sorte.normal(size=(1, 15)) + np.sqrt(0.5) * sorte.normal(size=(4, 15))
        for h in range(1, 15):
            e[:, h] = 0.7 * e[:, h - 1] + np.sqrt(1 - 0.49) * e[:, h]
        return e

    def prevista(o: int) -> list[np.ndarray]:
        """Média e amplitude [subsistema, dia] que a previsão daria: a parte que ela acerta do desvio medido, e um erro sem relação com o que previu."""
        return [e[:, o + 2 : o + 17] + certo * (v - e)[:, o + 2 : o + 17] + np.sqrt(certo * (1 - certo)) * d[:, None] * ruido() for v, e, d in zip((b.media, b.amplitude), epoca, padrao)]

    saida = {k: np.empty((4, len(origens), 15)) for k in ("previsao", "normal", "semana", "programa")}
    entradas, y = [b.entradas(i) for i in range(4)], np.log(b.carga)
    for j, o in enumerate(origens):
        programa, cal = b.programado(o, b.dias[o : o + 15]), b.calendario[o : o + 15]
        programa[:, 1 if com_programa else 0 :] = np.nan  # na hora da previsão só saiu o programa do primeiro dia
        clima = {"previsao": prevista(o), "normal": [e[:, o + 2 : o + 17] for e in epoca]}
        for i in range(4):
            coef, resto = _ajustar(entradas[i][:o], y[:o, i])
            resto[-3:] += b.provisoria[i] * sorte.normal()
            for k, (media, amplitude) in clima.items():
                f = np.column_stack([_clima(np.r_[b.media[i][o : o + 2], media[i]], amplitude[i]), cal]) @ coef
                saida[k][i, j] = np.exp(f + _correcao(resto, programa[i] - f))
            saida["semana"][i, j] = [b.carga[o + h - 7 * (h // 7 + 1), i] for h in range(15)]
        saida["programa"][:, j] = np.exp(programa)
    return saida | {"real": np.stack([b.carga[o : o + 15].T for o in origens], axis=1)}


@lru_cache(maxsize=1)
def _teste(_marca: tuple, com_programa: bool) -> dict:
    """Medido sobre previsto, menos 1, em cada origem e dia à frente: com a temperatura prevista, com a da época, repetindo a última semana e só
    com o programa do ONS. com_programa: se ele entra na previsão de agora, entra na do teste."""
    b = _Base()
    inicio = max(400, int(np.searchsorted(b.dias, pd.Timestamp(TESTE_DESDE))))
    origens = np.arange(inicio, len(b.dias) - 14, PASSO)
    if len(origens) < 20:
        return {}
    com_sin = lambda v: np.concatenate([v.sum(axis=0, keepdims=True), v])
    contas = {k: com_sin(v) for k, v in _simular(b, origens, com_programa).items()}
    real = contas.pop("real")
    dias = b.dias.to_numpy()[origens[:, None] + np.arange(15)]
    md = pd.DatetimeIndex(dias.ravel())
    festas = (((md.month == 12) & (md.day >= 22)) | ((md.month == 1) & (md.day <= 4))).reshape(dias.shape)
    return {"erro": {k: real / v - 1 for k, v in contas.items()}, "festas": festas, "origens": len(origens), "de": b.dias[origens[0]].date().isoformat(), "ate": b.dias[origens[-1] + 14].date().isoformat()}


def _acima_do_programa(b: _Base, origem: int) -> np.ndarray:
    """[subsistema]: razão entre a carga medida e a que o ONS programou, nas semanas antes da origem."""
    f = b.folga[max(0, origem - JUNTOS) : origem]
    n = np.isfinite(f).sum(axis=0)
    return np.exp(np.where(n >= 7, np.nansum(f, axis=0) / np.maximum(n, 1), 0.0))


def simulada(quais: pd.DatetimeIndex) -> pd.DataFrame:
    """[origem x dias à frente], em MWmed do SIN no nível do programa do ONS: o que a previsão teria dito na manhã de cada dia. É para prova.py."""
    b = _Base()
    origens = np.flatnonzero(b.dias.isin(quais) & (np.arange(len(b.dias)) >= 400) & (np.arange(len(b.dias)) < len(b.dias) - 14))
    acima = np.stack([_acima_do_programa(b, o) for o in origens], axis=1)
    return pd.DataFrame((_simular(b, origens, True)["previsao"] / acima[:, :, None]).sum(axis=0), index=b.dias[origens])


def _faixa(t: dict, dias: pd.DatetimeIndex, primeiro: int) -> np.ndarray:
    """[local, 10% e 90%, dia] da razão medido/previsto. Entre o Natal e o começo de janeiro abre mais, na proporção do que o teste errou a mais."""
    e = t["erro"]["previsao"]
    saida = np.empty((len(DIMS), 2, len(dias)))
    for i in range(len(DIMS)):
        festas = np.abs(e[i][t["festas"]])
        abre = np.nanmean(festas) / np.nanmean(np.abs(e[i])) if np.isfinite(festas).sum() >= 30 else 1.0
        for j, d in enumerate(dias):
            h = min(15, primeiro + j)
            a, b = next(f for f in FAIXAS if h <= f[1])
            q = np.nanpercentile(e[i][:, a - 1 : b], [10, 90])
            saida[i, :, j] = q * (max(1.0, abre) if (d.month, d.day) >= (12, 22) or (d.month, d.day) <= (1, 4) else 1.0)
    return saida


# ---------------------------------------------------------------- a previsão

def _prever() -> dict:
    s, b = temperatura._Situacao(), _Base()
    ultimo = b.dias[-1]
    fim = max(r[0].dias[-1] for r in s.rodadas.values())
    eixo = pd.date_range(ultimo + pd.Timedelta(days=1), fim)
    if not len(eixo):
        raise FileNotFoundError("Ainda sem dados de temperatura prevista para os dias seguintes à carga medida.")
    antes, cal = pd.date_range(ultimo - pd.Timedelta(days=1), fim), _calendario(eixo)  # os dois dias anteriores entram na conta
    onde = [temperatura.locais().index(x) for x in SUBSISTEMAS]
    epoca = _normal(antes)
    medido = _medida(antes)
    ajustes = [_ajustar(b.entradas(i), np.log(b.carga[:, i])) for i in range(4)]
    programa = b.programado(len(b.dias), eixo)

    def regressao(media: np.ndarray, amplitude: np.ndarray) -> np.ndarray:
        """[subsistema, dia], em logaritmo."""
        return np.stack([np.column_stack([_clima(media[i], amplitude[i][2:]), cal]) @ c for i, (c, _) in enumerate(ajustes)])

    def correcao(f: np.ndarray) -> np.ndarray:
        return np.stack([_correcao(r, programa[i] - f[i]) for i, (_, r) in enumerate(ajustes)])

    def carga(v: np.ndarray) -> np.ndarray:
        """[SIN e subsistemas, dia]"""
        v = np.exp(v)
        return np.concatenate([v.sum(axis=0, keepdims=True), v])

    def temperaturas(modelo: str) -> tuple[np.ndarray, np.ndarray]:
        """Medida onde já se mediu; depois a rodada mais nova e, no dia que ela não cobre, a anterior."""
        media, amplitude = np.empty((4, len(antes))), np.empty((4, len(antes)))
        for i, x in enumerate(SUBSISTEMAS):
            q = pd.DataFrame({"media": medido[0][i], "amplitude": medido[1][i]}, index=antes)
            for r in s.rodadas[modelo]:
                q = q.fillna(pd.DataFrame({"media": r.v[0][:, onde[i]], "amplitude": r.v[1][:, onde[i]] - r.v[2][:, onde[i]]}, index=r.dias))
            media[i], amplitude[i] = q.interpolate(limit_direction="both").to_numpy().T
        return media, amplitude

    t = {m: temperaturas(m) for m in s.rodadas}
    f = {m: regressao(*v) for m, v in t.items()}
    c = {m: correcao(v) for m, v in f.items()}
    previsto = {m: carga(f[m] + c[m]) for m in f}
    # A mesma correção com outra temperatura: a diferença é só o que o tempo pede.
    media_c, primeira = np.mean(list(c.values()), axis=0), next(iter(t.values()))
    com = lambda v, e: np.concatenate([v[:, :2], e[:, 2:]], axis=1)  # os dois dias medidos ficam como estão
    normal, mais = (carga(regressao(com(primeira[0], epoca[0] + g), com(primeira[1], epoca[1])) + media_c) for g in (0, 1))
    return {"situacao": s, "base": b, "eixo": eixo, "previsto": previsto, "centro": np.mean(list(previsto.values()), axis=0), "normal": normal, "por_grau": (mais - normal)[:, 2:].mean(axis=1),
            "programados": [d.date().isoformat() for d, tem in zip(eixo, np.isfinite(programa).all(axis=0)) if tem]}


def na_regua_do_programa() -> pd.DataFrame:
    """[dia x subsistema], em MWmed: a mesma previsão, no nível em que o ONS vem programando a carga, para os dias depois do último medido."""
    p = _prever()
    return pd.DataFrame(p["centro"][1:].T / _acima_do_programa(p["base"], len(p["base"].dias)), index=p["eixo"], columns=list(SUBSISTEMAS))


def _semanas(p: dict, faixa: np.ndarray | None) -> list[dict]:
    """As semanas operativas inteiras, da corrente em diante: o que já se mediu mais o que falta."""
    b, eixo, saida = p["base"], p["eixo"], []
    inicio = pd.Timestamp(p["situacao"].rodada)
    inicio -= pd.Timedelta(days=(inicio.day_of_week - 5) % 7)
    medido = pd.DataFrame(np.concatenate([b.carga.sum(axis=1)[None], b.carga.T]).T, index=b.dias)
    linhas = {"centro": p["centro"], "normal": p["normal"], **p["previsto"]}
    if faixa is not None:
        linhas |= {k: p["centro"] * (1 + faixa[:, n]) for n, k in enumerate(("p10", "p90"))}
    while (fim := inicio + pd.Timedelta(days=6)) <= eixo[-1]:
        dias = pd.date_range(inicio, fim)
        v = {k: pd.concat([medido, pd.DataFrame(l.T, index=eixo)]).reindex(dias).mean(skipna=False) for k, l in linhas.items()}
        ano = _do_ano_anterior(b, dias).mean(axis=1)
        saida.append({"inicio": inicio.date().isoformat(), "fim": fim.date().isoformat(), "medidos": int((dias <= b.dias[-1]).sum()),
                      "valores": {x: {**{k: _num(l[i], 0) for k, l in v.items()}, "ano": _num(ano[i], 0)} for i, x in enumerate(DIMS)}})
        inicio += pd.Timedelta(days=7)
    return saida


def _do_ano_anterior(b: _Base, dias: pd.DatetimeIndex) -> np.ndarray:
    """[SIN e subsistemas, dia]: o mesmo dia da semana, 364 dias antes."""
    v = pd.DataFrame(b.carga, index=b.dias).reindex(dias - pd.Timedelta(days=364)).to_numpy().T
    return np.concatenate([v.sum(axis=0, keepdims=True), v])


def _carga_do_pmo(mes: pd.Period) -> dict[str, float]:
    """MWmed que o PMO do mês considerou. O SE/CO fica fora: ali o NEWAVE soma o consumo paraguaio de Itaipu."""
    if not brutos("pmo"):
        return {}
    with con() as c:
        return dict(c.execute(f"""select dim, sum(media) from {ler_parquet(brutos('pmo'))} where pmo = ? and strftime(mes, '%Y-%m') = pmo and variavel in ('MERL', 'GUNS') and dim in ('S', 'NE', 'N')
                                  group by 1""", [str(mes)]).fetchall())


def _mes(p: dict) -> dict | None:
    """O mês da rodada: o que se mediu mais o que falta, até o fim dele ou até onde a previsão chega."""
    b, eixo = p["base"], p["eixo"]
    ini = pd.Timestamp(p["situacao"].rodada).replace(day=1)
    fim = min(ini + pd.offsets.MonthEnd(0), eixo[-1])
    dias = pd.date_range(ini, fim)
    medido = np.concatenate([b.carga.sum(axis=1)[None], b.carga.T])
    v = pd.concat([pd.DataFrame(medido.T, index=b.dias), pd.DataFrame(p["centro"].T, index=eixo)]).reindex(dias)
    antes = pd.DataFrame(medido.T, index=b.dias).reindex(dias - pd.DateOffset(years=1))
    if v.isna().any(axis=None):
        return None
    fecha = fim == ini + pd.offsets.MonthEnd(0)
    pmo = _carga_do_pmo(pd.Period(ini, "M")) if fecha else {}
    return {"mes": f"{ini:%Y-%m}", "ate": fim.date().isoformat(), "fecha": bool(fecha), "medidos": int((dias <= b.dias[-1]).sum()), "dias": len(dias),
            "valores": {x: {"previsto": _num(v[i].mean(), 0), "ano": _num(antes[i].mean(), 0) if antes[i].notna().mean() >= 0.9 else None, "pmo": _num(pmo.get(x), 0)} for i, x in enumerate(DIMS)}}


@guardado
def resumo() -> dict:
    p = _prever()
    t = _teste(_marca(), bool(p["programados"]))
    s, b, eixo = p["situacao"], p["base"], p["eixo"]
    dias = pd.date_range(b.dias[-1] - pd.Timedelta(days=PASSADOS - 1), eixo[-1])
    ano = _do_ano_anterior(b, dias)
    medido = pd.DataFrame(np.concatenate([b.carga.sum(axis=1)[None], b.carga.T]).T, index=b.dias).reindex(dias)
    faixa = _faixa(t, eixo, 1) if t else None
    no_eixo = lambda v: [_num(x, 0) for x in pd.Series(v, index=eixo).reindex(dias)]
    locais = {}
    for i, x in enumerate(DIMS):
        locais[x] = {"medido": [_num(v, 0) for v in medido[i]], "centro": no_eixo(p["centro"][i]), "normal": no_eixo(p["normal"][i]), "ano": [_num(v, 0) for v in ano[i]], **{m: no_eixo(v[i]) for m, v in p["previsto"].items()},
                     **({"p10": no_eixo(p["centro"][i] * (1 + faixa[i, 0])), "p90": no_eixo(p["centro"][i] * (1 + faixa[i, 1]))} if t else {})}
    media = lambda v: _num(100 * np.nanmean(np.abs(v)), 1) if np.isfinite(v).any() else None
    saida = {"rodada": s.rodada.isoformat(), "rodadas": {m: r[0].data.isoformat() for m, r in s.rodadas.items()}, "medido_ate": b.dias[-1].date().isoformat(), "oficial_ate": b.oficial.date().isoformat(),
             "programados": p["programados"], "dias": [d.date().isoformat() for d in dias], "locais": locais, "semanas": _semanas(p, faixa), "mes": _mes(p), "por_grau": {x: _num(v, 0) for x, v in zip(DIMS, p["por_grau"])},
             "erro": {"origens": t["origens"], "de": t["de"], "ate": t["ate"], "faixas": ["1 dia" if z == 1 else f"{a} e {z} dias" if z == a + 1 else f"{a} a {z} dias" for a, z in FAIXAS],
                      "valores": {x: {k: [media(v[i][:, a - 1 : z]) for a, z in FAIXAS] for k, v in t["erro"].items()} for i, x in enumerate(DIMS)}} if t else None}
    return saida | {"fatos": _fatos(saida, s)}


# ---------------------------------------------------------------- em palavras

def _fatos(r: dict, s) -> list[dict]:
    gw = lambda v, sinal=False: pt(v / 1000, 1, sinal)
    fatos = []
    principal = s.semanas[s.principal][0].date().isoformat()
    if w := next((x for x in r["semanas"] if x["inicio"] == principal), None):
        v = w["valores"]["SIN"]
        faixa = f", com 80% de chance de ficar entre {gw(v['p10'])} e {gw(v['p90'])}" if "p10" in v else ""
        texto = f"Na semana operativa de {_dia(w['inicio'])} a {_dia(w['fim'])}, a carga do SIN deve ficar em {gw(v['centro'])} GW médios{faixa}."
        if v["ano"]:
            dif = 100 * (v["centro"] / v["ano"] - 1)
            texto += f" É {pt(abs(dif), 1)}% {'a mais' if dif >= 0 else 'a menos'} que na mesma semana de um ano antes."
        efeito = {x: q["centro"] - q["normal"] for x, q in w["valores"].items()}
        fortes = sorted((x for x in SUBSISTEMAS if abs(efeito[x]) >= 1000 * MINIMO), key=lambda x: -abs(efeito[x]))
        fatos.append({"tema": "Carga em 15 dias", "texto": texto})
        fatos.append({"tema": "Peso da temperatura", "texto": f"Na mesma semana, a temperatura prevista {'soma' if efeito['SIN'] >= 0 else 'tira'} {gw(abs(efeito['SIN']))} GW ao que o SIN pediria com a temperatura da época"
                                                              + (f": {_lista([f'{gw(efeito[x], True)} GW em {CURTO[x]}' for x in fortes])}." if fortes else ", sem destaque em nenhum subsistema.")})
    if m := r["mes"]:
        v, nome = m["valores"]["SIN"], MESES[int(m["mes"][5:7]) - 1]
        texto = f"{_maiuscula(nome)} deve fechar em {gw(v['previsto'])} GW médios no SIN" if m["fecha"] else f"De 1º a {int(m['ate'][8:10])} de {nome}, a carga do SIN deve ficar em {gw(v['previsto'])} GW médios"
        if v["ano"]:
            dif = 100 * (v["previsto"] / v["ano"] - 1)
            texto += f", {pt(abs(dif), 1)}% {'acima' if dif >= 0 else 'abaixo'} do mesmo período do ano anterior" if not m["fecha"] else f", {pt(abs(dif), 1)}% {'acima' if dif >= 0 else 'abaixo'} de {nome} do ano anterior"
        contra = [(x, 100 * (q["previsto"] / q["pmo"] - 1)) for x, q in m["valores"].items() if q["pmo"]]
        if contra:
            texto += f". Contra a carga que o PMO do mês considerou: {_lista([f'{pt(d, 1, True)}% em {CURTO[x]}' for x, d in contra])}"
        fatos.append({"tema": "O mês", "texto": texto + "."})
    g = r["por_grau"]
    fatos.append({"tema": "Quanto vale 1 °C", "texto": f"Nesta época, 1 °C a mais em todos os dias soma {pt(g['SIN'])} MWmed à carga do SIN: {_lista([f'{pt(g[x])} em {CURTO[x]}' for x in SUBSISTEMAS])}."})
    if e := r["erro"]:
        q = e["valores"]["SIN"]
        a, z = q["previsao"], q["semana"]
        texto = f"Em {e['origens']} previsões de teste, o erro médio no SIN foi de {pt(a[0], 1)}% no primeiro dia, {pt(a[2], 1)}% do 4º ao 7º e {pt(a[-1], 1)}% do 12º ao 15º. Repetir a última semana erraria {pt(z[0], 1)}%, {pt(z[2], 1)}% e {pt(z[-1], 1)}%"
        if (o := q["programa"][0]) is not None:
            texto += f". O programa do ONS sozinho, já no nível da carga medida, erraria {pt(o, 1)}% no primeiro dia"
        fatos.append({"tema": "Quanto confiar", "texto": texto + "."})
    return fatos


def destaque() -> dict | None:
    """A linha da Mesa. None sem previsão de temperatura recente ou sem carga."""
    try:
        s = temperatura._Situacao()
        if date.today() - s.rodada > timedelta(days=temperatura.VELHA):
            return None
        fatos = {f["tema"]: f["texto"] for f in resumo()["fatos"]}
    except FileNotFoundError:
        return None
    return {"tema": "Carga em 15 dias", "texto": fatos["Carga em 15 dias"]} if "Carga em 15 dias" in fatos else None
