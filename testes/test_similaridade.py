"""Anos de similaridade: ano igual tem distância zero, receitas e pesos funcionam, e a prova bate com uma conta feita passo a passo."""
import json
import statistics
from datetime import date

import numpy as np
import pandas as pd
import pytest

from central import chuva_mensal, config, externos, grades, historico, series, similaridade
from central.deposito import gravar
from chuva_falsa import guardar_mes, historico as chuva_historica
from monitor_falso import MAR4, MonitorFalso, posicoes


def serie_mensal(pasta, bruto, valores: dict[str, float], campo="anomalia"):
    linhas = ", ".join(f"(date '{m}-01', {float(v)})" for m, v in valores.items())
    bruto(pasta, f"select * from (values {linhas}) t(data, {campo})")


def meses(de: str, ate: str, conta):
    return {str(p): conta(p.year, p.month) for p in pd.period_range(de, ate, freq="M")}


def test_ano_igual_fica_em_primeiro_com_distancia_zero(hidrologia):
    r = similaridade.calcular(3)
    assert r["referencia"] == "2026-06-20" and r["janela"] == ["2026-04", "2026-05", "2026-06"]
    assert (r["anos"][0]["ano"], r["anos"][0]["distancia"]) == (2021, 0)
    assert [a["ano"] for a in r["anos"][1:3]] == [2025, 2024]  # quanto mais longe de 2026, maior o desvio
    assert r["receita"] == "hidrologia-e-clima" and r["pesos"] == {"ena.longa": 1, "ear.subsistema": 0}
    assert r["prova"] == {}  # nove anos não bastam para provar nada


def test_o_que_veio_depois_usa_razao_das_somas(hidrologia):
    t = similaridade.calcular(3)["trajetorias"]
    sin = t["dims"]["SIN"]
    assert sin["2021"]["seguinte"] == {"ena": 100.0, "ear": 3.0}  # EAR sobe 1 p.p. por mês nos dados do teste
    assert sin["2026"]["seguinte"] is None and sin["2026"]["ena"][-1] is None and sin["2025"]["ena"][-1] is not None
    assert t["medianas"]["SIN"] == 140  # mediana de 100, 115, 125, 135, 145, 165, 175 e 185


def test_pesos_proprios_valem_no_lugar_da_receita(hidrologia):
    r = similaridade.calcular(3, {"ear.subsistema": 2})
    assert r["receita"] is None and r["pesos"] == {"ena.longa": 0, "ear.subsistema": 2}
    assert all(set(a["partes"]) == {"ear.subsistema"} for a in r["anos"])
    with pytest.raises(ValueError, match="ao menos um fator"):
        similaridade.calcular(3, {"ena.longa": 0})


def test_receita_sem_dado_do_clima(hidrologia):
    assert similaridade.calcular(receita="hidrologia")["anos"] == similaridade.calcular()["anos"]  # sem índice, sobra a ENA
    with pytest.raises(ValueError, match="ao menos um fator"):
        similaridade.calcular(receita="clima")


@pytest.mark.parametrize("m", [0, 25])
def test_janela_invalida(hidrologia, m):
    with pytest.raises(ValueError, match="entre 1 e 24"):
        similaridade.calcular(m)


def test_mes_corrente_compara_os_mesmos_dias(hidrologia, bruto):
    """Junho de 2026 vai até o dia 20: a cheia de 21 a 30 de junho de 2021 não pode afastar 2021."""
    antes = series.ler("ena.subsistema", "SE")["mwmed"]
    a = config.BRUTO / "ena_sub" / "2026.parquet"
    copia = a.with_name("copia.parquet")
    a.rename(copia)
    bruto("ena_sub", f"""select * replace (ena_bruta_regiao_mwmed * if(ena_data > date '2021-06-20' and ena_data < date '2021-07-01', 9, 1) as ena_bruta_regiao_mwmed,
                                           ena_bruta_regiao_percentualmlt * if(ena_data > date '2021-06-20' and ena_data < date '2021-07-01', 9, 1) as ena_bruta_regiao_percentualmlt)
                         from '{copia.as_posix()}'""")
    copia.unlink()
    series.construir()
    assert series.ler("ena.subsistema", "SE")["mwmed"].loc["2021-06-25"] == 9 * antes.loc["2021-06-25"]
    r = similaridade.calcular(3)
    assert (r["anos"][0]["ano"], r["anos"][0]["distancia"]) == (2021, 0)


