"""Mileto, a Central do Setor Elétrico: dados abertos de ONS, CCEE e ANEEL em um só lugar.

Uso em notebook:

    from central import serie, series_disponiveis
    ena = serie("ena.subsistema", "SE")          # DataFrame indexado por data
    series_disponiveis()                         # o que existe e com quais campos
"""

__version__ = "0.1.0"


def serie(id: str, dim: str | None = None, de: str | None = None, ate: str | None = None):
    """Devolve uma série normalizada como DataFrame (índice = data)."""
    from .series import ler

    return ler(id, dim, de, ate)


def series_disponiveis():
    """Lista as séries com fonte, frequência, campos e período coberto."""
    import pandas as pd

    from .series import descrever

    return pd.DataFrame(descrever()).set_index("id")
