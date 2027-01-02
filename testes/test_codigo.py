"""O instalador aceita o Python 3.11, e o GitHub testa no 3.12: o que só vale no mais novo não pode entrar."""
import sys
import tokenize
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(sys.version_info < (3, 12), reason="no 3.11, o arquivo nem abriria")
def test_textos_com_chaves_abrem_no_python_3_11():
    """Até o 3.11, dentro das chaves de um f-string não se repete a aspa de fora, nem há barra invertida ou mudança de linha."""
    so_no_novo = []
    for arquivo in (a for pasta in ("central", "testes") for a in (RAIZ / pasta).rglob("*.py")):
        fora = []  # a aspa de cada f-string aberto
        with arquivo.open("rb") as f:
            for t in tokenize.tokenize(f.readline):
                texto = t.string.lstrip("rRbBfFuU") if t.type in (tokenize.STRING, tokenize.FSTRING_START) else ""
                if t.type == tokenize.FSTRING_END:
                    fora.pop()
                elif any(texto.startswith(a) for a in fora) or (fora and (t.type == tokenize.STRING and "\\" in texto or t.type in (tokenize.NL, tokenize.COMMENT) and len(fora[-1]) == 1)):
                    so_no_novo.append(f"{arquivo.relative_to(RAIZ).as_posix()}:{t.start[0]}")
                if t.type == tokenize.FSTRING_START:
                    fora.append(texto)
    assert so_no_novo == []