def test_indice_atrasado_entra_com_os_seus_ultimos_meses(hidrologia, bruto):
    """RONI até abril: compara fevereiro a abril. Maio e junho dos outros anos ficam de fora."""
    serie_mensal("roni", bruto, meses("2017-01", "2026-04", lambda a, m: 50 if m in (5, 6) else 0.5 if a in (2019, 2026) else a - 2010))
    series.construir()
    r = similaridade.calcular(receita="clima")
    (f,) = [f for f in r["fatores"] if f["serie"] == "clima.roni"]
    assert (f["de"], f["ate"], f["velho"], f["curto"], f["inicio"]) == ("2026-02", "2026-04", False, "RONI", 2017)
    assert (r["anos"][0]["ano"], r["anos"][0]["distancia"]) == (2019, 0)


def test_indice_parado_ha_meses_sai_da_conta(hidrologia, bruto):
    serie_mensal("roni", bruto, meses("2017-01", "2026-01", lambda a, m: a - 2010 + m / 10))
    series.construir()
    r = similaridade.calcular()
    assert [f["velho"] for f in r["fatores"] if f["serie"] == "clima.roni"] == [True]
    assert all(set(a["partes"]) == {"ena.longa"} for a in r["anos"])


def test_dado_novo_troca_o_resultado_guardado(hidrologia, bruto):
    assert similaridade.calcular(receita="hidrologia")["anos"][0]["ano"] == 2021
    serie_mensal("roni", bruto, meses("2017-01", "2026-06", lambda a, m: 1 if a in (2023, 2026) else a - 2000))
    series.construir()
    assert similaridade.calcular(receita="clima")["anos"][0]["ano"] == 2023


# ---- pasta externos/

def test_fator_da_pasta_externos(hidrologia):
    # O índice de 2020 repete 2026; o de 2021 fica longe.
    linhas = ["data;valor"] + [f"{a}-{m:02d};{ {2026: 1, 2020: 1, 2021: 9}.get(a, a - 2010) }" for a in range(2018, 2027) for m in range(1, 13) if (a, m) <= (2026, 6)]
    (config.EXTERNOS / "indice.csv").write_text("\n".join(linhas), "utf-8")
    (config.EXTERNOS / "indice.json").write_text(json.dumps({"nome": "Índice", "frequencia": "mensal", "fator": True}), "utf-8")
    assert externos.importar() == {}
    r = similaridade.calcular(3)
    com = {a["ano"]: a for a in r["anos"]}
    assert r["pesos"]["ext.indice"] == 1 and com[2021]["distancia"] > 0 and com[2020]["partes"]["ext.indice"] == 0
    assert "ext.indice" not in similaridade.calcular(receita="hidrologia")["anos"][0]["partes"]  # só entra na receita padrão
    assert similaridade.calcular(3, {"ext.indice": 1})["anos"][0]["ano"] == 2020
    sem = similaridade.calcular(3, externos=False)
    assert sem["anos"][0]["distancia"] == 0 and not any("ext." in f["serie"] for f in sem["fatores"]) and "ext.indice" not in sem["pesos"]


def test_ano_com_muitos_buracos_nao_entra(hidrologia):
    # Índice só desde 2024 e com peso alto: os anos sem ele cobrem menos de 60% da conta.
    linhas = ["data;valor"] + [f"{a}-{m:02d};{a - 2020 + m / 10}" for a in (2024, 2025, 2026) for m in range(1, 7)]
    (config.EXTERNOS / "novo.csv").write_text("\n".join(linhas), "utf-8")
    (config.EXTERNOS / "novo.json").write_text('{"frequencia": "mensal", "fator": true}', "utf-8")
    externos.importar()
    assert {a["ano"] for a in similaridade.calcular(3, {"ena.longa": 1, "ext.novo": 5})["anos"]} == {2024, 2025}


