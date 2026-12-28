"""Fatos da Mesa sobre dados de conta conhecida: janelas de dias, comparação com o ano anterior e textos."""
import pytest

from central import painel, series

FIM = "2026-12-25"


def dias(de):
    return f"(select cast(d as date) d from generate_series(date '{de}', date '{FIM}', interval 1 day) t(d))"


@pytest.fixture
def mesa(bruto):
    subs = "(values ('SE', 1.2), ('S', 2.0), ('NE', 0.5), ('N', 0.98)) s(q, p)"
    k = "(case year(d) when 2026 then p when 2025 then 0.8 else 1 end)"
    bruto("ena_sub", f"""select d ena_data, q id_subsistema, 1000 * {k} ena_bruta_regiao_mwmed, 100 * {k} ena_bruta_regiao_percentualmlt,
                          1000 * {k} ena_armazenavel_regiao_mwmed, 100 * {k} ena_armazenavel_regiao_percentualmlt from {dias('2024-01-01')}, {subs}""")
    ear = f"(60 - 0.04 * date_diff('day', d, date '{FIM}'))"  # sobe 0,28 p.p. por semana e 14,6 p.p. por ano
    bruto("ear_sub", f"""select d ear_data, q id_subsistema, {ear} ear_verif_subsistema_percentual, 10 * {ear} ear_verif_subsistema_mwmes,
                          1000.0 ear_max_subsistema from {dias('2024-01-01')}, {subs}""")
    bruto("carga", f"select d din_instante, q id_subsistema, case year(d) when 2026 then 100.0 else 80.0 end val_cargaenergiamwmed from {dias('2024-01-01')}, {subs}")
    # 11/12 fica fora dos 14 dias que terminam em 25/12; o pico é 16/12 às 19h.
    bruto("cmo_30min", f"""select h din_instante, q id_subsistema, case when cast(h as date) = date '2026-12-11' then 1000.0
                            when h = timestamp '2026-12-16 19:00' then 500.0 else 100.0 end val_cmo
                           from generate_series(timestamp '2026-12-01 00:00', timestamp '{FIM} 23:30', interval 30 minute) t(h), {subs}""")
    bruto("cmo_semanal", f"""select d din_instante, q id_subsistema, v val_cmomediasemanal, v val_cmoleve, v val_cmomedia, v val_cmopesada from (
                              select cast(d as date) d, q, case when q <> 'N' then 0.0 when d < date '2026-11-20' then 10.0 else 289.25 end v
                              from generate_series(date '2026-11-06', date '{FIM}', interval 7 day) t(d), {subs})""")
    erros = series.construir()
    assert not {"ena.subsistema", "ear.subsistema", "carga.diaria", "cmo.diario", "cmo.semanal"} & set(erros), erros


def test_fatos_da_mesa(mesa):
    fatos = {d["tema"]: d["texto"] for d in painel.resumo()["destaques"]}
    cmo = fatos["CMO"]
    assert "R$ 0,00 em SE/CO, S e NE; R$ 289,25 em N" in cmo and "se repete há 6 semanas" in cmo
    assert "média de R$ 100,60 em 14 dias e pico de R$ 500,00 em 16/12 às 19:00" in cmo  # (672 × 100 + 400) / 672
    assert fatos["ENA"] == "Em dezembro, até o dia 25, a ENA do SIN soma 117% da MLT. Acima da média: SE/CO (120%) e S (200%); perto da média: N (98%); abaixo da média: NE (50%)."
    assert fatos["Reservatórios"].startswith("O SIN está com 60,0% da energia armazenável em 25/12: +0,3 p.p. em sete dias, 14,6 p.p. acima de 2025. É o maior nível")
    assert fatos["Carga"] == "Carga média do SIN em dezembro, até o dia 25: 400 MWmed, 25,0% acima do mesmo período de 2025."


def test_carga_compara_os_mesmos_dias_nos_dois_anos(mesa, bruto):
    """O dia que falta em 2026 sai também de 2025, e a Mesa diz qual foi."""
    assert painel.resumo()["carga_fora"] == []
    subs = "(values ('SE'), ('S'), ('NE'), ('N')) s(q)"
    bruto("carga", f"""select d din_instante, q id_subsistema, case when d = date '{FIM}' then 10.0 when year(d) = 2026 then 100.0
                        when d = date '2025-12-25' then 1000.0 else 80.0 end val_cargaenergiamwmed from {dias('2025-01-01')}, {subs}""")
    bruto("balanco", f"""select h din_instante, q id_subsistema, 0.0 val_gerhidraulica, 0.0 val_gertermica, 0.0 val_gereolica, case when cast(h as date) = date '{FIM}' then 0.0
                          else 100.0 end val_gersolar, 100.0 val_carga, 0.0 val_intercambio from generate_series(timestamp '2026-12-01 00:00', timestamp '{FIM} 23:00', interval 1 hour) t(h), {subs}""")
    series.construir()
    r = painel.resumo()
    assert r["carga_fora"] == [FIM]
    assert {d["tema"]: d["texto"] for d in r["destaques"]}["Carga"] == "Carga média do SIN em dezembro, até o dia 24: 400 MWmed, 25,0% acima do mesmo período de 2025."


