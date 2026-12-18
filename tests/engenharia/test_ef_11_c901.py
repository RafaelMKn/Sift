import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "ef_11"


@pytest.mark.parametrize(("fixture", "esperado"), [("ok", 0), ("canario", 1)])
def test_c901_funcao_nova_com_complexidade_11(fixture, esperado, tmp_path):
    base = tmp_path / "base.txt"
    base.touch()
    resultado = subprocess.run(  # noqa: S603 — executa script local sobre fixture.
        [
            sys.executable,
            "scripts/catraca-c901.py",
            "--baseline",
            str(base),
            str(FIXTURES / f"c901-{fixture}.py"),
        ],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == esperado, resultado.stdout + resultado.stderr
    if esperado:
        assert f"c901-{fixture}.py:decidir:11" in resultado.stdout


def test_c901_rejeita_excecao_nova_mesmo_se_registrada(tmp_path):
    git = shutil.which("git")
    assert git is not None
    base = tmp_path / "base.txt"
    base.touch()
    for args in (
        ["init", "-q"],
        ["add", "--", base.name],
        [
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "base",
        ],
    ):
        subprocess.run([git, *args], cwd=tmp_path, check=True)  # noqa: S603 — repositório sintético.

    alvo = tmp_path / "exemplo.py"
    comando = [
        sys.executable,
        str(RAIZ / "scripts/catraca-c901.py"),
        "--base-git",
        "HEAD",
        "--baseline",
        base.name,
        alvo.name,
    ]
    shutil.copy(FIXTURES / "c901-ok.py", alvo)
    ok = subprocess.run(  # noqa: S603 — catraca local.
        comando, cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr

    shutil.copy(FIXTURES / "c901-canario.py", alvo)
    base.write_text("exemplo.py:decidir:11\n", encoding="utf-8")
    canario = subprocess.run(  # noqa: S603 — catraca local.
        comando, cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert canario.returncode == 1, canario.stdout + canario.stderr
    assert "a exceção cresceu ou é nova: exemplo.py:decidir" in canario.stdout
