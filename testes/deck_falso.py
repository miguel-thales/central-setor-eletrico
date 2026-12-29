"""Um deck do DESSEM de mentira, com as linhas no formato de verdade, e um Acervo da CCEE que só responde à lista e a pedidos de pedaços."""
import io
import json
import random
import zipfile
from dataclasses import replace
from datetime import date, datetime, timedelta

import requests

from central import rede
from central.fontes import acervo

NUMERO = {"SE": 1, "S": 2, "NE": 3, "N": 4}
EXTENSO = {"SE": "Sudeste", "S": "Sul", "NE": "Nordeste", "N": "Norte"}
CARGA = {"SE": 40000, "S": 12000, "NE": 12000, "N": 8000}
# restrição -> fluxo e limite fixo e, quando há, o da reta e o da tabela, em MW, e o peso no custo. O Nordeste manda 5.000: 3.000 ao Sudeste e 2.000 ao nó do Norte,
# onde o Norte recebe 1.000 e os outros 1.000 seguem para o Sudeste pelo tronco. Belo Monte manda mais 400 pelas linhas dela.
REDE = {901: (-5000, 11000), 902: (5000, 16000), 905: (-1000, 8000), 907: (1000, 5000), 941: (-2000, 7800), 942: (400, 8000), 959: (-4000, 9000), 960: (-400, 4200),
        961: (-3000, 6000), 962: (-1000, 5000), 977: (2000, 6800), 981: (4000, 13000), 982: (3000, 99999, 10000, 9000), 987: (4000, 7000)}
DEPOIS = ((0, 2), (2, 15), (17, 7))  # do segundo dia em diante o modelo junta as horas: começo e duração de cada estágio


def _zip(arquivos: dict[str, str], hora: datetime) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for nome, texto in arquivos.items():
            z.writestr(zipfile.ZipInfo(nome, hora.timetuple()[:6]), texto.encode("latin-1"), zipfile.ZIP_DEFLATED)
    return b.getvalue()


def estagios(dias: int) -> list[tuple[float, float]]:
    """Começo e duração, em horas contadas do primeiro dia: meia hora nele, trechos longos nos outros."""
    return [(m / 2, 0.5) for m in range(48)] + [(24 * k + a, d) for k in range(1, dias) for a, d in DEPOIS]


def _limites(rede) -> dict[str, list[str]]:
    """As três tabelas em que o resultado diz o fluxo e o limite de cada restrição. rede(n, m): o que REDE traz da restrição n na meia hora m."""
    fixo, reta, tabela = [], [], []
    for i in range(1, 50):  # a 49ª é do segundo dia
        for n in REDE:
            q = rede(n, i - 1)
            fluxo, teto, da_reta, da_tabela, peso = (*q, *(None, None, 0)[len(q) - 2:])
            for trecho in sorted(acervo.RESTRICOES[n]):
                tipo, nome = ("CONT", trecho) if trecho.startswith("M") else ("INTE", f"INTE-{trecho}")
                for sinal in (1, -1):  # o sentido contrário vem junto, com o sinal trocado
                    fixo.append(f" OTIMI ;CONJUNTA ; {i:2}  ; MEDIA ;     6 ; {nome if sinal > 0 else 'INTE-X-Y':<12} ;      ; {tipo} ;   RE ;   {n} ; {sinal:7.4f} ;  -   ; {0:12.4f} ; {-99999:12.4f} ; {fluxo:12.4f} ; {teto:12.4f} ; {peso:19.5f} ;")
            if da_reta is not None:
                reta.append(f"{i:4} ;    112 ;     0 ;    {n}  ; {fluxo:10.2f} ; {da_reta:10.2f} ;    1   ; {da_reta:10.2f} ;      942   ;   RELE     ; {400:10.2f} ; {0:10.4f} ; {0:18.8f} ;")
            if da_tabela is not None:
                tabela.append(f"{i:4} ;   110 ; {'FNESE em funcao do FNXG':<50} ;     0 ;    {n}  ; {fluxo:10.2f} ; {da_tabela:10.2f}  ; {da_tabela:10.2f}  ;    RE   ;   990 ; {702:10.1f} ; {peso:18.8f} ;")
    return {"PDO_RESTOPER.DAT": ["* RESTRICOES *", *fixo], "PDO_OPER_LPP.DAT": ["* LPP *", *reta], "PDO_OPER_RSTTAB.DAT": ["* TABELAS *", *tabela]}


