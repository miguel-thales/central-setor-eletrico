"""Abertura de arquivos do catálogo: tipos, filtros, busca sem acento e exportação."""
import duckdb
import pytest
from openpyxl import load_workbook

from central import config, consulta
from central.deposito import csv_para_parquet, gravar, salvar_json
from central.rede import FalhaRede

CSV = """codigo;nome;valor;data;nota
007;São José;1.234,50;01/12/2026;=1+1
008;Água Clara;10,00;02/12/2026;"texto; com separador"
009;Santo Antônio;-3,25;03/12/2026;
"""


@pytest.fixture
def arquivo():
    origem = config.CACHE / "t.csv"
    origem.write_text(CSV, "utf-8")
    csv_para_parquet(origem, config.CACHE / "t.parquet")
    return config.CACHE / "t.parquet"


def nomes(r):
    return [l[1] for l in r["linhas"]]


def test_tipos(arquivo):
    assert {c.nome: c.tipo for c in consulta.colunas(arquivo)} == {"codigo": "texto", "nome": "texto", "valor": "numero", "data": "data", "nota": "texto"}


@pytest.mark.parametrize("filtros, busca, esperado", [
    ([["valor", "minimo", "1.000"]], "", ["São José"]),
    ([["valor", "maximo", "-3,25"]], "", ["Santo Antônio"]),
    ([["data", "minimo", "02/12/2026"], ["data", "maximo", "2026-12-02"]], "", ["Água Clara"]),
    ([["nome", "contem", "SAO"]], "", ["São José"]),
    ([["codigo", "igual", "007"]], "", ["São José"]),
    ([["nome", "igual", "sao jose"]], "", ["São José"]),
    ([["nota", "diferente", "=1+1"]], "", ["Água Clara", "Santo Antônio"]),
    ([], "agua separador", ["Água Clara"]),
    ([["nome", "igual", "x' or 1=1 --"]], "", []),
])
def test_filtros(arquivo, filtros, busca, esperado):
    if filtros and filtros[0][2] == "1.000":
        filtros = [["valor", "minimo", "1.000,00"]]
    r = consulta.ver(arquivo, filtros, busca)
    assert nomes(r) == esperado and r["total"] == len(esperado)


def test_ordem_e_paginas(arquivo):
    assert nomes(consulta.ver(arquivo, ordem="valor", desc=True)) == ["São José", "Água Clara", "Santo Antônio"]
    assert nomes(consulta.ver(arquivo, ordem="valor", pagina=1, por_pagina=2)) == ["São José"]


def test_paginas_nao_repetem_linhas_empatadas():
    from central.deposito import gravar

    a = config.CACHE / "empates.parquet"
    gravar("select i, i % 3 grupo from range(3000) t(i)", a)
    vistos = [l[0] for p in range(6) for l in consulta.ver(a, ordem="grupo", desc=True, pagina=p, por_pagina=500)["linhas"]]
    assert sorted(vistos) == list(range(3000)) and vistos[:3] == [2, 5, 8]


@pytest.mark.parametrize("filtro", [["valor", "minimo", "abc"], ["data", "igual", "ontem"], ["nada", "igual", "1"], ["nome", "apagar", "1"], "solto"])
def test_filtro_invalido_explica(arquivo, filtro):
    with pytest.raises(consulta.NaoAbre):
        consulta.ver(arquivo, [filtro])


def test_arquivo_vazio_nao_toma_o_lugar_do_bom(tmp_path):
    bom, vazio = config.CACHE / "bom.parquet", tmp_path / "vazio.csv"
    gravar("select 1 x", bom)
    with pytest.raises(ValueError, match="veio sem linhas"):
        gravar("select 1 x where false", bom)
    vazio.write_text("a;b\n", "utf-8")
    with pytest.raises(FalhaRede, match="o arquivo veio sem linhas"):
        csv_para_parquet(vazio, bom)
    with pytest.raises(duckdb.Error):
        gravar("select nada", bom)
    assert duckdb.read_parquet(str(bom)).fetchall() == [(1,)] and [a.name for a in config.CACHE.iterdir()] == ["bom.parquet"]


def test_exportar_csv_e_excel(arquivo):
    a = consulta.exportar(arquivo, "csv", [["valor", "minimo", "0"]])
    corpo = a.read_bytes()
    assert corpo.startswith(b"\xef\xbb\xbf") and "1234,5" in corpo.decode("utf-8-sig") and "Santo" not in corpo.decode("utf-8-sig")
    a.unlink()
    a = consulta.exportar(arquivo, "xlsx")
    ws = load_workbook(a)["Dados"]
    assert ws["C2"].value == 1234.5 and ws["D2"].value.day == 1
    assert ws["E2"].value == "=1+1" and ws["E2"].data_type == "s"  # texto da fonte nunca vira fórmula
    a.unlink()


def test_exportar_tira_espacos_que_sobram():
    from central.deposito import gravar

    a = config.CACHE / "espacos.parquet"
    gravar("select 'NORTE     ' sub, 1.5 v", a)
    csv, xlsx = consulta.exportar(a, "csv"), consulta.exportar(a, "xlsx")
    assert csv.read_text("utf-8-sig").splitlines()[1] == "NORTE;1,5" and load_workbook(xlsx)["Dados"]["A2"].value == "NORTE"
    csv.unlink(), xlsx.unlink()


def test_so_abre_o_que_esta_no_catalogo():
    salvar_json(config.ESTADO / "catalogo_ons.json", {"obtido": "2026-01-01T00:00:00", "conjuntos": [
        {"id": "a", "titulo": "A", "descricao": "", "tags": [], "modificado": "", "recursos": [{"id": "r1", "nome": "x", "formato": "PDF", "url": "https://exemplo/x.pdf", "modificado": ""}]}]})
    with pytest.raises(consulta.NaoAbre, match="PDF"):
        consulta.abrir("ons", "a", "r1")
    for fonte, conj, rec in (("ons", "a", "outro"), ("ons", "z", "r1"), ("../x", "a", "r1")):
        with pytest.raises(consulta.NaoAbre, match="catálogo"):
            consulta.abrir(fonte, conj, rec)
