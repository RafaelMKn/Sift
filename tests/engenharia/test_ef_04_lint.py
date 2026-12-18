"""Contrato da regra BLE001 no Ruff usado pelo projeto."""

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_04"


def test_ruff_reprova_captura_generica_sem_justificativa():
    def checar(nome):
        return subprocess.run(  # noqa: S603 — executável da venv e fixture versionada.
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--config",
                str(RAIZ / "ruff.toml"),
                str(FIXTURES / nome),
            ],
            cwd=RAIZ,
            capture_output=True,
            text=True,
            check=False,
        )

    ok = checar("ruff_ok.py")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    canario = checar("ruff_canario.py")
    assert canario.returncode == 1 and "BLE001" in canario.stdout, (
        canario.stdout + canario.stderr
    )


def test_guia_de_ruff_aponta_para_catraca_c901_separada():
    guia = (RAIZ / "docs/engenharia/lint.md").read_text(encoding="utf-8")
    assert "[plugin C901](../../verificar.d/py-c901.sh)" in guia
    assert "--extend-ignore C901" not in guia
