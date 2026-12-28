"""A vigia do site: avisa do que parou, com o motivo, sem repetir todo dia o que só a fonte resolve."""
import importlib.util
import io
import json
from datetime import date, datetime, timedelta

import pytest

from central import config

_e = importlib.util.spec_from_file_location("vigia", config.RAIZ / ".github" / "vigia.py")
vigia = importlib.util.module_from_spec(_e)
_e.loader.exec_module(vigia)

AGORA = 1_800_000_000
FEITO = datetime(2027, 1, 15, 5, 0)


def situacao(horas_do_site=1, erros=None, fora=(), atrasos=(), **fontes):
    """`fontes`: dias desde a última conferência, ou None para nunca. `atrasos`: (fonte, dias além do prazo)."""
    return {"agora": FEITO.isoformat(), "segundos": AGORA - horas_do_site * 3600, "erros": erros or {}, "fora": list(fora),
            "fontes": [{"nome": n.upper(), "conferido": None if d is None else (FEITO - timedelta(days=d)).isoformat(), "falhas": [], "bloqueio": None} for n, d in fontes.items()],
            "series": [{"nome": f"Série {f}", "fonte": f, "fim": "2027-01-01", "atraso": d} for f, d in atrasos]}


def test_tudo_em_dia_nao_avisa():
    assert vigia.problemas(situacao(ons=0, ccee=2, atrasos=[("ONS", 6)]), AGORA) == []


def test_site_parado():
    ((avisar, p),) = vigia.problemas(situacao(horas_do_site=30, ons=0), AGORA)
    assert avisar and "parado há 30 horas" in p and "15/01/2027 às 05:00" in p


@pytest.mark.parametrize("dias, email, texto", [(3, True, "há 3 dias"), (4, False, "há 4 dias"), (10, True, "há 10 dias"), (None, True, "nunca foi lida")])
def test_fonte_sem_resposta_traz_o_motivo_e_cobra_uma_vez_por_semana(dias, email, texto):
    s = situacao(ons=0, ccee=dias)
    s["fontes"][1]["bloqueio"] = "Acesso recusado pelo portal"
    ((avisar, p),) = vigia.problemas(s, AGORA)
    assert avisar is email and p.startswith("CCEE") and texto in p and "Acesso recusado pelo portal" in p


def test_fonte_opcional_so_cobra_se_ja_respondeu():
    """A CCEE pode recusar a rede do GitHub desde o começo: aí o site faz a conta sozinho e não há o que consertar."""
    s = situacao(ons=0, deck=None)
    s["fontes"][1]["opcional"] = True
    assert vigia.problemas(s, AGORA) == []
    s = situacao(ons=0, ccee=0, **{"ccee, deck": 3}, atrasos=[("CCEE", 7)])
    s["fontes"][2]["opcional"] = True
    (avisar, p), (_, series) = vigia.problemas(s, AGORA)
    assert avisar and p.startswith("CCEE, DECK: sem conferência há 3 dias") and "conta da própria central" in p and "Série CCEE" in series  # a parada do deck não esconde o atraso das séries


@pytest.mark.parametrize("s, trecho", [(situacao(erros={"chuva.bacia": "x"}, ons=0), "chuva.bacia"), (situacao(fora=["merito"], ons=0), "merito")])
def test_o_que_pede_conserto_avisa_todo_dia(s, trecho):
    ((avisar, p),) = vigia.problemas(s, AGORA)
    assert avisar and trecho in p


def test_serie_parada_avisa_mas_nao_repete_a_fonte_que_ja_caiu():
    ((avisar, p),) = vigia.problemas(situacao(ons=0, atrasos=[("ONS", 7), ("ONS", 9)]), AGORA)
    assert avisar and p.count("Série ONS, até 2027-01-01") == 2
    assert not vigia.problemas(situacao(ons=0, atrasos=[("ONS", 8)]), AGORA)[0][0]
    ((_, p),) = vigia.problemas(situacao(ccee=9, atrasos=[("CCEE", 7)]), AGORA)
    assert p.startswith("CCEE: sem conferência")


@pytest.mark.parametrize("hoje, falta, email", [("2026-12-25", None, None), ("2026-12-26", "2027", True), ("2026-12-28", "2027", False), ("2027-01-02", "2027", True), ("2026-06-01", None, None)])
def test_limites_do_pld_do_ano_seguinte(hoje, falta, email):
    achados = vigia.falta_limite(date.fromisoformat(hoje), ["ano;minimo", "2026;57,31"])
    assert achados == [] if falta is None else achados[0][0] is email and falta in achados[0][1]


def test_limites_do_pld_de_2027_estao_no_projeto():
    assert vigia.falta_limite(date(2026, 12, 27), vigia.LIMITES.read_text("utf-8-sig").splitlines()) == []


@pytest.mark.parametrize("s, codigo, trecho", [(situacao(ons=0), 0, "Site em dia"), (situacao(ons=4), 0, "::warning::ONS"), (situacao(ons=3), 1, "::error::ONS"), (OSError("404"), 1, "Não consegui ler o site")])
def test_so_falha_no_dia_de_avisar(s, codigo, trecho, monkeypatch, capsys):
    def abrir(*a, **k):
        if isinstance(s, Exception):
            raise s
        return io.BytesIO(json.dumps(s).encode())

    monkeypatch.setattr(vigia.urllib.request, "urlopen", abrir)
    monkeypatch.setattr(vigia.time, "time", lambda: AGORA)
    monkeypatch.setattr(vigia, "falta_limite", lambda *a: [])
    assert vigia.main("https://exemplo/") == codigo and trecho in capsys.readouterr().out
