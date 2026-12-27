"""Pasta externos/: planilhas próprias viram séries, e erro de digitação aparece com a linha."""
import json
import shutil

import pytest

from central import atualizacao, config, externos, series


def criar(nome, texto, meta=None):
    (config.EXTERNOS / f"{nome}.csv").write_text(texto, "utf-8")
    if meta is not None:
        (config.EXTERNOS / f"{nome}.json").write_text(meta if isinstance(meta, str) else json.dumps(meta), "utf-8")


def test_numeros_datas_e_locais():
    criar("Chuva Bacias", "data;local;valor\n2026-12-01;Grande;1.234,5\n01/12/2026;Paranaíba;12.4\n2026-12-02;Grande;\n2026-12-03;Grande;2\n2026-12-03;Grande;4\n")
    assert externos.importar() == {}
    s = series.ler("ext.chuva_bacias", "Grande")["valor"]
    assert s.iloc[0] == 1234.5 and s.isna().iloc[1] and s.iloc[2] == 3
    assert series.ler("ext.chuva_bacias", "Paranaíba")["valor"].tolist() == [12.4]


def test_sem_local_e_varias_colunas():
    criar("indices", "data,aao,mjo\n2026-01,0.5,1\n2026-02,-0.2,2\n", {"frequencia": "mensal", "fator": "aao", "campos": {"aao": {"nome": "Antártica"}}})
    assert externos.importar() == {}
    d = next(x for x in series.descrever() if x["id"] == "ext.indices")
    assert (d["dims"], d["frequencia"], d["fator"], list(d["campos"]), d["campos"]["aao"]["nome"]) == (["Único"], "M", "aao", ["aao", "mjo"], "Antártica")


@pytest.mark.parametrize("texto, meta, trecho", [
    ("data;valor\n2026-13-01;1\n", None, "2026-13-01"),
    ("data;valor\n2026-12-01;doze\n", None, "doze"),
    ("dia;valor\n2026-12-01;1\n", None, "data"),
    ("data;local\n2026-12-01;x\n", None, "coluna de valor"),
    ("data;valor\n2026-12-01;1\n", '{\n "nome": "x",\n}', "linha 3"),
])
def test_erros_em_portugues(texto, meta, trecho):
    criar("ruim", texto, meta)
    criar("boa", "data;valor\n2026-12-01;1\n")
    atualizacao.montar()
    erros = atualizacao.situacao()["erros"]
    assert trecho in erros["externos/ruim.csv"]
    assert "ext.boa" in {s["id"] for s in series.descrever()}  # uma planilha ruim não derruba as outras


def test_modelo_que_vai_no_projeto():
    for ext in ("csv", "json"):
        shutil.copy(config.RAIZ / "externos" / f"_modelo.{ext}", config.EXTERNOS / f"chuva.{ext}")
        shutil.copy(config.RAIZ / "externos" / f"_modelo.{ext}", config.EXTERNOS / f"_modelo.{ext}")
    assert externos.importar() == {}
    ids = {d["id"]: d for d in series.descrever()}
    assert list(ids) == ["ext.chuva"]
    assert ids["ext.chuva"]["grupo"] == "Meteorologia" and ids["ext.chuva"]["campos"]["valor"]["agrega"] == "soma"
    assert series.ler("ext.chuva", "Paranaíba")["valor"].tolist() == [8.1, 3.7]


def test_arquivo_apagado_some_da_central():
    criar("boa", "data;valor\n2026-12-01;1\n")
    externos.importar()
    (config.EXTERNOS / "boa.csv").unlink()
    series._descrever.cache_clear()
    assert series.descrever() == []
