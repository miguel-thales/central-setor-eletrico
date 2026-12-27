"""Tabelas regulatórias da ANEEL, tratadas a partir dos arquivos brutos."""
from __future__ import annotations

import csv
import re
import unicodedata
from datetime import date

from . import config
from .deposito import brutos, con, gravar, ler_json, ler_parquet, salvar_json

VERSAO = "6"


def _n(c: str) -> str:
    """Número no padrão da ANEEL: vírgula decimal e sem separador de milhar."""
    return f"try_cast(replace({c}, ',', '.') as double)"


def _d(c: str) -> str:
    return f"try_cast({c} as date)"


def _t(c: str) -> str:
    # chr(150): travessão gravado em Windows-1252 dentro de arquivo UTF-8 (leilões da ANEEL).
    return f"nullif(trim(replace({c}, chr(150), '–')), '')"


def normalizar(texto: str) -> str:
    """Minúsculas sem acento, para busca."""
    t = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def _decisoes() -> str:
    # NomClassificacaoAssunto e resultado vêm com espaços sobrando em alguns anos.
    return f"""
        select {_d('DatReuniao')} data, {_t('IdeReuniao')} reuniao, {_t('NomDiretorRelator')} relator,
               {_t('NumProcesso')} processo, {_t('NomClassificacaoAssunto')} classe, {_t('TxtAssunto')} assunto,
               {_t('TxtDecisaoJulgamento')} decisao, {_t('DscResultadoJulgamento')} resultado,
               {_t('NomTipoAtoAdministrativo')} ato,
               case when trim(NumAtoAdministrativo) in ('', '0') then null else trim(NumAtoAdministrativo) end numero,
               try_cast(NumOrdem as integer) ordem,
               lower(strip_accents(concat_ws(' ', TxtAssunto, TxtDecisaoJulgamento, NumProcesso, NomDiretorRelator,
                                             NomClassificacaoAssunto, NomTipoAtoAdministrativo, NumAtoAdministrativo))) busca
        from {ler_parquet(brutos('decisoes'))}
        order by data desc, reuniao desc, ordem"""


def _expansao() -> str:
    # A previsão de operação está por unidade geradora; viabilidade e obra, por usina.
    return f"""
        with u as (
          select CodCEG ceg, any_value({_t('DscViabilidade')}) viabilidade, any_value({_t('DscSituacaoObra')}) obra,
                 any_value({_t('NomConexao')}) conexao
          from {ler_parquet(brutos('ralie_usina'))} group by 1)
        select g.CodCEG ceg, any_value({_t('g.NomEmpreendimento')}) usina, any_value({_t('g.SigUFPrincipal')}) uf,
               any_value({_t('g.DscOrigemCombustivel')}) fonte, any_value({_t('g.SigTipoGeracao')}) tipo,
               {_d('g.DatPrevisaoOpComercialSFG')} previsao, count(*) unidades,
               sum({_n('g.MdaPotenciaUnitaria')}) / 1000 mw,
               any_value(u.viabilidade) viabilidade, any_value(u.obra) obra, any_value(u.conexao) conexao,
               max({_d('g.DatRalie')}) referencia
        from {ler_parquet(brutos('ralie_ug'))} g left join u on u.ceg = g.CodCEG
        group by g.CodCEG, previsao order by previsao nulls last, mw desc"""


def _liberacoes() -> str:
    return f"""
        select {_d('DatLiberOpComerRealizado')} data, any_value({_t('NomUsina')}) usina, CodCEG ceg,
               any_value({_t('SigUFUsina')}) uf, any_value({_t('DscOrigemCombustivel')}) fonte,
               any_value({_t('SigTipoGeracao')}) tipo, count(*) unidades,
               sum({_n('MdaPotenciaLiberadaComercial')}) / 1000 mw,
               any_value({_t('DscComercializacaoEnergia')}) ambiente, any_value({_t('DscSistema')}) sistema
        from {ler_parquet(brutos('liberacoes'))}
        where {_d('DatLiberOpComerRealizado')} is not null
        group by 1, CodCEG order by data desc, mw desc"""


def _leiloes_geracao() -> str:
    return f"""
        select {_d('DatLeilao')} data, {_t('DscNumeroLeilaoCCEE')} leilao, {_t('DscTipoLeilao')} tipo,
               {_t('NomEmpreendimento')} usina, {_t('DscFonteEnergia')} fonte, {_t('SigUFPrincipal')} uf,
               {_n('MdaPotenciaInstaladaMW')} mw, {_n('MdaGarantiaFisicaSEL')} garantia_fisica,
               {_n('VlrEnergiaVendida')} energia_mwmed, {_n('VlrPrecoTeto')} preco_teto, {_n('VlrPrecoLeilao')} preco,
               {_n('VlrDesagio')} desagio, try_cast(MdaDuracaoContrato as integer) anos, {_t('DscEmpresaVencedora')} vencedor
        from {ler_parquet(brutos('leiloes_geracao'))} order by data desc, lower(strip_accents(usina)), leilao, vencedor"""