# ---- a conta, refeita passo a passo

def test_mes_vizinho_atravessa_o_ano():
    q = similaridade.quadro(pd.Series(range(36), index=pd.period_range("1970-01", periods=36, freq="M")), 1972)
    linha = lambda ano: ano - similaridade.ANO0
    assert similaridade.coluna(q, 2, -2)[linha(1971)] == 11  # dezembro de 1970
    assert similaridade.coluna(q, 11, 3)[linha(1970)] == 13  # fevereiro de 1971
    assert similaridade.coluna(q, 2, -14)[linha(1972)] == 11 and np.isnan(similaridade.coluna(q, 1, -1)[linha(1970)])


DIMS = ("SE", "S", "NE", "N")
MLT = {"SE": 400.0, "S": 100.0, "NE": 80.0, "N": 120.0}


@pytest.fixture
def longa(bruto):
    """ENA mensal de 1970 a novembro de 2026, com memória de um mês para o outro, e um índice que não tem relação com ela."""
    rng, ena, nivel = np.random.default_rng(7), {}, dict.fromkeys(DIMS, 0.0)
    for p in pd.period_range("1970-01", "2026-11", freq="M"):
        for d in DIMS:
            nivel[d] = 0.85 * nivel[d] + 0.2 * rng.normal()
            ena[d, p.year, p.month] = round(MLT[d] * float(np.exp(nivel[d])), 3)

    def linhas(vale):
        return ", ".join(f"(date '{pd.Period(year=a, month=m, freq='M').end_time.date()}', '{d}', {v}, {MLT[d]})" for (d, a, m), v in ena.items() if vale(a))

    gravar(f"select * from (values {linhas(lambda a: a < 2000)}) t(data, dim, mwmed, mlt)", historico.ARQUIVO)
    bruto("ena_sub", f"""select data ena_data, dim id_subsistema, v ena_bruta_regiao_mwmed, 100 * v / mlt ena_bruta_regiao_percentualmlt, v ena_armazenavel_regiao_mwmed,
                                100 * v / mlt ena_armazenavel_regiao_percentualmlt from (values {linhas(lambda a: a >= 2000)}) t(data, dim, v, mlt)""")
    bruto("ear_sub", "select date '2026-11-30' ear_data, d id_subsistema, 50.0 ear_verif_subsistema_percentual, 50.0 ear_verif_subsistema_mwmes, 100.0 ear_max_subsistema from (values ('SE'), ('S'), ('NE'), ('N')) t(d)")
    indice = meses("1968-01", "2026-09", lambda a, m: round(float(rng.normal()), 2))
    serie_mensal("roni", bruto, indice)
    assert not {"ena.longa", "ear.subsistema", "clima.roni"} & set(series.construir())
    return ena, {(int(k[:4]), int(k[5:])): v for k, v in indice.items()}


def em_desvios(valores, ultimo):
    """Diferença ao quadrado entre dois anos, em desvios-padrão do mês. None quando falta um dos dois."""
    dp = {m: statistics.stdev([valores[a, m] for a in range(1970, ultimo + 1) if (a, m) in valores]) for m in range(1, 13)}
    return lambda a, b, m: ((valores[a, m] - valores[b, m]) / dp[m]) ** 2 if (a, m) in valores and (b, m) in valores else None


