"""O que está fora do comum agora: a posição de cada indicador entre todos os anos, na mesma época, e os recordes dos últimos dias.

Na época: a ENA (média de sete dias), a energia armazenada e o volume dos grandes reservatórios se comparam com a mesma data de cada ano; a
chuva, com os mesmos meses. Entra o que está entre os 10% mais altos ou mais baixos, com pelo menos 15 anos para comparar. Carga e geração
crescem de um ano para o outro: ficam fora desta conta e entram pelos recordes.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .deposito import brutos, con, guardado, ler_parquet
from .grades import BACIAS
from .painel import CURTO, MESES, _lista, _maiuscula, _num, pt
from .series import SUBSISTEMAS, arquivo, ler, registro

EXTREMO, ANOS = 0.10, 15                               # parte dos anos em cada ponta; com menos anos a posição não diz nada
MEMORIA = 120                                          # dias para trás em que se conta há quanto tempo o indicador está ali
MLT_MINIMA, EAR_MINIMA, UTIL_MINIMO = 700, 3000, 2500  # MWmed, MWmês e hm³: bacia ou reservatório menor pesa pouco no SIN
PARADA = 15                                            # dias sem dado novo, contra as outras do grupo, que tiram uma bacia da lista
RECENTE = 30                                           # dias em que um recorde ainda é notícia
DIMS = ("SIN", *SUBSISTEMAS)
COM_MMGD = "2023-05-01"                                # a geração distribuída entrou na carga e na solar do ONS em 29/04/2023
RECORDES = (
    ("Carga do dia", "carga.diaria", "mwmed", DIMS, COM_MMGD), ("Carga em uma hora", "balanco.horario", "carga", DIMS, COM_MMGD),
    ("Geração solar do dia", "balanco.diario", "solar", ("SIN",), COM_MMGD), ("Geração solar em uma hora", "balanco.horario", "solar", ("SIN",), COM_MMGD),
    ("Geração eólica do dia", "balanco.diario", "eolica", ("SIN",), None), ("Corte de solar no dia", "sobra.cortes", "solar", ("SIN",), None), ("Corte de eólica no dia", "sobra.cortes", "eolica", ("SIN",), None),
    ("Energia vertida turbinável no dia", "sobra.vertida", "turbinavel", ("SIN",), None), ("Temperatura média do dia", "temperatura.medida", "media", DIMS, None),
)
_BACIA = {b: nome for b, (nome, _) in BACIAS.items()} | {"PARANA": "Paraná", "AMAZONAS": "Amazonas", "DOCE": "Doce", "PARAIBA DO SUL": "Paraíba do Sul"}


# ---------------------------------------------------------------- posição na época

def _pontas(agora: np.ndarray, outros: np.ndarray) -> dict | None:
    """O valor de agora entre os outros anos, se está em uma das pontas, e há quantos dias. agora: [dia]; outros: [dia, ano]. O último dia é hoje."""
    n = np.isfinite(outros).sum(axis=1)
    if not np.isfinite(agora[-1]) or n[-1] < ANOS:
        return None
    menos, mais = (outros < agora[:, None]).sum(axis=1), (outros > agora[:, None]).sum(axis=1)
    if min(menos[-1], mais[-1]) > EXTREMO * n[-1] or menos[-1] == mais[-1]:  # no meio, ou igual a quase todos os anos
        return None
    alto = mais[-1] < menos[-1]
    acima = mais if alto else menos
    fora = (acima > EXTREMO * n)[::-1]
    return {"lado": "alto" if alto else "baixo", "posicao": int(acima[-1]) + 1, "anos": int(n[-1]) + 1, "valor": _num(agora[-1], 1), "mediana": _num(np.nanmedian(outros[-1]), 1),
            "dias": int(np.argmax(fora)) if fora.any() else len(fora)}


def posicao(x: pd.Series, dias: int) -> dict | None:
    """A média dos últimos `dias` contra a da mesma data em cada ano anterior. None fora das pontas."""
    x = x.dropna()
    if x.empty:
        return None
    m = x.asfreq("D").rolling(dias, min_periods=max(1, dias - 2)).mean()
    inicio, fim = m.index[0], m.last_valid_index()
    datas = pd.date_range(fim - pd.Timedelta(days=MEMORIA - 1), fim)
    onde = np.stack([np.asarray((datas - pd.DateOffset(years=k) - inicio).days) for k in range(fim.year - inicio.year + 1)], axis=1)  # a coluna 0 é o próprio ano
    v = np.where(onde >= 0, m.to_numpy()[np.maximum(onde, 0)], np.nan)
    p = _pontas(v[:, 0], v[:, 1:])
    return p and p | {"data": fim.date().isoformat(), "desde": inicio.year}


def _item(grupo: str, medida: str, local: str, id: str, dim: str, unidade: str, p: dict | None) -> list[dict]:
    return [{"grupo": grupo, "medida": medida, "local": local, "serie": id, "dim": dim, "unidade": unidade, **p}] if p else []


def _volumes() -> pd.DataFrame:
    """[dim, volume] por dia, só dos reservatórios grandes."""
    a = str(arquivo("reservatorio.diario")).replace("\\", "/").replace("'", "''")
    with con() as c:
        return c.execute(f"""
            with cad as (select trim(nom_reservatorio) dim, max(try_cast(val_volutiltot as double)) util from {ler_parquet(brutos('reservatorios'))} where tip_reservatorio not ilike 'fio%' group by 1)
            select data, dim, volume from read_parquet('{a}') join cad using (dim) where util >= {UTIL_MINIMO} and volume is not null order by dim, data""").df().set_index("data")


def _agua() -> list[dict]:
    saida = []

    def por_nome(t: pd.DataFrame, campo: str, dias: int):
        """dim, tabela e posição de cada nome que ainda publica."""
        for d, q in t.groupby("dim"):
            if t.index.max() - q.index[-1] <= pd.Timedelta(days=PARADA):
                yield d, q, posicao(q[campo], dias)

    for grupo, medida, dias, unidade, geral, bacia, tamanho, minimo in (("ENA", "ENA, média de 7 dias", 7, "% da MLT", "ena.longa", "ena.bacia", "mlt", MLT_MINIMA), ("Armazenamento", "EAR", 1, "% do máximo", "ear.subsistema", "ear.bacia", "maximo", EAR_MINIMA)):
        if arquivo(geral).exists():
            for d in DIMS:
                saida += _item(grupo, medida, CURTO[d], geral, d, unidade, posicao(ler(geral, d)["pct"], dias))
        if arquivo(bacia).exists():
            for d, q, p in por_nome(ler(bacia), "pct", dias):
                if q[tamanho].iloc[-365:].mean() >= minimo:
                    saida += _item(grupo, medida, f"Bacia do {_BACIA.get(d, d)}", bacia, d, unidade, p)
    if arquivo("reservatorio.diario").exists() and brutos("reservatorios"):
        for d, _, p in por_nome(_volumes(), "volume", 1):
            saida += _item("Armazenamento", "Volume útil", d, "reservatorio.diario", d, "% do volume útil", p)
    return saida


def _chuva() -> list[dict]:
    """O acumulado de três meses em cada bacia; se ele não chama a atenção, o do último mês."""
    if not arquivo("chuva.bacia").exists():
        return []
    saida = []
    for d, q in ler("chuva.bacia").groupby("dim"):
        for meses in (3, 1):
            s = q["mm"].rolling(meses).sum().dropna()
            s = s[s.index.month == s.index[-1].month]
            if p := _pontas(s.to_numpy()[-1:], s.to_numpy()[None, :-1]):
                nome = BACIAS[d][0] if d in BACIAS else d
                saida += _item("Chuva", "Chuva em três meses" if meses == 3 else "Chuva do mês", f"Bacia do {nome}", "chuva.bacia", d, "mm", p | {"dias": None, "data": s.index[-1].date().isoformat(), "desde": s.index[0].year})
                break
    return saida


# ---------------------------------------------------------------- recordes

def recordes() -> list[dict]:
    """O maior valor da série inteira, quando ele veio nos últimos dias, e o que ele superou."""
    saida = []
    for nome, id, campo, dims, desde in RECORDES:
        if not arquivo(id).exists():
            continue
        a, c_ = str(arquivo(id)).replace("\\", "/").replace("'", "''"), registro()[id].campos[campo]
        with con() as c:
            linhas = c.execute(f"""
                with s as (select data, dim, {campo} v from read_parquet('{a}') where {campo} is not null and dim in ({', '.join('?' * len(dims))}) and data >= coalesce(cast(? as date), date '1900-01-01')),
                f as (select dim, max(data) - interval {RECENTE} day corte, min(data) inicio from s group by 1)
                select dim, max(v) filter (data > corte), arg_max(data, v) filter (data > corte), max(v) filter (data <= corte), arg_max(data, v) filter (data <= corte), year(min(inicio)) from s join f using (dim) group by 1""", [*dims, desde]).fetchall()
        for d, v, quando, antes, quando_antes, inicio in sorted(linhas, key=lambda l: dims.index(l[0])):
            if v is not None and antes is not None and v > antes:
                saida.append({"nome": nome, "serie": id, "dim": d, "local": CURTO[d], "unidade": "MW" if id == "balanco.horario" else c_.unidade, "casas": c_.casas, "valor": _num(v, c_.casas), "quando": quando,
                              "antes": _num(antes, c_.casas), "quando_antes": quando_antes, "desde": inicio})
    return saida


# ---------------------------------------------------------------- em palavras

def _fatos(itens: list[dict], quebrados: list[dict]) -> list[dict]:
    fatos = []
    for tema, geral, bacia, nome, o in (("Afluência", "ena.longa", "ena.bacia", "a ENA de sete dias", "a"), ("Armazenamento", "ear.subsistema", "ear.bacia", "o armazenamento", "o")):
        frases = []
        if subs := [i for i in itens if i["serie"] == geral]:
            ordem = lambda i: ("" if i["posicao"] == 1 else f"{i['posicao']}{'ª' if o == 'a' else 'º'} ") + ("maior" if i["lado"] == "alto" else "menor")
            frases.append(f"Em {subs[0]['anos']} anos, {nome} é {_lista([f'{o} {ordem(i)} para a data em ' + i['local'] for i in subs])}.")
        for lado, palavra in (("alto", "maior"), ("baixo", "menor")):
            if q := [i for i in itens if i["serie"] == bacia and i["lado"] == lado and i["posicao"] == 1]:
                frases.append(f"{_maiuscula(_nas_bacias(q))}, é {o} {palavra} desde {q[0]['desde']}." if frases else f"{_maiuscula(nome)} é {o} {palavra} para a data desde {q[0]['desde']} {_nas_bacias(q)}.")
        if frases:
            fatos.append({"tema": tema, "texto": " ".join(frases)})
    if chuva := [i for i in itens if i["medida"] == "Chuva em três meses"]:
        fim = int(chuva[0]["data"][5:7])
        recorde = [f"a {'maior' if lado == 'alto' else 'menor'} desde {q[0]['desde']} {_nas_bacias(q)}" for lado in ("alto", "baixo") if (q := [i for i in chuva if i["lado"] == lado and i["posicao"] == 1])]
        perto = [f"entre as {round(100 * EXTREMO)}% mais {'altas' if lado == 'alto' else 'baixas'} {_nas_bacias(q)}" for lado in ("alto", "baixo") if (q := [i for i in chuva if i["lado"] == lado and i["posicao"] > 1])]
        periodo = f"De {MESES[(fim - 3) % 12]} a {MESES[fim - 1]}, a chuva "
        fatos.append({"tema": "Chuva", "texto": f"{periodo}foi {_lista(recorde)}." + (f" Ficou {_lista(perto)}." if perto else "") if recorde else f"{periodo}ficou {_lista(perto)}."})
    if q := [r for r in quebrados if r["dim"] == "SIN"]:
        quando = lambda d: f"{d:%d/%m}" + (f" às {d:%H}h" if hasattr(d, "hour") else "")
        fatos.append({"tema": f"Recordes do SIN em {RECENTE} dias", "texto": _maiuscula("; ".join(f"{r['nome'].lower()}, {pt(r['valor'], r['casas'])} {r['unidade']} em {quando(r['quando'])}" for r in q)) + "."})
    return fatos


def _nas_bacias(itens: list[dict]) -> str:
    nomes = [i["local"].removeprefix("Bacia ") for i in itens]
    return f"na{'s' if len(nomes) > 1 else ''} bacia{'s' if len(nomes) > 1 else ''} {_lista(nomes)}"


@guardado
def resumo() -> dict:
    ordem = {"ENA": 0, "Armazenamento": 1, "Chuva": 2}
    itens = sorted([*_agua(), *_chuva()], key=lambda i: (ordem[i["grupo"]], i["serie"] not in ("ena.longa", "ear.subsistema"), i["posicao"] / i["anos"]))
    quebrados = recordes()
    if not any(arquivo(id).exists() for id in ("ena.longa", "ear.subsistema", "chuva.bacia", *(r[1] for r in RECORDES))):
        raise FileNotFoundError("Ainda sem dados de afluência, armazenamento, chuva e carga. Atualize a central para baixar.")
    return {"itens": itens, "recordes": quebrados, "extremo": round(100 * EXTREMO), "minimo_de_anos": ANOS, "recente": RECENTE, "fatos": _fatos(itens, quebrados)}