def _leiloes_transmissao() -> str:
    return f"""
        select try_cast(left(cast(DatLeilao as varchar), 10) as date) data, {_t('NumLeilao')} leilao,
               try_cast(NumLoteLeilao as integer) lote, {_t('NomEmpreendimento')} empreendimento,
               {_t('SigUFPrincipal')} uf, {_n('MdaExtensaoLinhaTransmissaoKm')} km, {_n('MdaSubEstacoesMVA')} mva,
               {_n('VlrInvestimentoPrevisto')} / 1e6 investimento_mi, {_n('VlrRAPEditalLeilao')} / 1e6 rap_edital_mi,
               {_n('VlrRAPVencedorLeilao')} / 1e6 rap_mi, {_t('NomVencedorLeilao')} vencedor
        from {ler_parquet(brutos('leiloes_transmissao'))} order by data desc, leilao, lote, empreendimento"""


def _tarifas() -> str:
    return f"""
        select trim(SigAgente) agente, trim(DscSubGrupo) subgrupo, trim(DscModalidadeTarifaria) modalidade,
               trim(NomPostoTarifario) posto, trim(DscClasse) classe, trim(DscSubClasse) subclasse,
               trim(DscDetalhe) detalhe, trim(DscUnidadeTerciaria) unidade, trim(DscBaseTarifaria) base,
               trim(SigAgenteAcessante) acessante, VlrTUSD tusd, VlrTE te, DatInicioVigencia inicio, DatFimVigencia fim,
               trim(DscREH) resolucao
        from {ler_parquet(brutos('tarifas'))}
        order by agente, inicio desc, subgrupo, modalidade, posto"""


NOMES = {
    "decisoes": "decisões da Diretoria", "expansao": "expansão da oferta", "liberacoes": "liberações para operação",
    "leiloes_geracao": "leilões de geração", "leiloes_transmissao": "leilões de transmissão", "tarifas": "tarifas",
}
TABELAS = {
    "decisoes": ("decisoes", _decisoes),
    "expansao": ("ralie_ug", _expansao),
    "liberacoes": ("liberacoes", _liberacoes),
    "leiloes_geracao": ("leiloes_geracao", _leiloes_geracao),
    "leiloes_transmissao": ("leiloes_transmissao", _leiloes_transmissao),
    "tarifas": ("tarifas", _tarifas),
}


def arquivo(nome: str):
    return config.TABELAS / f"{nome}.parquet"


def _de(nome: str) -> str:
    if not arquivo(nome).exists():
        raise FileNotFoundError(f"Ainda sem dados: {NOMES[nome]} (ANEEL). Atualize a central para baixar.")
    return "read_parquet('" + str(arquivo(nome)).replace("\\", "/").replace("'", "''") + "')"


def construir(aviso=lambda _: None) -> dict[str, str]:
    erros = {}
    guarda = config.ESTADO / "tabelas.json"
    marcas = ler_json(guarda, {})
    for nome, (origem, sql) in TABELAS.items():
        fontes = brutos(origem)
        if not fontes:
            erros[nome] = "sem dados baixados"
            continue
        nova = VERSAO + "|" + "|".join(f"{a.name}:{a.stat().st_size}:{int(a.stat().st_mtime)}" for a in fontes)
        if marcas.get(nome) == nova and arquivo(nome).exists():
            continue
        aviso(f"Montando tabela {nome}")
        try:
            if not gravar(sql(), arquivo(nome)):
                raise ValueError("a consulta não devolveu linhas")
            marcas[nome] = nova
        except Exception as e:
            erros[nome] = f"{type(e).__name__}: {e}"[:300]
    salvar_json(guarda, marcas)
    return erros


# ---------------------------------------------------------------- consultas

def linhas(sql: str, par: list | None = None) -> list[dict]:
    with con() as c:
        r = c.execute(sql, par or [])
        nomes = [d[0] for d in r.description]
        return [dict(zip(nomes, l)) for l in r.fetchall()]


_CAMPOS_DECISAO = "data, reuniao, relator, processo, classe, assunto, decisao, resultado, ato, numero"
_ORDEM_DECISAO = "order by data desc, reuniao desc, ordem, processo, assunto"


