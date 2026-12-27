"""ANEEL: bandeiras, decisões da Diretoria, expansão, leilões e tarifas."""
from __future__ import annotations

from dataclasses import dataclass

from .. import catalogo
from ..deposito import Relatorio, Remoto, sincronizar
from ..rede import Cliente


@dataclass(frozen=True)
class Arquivo:
    chave: str
    conjunto: str
    recurso: str      # nome do recurso no portal (comparação sem maiúsculas)
    formato: str = "CSV"


_RALIE = "ralie-relatorio-de-acompanhamento-da-expansao-da-oferta-de-geracao-de-energia-eletrica"

ARQUIVOS = [
    Arquivo("bandeiras", "bandeiras-tarifarias", "Bandeira Tarifária - Acionamento"),
    Arquivo("bandeiras_valor", "bandeiras-tarifarias", "Bandeira Tarifária - Adicional"),
    Arquivo("decisoes", "pautas-e-atas-das-reunioes-publicas-da-diretoria", "pautas-atas-reunioes-publicas-diretoria.csv"),
    Arquivo("leiloes_geracao", "resultado-de-leiloes", "resultado-leiloes-geracao.csv"),
    Arquivo("leiloes_transmissao", "resultado-de-leiloes", "resultado-leiloes-transmissao.csv"),
    Arquivo("ralie_usina", _RALIE, "ralie-usina-atual.csv"),
    Arquivo("ralie_ug", _RALIE, "ralie-unidade-geradora-atual.csv"),
    Arquivo(
        "liberacoes",
        "liberacao-para-operacao-comercial-de-empreendimentos-de-geracao",
        "detalhado-unidades-geradoras-liberadas-operacao-comercial.csv",
    ),
    Arquivo(
        "tarifas",
        "tarifas-distribuidoras-energia-eletrica",
        "tarifas-homologadas-distribuidoras-energia-eletrica.parquet",
        "PARQUET",
    ),
]


def remotos() -> tuple[list[Remoto], list[str]]:
    saida, avisos = [], []
    for a in ARQUIVOS:
        c = catalogo.conjunto("aneel", a.conjunto)
        r = next(
            (
                r
                for r in (c or {}).get("recursos", [])
                if r["formato"] == a.formato and r["nome"].casefold() == a.recurso.casefold()
            ),
            None,
        )
        if r:
            saida.append(Remoto(r["url"], f"{a.chave}/atual.parquet", csv=a.formato == "CSV"))
        else:
            avisos.append(f"{a.conjunto}: recurso “{a.recurso}” não encontrado no portal")
    return saida, avisos


def atualizar(aviso=lambda _: None) -> Relatorio:
    cliente = Cliente("aneel")
    aviso("ANEEL: lendo o catálogo")
    catalogo.atualizar("aneel", cliente)
    lista, avisos = remotos()
    rel = sincronizar(cliente, lista, aviso)
    rel.falhas += [("catálogo", a) for a in avisos]
    return rel
