"""Acervo da CCEE: o deck do DESSEM lido como ele vem, conferido antes de entrar, e o mínimo de chamadas ao site dela."""
from datetime import date, datetime

import pandas as pd
import pytest
import requests

from central import atualizacao, config
from central.deposito import manifesto
from central.fontes import acervo
from central.rede import Cliente, FalhaRede, pausa, registrar_pausa
from deck_falso import CARGA, Acervo, deck, estagios

DIA = date(2026, 12, 29)  # terça, da semana que termina em 1º de janeiro
NOME = "DS_CCEE_012027_SEMREDE_RV0D29.zip"
TARDE = datetime(2026, 12, 28, 18, 5)


@pytest.mark.parametrize("dia, mes, nome", [
    ("2026-12-25", "2026-12", "DS_CCEE_122026_SEMREDE_RV3D25.zip"), ("2026-12-26", "2027-01", "DS_CCEE_012027_SEMREDE_RV0D26.zip"), ("2027-01-01", "2027-01", "DS_CCEE_012027_SEMREDE_RV0D01.zip"),
    ("2027-01-02", "2027-01", "DS_CCEE_012027_SEMREDE_RV1D02.zip"), ("2027-01-30", "2027-02", "DS_CCEE_022027_SEMREDE_RV0D30.zip")])
def test_nome_do_deck_segue_a_semana_operativa(dia, mes, nome):
    assert acervo.nome(date.fromisoformat(dia)) == (mes, nome)


# ---------------------------------------------------------------- a leitura

USINAS = [("PARQUE_UEE", "NE", lambda h: 1000 + 10 * h), ("OUTRO  _UEE", "S", lambda h: 200), ("5G263  _MMGD_F_263_00263_MGD", "SE", lambda h: 3000 if h % 24 == 12 else 0),
          ("PAINEL_UFV", "NE", lambda h: 500 if h % 24 == 12 else 0), ("RIACHO_PCH", "SE", lambda h: 7777), ("CANA_UTE", "SE", lambda h: 8888)]


def test_le_carga_eolica_solar_e_cmo_por_hora():
    t = acervo.ler(*deck(DIA, 4, lambda s, h: CARGA[s] + 100 * h, USINAS, lambda s, h: {"SE": 100, "S": 90, "NE": 0.2, "N": 100}[s] + h, datetime(2026, 12, 28, 17, 40)), DIA)
    assert len(t) == 4 * 24 * 4 and set(t["rodou"]) == {pd.Timestamp("2026-12-28 17:40")}
    v = lambda c, dim, dia, hora: t[(t["dim"] == dim) & (t["dia"] == dia) & (t["hora"] == hora)][c].item()
    # No primeiro dia, a média das duas meias horas; nos outros, o número do estágio em todas as horas dele. O deck só diz o dia do mês, e aqui o mês vira.
    assert v("carga", "SE", "2026-12-29", 3) == pytest.approx(40000 + 325) and v("cmo", "NE", "2026-12-29", 3) == pytest.approx(3.45)
    assert [v("carga", "N", "2027-01-01", h) for h in (0, 1, 2, 16, 17, 23)] == pytest.approx([8000 + 100 * (72 + x) for x in (0, 0, 2, 2, 17, 17)])
    assert [v("cmo", "SE", "2027-01-01", h) for h in (1, 2, 23)] == pytest.approx([172, 174, 189])
    # A eólica e a solar seguem por hora até o fim; a distribuída conta como solar, e a PCH e a biomassa ficam fora.
    assert v("eolica", "NE", "2027-01-01", 23) == pytest.approx(1000 + 10 * 95) and v("eolica", "S", "2026-12-30", 5) == 200 and v("eolica", "SE", "2026-12-30", 5) == 0
    assert (v("solar", "SE", "2026-12-31", 12), v("solar", "NE", "2026-12-31", 12), v("solar", "NE", "2026-12-31", 13)) == (3000, 500, 0)
    assert t[t["dim"] == "SE"]["estagio"].tolist() == [n for n, (_, d) in enumerate(estagios(4)) for _ in range(max(1, int(d))) if n >= 48 or n % 2 == 0]


def _troca(qual, de, para):
    return lambda nome, texto: texto.replace(de, para) if nome == qual else texto


