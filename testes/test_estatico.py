"""Cópia de leitura e site: não apagam pasta alheia, não levam dado interno nem detalhe da rede, e trazem prontas as consultas da ANEEL."""
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from central import atualizacao, config, ena_diaria, estatico, externos, regulatorio
from central.deposito import salvar_json
from central.fontes import campos as fonte_campos, chuva, temperatura, vento as fonte_vento
from central.fontes.modelos import salvar
from central.rede import registrar_pausa


@pytest.fixture
def poucas(monkeypatch):
    monkeypatch.setattr(estatico, "rotas", lambda: {"situacao": estatico._situacao, "serie/a/b": lambda: {"x": [1, float("nan")]}})


def falta():
    raise FileNotFoundError("Ainda sem dados: RONI (NOAA).")


def test_grava_e_regrava(tmp_path, poucas):
    alvo = tmp_path / "copia"
    estatico.exportar(str(alvo), lambda m: None)
    (alvo / "dados" / "sobra.json").write_text("{}")
    (alvo / "mapa" / "velho.webp").write_bytes(b"")
    estatico.exportar(str(alvo), lambda m: None)
    assert sorted(a.name for a in (alvo / "mapa").iterdir()) == ["altura.webp", "bacias.json", "linhas.json", "perto", "relevo.webp", "satelite.webp"]  # a base do mapa 3D vai junto
    assert len(list((alvo / "mapa" / "perto").iterdir())) == len(list((estatico.WEB / "mapa" / "perto").iterdir())) > 200
    assert 'data-modo="estatico"' in (alvo / "index.html").read_text("utf-8") and (alvo / "js" / "paginas" / "mesa.js").exists()
    assert not (alvo / "dados" / "sobra.json").exists()
    assert json.loads((alvo / "dados" / "serie" / "a" / "b.json").read_text()) == {"x": [1, None]}
    licencas = (alvo / "dados" / "LICENCAS.txt").read_text("utf-8")
    assert "opendatacommons.org/licenses/odbl" in licencas and "© ESA WorldCover project 2021" in licencas and "INPE/CPTEC" in licencas
    assert "pronto/campos_*" in licencas and "www.ecmwf.int" in licencas


def test_leva_pronta_a_temperatura_do_ecmwf(tmp_path, poucas):
    """A versão local baixa daqui o que custa 800 MB para calcular."""
    for dia in range(20, 27):
        salvar(temperatura.pasta("ecmwf"), date(2026, 12, dia), max=np.zeros(1))
    estatico.exportar(str(tmp_path / "copia"), lambda m: None)
    prontas = sorted(a.name for a in (tmp_path / "copia/dados/pronto/temperatura_ecmwf").iterdir())
    assert prontas == [f"2026-12-{d}.npz" for d in (23, 24, 25, 26)]


def test_leva_prontas_as_somas_da_chuva_do_ecmwf(tmp_path, poucas):
    """E o que custa 54 MB por período, que Chuva observada compara com o que caiu."""
    for dia in (1, 8):
        salvar(chuva.pasta("ecmwf_somas"), date(2027, 1, dia), dias7=np.zeros(3))
    estatico.exportar(str(tmp_path / "copia"), lambda m: None)
    prontas = sorted((tmp_path / "copia/dados/pronto/chuva_ecmwf").iterdir())
    assert [a.name for a in prontas] == ["2027-01-01.npz", "2027-01-08.npz"] and prontas[0].read_bytes() == (chuva.pasta("ecmwf_somas") / "2027-01-01.npz").read_bytes()


def test_leva_pronto_o_vento(tmp_path, poucas):
    """A versão local não lê GRIB2: pega daqui as rodadas de vento. O modelo que falta não segura a cópia."""
    a = fonte_vento.arquivo("gefs")
    a.parent.mkdir(parents=True, exist_ok=True)
    a.write_bytes(b"rodadas")
    estatico.exportar(str(tmp_path / "copia"), lambda m: None)
    assert [(x.name, x.read_bytes()) for x in (tmp_path / "copia/dados/pronto").iterdir()] == [("vento_gefs.npz", b"rodadas")]


