"""ENA por bacia de um dia para o outro: quanto cada uma mudou e quanto o ONS corrigiu do que já tinha publicado.

Vem do arquivo por bacia, que chega com o de submercado, um dia antes do das usinas. O ONS o regrava por cima e não mantém a versão de antes.
Para medir a correção, a central anota os últimos dias de cada versão: no disco e, de sete em sete dias, no repositório (arquivar).
"""
from __future__ import annotations

import io
import os
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime

import pandas as pd

from . import config
from .deposito import brutos, guardado, manifesto
from .ena import FALTA, _faltando, nome_da_bacia
from .painel import _lista, _num, pt
from .rede import Cliente, FalhaRede
from .series import ler

ARQUIVO = config.RAIZ / "referencias" / "ena_versoes"  # o que cada versão dizia, um arquivo por mês
JUNTAR = 7           # dias que se acumulam antes de ir para o repositório
GUARDAR = 40         # dias de versões no disco e no site: o que passou disso já foi para o repositório
ANOTAR = 5           # dias do fim de cada versão: o novo, os três que o ONS tem revisto e mais um
MOSTRAR = 6          # dias do quadro dos incrementos
MUDA = 0.5           # MWmed: menos do que isto é arredondamento
CITAR = 50.0         # MWmed: correção de um dia mais antigo que vale a frase
BRASILIA = timezone(timedelta(hours=-3))
_DIA = pd.Timedelta(days=1)
_CHAVE = ["gravado", "dia"]


# ---------------------------------------------------------------- o arquivo de agora

def _atual() -> tuple[pd.DataFrame, pd.DataFrame]:
    """ENA e MLT de cada bacia no arquivo que está no disco, [dia, bacia], no último ano. Zero sem % da MLT é a bacia que ainda não chegou: o ONS escreve 0 no lugar."""
    t = ler("ena.bacia")
    d = t[t.index > t.index.max() - 400 * _DIA].pivot(columns="dim", values=["mwmed", "mlt"]).sort_index()
    return d["mwmed"].mask((d["mwmed"] == 0) & d["mlt"].isna()), d["mlt"]


def _gravado() -> pd.Timestamp:
    """Quando o ONS gravou o arquivo do disco, em hora de Brasília. Sem isso no manifesto, vale a hora do arquivo."""
    horas = [pd.Timestamp(parsedate_to_datetime(r["modificado"]).astimezone(BRASILIA).replace(tzinfo=None)) for destino, r in manifesto().items() if destino.startswith("ena_bacia/") and r.get("modificado")]
    return max(horas or [pd.Timestamp.fromtimestamp(a.stat().st_mtime) for a in brutos("ena_bacia")]).floor("min")


# ---------------------------------------------------------------- as versões

def _aberto():
    return config.ESTADO / "ena_versoes.csv"


def _ler_csv(a) -> pd.DataFrame:
    return pd.read_csv(a, sep=";", parse_dates=_CHAVE).set_index(_CHAVE).astype(float)


def _gravar_csv(t: pd.DataFrame, destino) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    t = t.sort_index()[sorted(t)].round(1).reset_index()
    texto = t.assign(gravado=t["gravado"].dt.strftime("%Y-%m-%dT%H:%M"), dia=t["dia"].dt.strftime("%Y-%m-%d")).to_csv(sep=";", index=False, lineterminator="\n")
    if not destino.exists() or destino.read_text("utf-8") != texto:
        destino.write_text(texto, "utf-8", newline="\n")


def versoes() -> pd.DataFrame:
    """[gravado, dia] x bacia: o que cada versão dizia dos últimos dias dela. Do repositório e do que ainda está só no disco."""
    partes = [_ler_csv(a) for a in [*sorted(ARQUIVO.glob("????-??.csv")), _aberto()] if a.exists()]
    if not partes:
        return pd.DataFrame(index=pd.MultiIndex.from_arrays([pd.DatetimeIndex([]), pd.DatetimeIndex([])], names=_CHAVE))
    t = pd.concat(partes)
    return t[~t.index.duplicated()].sort_index()


def _recentes(t: pd.DataFrame) -> pd.DataFrame:
    quando = t.index.get_level_values("gravado")
    return t[quando > quando.max() - GUARDAR * _DIA]