def deck(dia: date, dias: int = 3, carga=lambda s, h: CARGA[s], usinas=(), cmo=lambda s, h: 100.0, rodou: datetime | None = None, rede=lambda n, m: REDE[n], troca=lambda nome, texto: texto) -> tuple[bytes, bytes]:
    """Os dois zips do dia. carga(s, h) e cmo(s, h): o valor do estágio que começa na hora h. usinas: (nome, submercado, mw(h)), uma por hora. rede: ver _limites. troca: estraga um arquivo."""
    inicio = datetime.combine(dia, datetime.min.time())
    d = lambda h: (inicio + timedelta(hours=h)).day
    e, rodou = estagios(dias), rodou or inicio - timedelta(hours=6, minutes=20)
    tm = [f"TM  {d(h):02}   {int(h % 24):2}   {int(h % 1 * 2)}    {dura:5g}     0    MEDIA" for h, dura in e]
    dp = [f"DP  {NUMERO[s]:2}  {d(h):2} {int(h % 24):2} {int(h % 1 * 2)}  F       {carga(s, h):9.2f}" for s in NUMERO for h, _ in e] + [f"DP  11  {dia.day:2}  0 0  F             0.0"]
    ren = ["&XXXXXX;XXXXX ;XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX ;XXXXXXXXXX ;XXX ;X;"]
    ren += [f"EOLICA ;{i:5} ;{nome:<40} ;      9999 ;1.0 ;0; " for i, (nome, _, _) in enumerate(usinas, 1)] + [f"EOLICASUBM ;{i:5} ;{s:<2} ;" for i, (_, s, _) in enumerate(usinas, 1)]
    for i, (_, _, mw) in enumerate(usinas, 1):
        for h in range(24 * dias):
            fim = "F  ;    ;  " if h == 24 * dias - 1 else f"{d(h + 1):02} ;{(h + 1) % 24:2} ;0 "
            ren.append(f"EOLICA-GERACAO ;{i:5} ;{d(h):02} ;{h % 24:2} ;0 ;{fim};{mw(h):10g} ;")
    sist = ["*  RESULTADO POR SISTEMA", "IPER ; Pat    ; SIST ; Cmarg      ; PI_Demanda ;"] + [f"{n:4} ; MEDIA  ; {s:<4} ; {cmo(s, h) if s in NUMERO else 0:10.2f} ; {0:10.2f} ;" for n, (h, _) in enumerate(e, 1) for s in (*NUMERO, "FC")]
    pld = ["* APLICACAO DOS LIMITES *"]
    for s, nome in EXTENSO.items():
        do_dia = [(cmo(s, h) + cmo(s, h + 0.5)) / 2 for h in range(24)]
        pld += [f"Submercado;{nome};"] + [f"{linha:<17};                ;                ;" + "".join(f"{v:<8.2f};" for v in do_dia) for linha in ("CMO_SR_EA", "PLD")]
    dentro = [{"entdados.dat": tm + dp, "renovaveis.dat": ren}, {"PDO_CMOSIST.DAT": sist, "PLD_CCEE_ITER.txt": pld, **_limites(rede)}]
    return tuple(_zip({n: t for n, x in arquivos.items() if (t := troca(n, "\r\n".join(x) + "\r\n")) is not None}, rodou) for arquivos in dentro)


class Acervo:
    """O site da CCEE: a lista, por POST, e um pacote por mês de operação, em pedaços. `recusa`: o status que ele passa a responder."""

    def __init__(self, monkeypatch):
        self.pacotes: dict[str, dict[str, bytes]] = {}
        self.pedidos: list[str] = []
        self.recusa, self.endereco, self.lista = None, "https://www.ccee.org.br/documents/80415/37727456", None
        monkeypatch.setattr(requests.Session, "post", lambda _, url, data=None, **k: self._responder("lista", self._listar(data)))
        monkeypatch.setattr(requests.Session, "get", lambda _, url, headers=None, **k: self._entregar(url, headers["Range"].removeprefix("bytes=")))
        monkeypatch.setitem(rede.POLITICAS, "acervo", replace(rede.POLITICAS["acervo"], intervalo=0))

    def guardar(self, mes: str, nome: str, entrada: bytes, resultado: bytes) -> None:
        # O enchimento vem primeiro e não comprime: o índice fica longe do começo do pacote, como no de verdade.
        self.pacotes.setdefault(mes, {"leia-me.pdf": random.Random(1).randbytes(90_000)}).update({nome: entrada, f"Resultado_{nome}": resultado})

    def pacote(self, mes: str) -> bytes:
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for nome, dado in self.pacotes[mes].items():
                z.writestr(nome, dado)
        return b.getvalue()

    def _listar(self, campos: dict) -> bytes:
        assert {c.rsplit("_", 1)[-1] for c in campos} == {"resultadosPagina", "keyword", "numberPage", "initialDate", "finalDate", "fc"}
        um = lambda mes, tipo, nome: {"nomeDocumentoList": tipo, "nomeComplementar": f"{nome} - {mes[5:]}/{mes[:4]}", "anoReferencia": mes[:4], "mesReferencia": str(int(mes[5:])), "url": f"{self.endereco}/{nome}_{mes}.zip/8d1f"}
        achados = [um(mes, tipo, nome) for mes in self.pacotes for tipo, nome in ((acervo.PACOTE, "Dessem"), (acervo.PACOTE, "Dessem Sombra"), ("Deck de Preços - Decomp", "Decomp"))]
        return json.dumps(self.lista if self.lista is not None else {"total": len(achados), "results": achados}).encode()

    def _entregar(self, url: str, faixa: str) -> requests.Response:
        assert url.startswith(f"{self.endereco}/Dessem_"), url
        dado, (a, b) = self.pacote(url.rsplit("_", 1)[-1][:7]), faixa.split("-")
        a, b = (int(a), int(b)) if a else (len(dado) - int(b), len(dado) - 1)
        return self._responder(faixa, dado[a : b + 1], 206, f"bytes {a}-{b}/{len(dado)}")

    def _responder(self, pedido: str, corpo: bytes, status: int = 200, faixa: str = "") -> requests.Response:
        self.pedidos.append(pedido)
        r = requests.Response()
        r.status_code, r._content, r.url = self.recusa or status, b"negado" if self.recusa else corpo, "https://www.ccee.org.br/"
        if faixa:
            r.headers["Content-Range"] = faixa
        return r
