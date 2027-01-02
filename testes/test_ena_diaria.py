"""ENA por bacia de um dia para o outro: as versões do arquivo do ONS, o que mudou no último dia e o que o ONS corrigiu."""
import json
from datetime import date

import pandas as pd
import pytest

from central import config, ena_diaria as diaria, series, servidor
from central.deposito import anotar
from central.rede import Cliente, FalhaRede

COLUNAS = "nom_bacia, ena_data, ena_bruta_bacia_mwmed, ena_bruta_bacia_percentualmlt, ena_armazenavel_bacia_mwmed, ena_armazenavel_bacia_percentualmlt"
MLT = 1000.0


@pytest.fixture
def publicar(bruto):
    """publicar(quando, ultimo, {bacia: valores}): o ONS grava o arquivo inteiro por cima do que havia. `quando`: a hora do servidor dele, em UTC; os valores acabam em `ultimo`; `mlt`: a de cada bacia no último dia."""
    def gravar(quando: str, ultimo: str, valores: dict[str, list], mlt: dict[str, float] | None = None, antes: int = 40):
        linhas = []
        for bacia, v in valores.items():
            v = [v[0]] * antes + v
            for d, x in zip(pd.date_range(end=ultimo, periods=len(v)), v):
                m = (mlt or {}).get(bacia, MLT) if d == pd.Timestamp(ultimo) else MLT
                linhas.append(f"('{bacia}', '{d:%Y-%m-%d}', {x}, {100 * x / m}, {x}, {100 * x / m})")
        bruto("ena_bacia", f"select * from (values {', '.join(linhas)}) t({COLUNAS})")
        anotar({"ena_bacia/2026.parquet": {"modificado": pd.Timestamp(quando).strftime("%a, %d %b %Y %H:%M:%S GMT"), "baixado": "2027-01-01T00:00:00"}})
        assert "ena.bacia" not in series.construir()
        return diaria.guardar()
    return gravar


ONTEM = {"GRANDE": [500, 510, 520, 530, 540], "PARANA": [9000, 9100, 9200, 9300, 9400], "URUGUAI": [300, 300, 300, 300, 300]}
HOJE = {"GRANDE": [500, 510, 520, 500, 480, 400], "PARANA": [9000, 9100, 9200, 9300, 9500, 9900], "URUGUAI": [300, 300, 300, 300, 300.2, 290]}


# ---------------------------------------------------------------- as versões

def test_cada_versao_entra_uma_vez_com_a_hora_de_brasilia(publicar):
    assert publicar("2027-01-01 22:01:56", "2026-12-31", ONTEM) is True
    assert diaria.guardar() is False                                              # o mesmo arquivo, lido de novo
    assert publicar("2027-01-02 01:30:00", "2026-12-31", ONTEM) is False          # regravado sem mudar nada
    assert publicar("2027-01-02 15:02:23", "2027-01-01", HOJE) is True
    t = diaria.versoes()
    assert [f"{g:%d/%m %H:%M}" for g in t.index.unique("gravado")] == ["01/01 19:01", "02/01 12:02"] and len(t) == 2 * diaria.ANOTAR
    assert t.xs(pd.Timestamp("2027-01-02 12:02"), level="gravado")["GRANDE"].tolist() == [510, 520, 500, 480, 400]
    assert diaria._aberto().read_text("utf-8").splitlines()[:2] == ["gravado;dia;GRANDE;PARANA;URUGUAI", "2027-01-01T19:01;2026-12-27;500.0;9000.0;300.0"]


def test_sem_manifesto_vale_a_hora_do_arquivo_e_sem_arquivo_nao_ha_erro(publicar):
    assert diaria.derivar() == {} and diaria.versoes().empty and diaria.arquivar() == []
    publicar("2027-01-02 15:02:23", "2027-01-01", HOJE)
    (config.ESTADO / "manifesto.json").unlink()
    assert abs((diaria._gravado() - pd.Timestamp.now()).total_seconds()) < 3600


def test_falha_ao_anotar_vira_aviso_sem_parar_a_montagem(monkeypatch):
    monkeypatch.setattr(diaria, "guardar", lambda: 1 / 0)
    assert diaria.derivar() == {"ena.versoes": "ZeroDivisionError: division by zero"}


def test_o_disco_guarda_quarenta_dias(publicar):
    publicar("2026-11-01 15:00:00", "2026-10-31", ONTEM)
    publicar("2027-01-01 22:01:56", "2026-12-31", ONTEM)
    assert [f"{g:%d/%m}" for g in diaria.versoes().index.unique("gravado")] == ["01/01"]