def mapas_diferentes(m, ultimo):
    """O mesmo para o mapa do mar: 2 (1 − r), com r a correlação entre os mapas dos dois anos, pesada pela área e sem a tendência de cada ponto."""
    lat, lon = (v[m.oceano] for v in posicoes(MAR4))
    dentro = (abs(lat) <= 30) & ((lon >= 120) | (lon <= 20))
    w, limpos = np.cos(np.radians(lat[dentro])), {}
    for mes in range(1, 13):
        anos = [a for a in range(1968, ultimo + 1) if pd.Period(f"{a}-{mes:02d}", "M") in m.meses]
        y = np.array([m.mar[m.meses.get_loc(pd.Period(f"{a}-{mes:02d}", "M"))][dentro] for a in anos])
        for k in range(y.shape[1]):
            y[:, k] -= np.polyval(np.polyfit(anos, y[:, k], 1), anos)
        limpos |= {(a, mes): linha for a, linha in zip(anos, y)}

    def z2(a, b, mes):
        if (a, mes) not in limpos or (b, mes) not in limpos:
            return None
        if (a, b, mes) not in feitos:
            x, y = (limpos[q, mes] - np.average(limpos[q, mes], weights=w) for q in (a, b))
            feitos[a, b, mes] = 2 * (1 - float((w * x * y).sum() / ((w * x * x).sum() * (w * y * y).sum()) ** 0.5))
        return feitos[a, b, mes]

    feitos = {}
    return z2


def passo_a_passo(ena, janela, outro, dim, hoje=(2026, 11)):
    """A mesma conta em laços simples: distância, dez vizinhos e erro contra a mediana dos outros anos.

    `outro` é o fator que acompanha a ENA: peso, meses de atraso e a função que dá a diferença ao quadrado entre dois anos no mês.
    """
    ate, vizinhos = lambda a, m: 12 * a + m, 10
    atras = lambda a, m, k: divmod(12 * a + m - 1 - k, 12)
    anos = range(1970, hoje[0] + 1)
    fatores = [(0.25, 0, em_desvios({(a, m): 100 * v / MLT[d] for (q, a, m), v in ena.items() if q == d}, hoje[0])) for d in DIMS] + [outro]

    def distancia(a, b, mes):
        soma = peso = previsto = 0
        for w, atrasado, z2 in fatores:
            for i in range(janela):
                (aa, m), (ab, _) = atras(a, mes, atrasado + i), atras(b, mes, atrasado + i)
                previsto += w * (z2(aa, aa, m + 1) is not None)
                if (v := z2(aa, ab, m + 1)) is not None:
                    soma, peso = soma + w * v, peso + w
        return (soma / peso) ** 0.5 if peso and peso / previsto >= 0.6 else None

    def seguinte(a, mes):
        fim = [divmod(12 * a + mes - 1 + k, 12) for k in (1, 2, 3)]
        ds = DIMS if dim == "SIN" else (dim,)
        if any((d, x, m + 1) not in ena for d in ds for x, m in fim):
            return None
        return 100 * sum(ena[d, x, m + 1] for d in ds for x, m in fim) / (3 * sum(MLT[d] for d in ds))

    e1 = e2 = casos = 0
    for mes in range(1, 13):
        for a in anos:
            y = seguinte(a, mes)
            if y is None or ate(a, mes) > ate(*hoje):
                continue
            outros = [(dist, b, v) for b in anos if b != a and (v := seguinte(b, mes)) is not None and (dist := distancia(a, b, mes)) is not None]
            if len(outros) < 2 * vizinhos:
                continue
            e1 += abs(statistics.median(v for *_, v in sorted(outros)[:vizinhos]) - y)
            e2 += abs(statistics.median(v for *_, v in outros) - y)
            casos += 1
    return e1 / casos, e2 / casos, casos, lambda b: distancia(hoje[0], b, hoje[1])


@pytest.mark.parametrize("janela, dim", [(2, "SIN"), (3, "S")])
def test_prova_bate_com_a_conta_passo_a_passo(longa, janela, dim):
    ena, indice = longa
    r = similaridade.calcular(janela)  # sem o monitor, o RONI fica no lugar do padrão do mar
    assert r["referencia"] == "2026-11-30" and r["pesos"] == {"ena.longa": 1, "ear.subsistema": 0, "clima.roni": 0.5}
    confere(r, dim, *passo_a_passo(ena, janela, (0.5, 2, em_desvios(indice, 2026)), dim))


