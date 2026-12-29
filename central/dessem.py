"""O deck do DESSEM na conta da central: a carga, a eólica e a solar com que o ONS rodou o modelo e o custo marginal (CMO) que ele deu.

O deck que forma o PLD de um dia vai até a sexta-feira: o de sábado cobre sete dias, o de sexta, um. O primeiro dia dele é o programa do ONS, e o
preço desse dia já é o PLD. Os outros são a previsão de quem opera o sistema, com o que a central não enxerga: a rede, as usinas em manutenção e o
valor da água.

A central não troca a conta dela pela do deck: mistura as duas, porque juntas elas erram menos do que cada uma sozinha. Os pesos vieram dos sábados
de 2026 (prova.py). Conforme o ONS publica programas mais novos do que o deck, ele pesa menos, e depois de três dias sai da conta.

O deck não é dado aberto (ver fontes/acervo.py): o site mostra a conta feita com ele, não a tabela. Sem mistura só aparecem, hora a hora, a solar do SIN
do segundo ao quarto dia; enquanto os portais não os trazem, o programa do ONS e o PLD do primeiro dia; e o fluxo e o limite de cada caminho entre os submercados (intercambio.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

import numpy as np
import pandas as pd

from . import vento
from .deposito import con, ler_parquet, manifesto
from .fontes import acervo

PARTES = ("carga", "eolica", "solar")
PESO = {"carga": (1, 0.6, 0.5, 0.5, 0.4, 0.3, 0.3), "eolica": (1, 0.7, 0.7, 0.6, 0.6, 0.5, 0.5), "solar": (1, 1, 1, 1, 0.9, 0.9, 0.9)}  # do deck, em cada dia depois do primeiro
NO_DIA, NOS_OUTROS = 4.0, 0.5    # no PLD, quanto vale uma hora do deck perto de uma hora de hoje: a do dia estimado e as dos outros dias
VALE = 3                         # dias de idade até o deck sair da conta


@dataclass(frozen=True)
class Deck:
    """As tabelas são [dia x hora]; carga e geração, do SIN, em MW."""
    dia: pd.Timestamp                  # o primeiro
    rodou: pd.Timestamp                # quando saiu o resultado do modelo
    partes: dict[str, pd.DataFrame]
    estagio: pd.DataFrame              # do segundo dia em diante o modelo junta horas parecidas: as do mesmo estágio têm o mesmo número
    cmo: dict[str, pd.DataFrame]       # submercado -> R$/MWh
    pld: dict[str, np.ndarray]         # submercado -> [hora], só do primeiro dia

    @property
    def dias(self) -> pd.DatetimeIndex:
        return self.estagio.index

    def carimbo(self) -> dict:
        """De quando ele é, até onde vai e quando a central o leu, para a página dizer."""
        dia = self.dia.date()
        lido = manifesto().get(f"dessem/{dia}.parquet", {}).get("baixado") or datetime.fromtimestamp(acervo.arquivo(dia).stat().st_mtime).isoformat(timespec="seconds")
        return {"dia": dia.isoformat(), "ate": self.dias[-1].date().isoformat(), "rodou": self.rodou.isoformat(timespec="minutes"), "lido": lido}

    def frescor(self, ultimo: pd.Timestamp) -> float:
        """De 1 a 0: quanto o deck ainda vale quando o ONS já informou até o dia `ultimo`."""
        idade = max((ultimo - self.dia).days, 0)
        return 0.0 if idade > VALE else 1 / (1 + idade)

    def em_blocos(self, t: pd.DataFrame) -> pd.DataFrame:
        """A média de cada estágio, repetida nas horas dele."""
        e, v = self.estagio.loc[t.index].to_numpy().ravel(), t.to_numpy(float).ravel()
        return pd.DataFrame((np.bincount(e, v)[e] / np.bincount(e)[e]).reshape(t.shape), index=t.index, columns=t.columns)

    def misturar(self, parte: str, da_central: pd.DataFrame, ultimo: pd.Timestamp) -> pd.DataFrame:
        """A conta da central com a previsão do deck nos dias que ele cobre. ultimo: o último dia que o ONS já informou."""
        dias, vale = da_central.index.intersection(self.dias), self.frescor(ultimo)
        if not vale or not len(dias):
            return da_central
        x, do_deck = da_central.loc[dias], self.partes[parte].loc[dias]
        if parte == "carga":  # a do deck é uma só em cada estágio: fica a média dele, com a forma que a central dá às horas
            do_deck = do_deck * x / self.em_blocos(x)
        peso = vale * np.array([PESO[parte][min((d - self.dia).days, 6)] for d in dias])[:, None]
        saida = da_central.copy()
        saida.loc[dias] = peso * do_deck + (1 - peso) * x
        return saida

    def liquida(self) -> pd.DataFrame:
        """A carga líquida que o modelo atendeu em cada estágio, em MW: é ela que faz par com o CMO."""
        return self.partes["carga"] - self.em_blocos(self.partes["eolica"]) - self.em_blocos(self.partes["solar"])


def ler(dia: date) -> Deck:
    with con() as c:
        t = c.execute(f"select * from {ler_parquet([acervo.arquivo(dia)])}").df()
    grade = lambda q, coluna: q.pivot_table(index="dia", columns="hora", values=coluna, aggfunc="sum").rename_axis(index=None, columns=None)
    cada = dict(list(t.groupby("dim")))
    return Deck(pd.Timestamp(dia), pd.Timestamp(t["rodou"].iloc[0]), {c: grade(t, c) for c in PARTES}, grade(cada["SE"], "estagio").astype(int), {s: grade(q, "cmo") for s, q in cada.items()},
                {s: q.loc[q["dia"] == pd.Timestamp(dia)].sort_values("hora")["pld"].to_numpy() for s, q in cada.items()})


def abrir() -> Deck | None:
    """O deck mais novo. None: a central não o busca ou ainda não o tem, e a conta segue sem ele."""
    dias = acervo.guardados() if acervo.ligado() else []
    return ler(dias[-1]) if dias else None


def teste() -> dict | None:
    """Os dias em que prova.py refez a conta com o deck e sem ele, por distância até o primeiro dia dele. Os erros estão nas tabelas `_deck` e `_sem_deck`."""
    z = vento.abrir()
    if "erro_pld_deck" not in z:
        return None
    n, so_sabado = z["origens_deck"].size, {int(d) for d in pd.DatetimeIndex(z["origens_deck"]).day_of_week} == {5}
    return {"antecedencias": z["antecedencias_deck"].tolist(), "casos": z["casos_deck"].tolist(), "de": str(z["periodo_deck"][0]), "ate": str(z["periodo_deck"][1]), "testados": f"{n} {'sábados' if so_sabado else 'dias'}", "so_sabado": so_sabado}