def test_versoes_vao_para_o_repositorio_de_sete_em_sete_dias(publicar):
    publicar("2026-12-27 15:00:00", "2026-12-26", ONTEM)
    uma = diaria._ler_csv(diaria._aberto()).reset_index()
    t = pd.concat([uma.assign(gravado=g + pd.Timedelta(hours=h)) for g in pd.date_range("2026-12-27 12:00", "2027-01-03 12:00") for h in (0, 7)]).set_index(["gravado", "dia"])
    diaria._gravar_csv(t, diaria._aberto())
    assert diaria.arquivar(date(2027, 1, 2)) == []  # só seis dias já passaram, mesmo com duas versões em cada um
    assert diaria.arquivar(date(2027, 1, 3)) == ["ENA por bacia de 2026-12", "ENA por bacia de 2027-01"] and diaria.arquivar(date(2027, 1, 4)) == []
    assert (diaria.ARQUIVO / "2026-12.csv").read_text("utf-8").count("\n") == 1 + 5 * 2 * diaria.ANOTAR
    t2 = t[t.index.get_level_values("gravado") >= "2027-01-03"]
    diaria._gravar_csv(pd.concat([t2.rename(index=lambda g: g + pd.Timedelta(days=k), level="gravado") for k in range(8)]), diaria._aberto())
    assert diaria.arquivar(date(2027, 1, 10)) == ["ENA por bacia de 2027-01"]  # junta ao mês que já existia
    assert diaria._ler_csv(diaria.ARQUIVO / "2027-01.csv").index.unique("gravado").normalize().nunique() == 9
    diaria._aberto().unlink()
    assert diaria.versoes().index.unique("gravado").normalize().nunique() == 14  # sem o disco, vale o que foi para o repositório


def test_a_maquina_que_ficou_fechada_le_do_site(publicar, monkeypatch):
    publicar("2027-01-01 22:01:56", "2026-12-31", ONTEM)
    publicar("2027-01-02 15:02:23", "2027-01-01", HOJE)
    texto = diaria._aberto().read_bytes()
    diaria._aberto().unlink()
    pedidos = []
    monkeypatch.setattr(Cliente, "pedir", lambda self, url, **k: pedidos.append(url) or type("R", (), {"content": texto})())
    monkeypatch.setitem(config.CFG["previsao"], "site", "https://exemplo.org/central/")
    diaria.do_site()
    assert pedidos == ["https://exemplo.org/central/dados/pronto/ena_versoes.csv"] and len(diaria.versoes()) == 2 * diaria.ANOTAR
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    diaria.do_site()
    assert len(pedidos) == 1  # o robô do site é quem escreve: não lê de si mesmo
    monkeypatch.delenv("GITHUB_ACTIONS")
    for falha in (FalhaRede("fora do ar"), None):  # sem rede ou com uma página no lugar do arquivo, fica o que já havia
        monkeypatch.setattr(Cliente, "pedir", lambda self, url, **k: (_ for _ in ()).throw(falha) if falha else type("R", (), {"content": b"<html>nada</html>"})())
        diaria.do_site()
    assert len(diaria.versoes()) == 2 * diaria.ANOTAR


# ---------------------------------------------------------------- a página

def test_incremento_e_correcao(publicar):
    publicar("2027-01-01 22:01:56", "2026-12-31", ONTEM)
    publicar("2027-01-02 15:02:23", "2027-01-01", HOJE)
    r = diaria.resumo()
    assert r["datas"] == ["2026-12-27", "2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01"] and r["gravado"] == "2027-01-02T12:02"
    b = {x["nome"]: x for x in r["bacias"]}
    assert b["Paraná"]["v"] == [9000, 9100, 9200, 9300, 9500, 9900] and b["Uruguai"]["v"][-1] == 290 and not any(x["falta"] for x in r["bacias"])
    assert r["correcao"] == {"gravado": "2027-01-01T19:01", "dias": ["2026-12-30", "2026-12-31"]}  # 29/12 não mudou; 0,2 MWmed é arredondamento
    assert (b["Grande"]["antes"], b["Grande"]["depois"]) == ([530, 540], [500, 480]) and (b["Paraná"]["antes"][-1], b["Paraná"]["depois"][-1]) == (9400, 9500)
    incremento, correcao = (f["texto"] for f in r["fatos"])
    assert incremento == "De 31/12 para 01/01, a ENA somada das bacias subiu 310 MWmed, 3,0%. As que mais caíram: Grande (−80) e Uruguai (−10). As que mais subiram: Paraná (+400)."
    assert correcao == "O ONS subiu a ENA de 31/12 em 40 MWmed, 0,4%, entre o arquivo de 01/01 às 19h01 e o de 02/01 às 12h02. As maiores correções: Paraná (+100) e Grande (−60)."
    json.dumps(r, allow_nan=False)


