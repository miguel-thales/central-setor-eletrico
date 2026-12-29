"""Operação do sistema: a água de cada usina, a ordem delas no rio, o intercâmbio contra o limite e o fechamento do dia."""
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from central import cascatas, config, intercambio, operacao, referencias, relevo, series
from central.deposito import gravar_tabela
from central.fontes import acervo
from central.grades import BACIAS, _dentro
from deck_falso import REDE, deck

FIM = pd.Timestamp("2026-12-27")            # o último dia fechado das vazões; a geração vai até a véspera
AGORA = pd.Timestamp("2026-12-29 09:00")    # e o arquivo por hora, até aqui
# Um rio com um afluente, que também manda água por um canal, e a foz em outro diagrama. A represa não gera.
RIO = """# comentário
diagrama,id,nome,rio,jusante,desvio
Alto,CIMA,Serra,Alto,MEIO,
Alto,LADO,Afluente,Claro,FOZ,MEIO
Alto,MEIO,Meio,,FOZ,
Alto,FOZ,Porto,,MAR,
Baixo,MAR,Barra,Baixo,oceano,
Baixo,CANAL,Canal,,,MAR
"""
#        tipo   sub   nível  volume  chega  turbina  verte  sai  transfere
VAZAO = {"CIMA": ("RCU", "SE", 700.0, 60.0, 500, 300, 0, 300, 0), "LADO": ("FIO", "SE", 640.0, 50.0, 130, 100, 0, 100, 30), "MEIO": ("FIO", "SE", 600.0, 40.0, 400, 300, 100, 400, 0),
         "FOZ": ("FIO", "S", 500.0, 45.0, 500, 200, 300, 500, 0), "MAR": ("RCU", "S", 400.0, 80.0, 560, 400, 160, 560, 0), "CANAL": ("RBB", "S", 410.0, 10.0, 60, 0, 0, 0, 60)}
BACIA = {"CIMA": "GRANDE", "LADO": "DOCE", "MEIO": "GRANDE", "FOZ": "PARANA", "MAR": "IJUI", "CANAL": ""}  # como no cadastro do ONS, que conta o Ijuí à parte e às vezes não diz a bacia
COLUNAS = ("val_nivelmontante", "volume", "val_vazaoafluente", "val_vazaoturbinada", "val_vazaovertida", "val_vazaodefluente", "val_vazaotransferida")


def _vazoes(bruto, chave, volume, quando, linhas=None, nome="2026"):
    """Uma linha por usina e instante. linhas(id, valores, quando): o que muda; None tira a leitura. O ONS às vezes troca o tipo de uma coluna: aqui a data do arquivo diário vem como texto."""
    t = []
    for q in quando:
        for i, (tipo, sub, *v) in VAZAO.items():
            v = dict(zip(COLUNAS, v))
            if linhas and (v := linhas(i, v, q)) is None:
                continue
            t.append({"din_instante": q.isoformat(sep=" ") if chave == "hidro" else q, "id_reservatorio": i, "nom_reservatorio": f"UHE {i}", "nom_bacia": BACIA[i], "tip_reservatorio": tipo, "id_subsistema": sub,
                      **{volume if k == "volume" else k: str(x) for k, x in v.items()}, "val_vazaooutrasestruturas": "0"})
    a = config.BRUTO / chave / f"{nome}.parquet"
    gravar_tabela(pd.DataFrame(t), a, dias=False)


@pytest.fixture
def rio(bruto, monkeypatch, tmp_path):
    (tmp_path / "cascata.csv").write_text(RIO, "utf-8")
    monkeypatch.setattr(cascatas, "TABELA", tmp_path / "cascata.csv")

    def montar(por_dia=None, por_hora=None, vertida=lambda i: (VAZAO[i][5] * 2.0, VAZAO[i][6] * 2.0, VAZAO[i][6] * 1.0), dias=40, horas=100, pula=None):
        _vazoes(bruto, "hidro", "val_volumeutilcon", pd.date_range(FIM - timedelta(days=dias - 1), FIM), por_dia)
        _vazoes(bruto, "hidro_hora", "val_volumeutil", pd.date_range(AGORA - timedelta(hours=horas - 1), AGORA, freq="h"), por_hora, "2026_12")
        # A geração, por usina e dia, em MWh; e o total de cada submercado, por hora. Cada m³/s rende 2 MW.
        linhas = [{"dia": d.date(), "hora": None, "dim": VAZAO[i][1], "usina": f"UHE {i}", **{k: 24 * x for k, x in zip(("geracao", "vertida", "turbinavel"), vertida(i))}} for d in pd.date_range(FIM - timedelta(days=dias - 1), FIM - timedelta(days=1)) for i in VAZAO if VAZAO[i][0] != "RBB" and d < FIM - timedelta(days=(pula or {}).get(i, 0))]
        linhas += [{"dia": d.date(), "hora": h, "dim": s, "usina": None, "geracao": 1.0, "vertida": 1.0, "turbinavel": 1.0} for d in pd.date_range(FIM - timedelta(days=dias - 1), FIM) for h in range(24) for s in series.SUBSISTEMAS if d < FIM or s == "SE"]
        gravar_tabela(pd.DataFrame(linhas).astype({"hora": "Int64"}), config.BRUTO / "vertida" / "2026_12.parquet", dias=False)
        bruto("reservatorios", """select * from (values ('CIMA', -20.0, -46.0, 710.0, 690.0, 8640.0, 9.0), ('LADO', -20.5, -47.0, 641.0, 639.0, 10.0, 9.0), ('MEIO', null, null, 601.0, 599.0, 20.0, 9.0),
                                  ('FOZ', -21.0, -49.0, 501.0, 499.0, 20.0, 9.0), ('MAR', -22.0, -51.0, 405.0, 390.0, 864.0, 9.0)) t(res_id, val_latitude, val_longitude, val_cotamaxima, val_cotaminima, val_volutiltot, val_produtividade65volutil)""", "atual")

    return montar


