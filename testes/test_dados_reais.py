"""Conferência dos dados já baixados em dados/. Só lê; sem dados, os testes são pulados."""
import json
from collections import defaultdict
from pathlib import Path

import duckdb
import numpy as np
import pytest

from central import cascatas, config, grades, relevo
from central.series import SERIES, fatia

PASTA = Path(__file__).resolve().parent.parent / "dados" / "series"


def sql(texto, *nomes):
    faltam = [n for n in nomes if not (PASTA / f"{n}.parquet").exists()]
    if faltam:
        pytest.skip(f"sem dados de {', '.join(faltam)}")
    c = duckdb.connect()
    return c.execute(texto.format(*(f"'{(PASTA / f'{n}.parquet').as_posix()}'" for n in nomes))).fetchall()


@pytest.mark.parametrize("id", [s.id for s in SERIES])
def test_sem_repeticao_e_sem_nomes_que_se_confundem(id):
    assert sql("select data, dim from {0} group by all having count(*) > 1 limit 5", id) == []
    nomes = defaultdict(set)
    for (d,) in sql("select distinct dim from {0}", id):
        nomes[fatia(d)].add(d)
    assert [v for v in nomes.values() if len(v) > 1] == []


def test_sin_e_a_soma_dos_subsistemas():
    assert sql("""select data from {0} group by data having count(*) = 5 and
                  abs(sum(mwmes) filter (dim = 'SIN') - sum(mwmes) filter (dim <> 'SIN')) > 1 limit 5""", "ear.subsistema") == []
    assert sql("""select data from {0} group by data having count(*) = 5 and
                  abs(max(pct) filter (dim = 'SIN') - 100 * sum(mwmed) filter (dim <> 'SIN') / sum(mlt) filter (dim <> 'SIN')) > 0.01 limit 5""", "ena.subsistema") == []


def test_usinas_somam_o_submercado():
    """A ENA por bacia e usina fecha com a do submercado. No SE/CO, o ONS não abre por usina uma parte pequena da bacia do Teles Pires."""
    usinas = PASTA.parent / "bruto" / "ena_usina"
    if not any(usinas.glob("*.parquet")):
        pytest.skip("sem dados de ENA por usina")
    r = sql(f"""with u as (select cast(ena_data as date) data, trim(id_subsistema) dim, trim(nom_reservatorio) usina, avg(ena_bruta_res_mwmed) v from read_parquet('{usinas.as_posix()}/*.parquet', union_by_name = true) group by all),
                     soma as (select data, dim, sum(v) v from u group by all)
                select dim, max(abs(s.v - e.mwmed)), max(e.mwmed - s.v), sum(s.v) / sum(e.mwmed) from soma s join {{0}} e using (data, dim) where data >= date '2000-10-01' group by 1""", "ena.subsistema")
    assert len(r) == 4 and all(maior < 1 for dim, maior, _, _ in r if dim != "SE")
    assert all(0 <= falta < 400 and parte > .995 for dim, _, falta, parte in r if dim == "SE")


def test_reservatorios_somam_o_subsistema():
    """A EAR máxima dos reservatórios fecha com a do subsistema, e a parte de cada um é a contribuição que o ONS publica."""
    usinas = PASTA.parent / "bruto" / "ear_usina"
    if not any(usinas.glob("*.parquet")):
        pytest.skip("sem dados de EAR por reservatório")
    r = sql(f"""with t as (select *, cast(ear_data as date) data from read_parquet('{usinas.as_posix()}/*.parquet', union_by_name = true)),
                     p as (select data, trim(id_subsistema) dim, earmax_reservatorio_subsistema_proprio_mwmes m, val_contribearmaxsubsistema c from t union all
                           select data, trim(id_subsistema_jusante), earmax_reservatorio_subsistema_jusante_mwmes, val_contribearmaxsubsistemajusante from t),
                     s as (select *, sum(m) over (partition by data, dim) total from p where m > 0)
                select dim, max(abs(total - e.maximo)), max(abs(m / total - c)) from s join {{0}} e using (data, dim) group by 1""", "ear.subsistema")
    assert len(r) == 4 and all(soma < 1 and parte < 1e-4 for _, soma, parte in r)


def test_ena_longa_continua_a_publicada():
    assert sql("""select count(*) from {0} l full join (select data, dim, mwmed from {1} where mwmed is not null and mlt > 0) p using (data, dim)
                  where data >= date '2000-01-01' and abs(coalesce(l.mwmed, 0) - coalesce(p.mwmed, 0)) > 0.01""", "ena.longa", "ena.subsistema") == [(0,)]
    # Sem dia faltando na parte estimada, que começa em 1970.
    assert sql("select dim, count(*), min(data)::varchar from {0} where data < date '2000-01-01' group by 1 order by 1", "ena.longa") == [
        (d, 10957, "1970-01-01") for d in ("N", "NE", "S", "SE", "SIN")]


def test_chuva_diaria_plausivel():
    assert sql("select data from {0} group by data having count(*) <> 13 or min(mm) < 0 or max(mm) > 150 or min(media) <= 0 limit 5", "chuva.gefs") == []
    assert sql("select data, dim from {0} where mm < 0 or mm > 150 limit 5", "chuva.observada") == []