def test_leva_prontas_as_versoes_da_ena(tmp_path, poucas):
    """O que o arquivo do ONS dizia antes de ser regravado: a máquina que ficou desligada só tem aqui onde ler. Vão os últimos 40 dias."""
    def versao(quando):
        return pd.DataFrame({"gravado": pd.Timestamp(quando), "dia": pd.Timestamp(quando).normalize(), "GRANDE": [500.0]}).set_index(["gravado", "dia"])
    ena_diaria._gravar_csv(pd.concat([versao("2026-11-01 12:00"), versao("2027-01-01 19:01")]), ena_diaria.ARQUIVO / "2026-11.csv")
    ena_diaria._gravar_csv(versao("2027-01-02 12:02"), ena_diaria._aberto())
    estatico.exportar(str(tmp_path / "copia"), lambda m: None)
    assert (tmp_path / "copia/dados/pronto/ena_versoes.csv").read_text("utf-8") == "gravado;dia;GRANDE\n2027-01-01T19:01;2027-01-01;500.0\n2027-01-02T12:02;2027-01-02;500.0\n"


def test_leva_prontos_os_campos_da_rodada_mais_nova(tmp_path, poucas):
    """O recorte de 5 MB que poupa às outras máquinas os 300 MB do ECMWF. Só a rodada mais nova, que é a que a página mostra."""
    for dia in (1, 2):
        salvar(fonte_campos.pasta("ecmwf"), date(2027, 1, dia), campos=np.zeros(3))
    estatico.exportar(str(tmp_path / "copia"), lambda m: None)
    prontas = list((tmp_path / "copia/dados/pronto").rglob("*.npz"))
    assert [a.relative_to(tmp_path / "copia/dados/pronto").as_posix() for a in prontas] == ["campos_ecmwf/2027-01-02.npz"]
    assert prontas[0].read_bytes() == (fonte_campos.pasta("ecmwf") / "2027-01-02.npz").read_bytes()


def test_parte_sem_dados_fica_fora_sem_derrubar_a_copia(tmp_path, monkeypatch):
    avisos = []
    monkeypatch.setattr(estatico, "rotas", lambda: {"situacao": estatico._situacao, "clima": falta, "resumo": lambda: {"a": 1}})
    estatico.exportar(str(tmp_path / "copia"), avisos.append)
    assert (tmp_path / "copia/dados/resumo.json").exists() and not (tmp_path / "copia/dados/clima.json").exists()
    assert avisos[0] == "Fora da cópia: clima. Ainda sem dados: RONI (NOAA)."
    assert json.loads((tmp_path / "copia/dados/situacao.json").read_text("utf-8"))["fora"] == ["clima"]


@pytest.mark.parametrize("erro", [KeyError("meses"), TypeError("mês sem limite"), ZeroDivisionError("sem horas"), RuntimeError("conta")])
def test_conta_que_quebra_tambem_fica_fora(tmp_path, monkeypatch, capsys, erro):
    """Um defeito em uma página não segura o site: ela sai desta vez, o erro inteiro vai para o registro da rotina e o vigia avisa pela lista."""
    def quebra():
        raise erro

    monkeypatch.setattr(estatico, "rotas", lambda: {"situacao": estatico._situacao, "gsf": quebra, "resumo": lambda: {"a": 1}})
    estatico.exportar(str(tmp_path / "copia"), lambda m: None)
    assert json.loads((tmp_path / "copia/dados/situacao.json").read_text("utf-8"))["fora"] == ["gsf"] and (tmp_path / "copia/dados/resumo.json").exists()
    assert f"{type(erro).__name__}: " in capsys.readouterr().err


@pytest.mark.parametrize("parte", ["situacao", "resumo", "series"])
def test_sem_o_essencial_a_copia_nao_sai(tmp_path, monkeypatch, parte):
    monkeypatch.setattr(estatico, "rotas", lambda: {"situacao": estatico._situacao, "resumo": dict, "series": list} | {parte: falta})
    with pytest.raises(FileNotFoundError):
        estatico.exportar(str(tmp_path / "copia"), lambda m: None)


def test_nao_mexe_em_pasta_de_outro_uso(tmp_path, poucas):
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "meu.js").write_text("importante")
    for pasta in (tmp_path, config.RAIZ, config.RAIZ / "web"):
        with pytest.raises(SystemExit):
            estatico.exportar(str(pasta), lambda m: None)
    assert (tmp_path / "js" / "meu.js").read_text() == "importante"