# ---------------------------------------------------------------- a ordem das usinas

def test_tabela_dos_rios():
    """A de verdade: cada usina uma vez, a água sempre descendo, sem volta, e nenhuma em cima da outra no desenho."""
    t = cascatas.tabela()
    por = {l["id"]: l for l in t}
    assert len(por) == len(t) == 175 and len({l["diagrama"] for l in t}) == 17
    for l in t:
        assert l["nome"] and all(l[k] is None or l[k] in por for k in ("jusante", "desvio")), l
        for saida in ("jusante", "desvio"):  # quem segue pelo canal na primeira usina também não volta ao começo
            i, vistos = l[saida], {l["id"]}
            while i:
                assert i not in vistos, (l["nome"], por[i]["nome"])
                vistos.add(i)
                i = por[i]["jusante"] or por[i]["desvio"]
    for d in {l["diagrama"] for l in t}:
        linhas = [l for l in t if l["diagrama"] == d]
        onde = cascatas.posicoes(linhas)
        assert len(set(onde.values())) == len(linhas) == len(onde), d
        assert all(onde[l["id"]][0] < onde[l["jusante"]][0] for l in linhas if l["jusante"] in onde), d


def test_diagrama_com_afluente_canal_e_foz(rio):
    rio()
    d = cascatas.diagrama("alto")
    nos = {n["id"]: n for n in d["nos"]}
    assert [n["linha"] for n in (nos["CIMA"], nos["LADO"], nos["MEIO"], nos["FOZ"])] == [0, 0, 1, 2] and nos["CIMA"]["coluna"] != nos["LADO"]["coluna"]  # o canal volta ao mesmo rio: o afluente fica acima do Meio
    assert (nos["LADO"]["jusante"], nos["LADO"]["desvio"], nos["FOZ"]["jusante"], nos["FOZ"]["fim"]) == ("FOZ", "MEIO", "MAR", None)
    assert d["seguem"] == [{"de": "FOZ", "id": "MAR", "nome": "Barra", "diagrama": "baixo", "rio": "Baixo", "desvio": False}] and d["chegam"] == []
    b = cascatas.diagrama("baixo")
    assert [n["fim"] for n in b["nos"]] == ["oceano", None] and [n["tipo"] for n in b["nos"]] == ["reservatorio", "represa"]
    assert [(c["id"], c["para"], c["vazao"][-1], c["vertida"][-1], c["agora"]) for c in b["chegam"]] == [("FOZ", "MAR", 500, 300, {"vazao": 500, "vertida": 300})]
    assert len(d["dias"]) == 40 and d["dias"][-1] == "2026-12-27" and d["energia_ate"] == "2026-12-26" and len(d["agora"]["horas"]) == cascatas.HORAS and d["agora"]["ate"] == "2026-12-29T09:00:00"
    with pytest.raises(KeyError, match="não há diagrama"):
        cascatas.diagrama("amarelo")


# ---------------------------------------------------------------- a energia da água

def test_energia_da_agua_vertida(rio):
    """A do ONS vale; onde ele deixa zero em usina que verte, vale vazão vezes rendimento. No dia que ele ainda não publicou, a geração também."""
    rio(vertida=lambda i: (VAZAO[i][5] * 2.0, 0.0 if i == "FOZ" else VAZAO[i][6] * 1.5, 50.0 if VAZAO[i][6] else 0.0))
    d = cascatas.diarias().set_index(["quando", "id"])
    vespera, ultimo = FIM - timedelta(days=1), FIM
    assert d.loc[(vespera, "MEIO"), ["geracao", "perdida", "cabia"]].tolist() == [600, 150, 50]
    assert d.loc[(vespera, "FOZ"), ["geracao", "perdida"]].tolist() == [400, 600] and pd.isna(d.at[(vespera, "FOZ"), "cabia"])
    assert d.loc[(ultimo, "MEIO"), ["geracao", "perdida"]].tolist() == [600, 200] and not d.at[(ultimo, "MEIO"), "medida"] and cascatas.energia_ate() == "2026-12-26"


