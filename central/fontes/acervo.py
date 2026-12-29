"""O deck do DESSEM de cada dia, do Acervo da CCEE: a carga, a eólica e a solar que entraram no modelo e o CMO que saiu dele, até a sexta-feira, com o PLD
do primeiro dia e o limite de cada troca de energia entre submercados.

A CCEE junta em um pacote por mês de operação a entrada (DS_CCEE_...) e o resultado (Resultado_DS_CCEE_...) do DESSEM que formou o PLD de cada
dia. O pacote cresce toda tarde e passa de 200 MB no fim do mês. A central lê o índice dele, que fica nos últimos 64 kB, e pede só o pedaço dos dois
arquivos do dia: uns 11 MB, uma vez por dia. Disso ficam no disco poucos kB.

O Acervo não é dado aberto: vale o termo de uso do site da CCEE. Por isso a tabela lida aqui não vai para o site nem para o repositório; dali sai a
conta da central feita com ela (dessem.py diz o que aparece sem mistura). O acesso tem o mesmo cuidado do portal de dados abertos: uma chamada por
vez, com espera, e parada na primeira recusa.
"""
from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config
from ..deposito import Relatorio, gravar_tabela
from ..rede import Cliente, FalhaRede, pausa
from .chuva import _colher, _registro

PAGINA = "https://www.ccee.org.br/web/guest/acervo-ccee"
_LISTA = "org_ccee_acervo_portlet_CCEEAcervoPortlet_INSTANCE_tixm"
PACOTE = "Deck de Preços - Dessem"
SAI = 16                         # hora em que se começa a procurar o do dia seguinte: ele sai entre 14h30 e 18h, e às sextas perto das 20h
INDICE = 1 << 16                 # bytes do fim do pacote: o índice de um mês cheio tem uns 9 kB
MAXIMO = 60_000_000              # bytes de um arquivo do dia, aberto; os de hoje têm até 10 milhões
MAXIMO_DENTRO = 200_000_000      # e de cada arquivo dentro dele; o das renováveis tem 25 milhões
SUBS = ("SE", "S", "NE", "N")
NUMERO = {1: "SE", 2: "S", 3: "NE", 4: "N"}                                 # do submercado no registro da carga
NOME = {"sudeste": "SE", "sul": "S", "nordeste": "NE", "norte": "N"}         # e no arquivo do PLD
# As restrições do DESSEM que limitam a troca entre submercados e os trechos que cada uma soma. FC é o nó em que Norte, Nordeste e Sudeste se encontram
# (Imperatriz e Colinas); IV, o de Ivaiporã, entre o Sul e o Sudeste. A 985 e a 986 descontam a geração que o esquema de proteção corta no Nordeste.
RESTRICOES = {901: {"FC-NE", "SE-NE"}, 902: {"NE-FC", "NE-SE"}, 905: {"N-FC"}, 907: {"FC-SE"}, 941: {"FC-NE"}, 942: {f"MBXNG{i}-E-F" for i in range(1, 5)}, 959: {"IV-S"}, 960: {"MDEST1-E-F", "MDEST2-E-F", "MDRIO1-E-F", "MDRIO2-E-F"},
              961: {"SE-NE"}, 962: {"SE-FC"}, 977: {"NE-FC"}, 981: {"FC-SE", "NE-SE"}, 982: {"NE-SE"}, 985: {"FC-SE", "NE-SE"}, 986: {"NE-SE"}, 987: {"S-IV"}}
SEM_LIMITE = 99_999              # MW: é assim que o deck diz que a restrição não tem número fixo
TIPO = {"UEE": "eolica", "UFV": "solar", "MGD": "solar"}                    # o fim do nome da usina; as outras fontes pequenas a carga líquida não abate


def ligado() -> bool:
    return config.CFG["ccee"]["ativa"] and config.CFG["ccee"]["deck"]


def pasta() -> Path:
    return config.BRUTO / "dessem"