@pytest.mark.parametrize("opcoes, erro", [
    ({"troca": _troca("PLD_CCEE_ITER.txt", "100.00", "101.00")}, "não é o que a CCEE usou"),
    ({"troca": _troca("PLD_CCEE_ITER.txt", "Submercado;Norte;", "Submercado;Acre;")}, "não é o que a CCEE usou"),
    ({"carga": lambda s, h: 5000}, "não fazem sentido"),
    ({"usinas": [("PARQUE_UEE", "NE", lambda h: 90000)]}, "não fazem sentido"),
    ({"troca": _troca("entdados.dat", "TM  30    2   0       15", "TM  30    2   0       14")}, "não fecham os dias"),
    ({"troca": _troca("PDO_CMOSIST.DAT", "  54 ; MEDIA  ; N ", "  54 ; MEDIA  ; X ")}, "um CMO por estágio"),
    ({"troca": lambda nome, texto: None if nome == "renovaveis.dat" else texto}, "sem renovaveis.dat"),
])
def test_deck_que_nao_fecha_nao_entra(opcoes, erro):
    with pytest.raises(ValueError, match=erro):
        acervo.ler(*deck(DIA, **opcoes), DIA)


# ---------------------------------------------------------------- as chamadas

@pytest.fixture
def site(monkeypatch):
    return Acervo(monkeypatch)


def test_busca_o_de_amanha_e_nao_volta_ao_site(site):
    site.guardar("2027-01", "DS_CCEE_012027_SEMREDE_RV0D28.zip", *deck(date(2026, 12, 28)))
    site.guardar("2027-01", NOME, *deck(DIA, usinas=USINAS))
    r = acervo.atualizar(agora=TARDE)
    assert (r.novos, r.falhas, r.bloqueio) == (["dessem/2026-12-29.parquet"], [], None) and acervo.guardados() == [DIA]
    assert len(site.pedidos) == 4 and site.pedidos[:2] == ["lista", "-65536"]  # a lista, o índice e os dois arquivos do dia
    baixou = sum(int(b) - int(a) for a, b in (p.split("-") for p in site.pedidos[2:]))
    assert baixou < len(site.pacote("2027-01")) / 4  # nunca o pacote inteiro
    m = manifesto()["dessem/2026-12-29.parquet"]
    assert m["url"].startswith("https://www.ccee.org.br/") and m["baixado"]
    assert acervo.atualizar(agora=TARDE).iguais == 1 and len(site.pedidos) == 4


@pytest.mark.parametrize("agora, dia", [(datetime(2026, 12, 29, 15, 59), "2026-12-29"), (datetime(2026, 12, 29, 16, 0), "2026-12-30"), (datetime(2026, 12, 29, 0, 5), "2026-12-29")])
def test_antes_das_16h_o_de_hoje_ainda_serve(site, agora, dia):
    for d in (29, 30):
        site.guardar("2027-01", f"DS_CCEE_012027_SEMREDE_RV0D{d}.zip", *deck(date(2026, 12, d), 2))
    assert acervo.atualizar(agora=agora).novos == [f"dessem/{dia}.parquet"]


def test_enquanto_o_de_amanha_nao_sai_vale_o_da_vespera(site):
    site.guardar("2027-01", "DS_CCEE_012027_SEMREDE_RV0D28.zip", *deck(date(2026, 12, 28)))
    assert acervo.atualizar(agora=TARDE).novos == ["dessem/2026-12-28.parquet"]
    pedidos = len(site.pedidos)
    r = acervo.atualizar(agora=TARDE)
    assert (r.novos, r.iguais, r.falhas) == ([], 1, []) and site.pedidos[pedidos:] == ["lista", "-65536"]  # não é falha: ele só não saiu
    site.guardar("2027-01", NOME, *deck(DIA))
    assert acervo.atualizar(agora=TARDE).novos == ["dessem/2026-12-29.parquet"] and acervo.guardados() == [date(2026, 12, 28), DIA]


def test_mes_de_operacao_que_ainda_nao_tem_pacote(site):
    """Na sexta, o deck do sábado pode abrir um pacote novo."""
    site.guardar("2026-12", "DS_CCEE_122026_SEMREDE_RV3D25.zip", *deck(date(2026, 12, 25), 1))
    assert acervo.atualizar(agora=datetime(2026, 12, 25, 16)).novos == ["dessem/2026-12-25.parquet"]


def test_acervo_sem_o_deck_e_falha(site):
    site.guardar("2027-01", "DS_CCEE_012027_SEMREDE_RV0D26.zip", *deck(date(2026, 12, 26)))
    r = acervo.atualizar(agora=TARDE)
    assert not r.novos and "29/12 nem o da véspera" in r.falhas[0][1] and acervo.guardados() == []