def test_usina_que_o_ons_pulou(rio):
    """Nos dias em que ele mediu as outras e pulou uma, a geração dela é a conta, e a rota marca. No dia ainda sem medida, a marca não entra: ali a conta é a de todas."""
    rio(pula={"FOZ": 3}, vertida=lambda i: (VAZAO[i][5] * 2.0, VAZAO[i][6] * 2.0, 0.0))
    v = cascatas.diagrama("alto")["valores"]
    assert cascatas.energia_ate() == "2026-12-26" and v["FOZ"]["conta"][-6:] == [0, 0, 1, 1, 1, 0] and v["FOZ"]["geracao"][-3:] == [400, 400, 400]
    assert not any("conta" in v[i] for i in ("CIMA", "LADO", "MEIO")) and v["MEIO"]["cabia"][-3:] == [0, 0, None] and v["MEIO"]["perdida"][-1] == 200  # zero é resposta do ONS, e vai na rota; sem resposta, vazio
    assert not any("conta" in u for u in cascatas.mapa()["usinas"])


def test_mapa_marca_a_usina_que_o_ons_pulou(rio):
    rio(pula={"FOZ": 2}, por_dia=lambda i, v, q: None if q == FIM else v)  # as vazões param no mesmo dia da energia
    m = cascatas.mapa()
    assert m["dia"] == m["energia_ate"] == "2026-12-26" and [u["id"] for u in m["usinas"] if u.get("conta")] == ["FOZ"]


def test_dia_so_com_itaipu_nao_passa_pelo_do_sin(rio):
    """O ONS solta um submercado antes dos outros: o dia espera os quatro."""
    rio()
    assert "sobra.vertida" not in series.construir()
    assert series.ler("sobra.vertida", "SIN").index.max() == FIM - timedelta(days=1) and series.ler("sobra.vertida", "SE").index.max() == FIM - timedelta(days=1)


def test_leituras_que_nao_podem_ser(rio):
    def estraga(i, v, q):
        if i == "CIMA" and q == FIM:
            return v | {"val_nivelmontante": 0, "volume": 900, "val_vazaoafluente": 0}
        return v | {"val_vazaodefluente": 10} if i == "FOZ" and q == FIM else v

    rio(estraga)
    d = cascatas.diarias().set_index(["quando", "id"])
    assert d.loc[(FIM, "CIMA"), ["nivel", "volume", "afluente"]].isna().all() and d.at[(FIM, "CIMA"), "turbinada"] == 300
    assert d.at[(FIM, "FOZ"), "defluente"] == 500  # a soma do que passou pelas turbinas e pelo vertedouro


# ---------------------------------------------------------------- as últimas 24 horas

def test_ultimas_24_horas(rio):
    """Média das 24 horas até a última leitura da usina. O que chega sai do balanço: o que saiu mais o que o reservatório guardou."""
    corte = AGORA - timedelta(hours=24)

    def por_hora(i, v, q):
        if i == "FOZ" and q > AGORA - timedelta(hours=30) or i == "MAR" and q > AGORA - timedelta(hours=5):
            return None  # uma parou há mais de um dia; a outra só está atrasada
        if i == "CIMA" and q > corte:  # subiu 1 ponto de 8.640 hm³ em um dia: 1.000 m³/s guardados
            passou = 200 if q > AGORA - timedelta(hours=12) else 400
            return v | {"volume": 61.0, "val_vazaoafluente": 77000, "val_vazaoturbinada": passou, "val_vazaodefluente": passou}
        return v

    rio(por_hora=por_hora)
    a = cascatas.agora()
    assert sorted(a.index) == ["CANAL", "CIMA", "LADO", "MAR", "MEIO"] and a.at["CIMA", "turbinada"] == 300 and a.at["CIMA", "afluente"] == pytest.approx(300 + 1000)
    assert a.at["LADO", "afluente"] == pytest.approx(130)  # o que saiu e o que foi pelo canal
    u = cascatas.diagrama("baixo")["agora"]["usinas"]["MAR"]
    assert u["ate"] == "2026-12-29T04:00:00" and (u["geracao"], u["perdida"]) == (800, 320) and "ate" not in cascatas.diagrama("alto")["agora"]["usinas"]["CIMA"]


def test_leitura_copiada_de_outra_usina_nao_entra(rio):
    """Duas usinas com o mesmo nível e a mesma vazão, sem volume que se aproveite; e a que repete na vertida o número da turbinada."""
    copia = {"val_nivelmontante": 123.45, "volume": 900, "val_vazaodefluente": 77, "val_vazaotransferida": 0}
    rio(por_hora=lambda i, v, q: v | copia if i in ("LADO", "MEIO") else v | {"val_vazaodefluente": 0, "val_vazaovertida": 200} if i == "FOZ" else v)
    assert sorted(cascatas.agora().index) == ["CANAL", "CIMA", "MAR"]


def test_sem_o_arquivo_por_hora(rio):
    rio()
    for a in (config.BRUTO / "hidro_hora").glob("*"):
        a.unlink()
    cascatas._horario.cache_clear(), cascatas.horarias.cache_clear(), cascatas.agora.cache_clear()
    assert cascatas.agora() is None and cascatas.diagrama("alto")["agora"] is None and cascatas.resumo()["agora"] is None and all(u["agora"] is None for u in cascatas.mapa()["usinas"])