def test_correcao_grande_em_dia_mais_antigo_aparece_na_frase(publicar):
    publicar("2027-01-01 22:01:56", "2026-12-31", ONTEM)
    publicar("2027-01-02 15:02:23", "2027-01-01", HOJE | {"PARANA": [9000, 9100, 12500, 9300, 9400, 9900]})
    assert diaria.resumo()["fatos"][1]["texto"].endswith("As maiores correções: Grande (−60). Nos dias anteriores, a maior foi em 29/12, na bacia Paraná: +3.300 MWmed.")


def test_anterior_e_a_ultima_versao_antes_do_dia_novo(publicar):
    publicar("2027-01-01 15:00:00", "2026-12-31", ONTEM | {"GRANDE": [500, 510, 520, 530, 600]})
    publicar("2027-01-01 22:01:56", "2026-12-31", ONTEM)
    publicar("2027-01-02 15:02:23", "2027-01-01", HOJE)
    publicar("2027-01-02 22:00:00", "2027-01-01", HOJE | {"GRANDE": [500, 510, 520, 500, 470, 410]})  # o mesmo dia, regravado à noite
    r = diaria.resumo()
    assert (r["correcao"]["gravado"], r["gravado"]) == ("2027-01-01T19:01", "2027-01-02T19:00")
    assert next(x for x in r["bacias"] if x["nome"] == "Grande")["antes"][-1] == 540 and next(x for x in r["bacias"] if x["nome"] == "Grande")["depois"][-1] == 470


def test_com_uma_versao_so_ha_o_incremento(publicar):
    publicar("2027-01-02 15:02:23", "2027-01-01", HOJE)
    r = diaria.resumo()
    assert r["correcao"] is None and [f["tema"] for f in r["fatos"]] == ["Incremento"] and "antes" not in r["bacias"][0]


def test_dia_sem_mudanca(publicar):
    publicar("2027-01-01 22:01:56", "2026-12-31", ONTEM)
    publicar("2027-01-02 15:02:23", "2027-01-01", {b: [*v, v[-1]] for b, v in ONTEM.items()})
    incremento, correcao = (f["texto"] for f in diaria.resumo()["fatos"])
    assert incremento == "De 31/12 para 01/01, a ENA somada das bacias quase não mudou (0 MWmed)."
    assert correcao == "O ONS não mudou a ENA de 31/12 entre o arquivo de 01/01 às 19h01 e o de 02/01 às 12h02." and diaria.resumo()["correcao"]["dias"] == ["2026-12-31"]


def test_bacia_que_ainda_nao_chegou_nao_e_queda(publicar):
    """O ONS escreve zero, com 0% da MLT, enquanto a bacia não chega; e a MLT menor denuncia a usina que falta."""
    publicar("2027-01-01 22:01:56", "2026-12-31", ONTEM)
    publicar("2027-01-02 15:02:23", "2027-01-01", HOJE | {"PARANA": [9000, 9100, 9200, 9300, 9500, 0]}, mlt={"GRANDE": 950.0}, antes=400)
    r = diaria.resumo()
    b = {x["nome"]: x for x in r["bacias"]}
    assert b["Paraná"]["v"][-2:] == [9500, None] and b["Paraná"]["falta"] == 100 and b["Grande"]["falta"] == 5 and b["Uruguai"]["falta"] is None
    assert r["fatos"][0]["texto"] == "De 31/12 para 01/01, a ENA somada das bacias caiu 90 MWmed, 11,6%, sem contar Paraná, que ainda não está no arquivo. As que mais caíram: Grande (−80) e Uruguai (−10)."


def test_rota(publicar):
    publicar("2027-01-02 15:02:23", "2027-01-01", HOJE)
    assert json.loads(servidor.corpo_de("ena-bacias"))["gravado"] == "2027-01-02T12:02"


def test_versoes_do_repositorio_se_leem():
    """O arquivo que vai com a central: cada versão com os cinco dias dela e as bacias com nome conhecido."""
    arquivos = sorted((config.RAIZ / "referencias" / "ena_versoes").glob("????-??.csv"))
    assert arquivos
    for a in arquivos:
        t = diaria._ler_csv(a)
        assert not t.index.duplicated().any() and (t.groupby(level="gravado").size() == diaria.ANOTAR).all() and {"PARANA", "GRANDE", "IGUACU"} <= set(t) and (t.dropna(axis=1, how="all") >= 0).any().all()
        assert set(t.index.unique("gravado").strftime("%Y-%m")) == {a.stem}