def test_padrao_do_mar_bate_com_a_conta_passo_a_passo(longa):
    ena, _ = longa
    m = MonitorFalso()
    m.mar += 0.03 * (np.arange(len(m.meses)) / 12)[:, None]  # o oceano esquenta 0,3 grau por década: não pode aproximar os anos recentes entre si
    m.mar = np.round(np.clip(m.mar, -6.3, 6.3) / 0.05) * 0.05
    m.guardar()
    r = similaridade.calcular(2)
    assert r["pesos"] == {"ena.longa": 1, "ear.subsistema": 0, "clima.roni": 0, "mar.padrao": 0.5}
    mar = next(f for f in r["fatores"] if f["serie"] == "mar.padrao")
    assert (mar["curto"], mar["de"], mar["ate"], mar["velho"]) == ("Padrão do mar", "2026-10", "2026-11", False)
    confere(r, "SIN", *passo_a_passo(ena, 2, (0.5, 0, mapas_diferentes(m, 2026)), "SIN"))


def confere(r, dim, erro, todos, casos, distancia):
    p = r["prova"][dim]
    assert (p["erro"], p["erro_todos"], p["casos"]) == (pytest.approx(erro, abs=0.001), pytest.approx(todos, abs=0.001), casos)
    assert p["ganho"] == pytest.approx(100 * (1 - erro / todos), abs=0.001) and p["de"] < p["ganho"] < p["ate"]
    for a in r["anos"]:
        assert a["distancia"] == pytest.approx(distancia(a["ano"]), abs=0.0001)
    assert len(r["anos"]) == 56 and [a["ano"] for a in r["anos"]] == sorted((a["ano"] for a in r["anos"]), key=distancia)


def test_prova_separa_o_que_ajuda_do_que_nao_ajuda(longa):
    """A ENA do teste tem memória; o índice é sorteio. A prova tem de mostrar as duas coisas."""
    provas = similaridade.calcular()["provas"]
    assert provas["hidrologia"]["SIN"]["de"] > 0 and provas["clima"]["SIN"]["de"] < 0
    assert provas["hidrologia"]["SIN"]["ganho"] > provas["hidrologia-e-clima"]["SIN"]["ganho"] > provas["clima"]["SIN"]["ganho"]


def test_referencia_no_passado_nao_ve_o_que_veio_depois(longa):
    ena, _ = longa
    r = similaridade.calcular(2, ref=date(2016, 5, 31))
    assert r["janela"] == ["2016-04", "2016-05"] and max(a["ano"] for a in r["anos"]) == 2015
    assert [f["ate"] for f in r["fatores"] if f["serie"] == "clima.roni"] == ["2016-05"]


# ---- chuva depois dos anos similares

def test_chuva_dos_tres_meses_seguintes(longa):
    rng = np.random.default_rng(3)
    chuva_historica(lambda mes: rng.integers(40, 400))
    for m in range(1, 12):
        guardar_mes(f"2026-{m:02d}", float(rng.integers(40, 400)))
    assert chuva_mensal.derivar() == {}
    series.construir()
    r = similaridade.calcular(3)["chuva"]
    assert [b["id"] for b in r["bacias"]] == list(grades.BACIAS) and "2025" in r["anos"] and "2026" not in r["anos"]
    t = series.ler("chuva.bacia", "JACUI")
    for ano in (1997, 2015, 2025):  # referência em novembro: dezembro a fevereiro do ano seguinte
        tri = t[f"{ano}-12":f"{ano + 1}-02"]
        assert len(tri) == 3 and r["anos"][str(ano)][list(grades.BACIAS).index("JACUI")] == pytest.approx(100 * tri["mm"].sum() / tri["normal"].sum(), abs=0.06)


def test_sem_a_chuva_o_resto_segue(longa):
    r = similaridade.calcular(3)
    assert r["chuva"]["anos"] == {} and len(r["anos"]) == 56