# ---------------------------------------------------------------- o que se passa no país e no mapa

def test_quem_verte(rio):
    rio(lambda i, v, q: v | {"val_vazaovertida": 0, "val_vazaodefluente": 300} if i == "MEIO" and q == FIM else v)
    r = cascatas.resumo()
    assert [(v["id"], v["dia"], v["vespera"], v["agora"], v["parte"]) for v in r["vertendo"]] == [("FOZ", 300, 300, 300, 60), ("MAR", 160, 160, 160, 29), ("MEIO", 0, 100, 100, 0)]
    assert [(d["nome"], d["vertendo"], len(d["usinas"])) for d in r["diagramas"]] == [("Alto", 1, 4), ("Baixo", 1, 2)] and r["fora"] == []
    f = {x["tema"]: x["texto"] for x in r["fatos"]}
    assert f["Vertendo"] == "Em 27/12, 2 usinas verteram. As maiores, em m³/s: Porto 300 (60% do que saiu dela) e Barra 160 (29%)."
    assert f["Últimas 24 horas"] == "Até 9h de 29/12, começaram a verter Meio."


def test_mapa_liga_so_quem_tem_lugar(rio, bruto):
    """Meio não tem coordenada: a água de Serra e a do canal do Afluente seguem direto para Porto. O reservatório diz quanta energia guarda, contando a que vai para o vizinho."""
    rio()
    bruto("ear_usina", """select 'UHE ' || nome nom_reservatorio, s id_subsistema, j id_subsistema_jusante, '2026-12-27' ear_data, m earmax_reservatorio_subsistema_proprio_mwmes, mj earmax_reservatorio_subsistema_jusante_mwmes
                          from (values ('CIMA', 'SE', 'S', 300.0, 50.0), ('MAR', 'S', null, 50.0, null)) t(nome, s, j, m, mj)""")
    bruto("ear_sub", "select date '2026-12-27' ear_data, s id_subsistema, 50.0 ear_verif_subsistema_percentual, m / 2 ear_verif_subsistema_mwmes, m ear_max_subsistema from (values ('SE', 300.0), ('S', 100.0), ('NE', 10.0), ('N', 10.0)) t(s, m)")
    assert "ear.subsistema" not in series.construir()
    m = cascatas.mapa()
    u = {x["id"]: x for x in m["usinas"]}
    assert m["sem_lugar"] == ["Meio", "Canal"] and sorted(u) == ["CIMA", "FOZ", "LADO", "MAR"]
    assert (u["CIMA"]["jusante"], u["LADO"]["jusante"], u["LADO"]["desvio"], u["FOZ"]["jusante"], u["MAR"]["jusante"]) == ("FOZ", "FOZ", "FOZ", "MAR", None)
    assert u["CIMA"]["guarda"] == 350 and u["CIMA"]["ear"] == {"SE": 100.0, "S": 50.0} and u["MAR"]["guarda"] == 50 and u["FOZ"]["guarda"] is None
    assert (u["FOZ"]["produz"], u["FOZ"]["turbinas"], u["FOZ"]["parte"], u["FOZ"]["grupo"], u["CIMA"]["rio"]) == (2, 200, 60, "Alto", "Alto") and u["FOZ"]["agora"]["perdida"] == 600


def test_bacia_de_cada_usina(rio):
    """O rio que o ONS conta à parte entra na bacia em que corre, e quem não tem bacia no cadastro fica com o nome do diagrama. Na lista, primeiro as que têm contorno."""
    rio()
    m = cascatas.mapa()
    assert {u["id"]: u["bacia"] for u in m["usinas"]} == {"CIMA": "grande", "LADO": "doce", "FOZ": "parana", "MAR": "uruguai"}
    assert m["bacias"] == [{"id": "grande", "nome": "Grande", "contorno": True}, {"id": "parana", "nome": "Paraná até Itaipu", "contorno": True}, {"id": "uruguai", "nome": "Uruguai", "contorno": True}, {"id": "doce", "nome": "Doce"}]


def test_rios_contados_a_parte():
    """Cada um deles está em uma bacia com contorno, e nenhum tem o seu próprio."""
    assert set(cascatas.DENTRO_DE.values()) <= set(BACIAS) and not set(cascatas.DENTRO_DE) & set(BACIAS)
    assert [l["id"] for l in cascatas.tabela() if l["rio"] == "Juruena"], "a usina que o mapa separa do Teles Pires"


def test_rendimento_do_cadastro_quando_falta_a_medida(rio):
    rio(vertida=lambda i: (0.0, 0.0, 0.0))
    assert cascatas.cadastro()["FOZ"]["produz"] == 9


# ---------------------------------------------------------------- o intercâmbio contra o limite

PARES = {("NE", "SE"): 3000, ("N", "SE"): 1400, ("NE", "N"): 2000, ("S", "SE"): 4000}  # como REDE, no fim com 400 de Belo Monte
DECK = date(2026, 12, 27)


