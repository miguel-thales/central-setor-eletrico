"""CCEE: PLD horário, MRE e a garantia física sazonalizada do ano.

O portal bloqueia o IP de quem chama em rajada. Por isso este conector baixa o
arquivo pronto de cada recurso (uma chamada por ano de PLD), nunca pagina a API,
espera entre chamadas e para no primeiro bloqueio (ver rede.py).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from .. import catalogo, config
from ..deposito import Relatorio, Remoto, sincronizar
from ..rede import AcessoBloqueado, Cliente, FalhaRede, pausa

# conjunto no portal -> pasta em bruto/
CONJUNTOS = {
    "pld_horario": "pld_horario",
    "mre_mensal": "mre_mensal",
    "sazonalizacao_mre_gf_fator_ajuste": "sazonalizacao",
}
ANUAIS = {"sazonalizacao_mre_gf_fator_ajuste"}  # sai uma vez por ano, por volta de fevereiro: basta a conferência semanal
CATALOGO_VALE = timedelta(hours=6)  # os endereços dos arquivos quase não mudam, e o catálogo custa três chamadas


def remotos(hoje: date | None = None) -> tuple[list[Remoto], list[str]]:
    """Só o arquivo mais novo se confere sempre; em janeiro, também o do ano que acabou, até ele se fechar."""
    saida, avisos, quantos = [], [], 2 if (hoje or date.today()).month == 1 else 1
    for conjunto, chave in CONJUNTOS.items():
        c = catalogo.conjunto("ccee", conjunto)
        recursos = [r for r in (c or {}).get("recursos", []) if r["formato"] == "CSV"]
        if not recursos:
            avisos.append(f"{conjunto}: sem arquivos no catálogo")
        novos = sorted({r["nome"] for r in recursos})[-quantos:]
        for r in sorted(recursos, key=lambda r: r["nome"], reverse=True):
            nome = re.sub(r"\W+", "_", r["nome"].casefold()).strip("_")
            saida.append(Remoto(r["url"], f"{chave}/{nome}.parquet", recente=r["nome"] in novos and conjunto not in ANUAIS, csv=True))
    return saida, avisos


def atualizar(aviso=lambda _: None) -> Relatorio:
    rel = Relatorio("ccee")
    if not config.CFG["ccee"]["ativa"]:
        return rel
    p = pausa("ccee")
    if p:
        rel.bloqueio = f"Em pausa até {p['ate'][:16].replace('T', ' ')} após bloqueio do portal."
        return rel
    cliente, obtido = Cliente("ccee"), catalogo.carregar("ccee")["obtido"]
    if not obtido or datetime.now() - datetime.fromisoformat(obtido) > CATALOGO_VALE:
        aviso("CCEE: lendo o catálogo, uma chamada por vez")
        try:
            catalogo.atualizar("ccee", cliente)
        except AcessoBloqueado as e:
            rel.bloqueio = str(e)
            return rel
        except FalhaRede as e:
            rel.falhas.append(("catálogo", str(e)))
            return rel
    lista, avisos = remotos()
    rel.juntar(sincronizar(cliente, lista, aviso))
    rel.falhas += [("catálogo", a) for a in avisos]
    return rel