def arquivo(dia: date) -> Path:
    return pasta() / f"{dia}.parquet"


def guardados() -> list[date]:
    return sorted(date.fromisoformat(a.stem) for a in pasta().glob("????-??-??.parquet"))


def arquivo_limites(dia: date) -> Path:
    return config.BRUTO / "limites" / f"{dia}.parquet"


# ---------------------------------------------------------------- o que há no Acervo

def nome(dia: date) -> tuple[str, str]:
    """O mês de operação, AAAA-MM, e o nome do deck do dia. A semana operativa vai de sábado a sexta e pertence ao mês da sexta."""
    sexta = dia + timedelta(days=(4 - dia.weekday()) % 7)
    return f"{sexta:%Y-%m}", f"DS_CCEE_{sexta:%m%Y}_SEMREDE_RV{(sexta.day - 1) // 7}D{dia:%d}.zip"


def _pacotes(cliente: Cliente, dia: date) -> dict[str, str]:
    """mês de operação -> endereço do pacote. É o pedido que a página do Acervo faz; o pacote do mês sai na última semana do anterior."""
    p = f"_{_LISTA}_"
    url = f"{PAGINA}?p_p_id={_LISTA}&p_p_lifecycle=2&p_p_state=normal&p_p_mode=view&p_p_cacheability=cacheLevelPage&{p}param1=Value1&{p}periodo=365&{p}fc=39789%2C39792"
    campos = {"resultadosPagina": "100", "keyword": "Dessem", "numberPage": "1", "initialDate": f"{dia - timedelta(days=45):%d/%m/%Y}", "finalDate": f"{dia:%d/%m/%Y}", "fc": ""}
    try:
        lista = cliente.pedir(url, {p + k: v for k, v in campos.items()}).json()["results"]
        return {f"{x['anoReferencia']}-{int(x['mesReferencia']):02}": x["url"] for x in lista
                if x["nomeDocumentoList"] == PACOTE and "sombra" not in str(x.get("nomeComplementar")).casefold() and re.match(r"https://www\.ccee\.org\.br/", x["url"])}
    except (ValueError, KeyError, TypeError) as e:
        raise FalhaRede("a lista do Acervo da CCEE mudou de formato") from e


def _indice(cliente: Cliente, url: str) -> dict[str, tuple[int, int, zipfile.ZipInfo]]:
    """arquivo -> onde o pedaço dele começa no pacote, quantos bytes tem e o registro do índice."""
    fim, total = cliente.fim(url, INDICE)
    try:
        z = zipfile.ZipFile(io.BytesIO(fim))
    except zipfile.BadZipFile as e:
        raise FalhaRede("o pacote do Acervo da CCEE não é um zip inteiro") from e
    dentro, antes = sorted(z.infolist(), key=lambda x: x.header_offset), total - len(fim)  # as posições vêm contadas do começo do pedaço lido
    return {x.filename: (x.header_offset + antes, prox - x.header_offset, x) for x, prox in zip(dentro, [*(x.header_offset for x in dentro[1:]), z.start_dir])}


def _arquivo(cliente: Cliente, inicio: int, tamanho: int, x: zipfile.ZipInfo, url: str) -> bytes:
    """Um arquivo do pacote, conferido. O zipfile só abre com o índice no fim; aqui o pedaço traz o cabeçalho do arquivo e o conteúdo."""
    if max(x.file_size, tamanho) > MAXIMO:
        raise FalhaRede(f"{x.filename} veio com {x.file_size / 1e6:.0f} MB, mais do que se espera de um deck")
    b = cliente.trecho(url, inicio, tamanho)
    marca, metodo, nome_, extra = struct.unpack_from("<4s4xH16xHH", b)
    corpo = b[30 + nome_ + extra :][: x.compress_size]
    if marca == b"PK\x03\x04" and metodo == zipfile.ZIP_DEFLATED:
        try:
            corpo = zlib.decompressobj(-15).decompress(corpo, x.file_size + 1)
        except zlib.error:
            corpo = b""
    if len(corpo) != x.file_size or zlib.crc32(corpo) != x.CRC:
        raise FalhaRede(f"{x.filename} chegou com defeito")
    return corpo


