"""Contas das séries: soma do SIN, razão das somas, sentido do intercâmbio e leitura do PLD."""
import pytest

from central import config, historico, series
from central.deposito import csv_para_parquet

SUBS = "(values ('SE', 100.0, 50.0), ('S', 100.0, 200.0), ('NE', 100.0, 100.0), ('N', 100.0, 100.0)) s(q, mw, pct)"


def test_ena_do_sin_e_razao_das_somas(bruto):
    bruto("ena_sub", f"""select date '2026-01-01' ena_data, q id_subsistema, mw ena_bruta_regiao_mwmed, pct ena_bruta_regiao_percentualmlt,
                          mw ena_armazenavel_regiao_mwmed, pct ena_armazenavel_regiao_percentualmlt from {SUBS}
                         union all select date '2026-01-02', q, mw, pct, mw, pct from {SUBS} where q <> 'N'""")
    series.construir()
    s = series.ler("ena.subsistema", "SIN")
    # MLT: 200 + 50 + 100 + 100 = 450; a média simples dos percentuais daria 112,5%.
    assert s["mlt"].iloc[0] == pytest.approx(450) and s["pct"].iloc[0] == pytest.approx(400 / 450 * 100)
    assert len(s) == 1  # sem os quatro subsistemas não há SIN


def test_ena_longa_junta_estimativa_e_publicada(bruto):
    from central.deposito import gravar

    antiga = "select date '1999-12-31' data, q dim, {k} * mw mwmed, 100 * mw / pct mlt from " + SUBS
    gravar(antiga.format(k=1), historico.ARQUIVO)
    bruto("ena_sub", f"""select cast(d as date) ena_data, q id_subsistema, mw ena_bruta_regiao_mwmed, pct ena_bruta_regiao_percentualmlt, mw ena_armazenavel_regiao_mwmed,
                          pct ena_armazenavel_regiao_percentualmlt from generate_series(date '2000-01-01', date '2000-01-03', interval 1 day) t(d), {SUBS}""")
    assert "ena.longa" not in series.construir()
    s = series.ler("ena.longa", "SIN")
    assert len(s) == 4 and str(s.index[0].date()) == "1999-12-31"
    assert s["pct"].tolist() == pytest.approx([400 / 450 * 100] * 4)  # razão das somas também na parte estimada
    gravar(antiga.format(k=3), historico.ARQUIVO)  # refeita a estimativa, a série se remonta sozinha
    avisos = []
    series.construir(avisos.append)
    assert avisos == ["Montando ENA desde 1970"] and series.ler("ena.longa", "SE")["mwmed"].tolist() == [300, 100, 100, 100]


def test_indices_que_vem_de_dois_arquivos(bruto):
    bruto("nino_mensal", "select * from (values (date '2026-10-01', 'Niño 3', 29.24, 4.16), (date '2026-11-01', 'Niño 3', 29.61, 4.41)) t(data, dim, tsm, anomalia)")
    bruto("nino_mensal_rel", "select date '2026-10-01' data, 'Niño 3' dim, 3.55 relativa")  # o relativo de novembro ainda não saiu
    bruto("tna", "select * from (values (date '1949-12-01', 9.0), (date '2026-09-01', 0.8), (date '2026-10-01', 0.69)) t(data, anomalia)")
    bruto("tsa", "select * from (values (date '1949-12-01', 9.0), (date '2026-10-01', 0.72)) t(data, anomalia)")
    assert not {"clima.nino", "clima.atlantico"} & set(series.construir())
    n = series.ler("clima.nino", "Niño 3")
    assert n["anomalia"].tolist() == [4.16, 4.41] and n["relativa"].iloc[0] == 3.55 and n["relativa"].isna().iloc[1]
    d = series.ler("clima.atlantico", "Dipolo do Atlântico")["anomalia"]
    assert len(d) == 1 and d.iloc[0] == pytest.approx(-0.03)  # norte menos sul, só onde há os dois


def test_intercambio_tem_sentido_fixo(bruto):
    hora = "generate_series(timestamp '2026-01-0{d} 00:00', timestamp '2026-01-0{d} 23:00', interval 1 hour) t(h)"
    bruto("intercambio", f"""select h din_instante, 'N' id_subsistema_origem, 'NE' id_subsistema_destino, 100.0 val_intercambiomwmed, 90.0 val_intercambioprogmwmed
                             from {hora.format(d=1)} union all select h, 'NE', 'N', 40.0, 30.0 from {hora.format(d=2)}""")
    series.construir()
    s = series.ler("intercambio.diario", "N-NE")
    assert s["verificado"].tolist() == [100, -40] and s["programado"].tolist() == [90, -30]


def test_cmo_do_dia_exige_dia_completo(bruto):
    bruto("cmo_30min", """select h din_instante, 'SE' id_subsistema, case when hour(h) = 19 then 480.0 else 0.0 end val_cmo
                          from generate_series(timestamp '2026-01-01 00:00', timestamp '2026-01-02 11:30', interval 30 minute) t(h)""")
    series.construir()
    s = series.ler("cmo.diario", "SE")
    assert len(s) == 1 and s["medio"].iloc[0] == pytest.approx(20) and s["maximo"].iloc[0] == 480