@pytest.fixture
def trocas(bruto):
    """Vinte dias de fluxo, com as pontas trocadas como o ONS faz, e o deck do último dia. O limite do Nordeste para o Sudeste muda ao longo dele."""
    valores = ", ".join(f"('{a}', '{b}', {v}.0)" for (a, b), v in PARES.items())
    bruto("intercambio", f"""select h din_instante, a id_subsistema_origem, b id_subsistema_destino, case when a = 'NE' and b = 'SE' and h = timestamp '2026-12-27 14:00' then 6000.0 else v end val_intercambiomwmed, v - 100 val_intercambioprogmwmed
                             from generate_series(timestamp '2026-12-08 00:00', timestamp '2026-12-27 23:00', interval 1 hour) t(h), (values {valores}) p(a, b, v)""")
    assert "intercambio.diario" not in series.construir()

    def ler(rede=lambda n, m: (3000, 10000 - 100 * abs(m - 28) if m != 29 else 6000) if n == 982 else REDE[n], dia=DECK):
        resultado = deck(dia, 2, rede=rede)[1]
        gravar_tabela(acervo.limites(resultado, dia), acervo.arquivo_limites(dia), dias=False)

    return ler


def test_uso_do_limite(trocas):
    trocas()
    r = intercambio.resumo()
    c = {x["id"]: x for x in r["corredores"]}
    ultimo = {i: (x["medido"][-1], x["programado"][-1], x["limite_ida"][-1], x["limite_volta"][-1]) for i, x in c.items()}
    # O Norte manda 1.400 ao Sudeste e recebe 2.000 do Nordeste. Entre Norte e Sudeste, o limite soma o tronco (5.000) e as linhas de Belo Monte (8.000).
    assert ultimo == {"ne": (5000, 4800, 16000, 11000), "ne-se": (3000, 2900, 8100, 6000), "n-se": (1400, 1300, 13000, 9200), "nne-se": (4400, 4200, 21000, None), "ne-n": (2000, 1900, 6800, 7800), "n": (-600, -600, 16000, None), "s-se": (4000, 3900, 7000, 9000)}
    u = next(x for x in r["uso"] if x["id"] == "ne-se")
    # Às 14h a meia hora mais apertada é a das 14h30, com 6.000 MW.
    assert u["dia"] == {"sentido": "Nordeste para o Sudeste", "maior": 100, "quando": "2026-12-27T14:00:00", "fluxo": 6000, "limite": 6000, "folga": 0, "perto": 1, "com_limite": 24, "de": 24}
    assert (u["modelo"]["maior"], u["modelo"]["quando"], u["modelo"]["fluxo"]) == (50, "2026-12-27T14:30:00", 3000) and r["faltam"] == []
    assert len(r["horas"]) == 24 * intercambio.DIAS and r["deck"]["dia"] == "2026-12-27" and r["deck"]["presos"] == [] and r["pld"] == {}


def test_dia_sem_deck_repete_so_o_limite_que_nao_muda(trocas):
    """O do Nordeste para o Sudeste depende da solar de Minas: em outro dia, a central não o conhece. O teto fixo do que o Nordeste recebe vale por três semanas."""
    trocas()
    horas = pd.date_range("2026-12-26", periods=48, freq="h")
    l, veio = intercambio.limites_em(horas)
    assert veio == {"2026-12-26": "2026-12-27", "2026-12-27": "2026-12-27"}
    assert np.isnan(l["ne-se"]["ida"][:24]).all() and np.isfinite(l["ne-se"]["ida"][24:]).all() and set(l["ne"]["volta"]) == {11000}
    longe = pd.date_range(DECK - timedelta(days=intercambio.VIZINHO + 1), periods=24, freq="h")
    assert np.isnan(intercambio.limites_em(longe)[0]["ne"]["volta"]).all()


def test_limite_que_prende_separa_e_se_diz(trocas):
    trocas(lambda n, m: (8000, 8000, None, None, 12.5) if n == 982 and 36 <= m < 40 else REDE[n][:2] if n != 982 else (3000, 8000))
    r = intercambio.resumo()
    assert r["deck"]["presos"] == [{"limite": "do Nordeste para o Sudeste", "meias": [36, 37, 38, 39], "peso": 12.5}]
    f = {x["tema"]: x["texto"] for x in r["fatos"]}
    assert f["No DESSEM de 27/12"] == "O caminho mais cheio é o do Nordeste para o Sudeste, às 18h: 8.000 MW, 100% do limite de 8.000. O limite do Nordeste para o Sudeste prendeu das 18h às 20h."
    assert f["Quem mandou e quem recebeu"].startswith("Em 27/12, o Nordeste mandou 5.125, o Norte recebeu 600 e o Sul mandou 4.000 MW médios. O Sudeste recebeu 8.525, contra 8.400 nos sete dias antes.")


