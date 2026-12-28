"""GSF do MRE, estimado mês a mês: quanto as hidrelétricas geraram da garantia física que tinham para o mês.

A CCEE publica o ajuste do MRE meses depois. A central divide a geração hidráulica do SIN, que o ONS publica todo dia, pela garantia física
sazonalizada do MRE, que a CCEE fixa para o ano inteiro em fevereiro. A geração do ONS inclui usinas fora do MRE e ignora perdas até o
centro de gravidade; contra os meses que a CCEE já publicou (referencias/gsf_oficial.csv), a diferença é pequena, e a página a mostra.
"""
from __future__ import annotations

import csv

import pandas as pd

from . import config
from .deposito import con, guardado
from .painel import MESES, _num, mesmo_dia, pt
from .series import arquivo, ler

OFICIAL = config.RAIZ / "referencias" / "gsf_oficial.csv"


def _oficial() -> dict[str, float]:
    with OFICIAL.open(encoding="utf-8-sig", newline="") as f:
        return {l["mes"]: float(l["gsf"].replace(",", ".")) for l in csv.DictReader(f, delimiter=";")}


def _pld_da_agua() -> pd.Series:
    """mês -> PLD de SE/CO ponderado pela geração hidráulica de cada hora: é a esse preço que a diferença de energia do MRE se acerta."""
    if not arquivo("pld.horario").exists():
        return pd.Series(dtype=float)
    a, b = (str(arquivo(x)).replace("\\", "/").replace("'", "''") for x in ("pld.horario", "balanco.horario"))
    with con() as c:
        t = c.execute(f"""select strftime(data, '%Y-%m') mes, sum(pld * hidraulica) / sum(hidraulica) v from read_parquet('{a}') p join read_parquet('{b}') b using (data)
                          where p.dim = 'SE' and b.dim = 'SIN' group by 1""").df()
    return t.set_index("mes")["v"]


@guardado
def resumo() -> dict:
    if not arquivo("gsf.mensal").exists():
        raise FileNotFoundError("Ainda sem dados do GSF: falta a garantia física do MRE, da CCEE. Atualize a central para baixar.")
    d, pld, oficial = ler("gsf.mensal", "MRE"), _pld_da_agua(), _oficial()
    hidro = ler("balanco.diario", "SIN")["hidraulica"].dropna()
    linhas = []
    for data, l in d.iterrows():
        mes = f"{data:%Y-%m}"
        gsf, preco = _num(l["gsf"], 1), _num(pld.get(mes), 2)
        linhas.append({"mes": mes, "gsf": gsf, "geracao": _num(l["geracao"], 0), "garantia": _num(l["garantia"], 0), "pld": preco, "custo": _num((1 - l["gsf"] / 100) * pld[mes], 1) if preco is not None else None,
                       "oficial": oficial.get(mes)})
    erros = [abs(l["gsf"] - l["oficial"]) for l in linhas if l["oficial"] is not None]
    no_ano = {}
    for ano, q in d.groupby(d.index.year):
        dias = [int((hidro.index.to_period("M") == x.to_period("M")).sum()) for x in q.index]
        no_ano[int(ano)] = {"gsf": _num(100 * (q["geracao"] * dias).sum() / (q["garantia"] * dias).sum(), 1), "meses": len(q), "de": f"{q.index[0]:%Y-%m}"}
    fim = hidro.index[-1]
    corrente = {}
    if (garantia := d["garantia"].get(pd.Timestamp(fim.year, fim.month, 1))) is not None:  # em janeiro, só depois que a CCEE publica a sazonalização do ano
        v = hidro[hidro.index >= fim.replace(day=1)]
        antes = pd.Timestamp(mesmo_dia(fim.date(), fim.year - 1))
        g_antes, h_antes = d["garantia"].get(pd.Timestamp(antes.year, antes.month, 1)), hidro[antes.replace(day=1) : antes]
        corrente = {"dias": [x.date().isoformat() for x in v.index], "gsf": [_num(100 * x / garantia, 1) for x in v], "acumulado": [_num(100 * x / garantia, 1) for x in v.expanding().mean()],
                    "ano_anterior": _num(100 * h_antes.mean() / g_antes, 1) if g_antes and len(h_antes) else None}
    saida = {"meses": linhas, "anos": no_ano, "corrente": corrente, "ate": fim.date().isoformat(),
             "conferencia": {"n": len(erros), "medio": _num(sum(erros) / len(erros), 1), "maior": _num(max(erros), 1), "de": min(oficial), "ate": max(oficial)} if erros else None}
    return saida | {"fatos": _fatos(saida)}


def _fatos(r: dict) -> list[dict]:
    m, ano = r["meses"][-1], int(r["meses"][-1]["mes"][:4])
    nome = MESES[int(m["mes"][5:7]) - 1]
    parcial = f", até o dia {int(r['ate'][8:10])}," if r["ate"][:7] == m["mes"] else ""
    antes = next((x for x in r["meses"] if x["mes"] == f"{ano - 1}{m['mes'][4:]}"), None)
    texto = f"Em {nome} de {ano}{parcial} as hidrelétricas geraram {pt(m['gsf'], 1)}% da garantia física do MRE"
    if antes:
        texto += f", contra {pt(antes['gsf'], 1)}% em {nome} de {ano - 1}"
    fatos = [{"tema": "GSF do mês", "texto": texto + "."}]
    a, b = r["anos"][ano], r["anos"].get(ano - 1)
    comparar = b and b["meses"] == 12 and a["meses"] == 12
    fatos.append({"tema": "No ano", "texto": f"De {MESES[int(a['de'][5:7]) - 1]} a {nome}, o GSF de {ano} está em {pt(a['gsf'], 1)}%" + (f"; o de {ano - 1} fechou em {pt(b['gsf'], 1)}%." if comparar else ".")})
    com = [x for x in r["meses"] if x["custo"] is not None and int(x["mes"][:4]) == ano]
    if com:
        pior = max(com, key=lambda x: x["custo"])
        media = sum(x["custo"] * x["garantia"] for x in com) / sum(x["garantia"] for x in com)
        fatos.append({"tema": "Quanto isso custa", "texto": f"Uma usina do MRE que vendeu toda a garantia física e não tem proteção gastou em {ano}, na média, cerca de R$ {pt(media, 0)} por MWh vendido para cobrir o que o MRE não gerou. O mês mais caro foi {MESES[int(pior['mes'][5:7]) - 1]}: R$ {pt(pior['custo'], 0)}."})
    if c := r["conferencia"]:
        fatos.append({"tema": "Confiança", "texto": f"Nos {c['n']} meses em que a CCEE já publicou o GSF, a estimativa errou {pt(c['medio'], 1)} ponto em média e {pt(c['maior'], 1)} no pior mês."})
    return fatos


def destaque() -> dict | None:
    """A linha da Mesa."""
    try:
        r = resumo()
    except FileNotFoundError:
        return None
    return {"tema": "GSF", "texto": r["fatos"][0]["texto"].rstrip(".") + f"; no ano, {pt(r['anos'][max(r['anos'])]['gsf'], 1)}%."}