def test_recusa_do_site_para_a_coleta(site):
    site.guardar("2027-01", NOME, *deck(DIA))
    site.recusa = 403
    assert acervo.atualizar(agora=TARDE).bloqueio and pausa("acervo") and not pausa("ccee")
    site.recusa = None
    assert "Em pausa" in acervo.atualizar(agora=TARDE).bloqueio and len(site.pedidos) == 1


def test_bloqueio_no_portal_de_dados_abertos_tambem_segura(site):
    registrar_pausa("ccee", 403, "bloqueado", 1)
    assert "Em pausa" in acervo.atualizar(agora=TARDE).bloqueio and not site.pedidos


def test_so_le_do_site_da_ccee(site):
    site.guardar("2027-01", NOME, *deck(DIA))
    site.endereco = "https://www.ccee.org.br.exemplo.com/documents"
    r = acervo.atualizar(agora=TARDE)
    assert not r.novos and r.falhas and site.pedidos == ["lista"]


@pytest.mark.parametrize("lista", [{"erro": 1}, {"results": [{"url": None}]}])
def test_lista_que_mudou_de_formato(site, lista):
    site.lista = lista
    assert "mudou de formato" in acervo.atualizar(agora=TARDE).falhas[0][1]


def test_arquivo_com_defeito_nao_entra(site, monkeypatch):
    site.guardar("2027-01", NOME, *deck(DIA))
    inteiro = site.pacote("2027-01")
    meio = inteiro.find(NOME.encode()) + 400
    monkeypatch.setattr(site, "pacote", lambda mes: inteiro[:meio] + bytes([inteiro[meio] ^ 255]) + inteiro[meio + 1 :])
    r = acervo.atualizar(agora=TARDE)
    assert not r.novos and r.falhas and acervo.guardados() == []


def test_arquivo_grande_demais_nao_se_baixa(site, monkeypatch):
    site.guardar("2027-01", NOME, *deck(DIA))
    monkeypatch.setattr(acervo, "MAXIMO", 1000)
    assert "mais do que se espera" in acervo.atualizar(agora=TARDE).falhas[0][1] and len(site.pedidos) == 2


def test_fim_do_arquivo_precisa_vir_inteiro(site, monkeypatch):
    site.guardar("2027-01", NOME, *deck(DIA))
    c, url = Cliente("acervo"), f"{site.endereco}/Dessem_2027-01.zip/8d1f"
    fim, total = c.fim(url, 100)
    assert len(fim) == 100 and total == len(site.pacote("2027-01")) and site.pacote("2027-01").endswith(fim)
    certo = site._responder
    for faixa in ("", "bytes 0-99/500", "bytes 401-499/500"):  # sem dizer a faixa, com outro pedaço, ou com menos bytes do que diz
        monkeypatch.setattr(site, "_responder", lambda p, corpo, status, _, faixa=faixa: certo(p, corpo, status, faixa))
        with pytest.raises(FalhaRede, match="não veio inteiro"):
            c.fim(url, 100)


# ---------------------------------------------------------------- na rotina

def test_ccee_recebe_uma_chamada_por_vez():
    assert not any({"ccee", "acervo"} <= set(etapa) for etapa in atualizacao.ETAPAS) and any("acervo" in etapa for etapa in atualizacao.ETAPAS)


@pytest.mark.parametrize("troca", [{"deck": False}, {"ativa": False}])
def test_desligado_no_config(site, monkeypatch, troca):
    monkeypatch.setitem(config.CFG, "ccee", config.CFG["ccee"] | troca)
    assert atualizacao.rodar(lambda m: None, ("acervo",)) == {} and not site.pedidos
    assert "acervo" not in {f["id"] for f in atualizacao.situacao()["fontes"]}


def test_o_arquivo_novo_do_acervo_nao_conta_como_do_portal(site):
    site.guardar("2027-01", NOME, *deck(DIA))
    acervo.atualizar(agora=TARDE)
    f = {x["id"]: x for x in atualizacao.situacao()["fontes"]}
    assert f["acervo"]["novidade"] and not f["ccee"]["novidade"] and f["acervo"]["portal"] == acervo.PAGINA and (f["acervo"]["opcional"], f["ccee"]["opcional"]) == (True, False)
