"""Rede: bloqueio para tudo, erro nunca vira “fim dos dados”, arquivo bom não se perde."""
import hashlib
import json
import ssl
import time

import pytest
import requests

from central import config, rede
from central.deposito import Remoto, manifesto, sincronizar
from central.rede import AcessoBloqueado, ArquivoGrande, Cliente, FalhaRede, Politica, liberar, pausa

PAGINA = """<html><style>x{}</style><body><h1>Acesso bloqueado</h1><p>IP: 203.0.113.7</p>
<p>Error code: 0.abc123.1798334782.2ef8b85c</p></body></html>"""


class Resposta:
    def __init__(self, status=200, corpo=b"", cab=None, corta=False):
        self.status_code, self._corpo, self.headers, self._corta = status, corpo, cab or {}, corta

    @property
    def text(self):
        return self._corpo.decode("utf-8")

    def json(self):
        return json.loads(self._corpo)

    def iter_content(self, n):
        yield self._corpo[: len(self._corpo) // 2] if self._corta else self._corpo
        if self._corta:
            raise requests.exceptions.ChunkedEncodingError("caiu")

    def close(self):
        pass


class Sessao:
    def __init__(self, *fila):
        self.fila, self.chamadas = list(fila), []

    def get(self, url, **k):
        self.chamadas.append((url, k))
        r = self.fila.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def post(self, url, data, **k):
        return self.get(url, data=data, **k)


def cliente(*fila, fonte="ons", tentativas=3):
    s = Sessao(*fila)
    return Cliente(fonte, Politica(1, 0, tentativas, 12), s, dormir=lambda _: None), s


def test_bloqueio_pausa_a_fonte_e_nenhuma_chamada_sai():
    c, s = cliente(Resposta(403, PAGINA.encode()), Resposta(200, b"{}"), fonte="ccee")
    with pytest.raises(AcessoBloqueado, match="0.abc123"):
        c.pedir("https://exemplo/a")
    p = pausa("ccee")
    assert (p["status"], p["codigo"], p["ip"]) == (403, "0.abc123.1798334782.2ef8b85c", "203.0.113.7")
    with pytest.raises(AcessoBloqueado):
        c.pedir("https://exemplo/b")
    assert len(s.chamadas) == 1
    liberar("ccee")
    assert c.pedir("https://exemplo/b").status_code == 200


def test_sincronizacao_para_no_primeiro_bloqueio():
    c, s = cliente(Resposta(403, PAGINA.encode()), fonte="ccee")
    rel = sincronizar(c, [Remoto(f"https://exemplo/{i}", f"x/{i}.parquet") for i in range(4)])
    assert rel.bloqueio and len(rel.falhas) == 4 and len(s.chamadas) == 1


def test_429_tambem_e_bloqueio():
    c, _ = cliente(Resposta(429, b"devagar"))
    with pytest.raises(AcessoBloqueado):
        c.pedir("https://exemplo")


def test_queda_e_erro_do_servidor_tentam_de_novo():
    c, s = cliente(requests.ConnectionError(), Resposta(503), Resposta(200, b"ok"))
    assert c.pedir("https://exemplo").text == "ok" and len(s.chamadas) == 3


def test_formulario_vai_por_post_com_o_mesmo_cuidado():
    c, s = cliente(Resposta(503), Resposta(200, b"ok"), Resposta(403, PAGINA.encode()))
    assert c.pedir("https://exemplo", {"mes": "01"}).text == "ok" and [k["data"] for _, k in s.chamadas] == [{"mes": "01"}] * 2
    with pytest.raises(AcessoBloqueado):
        c.pedir("https://exemplo", {"mes": "01"})


def test_404_nao_insiste():
    c, s = cliente(Resposta(404))
    with pytest.raises(FalhaRede, match="404"):
        c.pedir("https://exemplo")
    assert len(s.chamadas) == 1


def test_erro_da_api_nao_vira_lista_vazia():
    c, _ = cliente(Resposta(200, b'{"success": false, "error": "limite"}'))
    with pytest.raises(FalhaRede, match="limite"):
        c.json("https://exemplo")
    c, _ = cliente(Resposta(200, b"<html>manutencao</html>"))
    with pytest.raises(FalhaRede, match="JSON"):
        c.json("https://exemplo")


@pytest.mark.parametrize("ruim", [
    Resposta(200, b"novo conteudo", corta=True),
    Resposta(200, b"novo", {"Content-Length": "999"}),
])
def test_transferencia_incompleta_mantem_o_arquivo_anterior(ruim):
    alvo = config.BRUTO / "x" / "a.parquet"
    alvo.parent.mkdir()
    alvo.write_bytes(b"antigo")
    c, _ = cliente(ruim)
    with pytest.raises(FalhaRede):
        c.baixar("https://exemplo", alvo)
    assert alvo.read_bytes() == b"antigo" and [a.name for a in alvo.parent.iterdir()] == ["a.parquet"]


def test_etag_evita_baixar_de_novo():
    r = Remoto("https://exemplo/a", "x/a.parquet")
    c, s = cliente(Resposta(200, b"dados", {"ETag": '"1"'}), Resposta(304))
    assert sincronizar(c, [r]).novos == ["x/a.parquet"]
    assert sincronizar(c, [r]).iguais == 1
    assert s.chamadas[1][1]["headers"] == {"If-None-Match": '"1"'}
    assert manifesto()["x/a.parquet"]["bytes"] == 5


def test_limite_de_tamanho():
    alvo = config.CACHE / "a.parquet"
    for r in (Resposta(200, b"x" * 10, {"Content-Length": "10"}), Resposta(200, b"x" * 10)):
        c, _ = cliente(r)
        with pytest.raises(ArquivoGrande):
            c.baixar("https://exemplo", alvo, limite=5)
    assert not alvo.exists()


def test_bloqueio_segue_anotado_ate_a_fonte_responder():
    from central.rede import _gravar_pausa, _ler_pausa, esquecer, registrar_pausa

    p = registrar_pausa("ccee", 403, "bloqueado", 1)
    _gravar_pausa("ccee", p | {"desde": "2026-01-01T10:00:00", "contexto": "veio dos testes"})
    liberar("ccee")
    assert pausa("ccee") is None and _ler_pausa("ccee")["contexto"] == "veio dos testes"
    p = registrar_pausa("ccee", 403, "bloqueado", 1)  # recusou de novo
    assert (p["desde"], p["contexto"]) == ("2026-01-01T10:00:00", "veio dos testes") and p["ultima"] > p["desde"]
    esquecer("ccee")
    assert registrar_pausa("ccee", 403, "bloqueado", 1)["contexto"] is None


def test_certificado_do_emissor_vem_no_projeto_e_ainda_vale():
    """Sem ele, o Linux não lê a UNIFEI. A conferência continua até a raiz do sistema: isto só completa o caminho."""
    texto = rede.CADEIA.read_text("utf-8")
    der = ssl.PEM_cert_to_DER_cert(texto[texto.index("-----BEGIN"):])
    assert hashlib.sha256(der).hexdigest() == "e10747d4da7bab09cba9952f019d3534cb9fba070bf13d8791b1699cd2ff59dd"
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.load_verify_locations(rede.CADEIA)
    (cert,) = c.get_ca_certs()
    assert ssl.cert_time_to_seconds(cert["notAfter"]) - time.time() > 90 * 86400, "peça à fonte o certificado novo: rede.CADEIA vence em menos de três meses"
    assert dict(x[0] for x in cert["issuer"])["organizationName"] == "GlobalSign nv-sa"


@pytest.mark.parametrize("sistema, completa", [("linux", True), ("win32", False), ("darwin", False)])
def test_so_o_linux_precisa_do_certificado_do_emissor(monkeypatch, sistema, completa):
    lidos = []

    class Contexto:
        verify_mode, check_hostname = ssl.CERT_REQUIRED, True

        def __init__(self, protocolo):
            pass

        def load_verify_locations(self, arquivo):
            lidos.append(arquivo)

    monkeypatch.setattr(rede.sys, "platform", sistema)
    monkeypatch.setattr(rede.truststore, "SSLContext", Contexto)
    c = rede._contexto()
    assert lidos == ([rede.CADEIA] if completa else []) and c.verify_mode == ssl.CERT_REQUIRED and c.check_hostname


@pytest.mark.parametrize("erro, texto", [
    (requests.exceptions.SSLError("EOF occurred in violation of protocol"), "encerrou a conexão segura"),
    (requests.exceptions.SSLError("[SSL: CERTIFICATE_VERIFY_FAILED]"), "certificado recusado"),
    (requests.exceptions.ProxyError("407"), "proxy da rede"),
    (requests.exceptions.ConnectTimeout("30 s"), "não respondeu a tempo"),
    (requests.exceptions.ConnectionError("getaddrinfo"), "sem conexão com o portal"),
])
def test_queda_de_rede_em_portugues(erro, texto):
    class Cai:
        def get(self, *a, **k):
            raise erro

    with pytest.raises(FalhaRede, match=texto) as e:
        Cliente("aneel", sessao=Cai(), dormir=lambda s: None).pedir("https://exemplo/api?x=1")
    assert str(e.value).startswith("ANEEL: ") and "?x=1" not in str(e.value)