def _juntar(novas: pd.DataFrame) -> bool:
    """Acrescenta ao disco as versões que a central ainda não tem."""
    tem = versoes().index.unique("gravado")
    novas = novas[~novas.index.get_level_values("gravado").isin(tem)]
    if novas.empty:
        return False
    _gravar_csv(_recentes(pd.concat([*([_ler_csv(_aberto())] if _aberto().exists() else []), novas])), _aberto())
    return True


def guardar() -> bool:
    """Anota a versão do disco, se ela diz algo diferente da anterior."""
    v, quando, t = _atual()[0].iloc[-ANOTAR:].dropna(axis=1, how="all").round(1), _gravado(), versoes()
    antes = t[t.index.get_level_values("gravado") <= quando]
    if len(antes):
        ultima = antes.xs(antes.index[-1][0], level="gravado").dropna(axis=1, how="all")
        if list(ultima) == sorted(v) and list(ultima.index) == list(v.index) and ((ultima - v).abs().fillna(0) < 0.05).all(axis=None):
            return False
    return _juntar(pd.concat({quando: v.rename_axis("dia")}, names=["gravado"]))


def publicar(destino) -> None:
    """As versões recentes, para a máquina que ficou desligada: ela não tem outro lugar onde ler o que passou."""
    if len(t := versoes()):
        _gravar_csv(_recentes(t), destino)


def do_site() -> None:
    """Nas máquinas que não são o robô do site, traz dele as versões que passaram enquanto a central estava fechada. Sem o site, valem as do disco."""
    site = config.CFG["previsao"]["site"]
    if not site or os.environ.get("GITHUB_ACTIONS") == "true":
        return
    try:
        _juntar(_ler_csv(io.BytesIO(Cliente("monitor").pedir(f"{site.rstrip('/')}/dados/pronto/ena_versoes.csv").content)))
    except (FalhaRede, ValueError, KeyError):
        pass


def derivar(aviso=lambda _: None) -> dict[str, str]:
    """Roda a cada atualização, depois das séries. Falta de dado não é erro."""
    try:
        guardar()
    except FileNotFoundError:
        pass
    except Exception as e:
        return {"ena.versoes": f"{type(e).__name__}: {e}"}
    return {}


def arquivar(hoje: date | None = None) -> list[str]:
    """Leva para o repositório as versões dos dias que já passaram, de sete em sete: nenhuma fonte as traz de volta. Devolve os meses que mudaram."""
    if not _aberto().exists():
        return []
    guardadas = {a.stem: _ler_csv(a) for a in ARQUIVO.glob("????-??.csv")}
    t, ja = _ler_csv(_aberto()), {g for q in guardadas.values() for g in q.index.unique("gravado")}
    quando = t.index.get_level_values("gravado")
    novas = t[(quando < pd.Timestamp(hoje or date.today())) & ~quando.isin(ja)]
    quando = novas.index.get_level_values("gravado")
    if quando.normalize().nunique() < JUNTAR:
        return []
    for mes, q in novas.groupby(quando.strftime("%Y-%m")):
        _gravar_csv(pd.concat([guardadas[mes], q]) if mes in guardadas else q, ARQUIVO / f"{mes}.csv")
    return [f"ENA por bacia de {mes}" for mes in sorted(set(quando.strftime("%Y-%m")))]


# ---------------------------------------------------------------- a página

def _as_maiores(muda: pd.Series) -> str:
    return _lista([f"{nome_da_bacia(b)} ({pt(muda[b], sinal=True)})" for b in muda.index])


def _incremento(muda: pd.Series, antes: float, de: pd.Timestamp, ate: pd.Timestamp, ausentes: list[str]) -> str:
    total, texto = muda.sum(), f"De {de:%d/%m} para {ate:%d/%m}, a ENA somada das bacias "
    texto += f"{'subiu' if total > 0 else 'caiu'} {pt(abs(total))} MWmed, {pt(100 * abs(total) / antes, 1)}%" if abs(total) >= 0.001 * antes else f"quase não mudou ({pt(total, sinal=True)} MWmed)"
    texto += f", sem contar {_lista(ausentes)}, que ainda não {'estão' if len(ausentes) > 1 else 'está'} no arquivo." if ausentes else "."
    ordem = muda.sort_values()
    for nome, quais in (("caíram", ordem[ordem <= -MUDA].head(3)), ("subiram", ordem[ordem >= MUDA][::-1].head(3))):
        texto += f" As que mais {nome}: {_as_maiores(quais)}." if len(quais) else ""
    return texto


