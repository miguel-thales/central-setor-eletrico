"""Cliente HTTP que respeita o limite de cada portal.

Regras:
- cada fonte tem seu paralelismo e intervalo entre chamadas;
- erro nunca vira "fim dos dados": ou o arquivo chega inteiro, ou sobe exceção;
- se o portal bloquear o acesso, a fonte entra em pausa e nenhuma chamada nova
  sai até a pausa acabar. O bloqueio fica registrado para a tela e para o chamado.
"""
from __future__ import annotations

import json
import os
import re
import ssl
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter

from . import config

try:
    import truststore
except ImportError:  # sem ele vale a lista de certificados que vem com o requests
    truststore = None

AGENTE = "central-setor-eletrico/0.1 (dados abertos)"
# O servidor da UNIFEI manda o certificado dele sem o do emissor. O Windows busca o que falta; o Linux, onde o site é gerado, não.
# Com o emissor aqui, a conferência continua completa, até a raiz que já está no sistema.
CADEIA = config.RAIZ / "referencias" / "certificado_rnp.pem"
TEMPO_LIMITE = (10, 90)  # conexão, leitura


class FalhaRede(RuntimeError):
    """A fonte não respondeu como esperado."""


class AcessoBloqueado(FalhaRede):
    """O portal recusou o acesso; a fonte fica em pausa."""


class NaoEncontrado(FalhaRede):
    """O arquivo não existe na fonte: para uma rodada de previsão, é o mesmo que ainda não ter saído."""


class ArquivoGrande(FalhaRede):
    """Passa do limite definido para abrir pela tela."""


@dataclass(frozen=True)
class Politica:
    paralelo: int = 2
    intervalo: float = 0.5
    tentativas: int = 3
    pausa_horas: float = 1


_CCEE = Politica(paralelo=1, intervalo=float(config.CFG["ccee"]["intervalo_segundos"]), tentativas=1, pausa_horas=float(config.CFG["ccee"]["pausa_apos_bloqueio_horas"]))
POLITICAS = {
    "ons": Politica(paralelo=6, intervalo=0),
    "ons_api": Politica(paralelo=2, intervalo=0.3),
    "aneel": Politica(paralelo=2, intervalo=0.5),
    "ccee": _CCEE,
    "acervo": _CCEE,  # o site da CCEE, não o portal de dados abertos: a recusa de um não prova a do outro, e cada um tem a sua pausa
    "noaa": Politica(paralelo=3, intervalo=0.3),
    "monitor": Politica(paralelo=3, intervalo=0),
    "unifei": Politica(paralelo=2, intervalo=0.5),
    "gefs": Politica(paralelo=3, intervalo=0.05),
    "ecmwf": Politica(paralelo=1, intervalo=0.2),
    "ecmwf_nuvem": Politica(paralelo=10, intervalo=0),  # o espelho do Google, só no robô do site: milhares de pedaços pequenos
    "metar": Politica(paralelo=1, intervalo=1),
    "cpc": Politica(paralelo=2, intervalo=0.3),
    "merge": Politica(paralelo=3, intervalo=0.1),
    "chirps": Politica(paralelo=3, intervalo=0.2),
}


@dataclass
class Baixado:
    mudou: bool
    etag: str | None = None
    modificado: str | None = None
    bytes: int = 0


def _arquivo_pausa(fonte: str) -> Path:
    return config.ESTADO / f"pausa_{fonte}.json"


