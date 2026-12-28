"""Olha o site por fora, uma vez por dia. Se achar o que avisar, sai com erro, e aí o GitHub manda e-mail a quem mantém.

Uso: python .github/vigia.py https://usuario.github.io/repositorio/
Só usa o que vem com o Python: precisa funcionar mesmo quando o resto não funciona.
"""
import json
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

SITE = 12  # horas sem site novo: ele se refaz a cada duas
FONTE = 3  # dias sem conseguir conferir uma fonte
SERIE = 7  # dias além do prazo em que a fonte costuma publicar
LIMITES = Path(__file__).resolve().parent.parent / "referencias" / "limites_pld.csv"


def cobrar(dias: int, limite: int) -> bool:
    """O que não depende de quem mantém o site vira e-mail no dia em que passa do limite e depois uma vez por semana."""
    return dias >= limite and (dias - limite) % 7 == 0


def problemas(s: dict, agora: float) -> list[tuple[bool, str]]:
    """O que está errado e se é dia de mandar e-mail. `s` é o situacao.json do site e `agora`, segundos desde 1970."""
    feito, saida, paradas = datetime.fromisoformat(s["agora"]), [], []
    if (parado := (agora - s["segundos"]) / 3600) > SITE:
        saida.append((True, f"O site está parado há {parado:.0f} horas, desde {feito:%d/%m/%Y às %H:%M}. Veja em Actions a última execução de Atualizar o site."))
    for f in s["fontes"]:
        dias = (feito.date() - datetime.fromisoformat(f["conferido"]).date()).days if f.get("conferido") else None
        if dias is not None and dias < FONTE:
            continue
        opcional = f.get("opcional")  # nenhuma série depende dela, e a central faz a conta sem ela
        if opcional and dias is None:
            continue  # nunca respondeu à rede do GitHub: não há o que consertar aqui
        if not opcional:
            paradas.append(f["nome"])
        motivo = f.get("bloqueio") or (f"falha em {', '.join(f['falhas'][:3])}" if f.get("falhas") else "sem resposta")
        segue = "O site segue com a conta da própria central." if opcional else "O site segue com o último dado bom."
        saida.append((dias is None or cobrar(dias, FONTE), f"{f['nome']}: {'nunca foi lida' if dias is None else f'sem conferência há {dias} dias'} ({motivo}). {segue}"))
    if s.get("erros"):
        saida.append((True, f"Séries que não montaram: {', '.join(sorted(s['erros']))}. A fonte pode ter mudado o formato do arquivo."))
    if s.get("fora"):
        saida.append((True, f"Partes que ficaram fora do site: {', '.join(s['fora'][:12])}. O motivo está em Actions, no passo Gerar o site."))
    tarde = [x for x in s.get("series", []) if x.get("atraso", 0) >= SERIE and not any(p.startswith(x["fonte"]) for p in paradas)]
    if tarde:
        saida.append((any(cobrar(x["atraso"], SERIE) for x in tarde), "Séries que a fonte parou de publicar ou mudou de lugar: " + ", ".join(f"{x['nome']}, até {x['fim'][:10]}" for x in tarde) + "."))
    return saida


def falta_limite(hoje: date, linhas: list[str]) -> list[tuple[bool, str]]:
    """Os limites do PLD são o único dado digitado. A ANEEL publica os do ano seguinte em meados de dezembro, e a cobrança começa no dia 26."""
    ano = (hoje + timedelta(days=6)).year
    if any(l.startswith(f"{ano};") for l in linhas):
        return []
    return [(cobrar((hoje - date(ano - 1, 12, 26)).days, 0),
             f"Faltam o piso e os tetos do PLD de {ano}. Copie do despacho da ANEEL para uma linha nova em referencias/limites_pld.csv: o próprio GitHub edita o arquivo.")]


def main(endereco: str) -> int:
    pedido = urllib.request.Request(f"{endereco.rstrip('/')}/dados/situacao.json?{int(time.time())}", headers={"User-Agent": "vigia-da-central"})
    try:
        with urllib.request.urlopen(pedido, timeout=60) as r:
            achados = problemas(json.load(r), time.time())
    except (OSError, ValueError) as e:
        achados = [(True, f"Não consegui ler o site: {e}")]
    achados += falta_limite(date.today(), LIMITES.read_text("utf-8-sig").splitlines())
    for avisar, texto in achados:
        print(f"::{'error' if avisar else 'warning'}::{texto}")
    if not achados:
        print("Site em dia, fontes conferidas nos últimos três dias, limites do PLD preenchidos.")
    return int(any(avisar for avisar, _ in achados))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
