"""Olha o site por fora, uma vez por dia. Sai com erro, e aí o GitHub manda e-mail a quem mantém, se algo ficou parado.

Uso: python .github/vigia.py https://usuario.github.io/repositorio/
Só usa o que vem com o Python: precisa funcionar mesmo quando o resto não funciona.
"""
import json
import sys
import time
import urllib.request
from datetime import datetime

SITE = 12       # horas sem site novo: ele se refaz a cada duas
FONTE = 3 * 24  # horas sem conseguir conferir uma fonte


def horas(texto: str | None, agora: datetime) -> float:
    return (agora - datetime.fromisoformat(texto)).total_seconds() / 3600 if texto else float("inf")


def problemas(s: dict, agora: float) -> list[str]:
    """`s` é o situacao.json do site e `agora`, segundos desde 1970."""
    feito = datetime.fromisoformat(s["agora"])
    saida = []
    if (parado := (agora - s["segundos"]) / 3600) > SITE:
        saida.append(f"O site está parado há {parado:.0f} horas, desde {feito:%d/%m/%Y às %H:%M}. Veja em Actions a última execução de Atualizar o site.")
    for f in s["fontes"]:
        if (h := horas(f.get("conferido"), feito)) > FONTE:
            motivo = f.get("bloqueio") or (f"falha em {', '.join(f['falhas'][:3])}" if f.get("falhas") else "sem resposta")
            saida.append(f"{f['nome']}: {'nunca foi lida' if h == float('inf') else f'sem conferência há {h / 24:.0f} dias'} ({motivo}). O site segue com o último dado bom.")
    if s.get("erros"):
        saida.append(f"Séries que não montaram: {', '.join(sorted(s['erros']))}. A fonte pode ter mudado o formato do arquivo.")
    return saida


def main(endereco: str) -> int:
    pedido = urllib.request.Request(f"{endereco.rstrip('/')}/dados/situacao.json?{int(time.time())}", headers={"User-Agent": "vigia-da-central"})
    try:
        with urllib.request.urlopen(pedido, timeout=60) as r:
            achados = problemas(json.load(r), time.time())
    except (OSError, ValueError) as e:
        achados = [f"Não consegui ler o site: {e}"]
    for a in achados:
        print(f"::error::{a}")
    if not achados:
        print("Site em dia e todas as fontes conferidas nos últimos três dias.")
    return 1 if achados else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
