import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "ef_18" / "dod"


@pytest.mark.parametrize(
    ("caso", "erro"),
    [
        ("ok", ""),
        ("sem-check", "informe um check ou o marcador manual"),
        ("arquivo-inexistente", "arquivo inexistente"),
        ("vigente", ""),
    ],
)
def test_cada_item_da_dod_aponta_para_check_ou_e_manual(caso, erro):
    argumentos = [] if caso == "vigente" else [str(FIXTURES / f"{caso}.md")]
    resultado = subprocess.run(  # noqa: S603 — script versionado e fixtures locais
        [sys.executable, "scripts/checar-dod.py", *argumentos],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == int(bool(erro)), resultado.stdout + resultado.stderr
    if erro:
        assert f"{caso}.md:3:" in resultado.stderr
        assert erro in resultado.stderr