def _pld(texto: str, nome="pld_horario_2026", codificacao="utf-8"):
    origem = config.BRUTO / "pld_horario" / f"{nome}.csv"
    origem.parent.mkdir(exist_ok=True)
    origem.write_text(texto, codificacao)
    csv_para_parquet(origem, origem.with_suffix(".parquet"))
    origem.unlink()


@pytest.mark.parametrize("codificacao", ["utf-8", "latin-1"])
def test_pld_horario_do_csv_da_ccee(codificacao):
    linhas = ["MES_REFERENCIA;SUBMERCADO;PERIODO_COMERCIALIZACAO;DIA;HORA;PLD_HORA;OBSERVAÇÃO"]
    for sub, base in (("SUDESTE", 100), ("SUL", 200), ("NORDESTE", 300), ("NORTE", 400)):
        linhas += [f"202601;{sub};{h + 1};{'1' if sub == 'SUL' else '01'};{h};{base + h},50;ação" for h in range(24)]
    _pld("\n".join(linhas), codificacao=codificacao)
    erros = series.construir()
    assert "pld.horario" not in erros and "pld.diario" not in erros
    assert {d["id"]: d["dims"] for d in series.descrever()}["pld.diario"] == ["SE", "S", "NE", "N"]
    h = series.ler("pld.horario", "NE")
    assert str(h.index[5]) == "2026-01-01 05:00:00" and h["pld"].iloc[5] == pytest.approx(305.5)
    assert series.ler("pld.diario", "S")["medio"].iloc[0] == pytest.approx(200 + 11.5 + 0.5)


def test_pld_com_hora_de_1_a_24_sigla_e_milhar():
    linhas = ["MES_REFERENCIA;SUBMERCADO;DIA;HORA;PLD_HORA"]
    linhas += [f"2026-01;{sub};2;{h};{'1.234,56' if h == 19 else '57.31'}" for sub in ("SE/CO", "S", "NE", "N") for h in range(1, 25)]
    _pld("\n".join(linhas))
    assert "pld.horario" not in series.construir()
    s = series.ler("pld.horario", "SE")["pld"]
    assert (str(s.index[0]), str(s.index[-1])) == ("2026-01-02 00:00:00", "2026-01-02 23:00:00")
    assert str(s.idxmax()) == "2026-01-02 18:00:00" and s.max() == pytest.approx(1234.56)


@pytest.mark.parametrize("sub, valor, aviso", [("SUL", "5731", "fora do piso ou do teto"), ("SUL", "n/d", "ilegível"), ("LESTE", "100", "submercado desconhecido")])
def test_pld_suspeito_nao_e_gravado(sub, valor, aviso):
    _pld(f"MES_REFERENCIA;SUBMERCADO;DIA;HORA;PLD_HORA\n202601;SUL;1;0;100\n202601;{sub};1;1;{valor}")
    assert aviso in series.construir()["pld.horario"] and not series.arquivo("pld.horario").exists()


def test_pld_com_colunas_novas_avisa_em_vez_de_gravar_vazio():
    _pld("REFERENCIA;SUB;VALOR\n202601;SUL;1,0")
    erros = series.construir()
    assert "colunas inesperadas" in erros["pld.horario"] and not series.arquivo("pld.horario").exists()


def test_so_remonta_o_que_mudou(hidrologia, bruto):
    avisos = []
    series.construir(avisos.append)
    assert avisos == []
    bruto("ear_sub", "select date '2026-01-01' ear_data, 'SE' id_subsistema, 1.0 ear_verif_subsistema_percentual, 1.0 ear_verif_subsistema_mwmes, 9.0 ear_max_subsistema")
    series.construir(avisos.append)
    assert avisos == ["Montando EAR por subsistema"]


@pytest.mark.parametrize("nome, esperado", [("TRÊS MARIAS", "tres-marias"), ("N-NE", "n-ne"), ("Niño 3.4", "nino-3-4"), ("A. VERMELHA", "a-vermelha")])
def test_nome_no_endereco(nome, esperado):
    assert series.fatia(nome) == esperado


def test_periodos(hidrologia):
    p = series.periodo("ena.subsistema", series.resolver("ena.subsistema", "sin"), "30d")
    assert (p["datas"][0], p["datas"][-1], len(p["datas"])) == ("2026-05-22", "2026-06-20", 30)
    assert len(series.periodo("ena.subsistema", "SE", "2020")["datas"]) == 366
    for ruim in ("abc", "2026-01"):
        with pytest.raises(KeyError):
            series.periodo("ena.subsistema", "SE", ruim)
    with pytest.raises(KeyError):
        series.resolver("ena.subsistema", "marte")
    with pytest.raises(FileNotFoundError):
        series.resolver("carga.diaria", "SE")