def test_frase_do_caminho_que_soma_um_submercado(trocas):
    trocas(lambda n, m: (15840, 16000) if n == 902 else REDE[n][:2])
    assert next(x["texto"] for x in intercambio.resumo()["fatos"] if x["tema"].startswith("No DESSEM")).startswith("O caminho mais cheio é o do total que o Nordeste manda, às 0h: 15.840 MW, 99% do limite de 16.000. Mesmo assim, nenhum limite pesou no custo")


def test_frase_quando_o_sudeste_troca_de_lado():
    """Uma semana mandando energia e um dia recebendo: “contra” compararia duas coisas diferentes."""
    horas = pd.date_range("2026-12-20", periods=192, freq="h")
    f = {i: np.full(192, 0.0) for i in ("ne", "n", "s-se", "nne-se")} | {"nne-se": np.where(horas.date == horas[-1].date(), 500.0, -300.0)}
    assert intercambio._fatos([], f, horas, None, [], None, {})[0]["texto"].endswith("O Sudeste recebeu 500; nos sete dias antes, mandava 300.")


def test_sem_deck_ficam_os_fluxos(trocas):
    r = intercambio.resumo()
    assert r["deck"] is None and r["limite_de"] == {} and r["faltam"] == [] and all(u["dia"] is None and u["modelo"] is None for u in r["uso"]) and r["corredores"][0]["medido"][0] == 5000


def test_deck_antigo_sem_as_linhas_de_belo_monte(trocas, monkeypatch):
    """Um dia lido antes de a central conhecer uma restrição não derruba a página: ela diz quais caminhos faltam."""
    trocas()
    a = acervo.arquivo_limites(DECK)
    t = pd.DataFrame(intercambio._restricoes(DECK).stack(level=1, future_stack=True)).reset_index()
    gravar_tabela(t[~t["restricao"].isin([942, 960])], a, dias=False)
    for f in (intercambio._restricoes, intercambio.do_modelo):
        f.cache_clear()
    assert intercambio.resumo()["faltam"] == ["Norte e Sudeste", "Norte e Nordeste para o Sudeste", "Norte, no total"]


@pytest.mark.parametrize("meias, texto", [([36], "das 18h às 18h30"), ([0, 1, 2, 47], "das 0h às 1h30 e das 23h30 às 24h"), ([1, 3, 5, 7], "das 0h30 às 1h, das 1h30 às 2h e das 2h30 às 3h e em outras horas")])
def test_trechos_do_dia(meias, texto):
    assert intercambio._trechos(meias) == texto


# ---------------------------------------------------------------- o fechamento do dia

def test_fechamento_do_dia(rio, trocas, bruto):
    rio()
    subs = "(values ('SE', 25000.0, 40000.0, -8400.0), ('S', 14000.0, 10000.0, 4000.0), ('NE', 15000.0, 10000.0, 5000.0), ('N', 7400.0, 8000.0, -600.0)) s(q, g, c, i)"
    # Falta a última hora do dia 27: o balanço completo vai até a véspera.
    bruto("balanco", f"""select h din_instante, q id_subsistema, g - 1000 val_gerhidraulica, 200.0 val_gertermica, 300.0 val_gereolica, 500.0 val_gersolar, c val_carga, i val_intercambio
                         from generate_series(timestamp '2026-12-05 00:00', timestamp '2026-12-26 23:00', interval 1 hour) t(h), {subs} union all
                         select h, 'SIN', 57400.0, 800.0, 1200.0, 2000.0, 68000.0, 0.0 from generate_series(timestamp '2026-12-05 00:00', timestamp '2026-12-26 23:00', interval 1 hour) t(h)""")
    series.construir()
    r = operacao.resumo()
    assert r["dias"][0] == "2026-12-14" and len(r["dias"]) == operacao.DIAS and r["horas"] == 24 * operacao.DIAS and r["ate"]["balanco"] == "2026-12-26" and r["ate"]["fluxo"] == "2026-12-27"
    assert r["diario"]["SIN"]["carga"][-2:] == [68000, None] and r["diario"]["SE"]["intercambio"][-2] == -8400 and r["fluxo_diario"]["NE-SE"]["verificado"][-2:] == [3000, 3125] and r["fluxo_diario"]["N-NE"]["verificado"][-1] == -2000
    assert r["programado"] == {} and r["ear"] == {} and r["carga_medida"] == {}
    w = r["vertendo"][-2]
    assert (w["usinas"], w["perdida"], w["cabia"]) == (3, 1120, 560) and [m["id"] for m in w["maiores"]] == ["FOZ", "MAR", "MEIO"] and r["vertendo"][-1]["cabia"] is None
    f = {x["tema"]: x["texto"] for x in r["fatos"]}
    assert f["Carga e geração"].startswith("Em 26/12, o SIN consumiu 68.000 MW médios. Hidráulica 93%") and "Contra o programa" not in f
    assert f["Trocas"] == "Em 26/12, o Sudeste recebeu 8.400 MW médios dos vizinhos, 21% da carga dele. O Nordeste mandou 5.000."
    assert f["Água vertida"] == "Em 26/12, 3 usinas verteram. Essa água daria 1,1 GW médios; pelo menos 0,6 GW cabiam em turbinas que estavam paradas."
    for v, fim in ((1000, "Para outros países saíram 1.000."), (-320, "De outros países entraram 320."), (30, "O Nordeste mandou 5.000.")):
        r["diario"]["SIN"]["intercambio"][-2] = v
        assert next(x["texto"] for x in operacao._fatos(r) if x["tema"] == "Trocas").endswith(fim)


