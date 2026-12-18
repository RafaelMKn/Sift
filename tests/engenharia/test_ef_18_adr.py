import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "ef_18" / "adr"


@pytest.mark.parametrize(
    ("caso", "codigo"),
    [
        ("ok", 0),
        ("sem-status", 1),
        ("status-invalido", 1),
        ("rascunho", 1),
        ("status-vazio", 1),
        ("vigentes", 0),
    ],
)
def test_status_do_adr(caso, codigo):
    argumentos = [] if caso == "vigentes" else [str(FIXTURES / caso)]
    resultado = subprocess.run(  # noqa: S603 — script versionado e fixtures locais
        [sys.executable, "scripts/checar-adr.py", *argumentos],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == codigo, resultado.stdout + resultado.stderr
    if codigo:
        assert "0001-exemplo.md" in resultado.stderr
        assert "Status" in resultado.stderr