def _hora(t: pd.Timestamp) -> str:
    return f"{t:%d/%m} às {t.hour}h{t:%M}"


def _correcao(velha: pd.DataFrame, nova: pd.DataFrame, antes: pd.Timestamp, agora: pd.Timestamp) -> str:
    """O mesmo dia nos dois arquivos, somado e nas bacias que mais mudaram."""
    dia, muda = velha.index[-1], nova - velha
    ultimo = muda.loc[dia].dropna()
    era, total = velha.loc[dia, ultimo.index].sum(), ultimo.sum()
    if (ultimo.abs() < MUDA).all():
        texto = f"O ONS não mudou a ENA de {dia:%d/%m} entre o arquivo de {_hora(antes)} e o de {_hora(agora)}."
    else:
        como = f"{'subiu' if total > 0 else 'baixou'} a ENA de {dia:%d/%m} em {pt(abs(total))} MWmed, {pt(100 * abs(total) / era, 1)}%" if abs(total) >= 0.001 * era else f"quase não mudou a soma de {dia:%d/%m} ({pt(total, sinal=True)} MWmed)"
        maiores = ultimo[ultimo.abs() >= MUDA]
        texto = f"O ONS {como}, entre o arquivo de {_hora(antes)} e o de {_hora(agora)}. As maiores correções: {_as_maiores(maiores.loc[maiores.abs().nlargest(3).index])}."
    velhos = muda.iloc[:-1].stack()
    if len(velhos) and velhos.abs().max() >= CITAR:
        d, b = velhos.abs().idxmax()
        texto += f" Nos dias anteriores, a maior foi em {d:%d/%m}, na bacia {nome_da_bacia(b)}: {pt(velhos[(d, b)], sinal=True)} MWmed."
    return texto


@guardado
def resumo() -> dict:
    (v, mlt), gravado, t = _atual(), _gravado(), versoes()
    fim = v.index[-1]
    datas = pd.date_range(fim - (MOSTRAR - 1) * _DIA, fim)
    quadro, pontas = v.reindex(datas), v.reindex([fim - _DIA, fim])
    muda, ausentes = pontas.diff().iloc[-1].dropna(), [nome_da_bacia(b) for b in v if pontas[b].notna().tolist() == [True, False]]
    saida = {"datas": [f"{d:%Y-%m-%d}" for d in datas], "gravado": gravado.isoformat(timespec="minutes"), "correcao": None, "fatos": []}
    if len(muda):
        saida["fatos"].append({"tema": "Incremento", "texto": _incremento(muda, v.loc[fim - _DIA, muda.index].sum(), fim - _DIA, fim, ausentes)})
    # A versão anterior é a última que ainda terminava em um dia antes deste: a que valia até o ONS publicar o dia novo.
    fins = t.index.to_frame(index=False).groupby("gravado")["dia"].max()
    fins, velha, nova, dias = fins[(fins < fim) & (fins.index < gravado)], None, None, []
    if len(fins):
        antes = fins.index[-1]
        velha = t.xs(antes, level="gravado").dropna(axis=1, how="all")
        nova = v.reindex(index=velha.index, columns=velha.columns)
        dias = [d for d in velha.index if d == velha.index[-1] or ((nova.loc[d] - velha.loc[d]).abs() >= MUDA).any()]
        saida["correcao"] = {"gravado": antes.isoformat(timespec="minutes"), "dias": [f"{d:%Y-%m-%d}" for d in dias]}
        saida["fatos"].append({"tema": "Correção do ONS", "texto": _correcao(velha, nova, antes, gravado)})
    falta = {b: f for b in v if (f := 100.0 if nome_da_bacia(b) in ausentes else _faltando(mlt[[b]].set_axis(["mlt"], axis=1).dropna()) if pd.notna(mlt.loc[fim, b]) else 0.0) >= FALTA}
    saida["bacias"] = [{"nome": nome_da_bacia(b), "v": [_num(x, 1) for x in quadro[b]], "falta": _num(falta.get(b), 1),
                        **({"antes": [_num(velha.loc[d, b], 1) for d in dias], "depois": [_num(nova.loc[d, b], 1) for d in dias]} if velha is not None and b in velha else {})} for b in v if quadro[b].notna().any()]
    return saida
