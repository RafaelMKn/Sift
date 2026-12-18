import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/checar-titulo-pr.sh"
BASH = shutil.which("bash") or "bash"


@pytest.mark.parametrize(
    ("titulo", "codigo"),
    [
        pytest.param("fix(coleta): corrige origem", 0, id="ok"),
        pytest.param("feat!: altera contrato", 0, id="breaking"),
        pytest.param("ajusta coisas", 1, id="canario"),
        pytest.param("fix(coleta): ", 1, id="sem-descricao"),
    ],
)
def test_check_de_titulo_conventional(titulo, codigo):
    resultado = subprocess.run(  # noqa: S603 — script versionado com título da fixture.
        [BASH, str(SCRIPT), titulo],
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )
    assert resultado.returncode == codigo, resultado.stderr
    if codigo:
        assert "Conventional Commits" in resultado.stderr
