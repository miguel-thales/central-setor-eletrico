"""Monitor de teleconexões: o conjunto entra inteiro ou não entra, e uma fonte fora do ar não leva a outra."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from central import atualizacao, config, grades
from central.deposito import manifesto
from central.fontes import clima, monitor
from central.rede import AcessoBloqueado, FalhaRede
from monitor_falso import MonitorFalso


@pytest.fixture
def site(monkeypatch, tmp_path):
    """Endereço do monitor em uma pasta local, e a UNIFEI fora do ar."""
    pasta = MonitorFalso().publicar(tmp_path / "site")
    monkeypatch.setitem(config.CFG, "monitor", {"endereco": str(pasta)})

    class Fora:
        politica = SimpleNamespace(paralelo=2)

        def __init__(self, fonte):
            self.fonte = fonte

        def pedir(self, url, **k):
            assert self.fonte == "unifei"
            raise AcessoBloqueado("UNIFEI: acesso bloqueado (HTTP 403)")

    monkeypatch.setattr(clima, "Cliente", Fora)
    monkeypatch.setattr(monitor, "Cliente", lambda fonte: SimpleNamespace(politica=SimpleNamespace(paralelo=2)))
    return pasta


def test_mes_da_unifei_sai_do_horario_de_brasilia():
    ms = lambda *a: int(datetime(*a, tzinfo=timezone.utc).timestamp() * 1000)
    # Meia-noite do dia 1º em Brasília: 3h em Londres, ou 2h quando havia horário de verão.
    texto = json.dumps([[ms(2018, 12, 1, 2), 0.5], [ms(2026, 10, 1, 3), -1.25], [ms(2026, 11, 1, 3), None], [ms(2026, 12, 1, 3), 999.9]])
    assert monitor.unifei(texto) == [("2018-12-01", 0.5), ("2026-10-01", -1.25)]


def test_baixa_o_conjunto_e_depois_so_se_mudar(site):
    r = monitor.atualizar()
    assert r.novos == [monitor.NOME] and {f[0] for f in r.falhas} == {"sasdi", "itsmrg2", "itsmrg2_rg3", "iasas"} and r.bloqueio is None  # a UNIFEI cai sozinha
    assert str(grades.abrir().mar.meses[-1]) == "2026-11"
    r = monitor.atualizar()
    assert (r.novos, r.iguais) == ([], 1)
    MonitorFalso(fim="2026-12", rodada="2027-01").publicar(site)
    assert monitor.atualizar().novos == [monitor.NOME] and str(grades.abrir().mar.meses[-1]) == "2026-12"


@pytest.mark.parametrize("estraga, trecho", [
    (lambda p: (p / "sst4.b64.txt").write_bytes(MonitorFalso(fim="2026-12").arquivos()["sst4.b64.txt"]), "os metadados pedem"),
    (lambda p: MonitorFalso(fim="2026-10").publicar(p), "antes do que já está guardado"),
    (lambda p: MonitorFalso(rodada="2026-11").publicar(p), "anterior à guardada"),
    (lambda p: (p / "indices.json").write_bytes(b"<html>"), "não passou na conferência")])
def test_conjunto_que_nao_casa_nao_troca_o_guardado(site, estraga, trecho):
    monitor.atualizar()
    antes, conteudo = manifesto()[monitor.NOME], grades.arquivo().read_bytes()
    estraga(site)
    indices = site / "indices.json"
    if indices.read_bytes().startswith(b"{"):
        indices.write_bytes(indices.read_bytes().replace(b"16:24", b"17:00"))  # o monitor rodou de novo
    r = monitor.atualizar()
    falha = dict(r.falhas)[monitor.NOME]
    assert r.novos == [] and trecho in falha
    assert manifesto()[monitor.NOME] == antes and grades.arquivo().read_bytes() == conteudo and list(grades.arquivo().parent.glob("*.parte")) == []


class Rede:
    """O site pela rede: `horas` dá o Last-Modified de cada arquivo."""

    politica = SimpleNamespace(paralelo=3)

    def __init__(self, arquivos, horas):
        self.arquivos, self.horas, self.pedidos = arquivos, horas, []

    def pedir(self, url, headers=None):
        nome = url.rsplit("/", 1)[1]
        self.pedidos.append(nome)
        if (headers or {}).get("If-None-Match") == '"a"':
            return SimpleNamespace(status_code=304)
        return SimpleNamespace(status_code=200, content=self.arquivos[nome], headers={"Last-Modified": self.horas.get(nome, "Sat, 26 Dec 2026 16:30:00 GMT"), "ETag": '"a"'})


def test_publicacao_pela_metade_espera_a_proxima(site, monkeypatch):
    monkeypatch.setitem(config.CFG, "monitor", {"endereco": "https://exemplo/monitor/data/"})
    rede = Rede(MonitorFalso().arquivos(), {"sst2.b64.txt": "Fri, 25 Dec 2026 16:30:00 GMT"})
    monkeypatch.setattr(monitor, "Cliente", lambda fonte: rede)
    assert "republicado" in dict(monitor.atualizar().falhas)[monitor.NOME] and not grades.arquivo().exists()
    rede.horas = {"sst2.b64.txt": "Sat, 26 Dec 2026 16:30:02 GMT"}  # dois segundos: é a mesma publicação
    assert monitor.atualizar().novos == [monitor.NOME] and set(rede.pedidos) == set(grades.ARQUIVOS)
    rede.pedidos.clear()
    assert monitor.atualizar().iguais == 1 and rede.pedidos == ["indices.json"]  # nada mudou: um pedido basta


def test_monitor_fora_do_ar_guarda_o_que_tinha(site, monkeypatch):
    monitor.atualizar()
    monkeypatch.setitem(config.CFG, "monitor", {"endereco": "https://exemplo/data"})

    def cai(*a, **k):
        raise FalhaRede("monitor: sem resposta")

    monkeypatch.setattr(monitor, "Cliente", lambda fonte: SimpleNamespace(politica=SimpleNamespace(paralelo=2), pedir=cai))
    assert dict(monitor.atualizar().falhas)[monitor.NOME] == "monitor: sem resposta" and grades.abrir()


def test_endereco_do_monitor_aparece_nas_fontes(monkeypatch):
    portal = lambda: next(f for f in atualizacao.situacao()["fontes"] if f["id"] == "monitor").get("portal")
    monkeypatch.setitem(config.CFG, "monitor", {"endereco": "https://exemplo/monitor/data"})
    assert portal() == "https://exemplo/monitor"
    monkeypatch.setitem(config.CFG, "monitor", {"endereco": r"C:\copia\data"})
    assert portal() is None  # pasta deste computador não vai para a tela