def _pld(bruto, valor):
    """Colunas em texto, como no arquivo da CCEE."""
    bruto("pld_horario", f"""select strftime(h, '%Y%m') MES_REFERENCIA, q SUBMERCADO, cast(day(h) as text) DIA, cast(hour(h) as text) HORA, cast({valor} as text) PLD_HORA
                              from generate_series(timestamp '2025-12-01 00:00', timestamp '{FIM} 23:00', interval 1 hour) t(h), (values ('SUDESTE'), ('SUL'), ('NORDESTE'), ('NORTE')) s(q)""", "pld_horario_2026")
    erros = series.construir()
    assert "pld.horario" not in erros and "pld.diario" not in erros, erros.get("pld.horario")
    r = painel.resumo()
    assert r["destaques"][0]["tema"] == "PLD"  # o preço abre a lista
    return r["destaques"][0]["texto"]


def test_fato_do_pld(mesa, bruto):
    """25 dias × 24 h = 600 horas em dezembro: 540 no piso, 60 a 157,31 e, no Norte, o último dia a 100."""
    texto = _pld(bruto, f"""case when year(h) = 2025 then 200.0 when month(h) = 11 then 80.0 when h = timestamp '2026-12-10 19:00' then 757.31
                            when q = 'NORTE' and cast(h as date) = date '{FIM}' then 100.0 when hour(h) in (18, 19, 20) and day(h) <= 20 then 157.31 else 57.31 end""")
    # (600 × 57,31 + 60 × 100 + 600) / 600 = 68,31
    assert texto == ("PLD médio de 25/12: R$ 57,31, o piso, em SE/CO, S e NE; R$ 100,00 em N. A média de dezembro, até o dia 25, está em R$ 68,31 em SE/CO, contra "
                     "R$ 80,00 em novembro e R$ 200,00 no mesmo período de 2025. 90% das horas do mês ficaram no piso; a mais cara foi R$ 757,31, em 10/12 às 19h.")


def test_fato_do_pld_todo_no_piso(mesa, bruto):
    texto = _pld(bruto, "case when year(h) = 2025 then 58.60 else 57.31 end")
    assert "R$ 57,31, o piso, em todos os submercados" in texto and texto.endswith("Todas as horas do mês ficaram no piso.")


def test_limites_do_pld_na_virada_do_ano():
    limites = [{"ano": a, "minimo": p, "maximo_estrutural": t, "maximo_horario": h} for a, p, t, h in ((2025, 58.6, 751.73, 1542.23), (2026, 57.31, 785.27, 1611.04), (2027, 46.32, 823.09, 1688.63))]
    assert painel._texto_limites(limites, 2026) == "Em 1º de janeiro o piso passa de R$ 57,31 para R$ 46,32/MWh, o teto estrutural de R$ 785,27 para R$ 823,09 e o horário de R$ 1.611,04 para R$ 1.688,63."
    assert painel._texto_limites(limites, 2027) == "Em 2027, piso de R$ 46,32/MWh (R$ 57,31 em 2026), teto estrutural de R$ 823,09 (R$ 785,27) e teto horário de R$ 1.688,63 (R$ 1.611,04)."
    assert painel._texto_limites(limites[:1], 2025) == "Em 2025, piso de R$ 58,60/MWh, teto estrutural de R$ 751,73 e teto horário de R$ 1.542,23." and painel._texto_limites(limites, 2030) is None


def test_linha_do_clima(mesa, bruto):
    bruto("roni", """select cast(d as date) data, case when d = date '2026-10-01' then 2.15 when d = date '1997-10-01' then 2.22 else 0.1 end anomalia
                     from generate_series(date '1950-01-01', date '2026-10-01', interval 1 month) t(d)""")
    series.construir()
    texto = lambda: {d["tema"]: d["texto"] for d in painel.resumo()["destaques"]}["Clima"]
    assert texto() == "RONI em +2,15 °C de set a nov: El Niño muito forte, o 2º maior valor para a época desde 1950."
    bruto("nino_semanal", "select date '2026-12-16' data, 'Niño 3.4' dim, 30.2 tsm, 3.6 anomalia")
    bruto("nino_semanal_rel", "select date '2026-12-16' data, 'Niño 3.4' dim, 2.6 relativa")
    series.construir()
    assert texto().endswith("desde 1950. Na semana de 16/12, o Niño 3.4 estava em +2,6 °C contra a média dos trópicos.")


