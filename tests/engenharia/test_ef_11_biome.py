import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "ef_11"


@pytest.mark.parametrize(("fixture", "esperado"), [("ok", 0), ("canario", 1)])
def test_biome_reprova_nova_funcao_acima_de_15(fixture, esperado, tmp_path):
    shutil.copy(RAIZ / "biome.json", tmp_path)
    alvo = tmp_path / "web" / "src"
    alvo.mkdir(parents=True)
    shutil.copy(FIXTURES / f"biome-{fixture}.ts", alvo / "exemplo.ts")
    (tmp_path / "baseline.txt").touch()
    resultado = subprocess.run(  # noqa: S603 — Biome do lockfile e código TS sintético.
        [
            sys.executable,
            str(RAIZ / "scripts/catraca-biome.py"),
            "--biome",
            str(RAIZ / "web/node_modules/.bin/biome"),
            "--baseline",
            "baseline.txt",
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
        text=True,
    )
    assert resultado.returncode == esperado, resultado.stdout + resultado.stderr
    if esperado:
        assert "exemplo.ts" in resultado.stdout and ":21" in resultado.stdout
