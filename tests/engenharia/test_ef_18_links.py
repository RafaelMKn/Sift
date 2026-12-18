import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "ef_18" / "links"


@pytest.mark.parametrize(
    "caso", ["ok", "arquivo-quebrado", "ancora-quebrada", "vigentes"]
)
def test_links_internos_offline(caso):
    ci = any(
        os.environ.get(variavel) == "true" for variavel in ("CI", "GITHUB_ACTIONS")
    )
    if (
        not ci
        and not shutil.which("lychee")
        and not (RAIZ / ".venv/bin/lychee").is_file()
    ):
        pytest.skip("lychee ausente no PATH; veja CONTRIBUTING.md")
    argumentos = [] if caso == "vigentes" else [str(FIXTURES / f"{caso}.md")]
    bash = shutil.which("bash")
    assert bash is not None, "bash ausente no PATH"
    resultado = subprocess.run(  # noqa: S603 — plugin e fixtures versionados
        [bash, "verificar.d/docs-links.sh", *argumentos],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=False,
    )
    saida = resultado.stdout + resultado.stderr
    if caso in {"arquivo-quebrado", "ancora-quebrada"}:
        assert resultado.returncode == 2, saida
        assert "inexistente" in saida
    else:
        assert resultado.returncode == 0, saida
        assert "0 Errors" in saida