def buscar_decisoes(texto="", ano=None, classe="", ato="", pagina=0, por_pagina=30) -> dict:
    """Todas as palavras precisam aparecer; trecho entre aspas é buscado como frase."""
    cond, par = ["true"], []
    for frase, palavra in re.findall(r'"([^"]+)"|(\S+)', texto or ""):
        termo = normalizar(frase or palavra).replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        cond.append(r"busca like ? escape '\'")
        par.append(f"%{termo}%")
    if ano:
        cond.append("year(data) = ?")
        par.append(int(ano))
    if classe:
        cond.append("classe = ?")
        par.append(classe)
    if ato:
        cond.append("ato = ?")
        par.append(ato)
    onde = " and ".join(cond)
    total = linhas(f"select count(*) n from {_de('decisoes')} where {onde}", par)[0]["n"]
    itens = linhas(f"select {_CAMPOS_DECISAO} from {_de('decisoes')} where {onde} {_ORDEM_DECISAO} limit ? offset ?", [*par, por_pagina, pagina * por_pagina])
    return {"total": total, "pagina": pagina, "por_pagina": por_pagina, "itens": itens}


def filtros_decisoes() -> dict:
    d = _de("decisoes")
    return {
        "anos": [l["a"] for l in linhas(f"select distinct year(data) a from {d} order by 1 desc")],
        "classes": [l["classe"] for l in linhas(f"select classe from {d} where classe is not null group by 1 order by count(*) desc, 1")],
        "atos": [l["ato"] for l in linhas(f"select ato from {d} where ato is not null group by 1 order by count(*) desc, 1")],
        "ultima": linhas(f"select max(data) m from {d}")[0]["m"],
        "por_ano": {l["a"]: l["n"] for l in linhas(f"select year(data) a, count(*) n from {d} group by 1")},
    }


def decisoes_do_ano(ano: int) -> list[dict]:
    """Um ano inteiro, na ordem da busca: no site, quem busca é o navegador."""
    return linhas(f"select {_CAMPOS_DECISAO} from {_de('decisoes')} where year(data) = ? {_ORDEM_DECISAO}", [ano])


def expansao() -> dict:
    e = _de("expansao")
    return {
        "referencia": linhas(f"select max(referencia) r from {e}")[0]["r"],
        "por_ano": linhas(
            f"""select year(previsao) ano, coalesce(viabilidade, 'Sem classificação') viabilidade,
                       coalesce(fonte, 'Outras') fonte, round(sum(mw), 1) mw, count(distinct ceg) usinas
                from {e} group by all order by ano nulls last, viabilidade, fonte"""
        ),
        "proximas": linhas(
            f"""select previsao, usina, uf, fonte, round(sum(mw), 1) mw, viabilidade, obra, ceg from {e}
                where viabilidade = 'Alta' and previsao is not null group by all order by previsao, mw desc, usina, ceg limit 150"""
        ),
        "liberadas": linhas(
            f"""select data, usina, uf, fonte, round(mw, 1) mw, unidades, ambiente, ceg from {_de('liberacoes')}
                where data >= (select max(data) from {_de('liberacoes')}) - interval 90 day order by data desc, mw desc, usina, ceg"""
        ),
        "liberado_ano": linhas(
            f"""select year(data) ano, fonte, round(sum(mw), 1) mw from {_de('liberacoes')}
                where year(data) >= year(current_date) - 9 group by all order by 1, 2"""
        ),
    }


def leiloes() -> dict:
    return {
        "geracao": linhas(f"select * from {_de('leiloes_geracao')}"),
        "transmissao": linhas(f"select * from {_de('leiloes_transmissao')}"),
    }


def filtros_tarifas() -> dict:
    t = f"{_de('tarifas')} where fim >= current_date and inicio <= current_date"
    return {
        "agentes": [l["agente"] for l in linhas(f"select distinct agente from {t} order by 1")],
        "subgrupos": [l["subgrupo"] for l in linhas(f"select distinct subgrupo from {t} order by 1")],
    }


def tarifas(agente: str, subgrupo: str = "", base: str = "Tarifa de Aplicação", hoje: date | None = None) -> list[dict]:
    """Tarifas vigentes de uma distribuidora."""
    hoje = hoje or date.today()
    cond, par = ["agente = ?", "inicio <= ?", "fim >= ?"], [agente, hoje, hoje]
    if base:
        cond.append("base = ?")
        par.append(base)
    if subgrupo:
        cond.append("subgrupo = ?")
        par.append(subgrupo)
    return linhas(f"select * exclude (agente) from {_de('tarifas')} where {' and '.join(cond)}", par)


def limites_pld() -> list[dict]:
    """Piso e tetos do PLD: tabela mantida à mão em referencias/limites_pld.csv."""
    a = config.RAIZ / "referencias" / "limites_pld.csv"
    if not a.exists():
        return []
    with a.open(encoding="utf-8-sig", newline="") as f:
        saida = []
        for l in csv.DictReader(f, delimiter=";"):
            for k in ("minimo", "maximo_estrutural", "maximo_horario"):
                l[k] = float(l[k].replace(".", "").replace(",", "."))
            l["ano"] = int(l["ano"])
            saida.append(l)
    return saida