def test_temperatura_plausivel():
    faixa = "dim in ('SIN', 'SE', 'S', 'NE', 'N')"
    assert sql(f"select data, dim from {{0}} where {faixa} and not (min < media and media < max and min > 0 and max < 42) limit 5", "temperatura.medida") == []
    # Previsto e medido na mesma escala: na virada entre um e outro, o subsistema não salta mais do que o tempo muda.
    m = sql(f"select dim, avg(media) from {{0}} where {faixa} and data > (select max(data) from {{0}}) - 7 group by 1", "temperatura.medida")
    p = dict(sql(f"select dim, avg(gefs_media) from {{0}} where {faixa} group by 1", "temperatura.prevista"))
    assert len(m) == 5 and all(abs(v - p[d]) < 7 for d, v in m)
    # O verão é mais quente do que o inverno no Sul e quase igual no Norte.
    r = dict(sql("select dim, avg(media) filter (month(data) in (1, 2)) - avg(media) filter (month(data) in (6, 7)) from {0} group by 1", "temperatura.medida"))
    assert r["S"] > 6 > r["SE"] > 1 and abs(r["N"]) < 2


def test_temperatura_anda_com_a_carga():
    """No SE/CO, dia útil mais quente tem mais carga: se os pesos ou as datas se embaralharem, isto some."""
    r = sql("""select corr(t.media, c.mwmed) from {0} t join {1} c using (data, dim) where dim = 'SE' and dayofweek(data) between 1 and 5
               and data > (select max(data) from {1}) - 365""", "temperatura.medida", "carga.diaria")[0][0]
    assert r > 0.7


def test_indices_climaticos_plausiveis():
    assert sql("select data, anomalia from {0} where abs(anomalia) > 3.5 limit 5", "clima.roni") == []
    # RONI é o ONI menos o aquecimento dos trópicos: andam juntos, e a diferença cresce com os anos.
    r = sql("select corr(a.anomalia, b.anomalia), avg(b.anomalia - a.anomalia) filter (year(data) >= 2015) from {0} a join {1} b using (data)", "clima.roni", "clima.oni")[0]
    assert r[0] > 0.9 and 0.1 < r[1] < 1
    assert sql("select data from {0} group by data having count(*) <> 4 limit 5", "clima.nino_semanal") == []
    assert sql("select data from {0} where dim = 'Niño 3.4' and dayname(data) <> 'Wednesday' limit 5", "clima.nino_semanal") == []


def test_indices_do_monitor_concordam_com_os_da_noaa():
    # O mesmo mar em duas análises: ERSST desde 1950 e OISST, de satélite, desde 1981.
    r = sql("select dim, corr(a.relativa, b.relativa), abs(avg(a.relativa - b.relativa)) from {0} a join {1} b using (data, dim) group by 1", "clima.nino_longo", "clima.nino")
    assert len(r) == 4 and all(c > 0.95 and dif < 0.1 for _, c, dif in r)
    assert sql("select corr(a.indice, b.anomalia) from {0} a join {1} b using (data) where a.dim = 'MEI'", "clima.padroes", "clima.roni")[0][0] > 0.85
    # Os dois dipolos do Atlântico Sul, um do monitor e um da UNIFEI, têm o mesmo sinal: nordeste menos sudoeste.
    assert sql("select corr(a.anomalia, b.anomalia) from {0} a join {1} b using (data) where a.dim like '%(SAODI)' and b.dim like '%(SASDI)'", "clima.mar", "clima.atlantico_sul")[0][0] > 0.5


def test_chuva_por_bacia_fecha_com_a_media_e_acompanha_a_ena():
    r = sql("""select dim, sum(mm) / sum(normal) tudo, sum(mm) filter (year(data) between 1991 and 2020) / sum(normal) filter (year(data) between 1991 and 2020) media, min(mm),
                      count(*) - datediff('month', min(data), max(data)) - 1 from {0} group by 1""", "chuva.bacia")
    assert len(r) == 13 and all(abs(media - 1) < 0.002 and 0.9 < tudo < 1.1 and menor >= 0 and faltam == 0 for _, tudo, media, menor, faltam in r)
    r = sql("""with e as (select date_trunc('month', data) data, dim, 100 * sum(mwmed) / sum(mlt) pct from {1} group by all)
               select dim, corr(e.pct, c.mm / c.normal) from e join {0} c using (data, dim) where month(data) <= 3 group by 1""", "chuva.bacia", "ena.bacia")
    assert len(r) == 13 and all(c > 0.1 for _, c in r)


def test_previsoes_plausiveis():
    assert sql("select * from {0} where normal >= 30 and (least(nmme_pct, europeus_pct) < 10 or greatest(nmme_pct, europeus_pct) > 300) limit 5", "chuva.prevista") == []
    assert sql("select * from {0} where abs(relativa) > 5 or abs(anomalia) > 6 limit 5", "clima.nino_previsto") == []


