"""Monitor de teleconexões: índices do clima global, grades do mar e previsões sazonais, refeitos uma vez por dia.

O monitor trata as fontes (ERSST, CPC, NMME, GEFS, ROMI, Copernicus) e publica tudo de uma vez. A central guarda o conjunto
inteiro ou nada: pergunta por indices.json e, se ele mudou, traz os demais, confere uns contra os outros e troca o pacote.

O monitor não traz os quatro índices da UNIFEI: o servidor dela manda o certificado pela metade, e ele recusa. A central completa o
certificado (rede.CADEIA) e os busca direto.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from .. import config, grades
from ..deposito import Relatorio, anotar, manifesto
from ..rede import AcessoBloqueado, Cliente, FalhaRede, trocar
from .clima import Arquivo, colher

NOME = "monitor/atual.zip"
FOLGA = 600  # segundos: os servidores do GitHub registram a mesma publicação com alguns segundos de diferença
UNIFEI = "https://meteorologia.unifei.edu.br/teleconexoes/api.php?id="


def unifei(texto: str) -> list[tuple]:
    """[[milissegundos, valor], ...], à meia-noite do dia 1º no horário de Brasília."""
    linhas = []
    for t, v in json.loads(texto):
        if v is not None and abs(float(v)) < 900:
            d = datetime.fromtimestamp(t / 1000, timezone.utc) + timedelta(hours=12)
            linhas.append((f"{d:%Y-%m}-01", float(v)))
    return linhas


ARQUIVOS = [
    Arquivo("sasdi", UNIFEI + "sasdi", unifei, ("anomalia",), 550),
    Arquivo("itsmrg2", UNIFEI + "itsmrg2", unifei, ("anomalia",), 550),
    Arquivo("itsmrg2_rg3", UNIFEI + "itsmrg2_rg3", unifei, ("anomalia",), 550),
    Arquivo("iasas", UNIFEI + "iasas", unifei, ("indice",), 550, 800),
]


def endereco() -> str:
    return str(config.CFG["monitor"]["endereco"]).rstrip("/\\")


def _baixar(cliente: Cliente, antes: dict) -> tuple[dict[str, bytes], dict] | None:
    """O conteúdo de cada arquivo e o que anotar no manifesto. None: nada mudou desde `antes`."""
    base = endereco()
    if Path(base).is_dir():
        conteudo = {a: (Path(base) / a).read_bytes() for a in grades.ARQUIVOS}
        resumo = hashlib.sha1(conteudo["indices.json"]).hexdigest()
        return None if resumo == antes.get("resumo") else (conteudo, {"resumo": resumo})
    r = cliente.pedir(f"{base}/indices.json", headers={"If-None-Match": antes["etag"]} if antes.get("etag") else {})
    # indices.json leva a hora em que o monitor rodou: se ele é igual, o resto também é.
    if r.status_code == 304 or (resumo := hashlib.sha1(r.content).hexdigest()) == antes.get("resumo"):
        return None
    resto = [a for a in grades.ARQUIVOS if a != "indices.json"]
    with ThreadPoolExecutor(cliente.politica.paralelo) as ex:
        outros = dict(zip(resto, ex.map(lambda a: cliente.pedir(f"{base}/{a}"), resto)))
    # O site publica tudo de uma vez. Horários distantes são o cache dele no meio da troca.
    horas = [parsedate_to_datetime(h).timestamp() for x in (r, *outros.values()) if (h := x.headers.get("Last-Modified"))]
    if horas and max(horas) - min(horas) > FOLGA:
        raise FalhaRede("o monitor estava sendo republicado; a central tenta de novo na próxima atualização")
    return ({"indices.json": r.content, **{a: x.content for a, x in outros.items()}},
            {"resumo": resumo, "etag": r.headers.get("ETag"), "modificado": r.headers.get("Last-Modified")})


def _conferir(novo: grades.Grades, velho: grades.Grades | None) -> None:
    """Abre todas as matrizes, que é onde um arquivo de outro dia aparece, e recusa conjunto mais curto que o guardado."""
    campos = {"temperatura do mar": lambda g: g.mar, "temperatura do mar em 2°": lambda g: g.mar_recente}
    for nome, ler in campos.items():
        c = ler(novo)
        if (c.bruto[-1] == -128).mean() > 0.5:
            raise ValueError(f"{nome}: {c.meses[-1]} veio quase vazio")
        if velho and c.meses[-1] < ler(velho).meses[-1]:
            raise ValueError(f"{nome}: termina em {c.meses[-1]}, antes do que já está guardado")
    if ("nmme", "prate") not in novo.previstos:
        raise ValueError("falta a previsão de chuva")
    if velho and novo.rodada("nmme") < velho.rodada("nmme"):
        raise ValueError(f"a previsão é de {novo.rodada('nmme')}, anterior à guardada")
    for id in ("n34", "aao"):
        novo.indices["idx"][id]["v"], novo.indices["idx"][id]["start"]


def _conjunto() -> Relatorio:
    rel, cliente, antes = Relatorio("monitor"), Cliente("monitor"), manifesto().get(NOME, {})
    destino, agora = grades.arquivo(), datetime.now().isoformat(timespec="seconds")
    parcial = destino.with_name("atual.zip.parte")
    url = f"{endereco()}/indices.json"
    try:
        veio = _baixar(cliente, antes if destino.exists() and antes.get("url") == url else {})
        if veio:
            conteudo, registro = veio
            pacote = io.BytesIO()
            with zipfile.ZipFile(pacote, "w", zipfile.ZIP_DEFLATED) as z:
                for nome, corpo in conteudo.items():
                    z.writestr(nome, corpo)
            destino.parent.mkdir(parents=True, exist_ok=True)
            parcial.write_bytes(pacote.getvalue())
            _conferir(grades.Grades(parcial), grades.abrir())
            trocar(parcial, destino)
            rel.novos.append(NOME)
            anotar({NOME: {"url": url, "conferido": agora, "baixado": agora, "bytes": destino.stat().st_size, **registro}})
        else:
            rel.iguais += 1
            anotar({NOME: antes | {"conferido": agora}})
    except AcessoBloqueado as e:
        rel.bloqueio = str(e)
        rel.falhas.append((NOME, str(e)))
    except FalhaRede as e:
        rel.falhas.append((NOME, str(e)))
    except (KeyError, ValueError, TypeError, OSError) as e:  # conjunto que não casa: o anterior continua valendo
        rel.falhas.append((NOME, f"o conjunto do monitor não passou na conferência ({e})"[:300]))
    finally:
        parcial.unlink(missing_ok=True)
    return rel


def atualizar(aviso=lambda _: None) -> Relatorio:
    aviso("Monitor de teleconexões")
    with ThreadPoolExecutor(2) as ex:
        principal, regionais = ex.submit(_conjunto), ex.submit(colher, "unifei", ARQUIVOS)
        rel, outros = principal.result(), regionais.result()
    # Bloqueio na UNIFEI vira falha comum: o monitor em si segue sendo conferido.
    outros.bloqueio = None
    return rel.juntar(outros)