def test_nao_leva_bloqueio_nem_dado_interno():
    registrar_pausa("ccee", 403, "Error code: 0.segredo IP 203.0.113.7", 12)
    (config.EXTERNOS / "carteira.csv").write_text("data;valor\n2026-12-01;1\n2026-13-01;1\n", "utf-8")
    (config.EXTERNOS / "posicao.csv").write_text("data;valor\n2026-12-01;1\n", "utf-8")
    externos.importar()
    atualizacao.montar()
    assert "externos/carteira.csv" in atualizacao.situacao()["erros"]
    salvar_json(config.ESTADO / "situacao.json", {"fontes": {"ons": {"falhas": [["carga/2026.parquet", "OSError: C:/Users/fulano/dados"]], "bloqueio": None}},
                                                      "erros": {"chuva.bacia": "OSError: C:/Users/fulano/x", "externos/carteira.csv": "coluna posicao"}})
    s = estatico._situacao()
    texto = json.dumps(s, default=str)
    for proibido in ("203.0.113.7", "segredo", "carteira", "posicao", "pausa", "fulano"):
        assert proibido not in texto
    assert s["erros"] == {"chuva.bacia": "ficou com os dados anteriores"}  # o nome basta; o texto do erro traz caminho de pasta
    f = {x["id"]: x for x in s["fontes"]}
    assert f["ccee"]["bloqueio"] == "Acesso recusado pelo portal" and f["ons"]["falhas"] == ["carga/2026.parquet"] and f["aneel"]["bloqueio"] is None


def test_so_o_site_do_github_promete_atualizacao(monkeypatch):
    assert estatico._situacao()["codigo"] is None
    monkeypatch.setenv("GITHUB_REPOSITORY", "alguem/central")
    assert estatico._situacao()["codigo"] == "https://github.com/alguem/central"


def decisoes(bruto, n=70):
    """`n` decisões, metade em 2025 e metade em 2026, uma por dia."""
    bruto("decisoes", f"""select cast(date '2025-12-31' + cast(i - {n // 2} + 1 as integer) as varchar) DatReuniao, 'R' || i IdeReuniao, 'Relatoria ' || i % 3 NomDiretorRelator,
            '48500.' || i NumProcesso, case when i % 2 = 0 then 'Geração' else 'Tarifas' end NomClassificacaoAssunto, 'Assunto ' || i TxtAssunto, 'Decisão sobre a revisão ' || i TxtDecisaoJulgamento,
            '' DscResultadoJulgamento, 'DESPACHO' NomTipoAtoAdministrativo, '0' NumAtoAdministrativo, '1' NumOrdem from range({n}) t(i)""", "atual")


def test_decisoes_por_ano_somam_a_busca(bruto):
    decisoes(bruto)
    regulatorio.construir()
    f, rotas = regulatorio.filtros_decisoes(), estatico.rotas_aneel()
    assert f["por_ano"] == {2025: 35, 2026: 35} and f["anos"] == [2026, 2025]
    juntas = [i for a in f["anos"] for i in rotas[f"decisoes/{a}"]()]
    paginas = [i for p in range(3) for i in regulatorio.buscar_decisoes(pagina=p)["itens"]]
    assert juntas == paginas and len(juntas) == 70


def test_sem_a_aneel_a_copia_sai_sem_essa_parte():
    assert estatico.rotas_aneel() == {} and estatico.rotas_cascatas() == {}


def test_um_arquivo_por_diagrama(monkeypatch):
    monkeypatch.setattr(estatico.cascatas, "resumo", lambda: {"diagramas": [{"id": "grande"}, {"id": "tiete"}]})
    monkeypatch.setattr(estatico.cascatas, "diagrama", lambda id: {"id": id})
    assert {r: f()["id"] for r, f in estatico.rotas_cascatas().items()} == {"cascata/grande": "grande", "cascata/tiete": "tiete"}


def test_tarifas_por_distribuidora(bruto):
    bruto("tarifas", """select a SigAgente, 'A4' DscSubGrupo, 'Azul' DscModalidadeTarifaria, 'Ponta' NomPostoTarifario, '' DscClasse, '' DscSubClasse, '' DscDetalhe, 'kW' DscUnidadeTerciaria,
            b DscBaseTarifaria, '' SigAgenteAcessante, 1.5 VlrTUSD, 2.5 VlrTE, current_date - 10 DatInicioVigencia, current_date + v DatFimVigencia, 'REH 1' DscREH
            from (values ('Luz & Força', 'Tarifa de Aplicação', 100), ('Luz & Força', 'Base Econômica', 100), ('Velha', 'Tarifa de Aplicação', -5)) t(a, b, v)""", "atual")
    regulatorio.construir()
    rotas = estatico.rotas_aneel()
    assert list(rotas) == ["tarifas/luz-forca"] and {l["base"] for l in rotas["tarifas/luz-forca"]()} == {"Tarifa de Aplicação", "Base Econômica"}


def test_distribuidoras_de_nome_quase_igual_nao_se_sobrepoem(monkeypatch):
    monkeypatch.setattr(regulatorio, "filtros_tarifas", lambda: {"agentes": ["CPFL-A", "CPFL A"]})
    with pytest.raises(ValueError, match="cpfl-a"):
        estatico.rotas_aneel()
