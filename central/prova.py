"""Refaz referencias/carga_liquida.npz: onde estão os parques eólicos, a conta que leva o vento à geração e o quanto a carga líquida e o PLD
estimados erraram em dias passados.

Leva cerca de uma hora e baixa uns 3 GB. Só faz falta quando um dos modelos trocar de versão ou quando a potência instalada tiver mudado muito.
Tudo o que baixa fica na pasta de trabalho, que pode ser apagada no fim.

O teste chama as mesmas funções da página. Em cada dia passado elas só recebem o que se sabia na manhã dele: o programa do ONS e o PLD até o
próprio dia, a rodada das 00Z e a conta do vento ajustada até o mês anterior. A temperatura prevista é simulada, como em carga_prevista.py. Três
coisas vêm do período todo, e por isso o erro de verdade pode ser um pouco maior: a mistura do vento, os parâmetros da curva do preço e o lugar
dos parques de hoje.

Nos dias em que há deck do DESSEM guardado, o teste se faz duas vezes, com ele e sem ele: a diferença é o que o deck vale.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import ajuste, carga_prevista, catalogo, dessem, grades, liquida, pld_estimado, vento
from .deposito import gravar, ler_parquet
from .fontes import acervo
from .fontes import carga as api
from .fontes import ons
from .fontes import vento as fonte
from .fontes.modelos import salvar
from .rede import Cliente, FalhaRede, NaoEncontrado
from .series import SUBSISTEMAS

DESDE = date(2024, 9, 28)                      # o programa do ONS por usina começa em outubro de 2024
CADA, LONGE = 3, 9                             # dias entre as rodadas do dia seguinte e entre as das outras antecedências
ANTECEDENCIAS = {"gefs": (1, 3, 6, 10, 14), "ecmwf": (1, 3, 6, 9)}
GRADE = {"gefs": grades.DIARIA, "ecmwf": ajuste.FINA}
MISTURA = np.array([[1, 0.72, 0.23], [3, 0.8, 0.02], [6, 0.85, 0], [9, 0.6, 0], [10, 0.6, 0], [14, 0.5, 0]])  # dias depois do programa, peso do modelo e do último dia
BASTA = 40                                     # rodadas para ajustar a conta do vento
CADA_DECK, DO_DECK = 5, range(1, 7)            # dias entre os decks do teste, para o dia da semana variar, e as antecedências dele
CADASTRO = "siga-sistema-de-informacoes-de-geracao-da-aneel"
REGIAO = {"RN": "RN", "PB": "RN", "BA": "BA", "CE": "CE", "PI": "PI", "PE": "PE", "MA": "MA", "RS": "RS", "SC": "RS"}
CHANCES = (0, 0.05, 0.25, 0.5, 0.75, 0.95, 1.01)
_DIA = pd.Timedelta(days=1)


# ---------------------------------------------------------------- o que se baixa

def _parques(pasta: Path) -> pd.DataFrame:
    destino = pasta / "siga.csv"
    if not destino.exists():
        cliente = Cliente("aneel")
        c = catalogo.conjunto("aneel", CADASTRO) or next(x for x in catalogo.atualizar("aneel", cliente)["conjuntos"] if x["id"] == CADASTRO)
        cliente.baixar(next(r["url"] for r in c["recursos"] if r["formato"] == "CSV" and "empreendimentos" in r["url"]), destino)
    return parques(destino)


def parques(siga: Path) -> pd.DataFrame:
    """regiao, lat, lon, mw e inicio dos parques eólicos em operação, do cadastro da ANEEL."""
    t = pd.read_csv(siga, sep=";", encoding="utf-8", dtype=str)
    t = t[(t["SigTipoGeracao"] == "EOL") & t["DscFaseUsina"].str.startswith("Opera")]
    numero = lambda c: pd.to_numeric(t[c].str.strip().str.replace(".", "", regex=False).str.replace(",", ".", regex=False), errors="coerce")
    uf = t["SigUFPrincipal"].str.strip()
    p = pd.DataFrame({"regiao": uf.map(REGIAO), "lat": numero("NumCoordNEmpreendimento"), "lon": numero("NumCoordEEmpreendimento"), "mw": numero("MdaPotenciaFiscalizadaKw") / 1000, "inicio": pd.to_datetime(t["DatEntradaOperacao"], errors="coerce")})
    p.loc[(uf == "PI") & (p["lat"] > -6), "regiao"] = "CE"      # litoral do Piauí
    p.loc[(uf == "PE") & (p["lon"] < -39.5), "regiao"] = "PI"   # Araripe
    return p[p["lat"].between(-34, 6) & p["lon"].between(-74, -34) & (p["mw"] > 0)].dropna().reset_index(drop=True)


def _datas(ate: date) -> list[date]:
    return [DESDE + timedelta(days=i) for i in range(0, (ate - DESDE).days, CADA)]


def _com_deck() -> list[date]:
    """Os dias de deck em que o teste se refaz."""
    dias = []
    for d in acervo.guardados():
        if not dias or (d - dias[-1]).days >= CADA_DECK:
            dias.append(d)
    return dias


def _baixar_rodada(cliente: Cliente, modelo: str, rodada: date, destino: Path, tem_deck: bool = False) -> str:
    """Guarda o vento de cada antecedência, [passo, componente, célula], na grade do modelo sobre o Brasil. Devolve por que a rodada não veio, ou nada."""
    tem = {}
    if (a := destino / f"{rodada}.npz").exists():
        with np.load(a) as z:
            tem = {k: z[k] for k in z.files}
    quais = {*(ANTECEDENCIAS[modelo] if (rodada - DESDE).days % LONGE == 0 else (1,)), *(DO_DECK if tem_deck else ())}
    falta = [k for k in sorted(quais) if f"vento_{k}" not in tem]
    g = GRADE[modelo]

    def passo(hora: int) -> np.ndarray:
        saida = []
        for c in fonte.componentes(cliente, modelo, rodada, hora):
            i = np.rint((g[0] + g[1] * np.arange(g[2]) - c.grade[0]) / c.grade[1]).astype(int)
            j = np.rint(((g[3] + g[4] * np.arange(g[5]) - c.grade[3]) % 360) / c.grade[4]).astype(int) % c.grade[5]
            saida.append(c.v[np.ix_(i, j)].ravel())
        return np.array(saida, np.float16)

    try:
        for k in falta:
            tem[f"vento_{k}"] = np.stack([passo(h) for h in range(24 * k, 24 * k + 25, 6)])
            salvar(destino, rodada, **tem)
    except (NaoEncontrado, ValueError) as e:
        return str(e)
    return ""


def _baixar_programa(pasta: Path, aviso: Callable) -> tuple[list[Path], list[Path]]:
    """O programa diário e a previsão por usina de todos os dias, já resumidos como a central faz."""
    cliente, saida = Cliente("ons"), {}
    for a in (x for x in ons.ARQUIVOS if x.chave in ("programa", "previsto")):
        destino = pasta / a.chave
        destino.mkdir(parents=True, exist_ok=True)

        def um(url: str) -> None:
            alvo = destino / f"{url.rsplit('/', 1)[-1].rsplit('.', 1)[0]}.parquet"
            if alvo.exists():
                return
            inteiro = alvo.with_suffix(".inteiro")
            try:
                cliente.baixar(url, inteiro)
                gravar(a.resumo.replace("{origem}", ler_parquet([inteiro])), alvo)
            except (FalhaRede, ValueError) as e:
                aviso(f"  {alvo.stem}: {str(e)[:120]}")
            finally:
                inteiro.unlink(missing_ok=True)

        urls = [r["url"] for r in (catalogo.conjunto("ons", a.conjunto) or {"recursos": []})["recursos"] if r["formato"] == "PARQUET"]
        with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
            list(ex.map(um, urls))
        saida[a.chave] = sorted(destino.glob("*.parquet"))
        aviso(f"ONS, {a.chave}: {len(saida[a.chave])} dias")
    return saida["programa"], saida["previsto"]


def _baixar_carga(pasta: Path, ate: date) -> pd.DataFrame:
    """data, dim e mw da carga programada, de meia em meia hora."""
    destino, inicio = pasta / "carga.csv", DESDE - timedelta(days=30)
    if destino.exists():
        return pd.read_csv(destino, parse_dates=["data"])
    cliente = Cliente("ons_api")
    partes = [(dim, a, min(ate, a + timedelta(days=api.POR_CHAMADA - 1))) for dim in api.AREAS for a in (inicio + timedelta(days=k) for k in range(0, (ate - inicio).days + 1, api.POR_CHAMADA))]
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        t = pd.concat(list(ex.map(lambda p: api._pedir(cliente, "programada", *p), partes)), ignore_index=True).drop_duplicates(["data", "dim"], keep="last")
    t.to_csv(destino, index=False)
    return t


# ---------------------------------------------------------------- a conta do vento

def potencia(p: pd.DataFrame, dias) -> np.ndarray:
    """MW instalados em cada dia."""
    t = p.groupby("inicio")["mw"].sum().sort_index().cumsum()
    dias = pd.DatetimeIndex(dias)
    return t.reindex(t.index.union(dias)).ffill().reindex(dias).to_numpy()


def celulas(p: pd.DataFrame, grade: tuple) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """As células com parque: latitude e longitude, [célula, 2]; o peso de cada uma em cada região, [região, célula]; e a posição na grade."""
    i, j = np.rint((p["lat"] - grade[0]) / grade[1]).astype(int), np.rint((p["lon"] % 360 - grade[3]) / grade[4]).astype(int)
    onde, qual = np.unique((i * grade[5] + j).to_numpy(), return_inverse=True)
    peso = np.zeros((len(vento.REGIOES), len(onde)))
    np.add.at(peso, (p["regiao"].map(vento.REGIOES.index).to_numpy(), qual), p["mw"].to_numpy())
    return np.column_stack([grade[0] + grade[1] * (onde // grade[5]), (grade[3] + grade[4] * (onde % grade[5])) % 360]), peso / peso.sum(axis=1, keepdims=True), onde


def abrir_rodadas(pasta: Path, modelo: str, peso: np.ndarray, onde: np.ndarray) -> dict[date, np.ndarray]:
    """rodada -> [passo, região, 2], como fontes/vento.py guarda; NaN fora das antecedências baixadas."""
    saida = {}
    for a in sorted((pasta / modelo).glob("????-??-??.npz")):
        x = np.full((vento.PASSOS, len(vento.REGIOES), 2), np.nan)
        with np.load(a) as z:
            for n in z.files:
                k, v = int(n.removeprefix("vento_")), z[n][..., onde].astype(np.float32)
                x[4 * k : 4 * k + 5] = vento.nas_regioes(modelo, v[:, 0], v[:, 1], peso)
        saida[date.fromisoformat(a.stem)] = x
    return saida


def ajustar(rodadas: Mapping[str, Mapping[date, np.ndarray]], do_ons: pd.DataFrame, p: pd.DataFrame, ate: pd.Timestamp) -> dict | None:
    """A conta de cada modelo com os dias seguintes às rodadas, até `ate`. None: ainda há poucas."""
    z = {"mistura": MISTURA, "potencia": float(potencia(p, [ate])[0])}
    for m, r in rodadas.items():
        dias = [d for x in sorted(r) if (d := pd.Timestamp(x) + _DIA) <= ate and d in do_ons.index and np.isfinite(r[x][4:9]).all()]
        if len(dias) < BASTA:
            return None
        x = np.stack([r[(d - _DIA).date()] for d in dias])
        z[f"conta_{m}"] = vento.ajustar(vento.entradas(x, dias, 1), do_ons.loc[dias].to_numpy() / potencia(p, dias)[:, None])
    return z


# ---------------------------------------------------------------- o teste

def testar(p: Mapping[str, pd.DataFrame], precos: Mapping[str, pd.DataFrame], rodadas: Mapping[str, Mapping[date, np.ndarray]], parques_: pd.DataFrame, carga: pd.DataFrame,
           origens: Iterable[date] | None = None, quais: Iterable[int] = (1, 3, 6, 9, 10, 14), decks: Mapping[date, dessem.Deck] | None = None) -> dict[int, dict]:
    """antecedência -> dias (origem e alvo), o previsto e o real de cada parte [caso, hora] em MW, e do PLD por submercado.

    p: o programa do ONS, como liquida.programado(). carga: [origem x dias à frente], como carga_prevista.simulada(). origens: os dias em que a conta é
    feita, ou todos os que têm rodada. decks: o do DESSEM de cada origem, para a conta usá-lo.
    """
    ja, contas, saida = liquida.conhecida(p), {}, {}
    passado = pld_estimado.Passado(ja / 1000, precos)
    onde = {d: i for i, d in enumerate(passado.dias)}
    for k in quais:
        r = {"origem": [], "alvo": [], **{f"{q}_{c}": [] for q in ("previsto", "real") for c in (*liquida.PARTES, "liquida")}, "pld": {s: [] for s in SUBSISTEMAS}, "chance": {s: [] for s in SUBSISTEMAS}}
        for origem in sorted(set().union(*rodadas.values()) if origens is None else origens):
            d = pd.Timestamp(origem)
            alvo, mes = d + k * _DIA, d.to_period("M")
            if d not in onde or alvo not in onde or d not in carga.index or onde[d] < pld_estimado.MINIMO or not any(origem in v and np.isfinite(v[origem][4 * k : 4 * k + 5]).all() for v in rodadas.values()):
                continue
            if mes not in contas:
                contas[mes] = ajustar(rodadas, p["eolica"], parques_, mes.start_time - _DIA)
            if contas[mes] is None:
                continue
            sabido, deck = {c: t[t.index <= d] for c, t in p.items()}, decks[origem] if decks else None
            e = liquida.estimar(sabido, pd.Series({alvo: carga.loc[d].iloc[k]}), {m: {x: v for x, v in t.items() if x <= origem} for m, t in rodadas.items()}, pd.DatetimeIndex([alvo]), contas[mes], deck)
            if not np.isfinite(e["liquida"].to_numpy()).all():
                continue
            r["origem"].append(d)
            r["alvo"].append(alvo)
            for c in (*liquida.PARTES, "liquida"):
                r[f"previsto_{c}"].append(e[c].to_numpy()[0])
                r[f"real_{c}"].append((ja if c == "liquida" else p[c]).loc[alvo].to_numpy())
            (piso,), (teto,) = pld_estimado._limites([alvo])
            for s in SUBSISTEMAS:
                q, chance = pld_estimado.estimar(e["liquida"].to_numpy()[0] / 1000, piso, teto, *passado.ate(onde[d], s), k, pld_estimado.do_deck(deck, s, d, alvo))
                r["pld"][s].append(q)
                r["chance"][s].append(chance)
        saida[k] = {c: {s: np.array(v) for s, v in x.items()} if isinstance(x, dict) else pd.DatetimeIndex(x) if c in ("origem", "alvo") else np.array(x) for c, x in r.items()}
    return saida


COLUNAS_LIQUIDA = ("hora", "dia", "desvio_hora", "desvio_dia", "repetir_hora", "repetir_dia", "semana_hora", "semana_dia", *(f"{c}_{q}" for c in liquida.PARTES for q in ("hora", "dia")))
COLUNAS_PLD = ("hora", "dia", "repetir_hora", "repetir_dia", "semana_hora", "semana_dia", "piso", "cobre", "real", "vies", "vies_esperado")


def resumir(t: Mapping[int, dict], ja: pd.DataFrame, precos: Mapping[str, pd.DataFrame]) -> dict[str, np.ndarray]:
    """As tabelas de erro que vão para carga_liquida.npz."""
    hora, dia = (lambda e: float(np.nanmean(np.abs(e)))), (lambda e: float(np.nanmean(np.abs(e.mean(axis=1)))))
    liquidas, do_pld, chances = [], [], []
    for k, r in t.items():
        semana = r["alvo"] - 7 * -(-k // 7) * _DIA  # o mesmo dia da semana mais recente que já se conhecia
        antes = lambda q, quais: q.reindex(quais).to_numpy()
        real, e = r["real_liquida"], r["previsto_liquida"] - r["real_liquida"]
        liquidas.append([hora(e), dia(e), np.sqrt((e ** 2).mean()), np.sqrt((e.mean(axis=1) ** 2).mean()), hora(antes(ja, r["origem"]) - real), dia(antes(ja, r["origem"]) - real), hora(antes(ja, semana) - real), dia(antes(ja, semana) - real),
                         *(f(r[f"previsto_{c}"] - r[f"real_{c}"]) for c in liquida.PARTES for f in (hora, dia))])
        piso, linhas, quadro = pld_estimado._limites(r["alvo"])[0][:, None], [], []
        for s in SUBSISTEMAS:
            y, q, c = precos[s].loc[r["alvo"]].to_numpy(), r["pld"][s], r["chance"][s]
            fora = y > piso + pld_estimado.FORA
            linhas.append([hora(q[..., 1] - y), dia(q[..., 1] - y), hora(antes(precos[s], r["origem"]) - y), dia(antes(precos[s], r["origem"]) - y), hora(antes(precos[s], semana) - y), dia(antes(precos[s], semana) - y),
                           100 * ((q[..., 1] > piso + pld_estimado.FORA) == fora).mean(), 100 * ((y >= q[..., 0] - 0.01) & (y <= q[..., 2] + 0.01)).mean(), y.mean(), (q[..., 1] - y).mean(), (q[..., 3] - y).mean()])
            quadro.append([[(m := (c >= a) & (c < b)).sum(), 100 * c[m].mean() if m.any() else np.nan, 100 * fora[m].mean() if m.any() else np.nan] for a, b in zip(CHANCES, CHANCES[1:])])
        do_pld.append(linhas)
        chances.append(quadro)
    return {"antecedencias": np.array(list(t)), "casos": np.array([len(r["alvo"]) for r in t.values()]), "periodo": np.array([str(min(r["origem"].min() for r in t.values()).date()), str(max(r["alvo"].max() for r in t.values()).date())]),
            "colunas_liquida": np.array(COLUNAS_LIQUIDA), "erro_liquida": np.array(liquidas), "submercados": np.array(SUBSISTEMAS), "colunas_pld": np.array(COLUNAS_PLD), "erro_pld": np.array(do_pld),
            "chances": np.array(chances)}  # [antecedência, submercado, faixa, (horas, chance dada, saíram do piso)]


def tabelas_do_deck(com: Mapping[int, dict], sem: Mapping[int, dict], ja: pd.DataFrame, precos: Mapping[str, pd.DataFrame]) -> dict[str, np.ndarray]:
    """O teste nos dias com deck: os erros com ele, `_deck`, e nos mesmos dias sem ele, `_sem_deck`."""
    a, b = resumir(com, ja, precos), resumir(sem, ja, precos)
    return {**{f"{k}_deck": a[k] for k in ("antecedencias", "casos", "periodo", "erro_liquida", "erro_pld")}, **{f"{k}_sem_deck": b[k] for k in ("erro_liquida", "erro_pld")},
            "origens_deck": np.array(sorted({str(d.date()) for r in com.values() for d in r["origem"]}))}


# ---------------------------------------------------------------- tudo junto

def calcular(p: Mapping[str, pd.DataFrame], precos: Mapping[str, pd.DataFrame], pasta: Path, parques_: pd.DataFrame, carga: pd.DataFrame, aviso: Callable = print, com_deck: Iterable[date] = ()) -> dict[str, np.ndarray]:
    """O conteúdo de carga_liquida.npz, a partir do que já está na pasta de trabalho."""
    saida, rodadas = {}, {}
    for m in vento.MODELOS:
        saida[f"celula_{m}"], saida[f"peso_{m}"], onde = celulas(parques_, GRADE[m])
        rodadas[m] = abrir_rodadas(pasta, m, saida[f"peso_{m}"], onde)
        aviso(f"{m.upper()}: {len(rodadas[m])} rodadas, {len(onde)} células com parque")
    ja, teste = liquida.conhecida(p), lambda *quais: testar(p, precos, rodadas, parques_, carga, *quais)
    t = teste(sorted(r for r in set().union(*rodadas.values()) if (r - DESDE).days % CADA == 0))
    conta = ajustar(rodadas, p["eolica"], parques_, p["eolica"].index[-1])
    if com_deck:
        decks = {d: dessem.ler(d) for d in com_deck}
        aviso(f"DESSEM: {len(decks)} decks")
        saida |= tabelas_do_deck(teste(decks, DO_DECK, decks), teste(decks, DO_DECK), ja, precos)
    return saida | {k: np.asarray(v) for k, v in conta.items()} | resumir(t, ja, precos)


def refazer(trabalho: str | Path, aviso: Callable = print, destino: Path = vento.ARQUIVO) -> dict[str, np.ndarray]:
    """Baixa o que falta na pasta de trabalho e refaz tudo."""
    pasta, hoje = Path(trabalho), date.today()
    pasta.mkdir(parents=True, exist_ok=True)
    parques_ = _parques(pasta)
    carga = _baixar_carga(pasta, hoje)
    programa, previsto = _baixar_programa(pasta, aviso)
    com_deck, antes = _com_deck(), {}
    if destino.exists():
        with np.load(destino) as z:
            antes = {k: z[k] for k in z.files if k.endswith("_deck")}
    if antes and len(com_deck) < antes["origens_deck"].size:
        com_deck = []  # esta máquina tem menos decks do que os do teste já feito: ele continua valendo
    datas = sorted({*_datas(hoje - timedelta(days=1)), *com_deck})
    for m in vento.MODELOS:
        cliente = Cliente(fonte._CLIENTE[m])
        with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
            motivos = []
            for i, motivo in enumerate(ex.map(lambda r: _baixar_rodada(cliente, m, r, pasta / m, r in com_deck), datas), 1):
                motivos.append(motivo)
                if i % 25 == 0:
                    aviso(f"{m.upper()}: {i} de {len(datas)} rodadas")
        if faltam := [(r, x) for r, x in zip(datas, motivos) if x]:
            aviso(f"{m.upper()}: {len(faltam)} de {len(datas)} rodadas não vieram e ficam fora da conta. A primeira, de {faltam[0][0]:%d/%m/%Y}: {faltam[0][1]}")
    p = liquida.programado(carga, programa, previsto)
    r = antes | calcular(p, pld_estimado.precos(p["carga"].index[0]), pasta, parques_, carga_prevista.simulada(pd.DatetimeIndex(datas)), aviso, com_deck)
    np.savez_compressed(destino, **{k: v.astype(np.float32) if v.dtype == np.float64 else v for k, v in r.items()})
    return r