@pytest.mark.parametrize("v, texto", [(2.0, "El Niño muito forte"), (1.99, "El Niño forte"), (1.0, "El Niño moderado"), (0.5, "El Niño fraco"), (0.49, "neutro"),
                                      (-0.49, "neutro"), (-0.5, "La Niña fraca"), (-1.2, "La Niña moderada"), (-1.5, "La Niña forte")])
def test_fase_do_pacifico(v, texto):
    assert painel.fase(v) == texto


@pytest.fixture
def lagos(bruto):
    """Quatro reservatórios. O MIÚDO, com menos de 300 hm³, não entra na tabela; a água do ALTO ainda gera no NE."""
    nomes = "(values ('ALTO', 'SE', 15000.0), ('MEIO', 'SE', 9000.0), ('MIÚDO', 'SE', 100.0), ('BAIXO', 'NE', 28000.0)) r(nome, s, util)"
    bruto("reservatorios", f"select nome nom_reservatorio, s id_subsistema, 'B' nom_bacia, 'R' nom_ree, 'RIO' nom_rio, 'Reservatório com Usina' tip_reservatorio, util val_volutiltot from {nomes}", "atual")
    bruto("hidro", f"""select d din_instante, nome nom_reservatorio, 'RCU' tip_reservatorio, 50.0 val_volumeutilcon, 500.0 val_nivelmontante, 100.0 val_vazaoafluente, 90.0 val_vazaodefluente,
                              80.0 val_vazaoturbinada, 10.0 val_vazaovertida, 100.0 val_vazaonatural from {dias('2025-12-01')}, {nomes}""")
    assert "reservatorio.diario" not in series.construir()


def test_representatividade_dos_reservatorios(lagos, bruto):
    """Cada um contra a EAR máxima do subsistema, com o que ele guarda para o de jusante. O que ficou fora da tabela conta no total; o que parou de sair, não."""
    bruto("ear_usina", f"""select nome nom_reservatorio, s id_subsistema, j id_subsistema_jusante, d::varchar ear_data, m earmax_reservatorio_subsistema_proprio_mwmes, mj earmax_reservatorio_subsistema_jusante_mwmes
                           from {dias('2026-09-01')}, (values ('ALTO', 'SE', 'NE', 10.0, 30.0), ('MEIO', 'SE', null, 80.0, null), ('MIÚDO', 'SE', null, 10.0, null), ('BAIXO', 'NE', null, 70.0, null),
                                                              ('VELHO', 'SE', null, 500.0, null), ('SEM USINA', 'SE', null, null, null)) t(nome, s, j, m, mj)
                           where not (nome = 'BAIXO' and d = date '{FIM}') and not (nome = 'VELHO' and d > date '2026-10-01')""")  # o último dia pode chegar sem todos
    d = painel.reservatorios()
    assert [(i["nome"], i["representa"]) for i in d["itens"]] == [("BAIXO", {"NE": 70.0}), ("ALTO", {"SE": 10.0, "NE": 30.0}), ("MEIO", {"SE": 80.0})]
    assert str(d["representa_em"]) == str(d["data"]) == FIM


def test_reservatorios_sem_o_arquivo_de_ear(lagos):
    """Quem atualiza o programa antes dos dados continua com a tabela, sem a coluna."""
    d = painel.reservatorios()
    assert d["representa_em"] is None and [(i["nome"], i["volume"], i["representa"]) for i in d["itens"]] == [("BAIXO", 50.0, {}), ("ALTO", 50.0, {}), ("MEIO", 50.0, {})]


def test_merito_com_ultimo_dia_incompleto(bruto):
    """Doze horas publicadas: a média é das doze, não de vinte e quatro."""
    bruto("cvu", f"select timestamp '{FIM}' dat_fimsemana, 'ALFA' nom_usina, 'SE' id_subsistema, 7 cod_usinaplanejamento, 150.0 val_cvu")
    bruto("despacho", f"""select h din_instante, 7 cod_usinaplanejamento, 'Gás' nom_combustivel, 200.0 val_progdisponibilidade, 90.0 val_verifgeracao, 30.0 val_verifinflexibilidade
                          from generate_series(timestamp '{FIM} 00:00', timestamp '{FIM} 11:00', interval 1 hour) t(h)""", "2026_12")
    m = painel.merito()
    (u,) = m["itens"]
    assert str(m["dia"]) == FIM
    assert (u["cvu"], u["disponivel"], u["geracao"], u["inflexivel"]) == (150, 200, 90, 30)


@pytest.mark.parametrize("v, casas, sinal, texto", [(1234.5, 1, False, "1.234,5"), (-0.04, 1, True, "0,0"), (-3.2, 1, True, "−3,2"), (2, 0, True, "+2")])
def test_numero_em_portugues(v, casas, sinal, texto):
    assert painel.pt(v, casas, sinal) == texto