def test_faixas_plausiveis():
    # O Norte passa de 100% na própria fonte: chegou a 112,5% entre 2005 e 2023.
    assert sql("select data, dim, pct from {0} where pct not between 0 and 115 limit 5", "ear.subsistema") == []
    assert sql("select data, dim, mwmed from {0} where mwmed <= 0 limit 5", "carga.diaria") == []


def test_balanco_fecha():
    """Geração menos intercâmbio (positivo é exportação) dá a carga. Dia incompleto na fonte é exceção, e a central avisa."""
    total, abertos = sql("""select count(*), count(*) filter (abs(hidraulica + termica + eolica + solar - intercambio - carga) > 0.02 * carga)
                            from {0} where dim = 'SIN' and data > (select max(data) from {0}) - 730""", "balanco.diario")[0]
    assert abertos / total < 0.02


def test_intercambio_do_norte_bate_com_o_balanco():
    r = sql("""select median(abs(b.intercambio - i.v)) from (select data, sum(verificado) v from {0} where dim in ('N-NE', 'N-SE') group by 1) i
               join {1} b on b.data = i.data and b.dim = 'N' where i.data > (select max(data) from {0}) - 365""", "intercambio.diario", "balanco.diario")
    assert r[0][0] < 50


def bruto(texto, *chaves):
    """O mesmo, dos arquivos como vieram da fonte."""
    pastas = [PASTA.parent / "bruto" / c for c in chaves]
    if faltam := [p.name for p in pastas if not any(p.glob("*.parquet"))]:
        pytest.skip(f"sem dados de {', '.join(faltam)}")
    return duckdb.connect().execute(texto.format(*(f"read_parquet({[a.as_posix() for a in sorted(p.glob('*.parquet'))[-2:]]}, union_by_name = true)" for p in pastas))).fetchall()


def test_vazao_por_hora_bate_com_a_do_dia():
    """O arquivo por hora não passa pela conferência do ONS. Somado por dia, sem as leituras copiadas, ele dá as vazões do arquivo diário."""
    r = bruto("""with h as (select cast(din_instante - interval 1 hour as date) dia, trim(id_reservatorio) id, avg(try_cast(val_vazaodefluente as double)) v, avg(try_cast(val_vazaovertida as double)) w from {0} group by all having count(*) = 24),
                      d as (select cast(din_instante as date) dia, trim(id_reservatorio) id, try_cast(val_vazaodefluente as double) v, try_cast(val_vazaovertida as double) w from {1})
                 select median(sv), median(sw), count(*) from (select dia, sum(abs(h.v - d.v)) / sum(d.v) sv, sum(abs(h.w - d.w)) / sum(d.w) sw from h join d using (dia, id) where d.v > 0 group by 1)""", "hidro_hora", "hidro")
    assert r[0][2] >= 5 and r[0][0] < 0.05 and r[0][1] < 0.10


def test_toda_usina_do_ons_esta_em_um_diagrama():
    """Usina nova precisa entrar em referencias/cascata.csv; até lá, a página dos diagramas avisa que ela ficou de fora."""
    tabela = {l["id"] for l in cascatas.tabela()}
    informa = {i: t for i, t in bruto("select distinct trim(id_reservatorio), trim(tip_reservatorio) from {0} where din_instante >= (select max(din_instante) from {0}) - interval 7 day and try_cast(val_vazaodefluente as double) > 0", "hidro")}
    assert not {i for i, t in informa.items() if t in ("RCU", "FIO")} - tabela
    assert len(tabela & set(informa)) > 150


def test_usina_fica_dentro_do_contorno_da_bacia_dela(monkeypatch):
    """A bacia vem do cadastro do ONS, e o contorno, do IBGE. Só duas ficam do lado de fora, por um ou dois quilômetros: Itaipu, no rio da fronteira, e Henry Borden, no pé da serra, com água desviada do Tietê."""
    bruto("select 1 from {0} limit 1", "hidro"), bruto("select 1 from {0} limit 1", "reservatorios")
    monkeypatch.setattr(config, "BRUTO", PASTA.parent / "bruto")  # as duas contas daqui só leem
    d = json.loads((relevo.SAIDA / "bacias.json").read_text("utf-8"))
    arcos = [np.cumsum(np.array(a).reshape(-1, 2), axis=0) / 1000 for a in d["arcos"]]
    aneis = {b["id"]: [np.vstack([(arcos[n] if n >= 0 else arcos[~n][::-1])[1:] for n in v]).ravel().tolist() for v in b["voltas"]] for b in d["bacias"]}
    bacias, onde = cascatas._bacias(), cascatas.cadastro()
    com = [(l["nome"], fatia(bacias[l["id"]]), onde[l["id"]]) for l in cascatas.tabela() if l["id"] in bacias and l["id"] in onde and fatia(bacias[l["id"]]) in aneis and onde[l["id"]]["lat"] is not None]
    fora = {nome for nome, b, u in com if sum(int(grades._dentro(np.array([u["lon"]]), np.array([u["lat"]]), a)[0]) for a in aneis[b]) % 2 == 0}
    assert fora <= {"Itaipu", "Henry Borden"} and len(com) > 100