def _ler_pausa(fonte: str) -> dict | None:
    """O último bloqueio anotado, vencido ou não."""
    try:
        return json.loads(_arquivo_pausa(fonte).read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def pausa(fonte: str) -> dict | None:
    """Pausa vigente da fonte, ou None."""
    p = _ler_pausa(fonte)
    return p if p and datetime.fromisoformat(p["ate"]) > datetime.now() else None


def _gravar_pausa(fonte: str, p: dict) -> None:
    config.ESTADO.mkdir(parents=True, exist_ok=True)
    _arquivo_pausa(fonte).write_text(json.dumps(p, ensure_ascii=False, indent=1), "utf-8")


def liberar(fonte: str) -> None:
    """Encerra a pausa à mão. O bloqueio segue anotado, para o caso de o portal recusar de novo."""
    if p := _ler_pausa(fonte):
        _gravar_pausa(fonte, p | {"ate": datetime.now().isoformat(timespec="seconds")})


def esquecer(fonte: str) -> None:
    """A fonte respondeu: o bloqueio anotado deixa de valer."""
    _arquivo_pausa(fonte).unlink(missing_ok=True)


def _texto_puro(html: str) -> str:
    html = re.sub(r"<(style|script).*?</\1>", " ", html, flags=re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _motivo(e: requests.RequestException) -> str:
    """Queda de rede em palavras que a mesa entende e a TI consegue usar."""
    if "CERTIFICATE_VERIFY_FAILED" in str(e):
        return "certificado recusado (a rede da empresa pode estar inspecionando o tráfego)"
    x = requests.exceptions
    for tipo, texto in ((x.SSLError, "o portal encerrou a conexão segura"), (x.ProxyError, "o proxy da rede recusou a conexão"),
                        (x.Timeout, "o portal não respondeu a tempo"), (x.ConnectionError, "sem conexão com o portal")):
        if isinstance(e, tipo):  # do mais específico ao mais geral
            return texto
    return type(e).__name__


def _pagina(r) -> str:
    """Texto de uma página de recusa. Sem charset no cabeçalho, requests suporia latin-1; elas vêm em UTF-8."""
    if "charset" not in (r.headers.get("Content-Type") or "").lower():
        r.encoding = "utf-8"
    return r.text


def registrar_pausa(fonte: str, status: int, corpo: str, horas: float) -> dict:
    texto = _texto_puro(corpo)
    codigo = re.search(r"Error code:\s*([\w.]+)", texto, flags=re.I)
    ip = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", texto)
    antes, agora = _ler_pausa(fonte) or {}, datetime.now().isoformat(timespec="seconds")
    p = {
        "fonte": fonte,
        "desde": antes.get("desde") or agora,  # primeira recusa, enquanto a fonte não voltar a responder
        "ultima": agora,
        "ate": (datetime.now() + timedelta(hours=horas)).isoformat(timespec="seconds"),
        "status": status,
        "codigo": codigo.group(1) if codigo else None,
        "ip": ip.group(0) if ip else None,
        "mensagem": texto[:400],
        "contexto": antes.get("contexto"),  # anotação feita à mão no arquivo da pausa
    }
    _gravar_pausa(fonte, p)
    return p


def _contexto():
    c = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if sys.platform not in ("win32", "darwin"):
        c.load_verify_locations(CADEIA)
    return c


class _Certificados(HTTPAdapter):
    """Confere o certificado pelo sistema, como o navegador: aceita o da rede da empresa e completa a cadeia que o portal manda pela metade."""

    def init_poolmanager(self, *a, **k):
        super().init_poolmanager(*a, ssl_context=_contexto(), **k)

    def proxy_manager_for(self, proxy, **k):
        return super().proxy_manager_for(proxy, ssl_context=_contexto(), **k)


class Cliente:
    def __init__(self, fonte: str, politica: Politica | None = None, sessao=None, dormir=time.sleep):
        self.fonte = fonte
        self.politica = politica or POLITICAS.get(fonte, Politica())
        self._sessao = sessao
        self._local = threading.local()
        self._vagas = threading.Semaphore(self.politica.paralelo)
        self._trava = threading.Lock()
        self._proxima = 0.0
        self._dormir = dormir

    @property
    def sessao(self):
        if self._sessao is not None:
            return self._sessao
        if not hasattr(self._local, "s"):
            self._local.s = requests.Session()
            self._local.s.headers.update({"User-Agent": AGENTE, "Accept": "*/*"})
            if truststore:
                self._local.s.mount("https://", _Certificados())
        return self._local.s

    def _aguardar_vez(self) -> None:
        if not self.politica.intervalo:
            return
        with self._trava:
            espera = self._proxima - time.monotonic()
            self._proxima = max(self._proxima, time.monotonic()) + self.politica.intervalo
        if espera > 0:
            self._dormir(espera)

    def _checar_pausa(self) -> None:
        p = pausa(self.fonte)
        if p:
            raise AcessoBloqueado(
                f"{self.fonte.upper()} em pausa até {p['ate'][:16].replace('T', ' ')} "
                f"após bloqueio do portal (código {p.get('codigo') or p['status']})."
            )

    def _eh_bloqueio(self, r) -> bool:
        if r.status_code == 429:
            return True
        if r.status_code != 403:
            return False
        return self.fonte in ("ccee", "acervo") or bool(re.search(r"bloquead|blocked", _pagina(r)[:3000], re.I))

    def pedir(self, url: str, dados: dict | None = None, **opcoes):
        """GET, ou POST quando há `dados`, com novas tentativas só para queda de rede e erro 5xx."""
        erro = "sem resposta"
        for tentativa in range(self.politica.tentativas):
            self._checar_pausa()
            self._aguardar_vez()
            try:
                r = self.sessao.get(url, timeout=TEMPO_LIMITE, **opcoes) if dados is None else self.sessao.post(url, data=dados, timeout=TEMPO_LIMITE, **opcoes)
            except requests.RequestException as e:
                erro = _motivo(e)
            else:
                if self._eh_bloqueio(r):
                    p = registrar_pausa(self.fonte, r.status_code, _pagina(r), self.politica.pausa_horas)
                    raise AcessoBloqueado(
                        f"{self.fonte.upper()} bloqueou o acesso (HTTP {r.status_code}, "
                        f"código {p['codigo'] or 'não informado'}). Nova tentativa só depois de {p['ate'][:16]}."
                    )
                if r.status_code < 400:
                    return r
                erro = f"HTTP {r.status_code}"
                if r.status_code == 404:
                    raise NaoEncontrado(f"{self.fonte.upper()}: {erro} em {url.split('?')[0]}")
                if r.status_code < 500:
                    break
            if tentativa + 1 < self.politica.tentativas:
                self._dormir(2**tentativa)
        raise FalhaRede(f"{self.fonte.upper()}: {erro} em {url.split('?')[0]}")

    def json(self, url: str, **params) -> dict:
        with self._vagas:
            r = self.pedir(url, params=params)
            try:
                corpo = r.json()
            except ValueError as e:
                raise FalhaRede(f"{self.fonte.upper()}: resposta não é JSON em {url}") from e
        if isinstance(corpo, dict) and corpo.get("success") is False:
            raise FalhaRede(f"{self.fonte.upper()}: {corpo.get('error')}")
        return corpo

    def _pedaco(self, url: str, faixa: str) -> tuple[bytes, str]:
        """O pedaço e o que o servidor disse dele: “bytes 0-9/100”."""
        r = self.pedir(url, headers={"Range": f"bytes={faixa}"}, stream=True)
        try:
            if r.status_code != 206:  # sem isso, um servidor que ignora o pedido mandaria o arquivo inteiro
                raise FalhaRede(f"{self.fonte.upper()}: o servidor não entrega só um pedaço de {url}")
            return r.content, r.headers.get("Content-Range") or ""
        except requests.RequestException as e:
            raise FalhaRede(f"{self.fonte.upper()}: transferência interrompida em {url}") from e
        finally:
            r.close()

    def trecho(self, url: str, inicio: int, tamanho: int) -> bytes:
        """Só um pedaço do arquivo: numa previsão, o campo da chuva entre dezenas de outros."""
        dado, _ = self._pedaco(url, f"{inicio}-{inicio + tamanho - 1}")
        if len(dado) != tamanho:
            raise FalhaRede(f"{self.fonte.upper()}: pedaço incompleto ({len(dado)} de {tamanho} bytes)")
        return dado

    def fim(self, url: str, tamanho: int) -> tuple[bytes, int]:
        """Os últimos bytes do arquivo, onde fica o índice de um zip, e o tamanho dele inteiro."""
        dado, faixa = self._pedaco(url, f"-{tamanho}")
        m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", faixa)
        if not m or int(m[2]) + 1 != int(m[3]) or int(m[3]) - int(m[1]) != len(dado):
            raise FalhaRede(f"{self.fonte.upper()}: o fim do arquivo não veio inteiro")
        return dado, int(m[3])

    def baixar(self, url: str, destino: Path, etag: str | None = None, limite: float = float("inf")) -> Baixado:
        """Baixa para `destino`. Com etag, só transfere se o arquivo mudou na fonte."""
        cab = {"If-None-Match": etag} if etag else {}
        with self._vagas:
            r = self.pedir(url, headers=cab, stream=True)
            if r.status_code == 304:
                return Baixado(False, etag)
            grande = ArquivoGrande(f"Arquivo acima de {limite / 1e6:.0f} MB. Baixe pelo link da fonte.")
            if int(r.headers.get("Content-Length") or 0) > limite:
                r.close()
                raise grande
            destino.parent.mkdir(parents=True, exist_ok=True)
            parcial = destino.with_name(destino.name + f".{os.getpid()}.parte")
            total = 0
            try:
                with parcial.open("wb") as f:
                    for bloco in r.iter_content(1 << 18):
                        f.write(bloco)
                        total += len(bloco)
                        if total > limite:
                            raise grande
            except (requests.RequestException, ArquivoGrande) as e:
                r.close()
                parcial.unlink(missing_ok=True)
                if e is grande:
                    raise
                raise FalhaRede(f"{self.fonte.upper()}: transferência interrompida em {url}") from e
        esperado = r.headers.get("Content-Length")
        if esperado and not r.headers.get("Content-Encoding") and int(esperado) != total:
            parcial.unlink(missing_ok=True)
            raise FalhaRede(f"{self.fonte.upper()}: arquivo incompleto ({total} de {esperado} bytes)")
        trocar(parcial, destino)
        return Baixado(True, r.headers.get("ETag"), r.headers.get("Last-Modified"), total)


def trocar(origem: Path, destino: Path) -> None:
    """os.replace que tolera o arquivo aberto por uma consulta no Windows."""
    for tentativa in range(20):
        try:
            os.replace(origem, destino)
            return
        except PermissionError:
            if tentativa == 19:
                raise
            time.sleep(0.15)
