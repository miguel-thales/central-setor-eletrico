"""A vigia do site: avisa do que parou, com o motivo, e cala quando está tudo em dia."""
import importlib.util
from datetime import datetime, timedelta

import pytest

from central import config

_e = importlib.util.spec_from_file_location("vigia", config.RAIZ / ".github" / "vigia.py")
vigia = importlib.util.module_from_spec(_e)
_e.loader.exec_module(vigia)

AGORA = 1_800_000_000
FEITO = datetime(2027, 1, 15, 5, 0)


def situacao(horas_do_site=1, erros=None, **fontes):
    """`fontes`: horas desde a última conferência, ou None para nunca."""
    return {"agora": FEITO.isoformat(), "segundos": AGORA - horas_do_site * 3600, "erros": erros or {},
            "fontes": [{"nome": n.upper(), "conferido": None if h is None else (FEITO - timedelta(hours=h)).isoformat(), "falhas": [], "bloqueio": None} for n, h in fontes.items()]}


def test_tudo_em_dia_nao_avisa():
    assert vigia.problemas(situacao(ons=1, ccee=71), AGORA) == []


def test_site_parado():
    (p,) = vigia.problemas(situacao(horas_do_site=30, ons=1), AGORA)
    assert "parado há 30 horas" in p and "15/01/2027 às 05:00" in p


@pytest.mark.parametrize("horas, quando", [(96, "há 4 dias"), (None, "nunca foi lida")])
def test_fonte_sem_resposta_traz_o_motivo(horas, quando):
    s = situacao(ons=1, ccee=horas)
    s["fontes"][1]["bloqueio"] = "Acesso recusado pelo portal"
    (p,) = vigia.problemas(s, AGORA)
    assert p.startswith("CCEE") and quando in p and "Acesso recusado pelo portal" in p


def test_serie_que_nao_montou():
    (p,) = vigia.problemas(situacao(erros={"chuva.bacia": "x"}, ons=1), AGORA)
    assert "chuva.bacia" in p


def test_site_fora_do_ar_tambem_avisa(monkeypatch, capsys):
    def cai(*a, **k):
        raise OSError("404")

    monkeypatch.setattr(vigia.urllib.request, "urlopen", cai)
    assert vigia.main("https://exemplo/") == 1 and "Não consegui ler o site" in capsys.readouterr().out