# ---------------------------------------------------------------- o que há dentro do deck

def _linhas(z: zipfile.ZipFile, qual: str) -> list[str]:
    x = next((i for i in z.infolist() if i.filename.rsplit("/", 1)[-1].casefold() == qual), None)
    if x is None or x.file_size > MAXIMO_DENTRO:
        raise ValueError(f"o deck do DESSEM veio sem {qual}" if x is None else f"{qual} veio grande demais")
    return z.read(x).decode("latin-1").splitlines()


def _campos(l: str) -> list[str]:
    return [x.strip() for x in l.split(";")]


def ler(entrada: bytes, resultado: bytes, dia: date) -> pd.DataFrame:
    """dia, hora, estagio, dim, carga, eolica, solar, cmo e pld, em MW e R$/MWh, e quando o modelo rodou.

    O primeiro dia vem de meia em meia hora. Nos seguintes o modelo junta horas parecidas em estágios, e a carga e o CMO de cada um são um número só;
    a eólica e a solar continuam por hora. O PLD é só o do primeiro dia: a CCEE leva o CMO dele ao piso e ao teto e grava a conta no resultado.
    """
    e, r = (zipfile.ZipFile(io.BytesIO(b)) for b in (entrada, resultado))
    dados, ordem = _linhas(e, "entdados.dat"), {"I": 0} | {str((dia + timedelta(days=k)).day): k for k in range(10)}  # os arquivos só dizem o dia do mês
    quando = lambda d, h, m: 48 * ordem[d.strip().lstrip("0")] + 2 * int(h.strip() or 0) + int(m.strip() or 0)      # em meias horas

    estagios = [(quando(*q[1:4]), round(2 * float(q[4]))) for q in (l.split() for l in dados if l.startswith("TM "))]
    inicio, dura = np.array(estagios).T
    n = int(inicio[-1] + dura[-1])
    if inicio[0] or n % 48 or (inicio[1:] != inicio[:-1] + dura[:-1]).any():
        raise ValueError("os estágios do DESSEM não fecham os dias")

    carga = {s: np.zeros(n) for s in SUBS}
    for l in dados:
        if l.startswith("DP ") and (s := NUMERO.get(int(l[4:7]))):
            carga[s][quando(l[8:10], l[11:13], l[14:15]) :] = float(l[24:34])  # vale até o próximo registro do mesmo submercado

    # São uns 400 mil registros, um por usina e trecho: soma o que entra no começo de cada trecho e tira no fim dele.
    muda, tipo, sub = {(c, s): np.zeros(n + 1) for c in ("eolica", "solar") for s in SUBS}, {}, {}
    for l in _linhas(e, "renovaveis.dat"):
        if l.startswith("EOLICA-GERACAO"):
            p = l.split(";")
            if (c := tipo[int(p[1])]) and (a := quando(*p[2:5])) < n:
                v, t = muda[c, sub[int(p[1])]], float(p[8])
                v[a] += t
                v[n if p[5].strip() == "F" else min(quando(*p[5:8]), n)] -= t
        elif l.startswith("EOLICASUBM"):
            p = _campos(l)
            sub[int(p[1])] = p[2]
        elif l.split(";", 1)[0].strip() == "EOLICA":
            p = _campos(l)
            tipo[int(p[1])] = TIPO.get(p[2].rsplit("_", 1)[-1].upper())

    cmo = {s: [] for s in SUBS}
    for p in map(_campos, _linhas(r, "pdo_cmosist.dat")):
        if p[0].isdigit() and p[2] in cmo:
            cmo[p[2]].append(float(p[3]))
    if any(len(v) != len(dura) for v in cmo.values()):
        raise ValueError("o resultado do DESSEM não tem um CMO por estágio")

    hora = lambda v: np.asarray(v, float).reshape(-1, 2).mean(axis=1)
    rodou = max(datetime(*i.date_time[:5]) for i in r.infolist() if i.filename.rsplit("/", 1)[-1].casefold() == "pdo_cmosist.dat")
    t = pd.concat([pd.DataFrame({"dia": np.repeat(pd.date_range(dia, periods=n // 48), 24), "hora": np.tile(np.arange(24), n // 48), "estagio": np.repeat(np.arange(len(dura)), dura)[::2], "dim": s,
                                 "carga": hora(carga[s]), "eolica": hora(np.cumsum(muda["eolica", s][:n])), "solar": hora(np.cumsum(muda["solar", s][:n])), "cmo": hora(np.repeat(cmo[s], dura)), "rodou": rodou}) for s in SUBS], ignore_index=True)
    da_ccee, qual = {}, None
    for p in map(_campos, _linhas(r, "pld_ccee_iter.txt")):
        if p[0] == "Submercado":
            qual = NOME.get(p[1].casefold())
        elif p[0] in ("CMO_SR_EA", "PLD"):
            da_ccee[p[0], qual] = [float(x) for x in p[3:27]]
    t["pld"] = np.nan
    for s in SUBS:
        t.loc[(t["dim"] == s) & (t["dia"] == t["dia"].min()), "pld"] = da_ccee.get(("PLD", s), np.nan)
    _conferir(t, da_ccee)
    return t


def _conferir(t: pd.DataFrame, da_ccee: dict[tuple[str, str], list[float]]) -> None:
    """O CMO do primeiro dia tem de ser o que a CCEE usou no PLD, e a carga, a do país."""
    for s, q in t[t["dia"] == t["dia"].min()].groupby("dim"):
        if ("CMO_SR_EA", s) not in da_ccee or q["pld"].isna().any() or np.abs(q["cmo"].to_numpy() - da_ccee["CMO_SR_EA", s]).max() > 0.02:
            raise ValueError("o CMO lido do DESSEM não é o que a CCEE usou no PLD do dia")
    media = t.groupby("dia")[["carga", "eolica", "solar"]].sum() / 24
    if not (media["carga"].between(40e3, 160e3).all() and (media[["eolica", "solar"]] >= -1).all(axis=None) and (media["eolica"] + media["solar"] < media["carga"]).all()):
        raise ValueError("a carga e a geração lidas do deck do DESSEM não fazem sentido")


def _mw(t: str) -> float | None:
    """Um número do resultado; o traço quer dizer que ali não há."""
    return float(t) if (t := t.strip()) not in ("", "-") else None


def limites(resultado: bytes, dia: date) -> pd.DataFrame:
    """meia (0 a 47), restricao, fluxo, limite e preso, do primeiro dia, em MW. `preso`: quanto o custo cairia com 1 MW a mais de limite.

    O limite de cada meia hora pode estar em três lugares: fixo na restrição, em uma reta que depende da carga e de outros fluxos ou em uma tabela. Vale o menor.
    """
    r = zipfile.ZipFile(io.BytesIO(resultado))
    fluxo, limite, preso, trechos = {}, {}, {}, {}

    def anotar(k: tuple[int, int], teto: str, peso: str) -> None:
        if (v := _mw(teto)) and abs(v) < SEM_LIMITE:
            limite[k] = min(limite.get(k, np.inf), v)
        preso[k] = max(preso.get(k, 0.0), abs(_mw(peso) or 0.0))

    for l in _linhas(r, "pdo_restoper.dat"):
        p = l.split(";")
        if len(p) > 16 and p[8].strip() == "RE" and (n := int(p[9])) in RESTRICOES and (i := int(p[2])) <= 48:
            fluxo[n, i] = _mw(p[14])
            anotar((n, i), p[15], p[16])
            if p[7].strip() in ("INTE", "CONT") and float(p[10]) > 0:  # contratos: são assim as linhas de corrente contínua de Belo Monte
                trechos.setdefault(n, set()).add(p[5].replace("INTE-", "").replace(" ", ""))
    for nome_, qual, teto, peso in (("pdo_oper_lpp.dat", 3, 5, 12), ("pdo_oper_rsttab.dat", 4, 7, 11)):
        for p in map(_campos, _linhas(r, nome_)):
            if p[0].isdigit() and int(p[0]) <= 48 and (n := int(p[qual])) in RESTRICOES:
                anotar((n, int(p[0])), p[teto], p[peso])
    certas = [n for n, q in RESTRICOES.items() if trechos.get(n) == q and all((n, i) in fluxo for i in range(1, 49))]  # o ONS pode trocar o número de uma restrição
    if not {902, 905, 982, 987} <= set(certas):
        raise ValueError("as restrições de intercâmbio do DESSEM mudaram")
    t = pd.DataFrame([{"meia": i - 1, "restricao": n, "fluxo": fluxo[n, i], "limite": limite.get((n, i), np.nan), "preso": preso[n, i]} for n in certas for i in range(1, 49)])
    if not (t["limite"].dropna().between(300, 50e3).all() and (t["fluxo"].abs() < 50e3).all()):
        raise ValueError("os limites de intercâmbio lidos do DESSEM não fazem sentido")
    return t.assign(dia=pd.Timestamp(dia))


# ---------------------------------------------------------------- a atualização

def atualizar(aviso=lambda _: None, agora: datetime | None = None) -> Relatorio:
    """O deck de amanhã, a partir das 16h, ou o de hoje, se ainda falta. Quem já está no disco não se baixa de novo."""
    rel, agora = Relatorio("acervo"), agora or datetime.now()
    if p := pausa("ccee") or pausa("acervo"):  # se a CCEE recusou esta rede em um endereço, a central não insiste no outro
        rel.bloqueio = f"Em pausa até {p['ate'][:16].replace('T', ' ')} após bloqueio da CCEE."
        return rel
    ate = agora.date() + timedelta(days=int(agora.hour >= SAI))
    primeira = not arquivo_limites(ate).parent.exists()  # quem guardava o deck antes de a central ler os limites busca o último de novo, uma vez só, para não esperar o de amanhã
    if arquivo(ate).exists() and not primeira:
        rel.iguais = 1
        return rel
    aviso(f"CCEE: procurando o DESSEM de {ate:%d/%m}")
    cliente = Cliente("acervo")

    def buscar():
        pacotes, indices = _pacotes(cliente, agora.date()), {}
        for dia in (ate, ate - timedelta(days=1)):
            if arquivo(dia).exists() and not primeira:
                return None  # o novo ainda não saiu, e o de antes já está aqui
            mes, deck = nome(dia)
            if mes in pacotes and mes not in indices:
                indices[mes] = _indice(cliente, pacotes[mes])
            if {deck, f"Resultado_{deck}"} <= indices.get(mes, {}).keys():
                aviso(f"CCEE: baixando o DESSEM de {dia:%d/%m}")
                entrada, resultado = (_arquivo(cliente, *indices[mes][x], pacotes[mes]) for x in (deck, f"Resultado_{deck}"))
                gravar_tabela(ler(entrada, resultado, dia), arquivo(dia), dias=False)
                arquivo_limites(dia).parent.mkdir(parents=True, exist_ok=True)  # com a pasta no lugar, uma leitura que falhe não faz baixar o mesmo deck a cada rodada
                try:  # sem os limites, a carga e o CMO do dia continuam valendo
                    gravar_tabela(limites(resultado, dia), arquivo_limites(dia), dias=False)
                except (ValueError, IndexError) as e:
                    rel.falhas.append(("limites de intercâmbio do DESSEM", str(e)))
                return f"dessem/{dia}.parquet", _registro(pacotes[mes])
        raise ValueError(f"o Acervo da CCEE não traz o DESSEM de {ate:%d/%m} nem o da véspera")

    _colher(rel, "deck do DESSEM", buscar)
    return rel
