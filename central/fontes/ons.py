"""ONS: arquivos Parquet públicos, listados no catálogo do portal."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from .. import catalogo
from ..deposito import Relatorio, Remoto, sincronizar
from ..rede import Cliente


@dataclass(frozen=True)
class Arquivos:
    chave: str           # pasta em bruto/
    conjunto: str        # id no portal
    padrao: str          # nome do arquivo, com grupos (ano) e opcionalmente (mês)
    desde: int = 2000


# O padrão evita misturar arquivo anual e mensal do mesmo período (contagem dupla).
ARQUIVOS = [
    Arquivos("ena_sub", "ena-diario-por-subsistema", r"ENA_DIARIO_SUBSISTEMA_(\d{4})"),
    Arquivos("ena_bacia", "ena-diario-por-bacia", r"ENA_DIARIO_BACIAS_(\d{4})"),
    Arquivos("ena_ree", "ena-diario-por-ree-reservatorio-equivalente-de-energia", r"ENA_DIARIO_REE_(\d{4})"),
    Arquivos("ear_sub", "ear-diario-por-subsistema", r"EAR_DIARIO_SUBSISTEMA_(\d{4})"),
    Arquivos("ear_bacia", "ear-diario-por-bacia", r"EAR_DIARIO_BACIAS_(\d{4})"),
    Arquivos("ear_ree", "ear-diario-por-ree-reservatorio-equivalente-de-energia", r"EAR_DIARIO_REE_(\d{4})"),
    Arquivos("hidro", "dados-hidrologicos-res", r"DADOS_HIDROLOGICOS_RES_(\d{4})"),
    Arquivos("carga", "carga-energia", r"CARGA_ENERGIA_(\d{4})"),
    Arquivos("balanco", "balanco-energia-subsistema", r"BALANCO_ENERGIA_SUBSISTEMA_(\d{4})"),
    Arquivos("intercambio", "intercambio-nacional", r"INTERCAMBIO_NACIONAL_(\d{4})", 2023),
    Arquivos("cmo_semanal", "cmo-semanal", r"CMO_SEMANAL_(\d{4})"),
    Arquivos("cmo_30min", "cmo-semi-horario", r"CMO_SEMIHORARIO_(\d{4})"),
    Arquivos("cvu", "cvu-usitermica", r"CVU_USINA_TERMICA_(\d{4})", 2015),
    Arquivos("despacho", "geracao-termica-despacho-2", r"GERACAO_TERMICA_DESPACHO-2_(\d{4})_(\d{2})", 2024),
    Arquivos("demanda", "demanda_maxima_di", r"DEMANDA_MAXIMA_DI_(\d{4})"),
    Arquivos("reservatorios", "reservatorio", r"RESERVATORIOS()"),
]


def remotos(hoje: date | None = None) -> tuple[list[Remoto], list[str]]:
    """Arquivos a manter e avisos sobre conjuntos que mudaram de formato no portal."""
    hoje = hoje or date.today()
    saida, avisos = [], []
    for a in ARQUIVOS:
        c = catalogo.conjunto("ons", a.conjunto)
        achados: dict[str, Remoto] = {}
        for r in (c or {}).get("recursos", []):
            if r["formato"] != "PARQUET":
                continue
            m = re.fullmatch(a.padrao, r["url"].rsplit("/", 1)[-1].rsplit(".", 1)[0])
            if not m:
                continue
            partes = [g for g in m.groups() if g]
            if partes and int(partes[0]) < a.desde:
                continue
            nome = "_".join(partes) or "atual"
            recente = not partes or int(partes[0]) >= hoje.year - (1 if hoje.month <= 2 else 0)
            achados[nome] = Remoto(r["url"], f"{a.chave}/{nome}.parquet", recente)
        if not achados:
            avisos.append(f"{a.conjunto}: nenhum arquivo reconhecido no portal")
        saida += [achados[k] for k in sorted(achados, reverse=True)]
    return saida, avisos


def atualizar(aviso=lambda _: None) -> Relatorio:
    cliente = Cliente("ons")
    aviso("ONS: lendo o catálogo")
    catalogo.atualizar("ons", cliente)
    lista, avisos = remotos()
    rel = sincronizar(cliente, lista, aviso)
    rel.falhas += [("catálogo", a) for a in avisos]
    return rel
