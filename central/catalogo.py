"""Catálogo dos três portais (todos usam CKAN), guardado em disco."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache

from . import config
from .deposito import ler_json, salvar_json
from .rede import Cliente, FalhaRede

PORTAIS = {
    "ons": "https://dados.ons.org.br",
    "ccee": "https://dadosabertos.ccee.org.br",
    "aneel": "https://dadosabertos.aneel.gov.br",
}


def _limpar(texto: str | None) -> str:
    texto = re.sub(r"<[^>]+>", " ", texto or "")
    texto = re.sub(r"[-_*#]{3,}", " ", texto).replace("**", "")
    return re.sub(r"\s+", " ", texto).strip()


def _titulo(fonte: str, p: dict) -> str:
    t = _limpar(p.get("title")) or p["name"]
    if fonte == "ccee" and re.fullmatch(r"[A-Z0-9_]+", t):
        t = t.replace("_", " ").capitalize()
        for sigla in SIGLAS_CCEE:
            t = re.sub(rf"\b{sigla}\b", sigla.upper(), t, flags=re.I)
    return t


SIGLAS_CCEE = (
    "pld|mre|gf|acl|acr|ess|cvu|ccee|mcp|pch|cgh|uhe|eol|sol|bio|ccc|cde|rgr|ccear|ccen|ccgf|"
    "ccrbt|mcsd|mve|rrh|rrv|be|rb|uf|prh|ctg|ceg|cbr|coner|sigfi"
).split("|")


def resumir(fonte: str, pacotes: list[dict]) -> dict:
    """Só o que a central usa de cada pacote do CKAN."""
    conjuntos = []
    for p in pacotes:
        recursos = [
            {
                "id": r["id"],
                "nome": _limpar(r.get("name")) or r["url"].rsplit("/", 1)[-1],
                "formato": (r.get("format") or "").upper(),
                "url": r["url"],
                "modificado": (r.get("last_modified") or r.get("created") or "")[:10],
                "datastore": bool(r.get("datastore_active")),
            }
            for r in p["resources"]
            if (r.get("url") or "").startswith("http")  # vira link na tela
        ]
        conjuntos.append(
            {
                "id": p["name"],
                "titulo": _titulo(fonte, p),
                "descricao": _limpar(p.get("notes")),
                "modificado": (p.get("metadata_modified") or "")[:10],
                "tags": [t.get("display_name") or t.get("name") for t in p.get("tags", [])],
                "licenca": _limpar(p.get("license_title")), "licenca_url": u if (u := p.get("license_url") or "").startswith("http") else "",
                "recursos": recursos,
            }
        )
    return {
        "fonte": fonte,
        "obtido": datetime.now().isoformat(timespec="seconds"),
        "conjuntos": sorted(conjuntos, key=lambda c: c["id"]),
    }


def _arquivo(fonte: str):
    return config.ESTADO / f"catalogo_{fonte}.json"


def atualizar(fonte: str, cliente: Cliente | None = None) -> dict:
    """Baixa a lista completa de conjuntos e recursos do portal."""
    cliente = cliente or Cliente(fonte)
    pacotes, inicio = [], 0
    while True:
        r = cliente.json(f"{PORTAIS[fonte]}/api/3/action/package_search", rows=100, start=inicio)["result"]
        pacotes += r["results"]
        inicio += 100
        if inicio >= r["count"]:
            break
    if not pacotes:
        raise FalhaRede(f"{fonte.upper()}: catálogo veio vazio")
    cat = resumir(fonte, pacotes)
    salvar_json(_arquivo(fonte), cat)
    _ler.cache_clear()
    return cat


@lru_cache(maxsize=8)
def _ler(fonte: str, _versao: float) -> dict:
    return ler_json(_arquivo(fonte), {"fonte": fonte, "obtido": None, "conjuntos": []})


def carregar(fonte: str) -> dict:
    a = _arquivo(fonte)
    return _ler(fonte, a.stat().st_mtime if a.exists() else 0.0)


def conjunto(fonte: str, id: str) -> dict | None:
    return next((c for c in carregar(fonte)["conjuntos"] if c["id"] == id), None)


# ---------------------------------------------------------------- dicionários do ONS

def _arquivo_dicionarios():
    return config.ESTADO / "dicionarios_ons.json"


def atualizar_dicionarios(cliente: Cliente | None = None) -> int:
    """Descrição de cada coluna, publicada pelo ONS em JSON ao lado dos dados."""
    import json

    cliente = cliente or Cliente("ons")
    alvos = []
    for c in carregar("ons")["conjuntos"]:
        r = next((r for r in c["recursos"] if r["formato"] == "JSON"), None)
        if r:
            alvos.append((c["id"], r["url"]))

    def um(alvo):
        id, url = alvo
        try:
            corpo = cliente.pedir(url).content
        except FalhaRede:
            return id, None
        for cod in ("utf-8-sig", "latin-1"):
            try:
                d = json.loads(corpo.decode(cod))
                break
            except ValueError:
                continue
        else:
            return id, None
        itens = d.get("dicionario_simplificado") if isinstance(d, dict) else None
        return id, {i["codigo"].strip(): _limpar(i.get("descricao")) for i in itens or [] if i.get("codigo")}

    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        novos = {id: d for id, d in ex.map(um, alvos) if d}
    atual = ler_json(_arquivo_dicionarios(), {})
    atual.update(novos)
    salvar_json(_arquivo_dicionarios(), atual)
    return len(novos)


def dicionario(fonte: str, id: str) -> dict[str, str]:
    if fonte != "ons":
        return {}
    return (ler_json(_arquivo_dicionarios(), {}) or {}).get(id, {})