# ---------------------------------------------------------------- as datas nas páginas

def test_datas_da_operacao(rio, trocas):
    rio()
    r = referencias.referencias()
    assert (r["usinas.dia"]["ate"], r["usinas.hora"]["ate"], r["usinas.geracao"]["ate"]) == ("2026-12-27", "2026-12-29T09:00:00", "2026-12-26") and "dessem.limites" not in r


def test_arquivo_fora_do_padrao_nao_tira_as_datas_do_site(hidrologia, monkeypatch, capsys):
    def quebra(lidos):
        raise KeyError("val_nivelmontante")

    monkeypatch.setattr(referencias, "_da_operacao", quebra)
    assert "ena.subsistema" in referencias.referencias() and "KeyError" in capsys.readouterr().err


# ---------------------------------------------------------------- o chão do mapa 3D

def test_simplifica_e_guarda_a_linha():
    reta = np.array([[x / 10, 0.001 * (x % 2)] for x in range(11)] + [[1.0, 1.0]])
    assert relevo._simplificar(reta, 0.012).tolist() == [[0, 0], [1.0, 0], [1.0, 1.0]]
    assert relevo._em_centesimos(np.array([[-46.001, -20.0], [-46.0, -20.0], [-45.5, -20.25]])) == [-4600, -2000, 50, -25] and relevo._em_centesimos(np.array([[1.0, 1.0], [1.001, 1.001]])) == []
    s, n, o, l = relevo.AREA
    dentro = relevo._dentro(np.array([[o - 1, 0.0], [o + 1, 0.0], [o + 2, 0.0], [l + 1, 0.0], [l - 1, 0.0], [l - 2, 0.0]]))
    assert [t[:, 0].tolist() for t in dentro] == [[o + 1, o + 2], [l - 1, l - 2]]


def test_base_do_mapa_que_vai_no_site():
    """A área e a altura que o navegador lê são as que geraram as imagens, e os rios ficam dentro dela."""
    b = json.loads((relevo.SAIDA / "linhas.json").read_text("utf-8"))
    s, n, o, l = relevo.AREA
    assert (tuple(b["area"]), b["alto"], len(b["ufs"]) > 27) == (relevo.AREA, relevo.ALTO, True)
    for peso, *r in b["rios"]:
        p = np.cumsum(np.array(r).reshape(-1, 2), axis=0) / 100
        assert 0 < peso <= 2 and len(p) > 1 and (p[:, 0] >= o - .01).all() and (p[:, 0] <= l + .01).all() and (p[:, 1] >= s - .01).all() and (p[:, 1] <= n + .01).all()
    tamanhos = {a: Image.open(relevo.SAIDA / f"{a}.webp") for a in ("relevo", "altura")}
    assert {a: i.size for a, i in tamanhos.items()} == {"relevo": (relevo.LADO,) * 2, "altura": (relevo.LADO_ALTURA,) * 2}
    z = (np.asarray(tamanhos["altura"].convert("L"), float) / 255) ** 2 * relevo.ALTO
    em = lambda lat, lon: z[int((n - lat) / (n - s) * len(z)), int((lon - o) / (l - o) * len(z))]
    assert 900 < em(-15.8, -47.9) < 1300 and em(-3.1, -60.0) < 120 and em(-25, -38) == 0 and em(-22.4, -44.6) > 1200  # Brasília, Manaus, o mar e a Mantiqueira
    assert sum(a.stat().st_size for a in relevo.SAIDA.rglob("*") if a.is_file()) < 11e6


def test_imagem_de_satelite_que_vai_no_site():
    """Os quadros de perto são exatamente os que linhas.json anuncia: o navegador só pede o que existe. A água é azul, e a terra, não."""
    p = json.loads((relevo.SAIDA / "linhas.json").read_text("utf-8"))["perto"]
    assert (p["lados"], p["ponto"], len(p["tem"]), {len(f) for f in p["tem"]}) == (relevo.LADOS, relevo.PONTO, relevo.LADOS, {relevo.LADOS})
    quadros = {a.name: a for a in (relevo.SAIDA / "perto").iterdir()}
    assert set(quadros) == {f"{l}-{c}.webp" for l, f in enumerate(p["tem"]) for c, v in enumerate(f) if v == "1"} and max(a.stat().st_size for a in quadros.values()) < 120_000
    s, n, o, l = relevo.AREA
    pais = np.asarray(Image.open(relevo.SAIDA / "satelite.webp"), float)
    assert pais.shape == (relevo.INTEIRO, relevo.INTEIRO, 3)

    def cores(lat, lon):
        """A cor média ali, na imagem do país inteiro e no quadro de perto."""
        x, y = (lon - o) / (l - o), (n - lat) / (n - s)
        c, r = int(x * relevo.LADOS), int(y * relevo.LADOS)
        perto = np.asarray(Image.open(quadros[f"{r}-{c}.webp"]), float)
        j, i = int((x * relevo.LADOS - c) * relevo.PONTO), int((y * relevo.LADOS - r) * relevo.PONTO)
        assert perto.shape == (relevo.PONTO, relevo.PONTO, 3)
        return pais[int(y * len(pais)) - 1:, int(x * len(pais)) - 1:][:3, :3].mean(axis=(0, 1)), perto[max(i - 4, 0):i + 5, max(j - 4, 0):j + 5].mean(axis=(0, 1))

    for lugar in ((-9.75, -41.75), (-4.35, -49.6), (-25.1, -54.45), (-24.1, -45.8)):  # Sobradinho, Tucuruí, Itaipu e o mar
        assert all(c[2] > c[1] > c[0] for c in cores(*lugar)), lugar
    for lugar in ((-3.5, -63.5), (-15.0, -47.0), (-7.0, -39.0)):                     # a floresta, o cerrado e a caatinga
        assert all(c[2] < c[1] for c in cores(*lugar)), lugar
        assert np.abs(np.subtract(*cores(*lugar))).max() < 30, lugar