def test_dia_com_geracao_incompleta_vira_nota(bruto):
    hora = "generate_series(timestamp '2026-01-01 00:00', timestamp '2026-01-03 23:00', interval 1 hour) t(h)"
    bruto("balanco", f"""select h din_instante, 'SIN' id_subsistema, 60.0 val_gerhidraulica, 10.0 val_gertermica,
                          case when day(h) = 2 then 0.0 else 20.0 end val_gereolica, 10.0 val_gersolar, 100.0 val_carga, 0.0 val_intercambio from {hora}""")
    series.construir()
    nota = {d["id"]: d["nota"] for d in series.descrever()}["balanco.diario"]
    assert "02/01/2026" in nota and "01/01/2026" not in nota


def test_dia_sem_geracao_distribuida_fica_fora_ate_o_ons_completar(bruto):
    """Sem a MMGD, a carga publicada é menor que a real: o dia sai da carga e do balanço, com aviso, e volta sozinho."""
    subs = "(values ('SE'), ('S'), ('NE'), ('N')) s(q)"

    def publicar(solar_do_dia_2):
        solar = f"case when day(h) = 2 then {solar_do_dia_2} else 200.0 end"
        bruto("carga", f"""select cast(h as date) din_instante, q id_subsistema, avg(800.0 + {solar}) val_cargaenergiamwmed
                           from generate_series(timestamp '2026-01-01 00:00', timestamp '2026-01-03 23:00', interval 1 hour) t(h), {subs} group by all""")
        bruto("balanco", f"""select h din_instante, q id_subsistema, 700.0 val_gerhidraulica, 50.0 val_gertermica, 50.0 val_gereolica, {solar} val_gersolar,
                              800.0 + {solar} val_carga, 0.0 val_intercambio from generate_series(timestamp '2026-01-01 00:00', timestamp '2026-01-03 23:00', interval 1 hour) t(h), {subs}""")
        series.construir()
        notas = {d["id"]: d["nota"] for d in series.descrever()}
        return series.ler("carga.diaria", "SIN")["mwmed"], len(series.ler("balanco.diario", "S")), len(series.ler("balanco.horario", "S")), notas

    carga, dias, horas, notas = publicar(0.0)
    assert [str(d.date()) for d in carga.index] == ["2026-01-01", "2026-01-03"] and carga.tolist() == [4000, 4000]
    assert (dias, horas) == (2, 48)
    assert all("sem a geração distribuída: 02/01/2026." in notas[s] for s in ("carga.diaria", "balanco.diario", "balanco.horario"))
    carga, dias, horas, notas = publicar(200.0)
    assert (len(carga), dias, horas) == (3, 3, 72) and "geração distribuída:" not in notas["carga.diaria"]


def test_sol_fraco_antes_de_2023_nao_tira_o_dia(bruto):
    """Antes de 29/04/2023 o Sul quase não tinha solar medida: zero ali é o dado certo."""
    bruto("balanco", """select h din_instante, 'S' id_subsistema, 900.0 val_gerhidraulica, 100.0 val_gertermica, 0.0 val_gereolica, 0.0 val_gersolar, 1000.0 val_carga,
                         0.0 val_intercambio from generate_series(timestamp '2023-04-27 00:00', timestamp '2023-04-29 23:00', interval 1 hour) t(h)""")
    series.construir()
    assert [str(d) for d in series.dias_sem_mmgd()] == ["2023-04-29"]
    assert [str(d.date()) for d in series.ler("balanco.diario", "S").index] == ["2023-04-27", "2023-04-28"]


def test_demanda_maxima_de_dia_incompleto_fica_em_branco(bruto):
    bruto("demanda", """select * from (values (timestamp '2026-01-01 14:00', 'SE', 50000.0, 51000.0), (timestamp '2026-01-01 15:00', 'SE', 49000.0, 50500.0),
                          (timestamp '2026-01-02 14:00', 'SE', 16000.0, 53000.0)) t(dat_referencia, id_subsistema, val_demandaintegralizada, val_demandainstantanea)""")
    series.construir()
    s = series.ler("demanda.maxima", "SE")
    assert s["horaria"].iloc[0] == 50000 and s["horaria"].isna().tolist() == [False, True] and s["instantanea"].tolist() == [51000, 53000]


def test_cvu_nao_mistura_codigos(bruto):
    bruto("cvu", """select * from (values (timestamp '2026-01-02', 'ALFA', 1, 100.0), (timestamp '2026-01-02', 'ALFA', 2, 300.0),
                      (timestamp '2026-01-02', 'BETA. X', 3, 50.0), (timestamp '2026-01-09', 'BETA.X', 4, 60.0),
                      (timestamp '2026-01-02', 'GAMA F', 5, 70.0), (timestamp '2026-01-09', 'GAMA_F', 6, 80.0))
                    t(dat_fimsemana, nom_usina, cod_usinaplanejamento, val_cvu) cross join (select 'SE' id_subsistema)""")
    series.construir()
    s = series.ler("cvu.semanal").reset_index()
    assert set(s["dim"] if "dim" in s else []) == {"ALFA (1)", "ALFA (2)", "BETA.X", "GAMA F (5)", "GAMA_F (6)"}