def _aneis(b, arcos):
    """As voltas de uma bacia, em (lon, lat), conferindo que cada traço começa onde o anterior acaba e que o último chega ao primeiro."""
    for volta in b["voltas"]:
        partes = [arcos[n] if n >= 0 else arcos[~n][::-1] for n in volta]
        assert all((p[-1] == q[0]).all() for p, q in zip(partes, partes[1:] + partes[:1])), b["nome"]
        yield np.vstack([p[1:] for p in partes])


def test_bacias_que_vao_no_site():
    """As 13 da central, inteiras: voltas fechadas, do tamanho certo, com a usina de cada uma dentro e o nome em um lugar que é dela."""
    d = json.loads((relevo.SAIDA / "bacias.json").read_text("utf-8"))
    assert [(b["id"], b["nome"], b["sub"]) for b in d["bacias"]] == [(series.fatia(k), *v) for k, v in BACIAS.items()]
    arcos = [np.cumsum(np.array(a).reshape(-1, 2), axis=0) / 1000 for a in d["arcos"]]
    aneis = {b["nome"]: list(_aneis(b, arcos)) for b in d["bacias"]}
    dentro = lambda nome, lon, lat: sum(bool(_dentro(np.array([lon]), np.array([lat]), a.ravel().tolist())[0]) for a in aneis[nome]) % 2 == 1

    def area(a):
        """Mil km². Com o seno da latitude, a projeção guarda a área."""
        x, y = np.radians(a[:, 0]) * 6.371, np.sin(np.radians(a[:, 1])) * 6.371
        return abs(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)) / 2 * 1000

    for nome, mil_km2, lat, lon, usina in (("Paranaíba", 224, -18.41, -49.10, "Itumbiara"), ("Grande", 144, -20.67, -46.32, "Furnas"), ("Tietê", 73, -22.52, -48.53, "Barra Bonita"), ("Paranapanema", 103, -22.66, -51.36, "Capivara"),
                                           ("Paraná até Itaipu", 283, -22.48, -52.96, "Porto Primavera"), ("Madeira", 1371, -8.80, -63.95, "Santo Antônio"), ("Teles Pires", 144, -9.35, -56.78, "Teles Pires"), ("Iguaçu", 68, -26.01, -51.67, "Foz do Areia"),
                                           ("Uruguai", 349, -27.28, -52.38, "Itá"), ("Jacuí", 83, -29.02, -53.19, "Passo Real"), ("São Francisco", 640, -9.43, -40.83, "Sobradinho"), ("Tocantins", 768, -3.83, -49.65, "Tucuruí"), ("Xingu", 510, -3.13, -51.78, "Belo Monte")):
        assert sum(map(area, aneis[nome])) == pytest.approx(mil_km2, rel=0.01), nome
        assert [n for n in aneis if dentro(n, lon, lat)] == [nome], usina
    for b in d["bacias"]:
        assert [n for n in aneis if dentro(n, *b["miolo"])] == [b["nome"]]
        x, y = np.array(b["cantos"]).T
        assert relevo.AREA[2] < x.min() < b["miolo"][0] < x.max() < relevo.AREA[3] and relevo.AREA[0] < y.min() < b["miolo"][1] < y.max() < relevo.AREA[1]
    # O que o mapa apaga é a terra dos vizinhos: nem o Brasil, nem o mar.
    fora = [(np.cumsum(np.array(a).reshape(-1, 2), axis=0) / 1000).ravel().tolist() for a in d["vizinhos"]]
    apaga = lambda lat, lon: any(_dentro(np.array([lon]), np.array([lat]), a)[0] for a in fora)
    assert apaga(-17, -65) and apaga(-31, -62) and apaga(4, -72) and not any(apaga(*p) for p in ((-15.8, -47.9), (-30, -51.2), (-3.1, -60), (-8.8, -36), (-25, -44), (-23.0, -44.0), (-25.4, -54.4)))
