import json
import subprocess
import sys
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "ef_11"
CATRACA = Path(__file__).resolve().parents[2] / "scripts" / "catraca-metricas.py"


def medir(formato, relatorio, piso):
    return subprocess.run(  # noqa: S603 — Python e script locais, com fixtures controladas.
        [sys.executable, str(CATRACA), formato, str(relatorio), str(piso)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cobertura_python_avisa_se_sobe_e_falha_se_cai(tmp_path):
    piso = tmp_path / "piso.txt"
    piso.write_text("87.40\n", encoding="utf-8")

    ok = medir("python", FIXTURES / "cobertura-ok.json", piso)
    assert ok.returncode == 0, ok.stderr
    assert "87.50%" in ok.stdout and "suba o piso" in ok.stdout

    canario = medir("python", FIXTURES / "cobertura-canario.json", piso)
    assert canario.returncode == 1, canario.stderr
    assert "75.00%" in canario.stdout and "abaixo do piso" in canario.stdout


def test_cobertura_web_reprova_uma_metrica_abaixo_do_piso(tmp_path):
    piso = tmp_path / "piso.txt"
    piso.write_text("lines=75.00\nstatements=75.00\nfunctions=75.00\nbranches=75.00\n")

    ok = medir("web", FIXTURES / "web-ok.json", piso)
    assert ok.returncode == 0, ok.stderr

    canario = medir("web", FIXTURES / "web-canario.json", piso)
    assert canario.returncode == 1, canario.stderr
    assert "branches: 50.00%" in canario.stdout and "abaixo do piso" in canario.stdout


@pytest.mark.parametrize(("faltam", "exit_esperado"), [(10_000, 0), (10_001, 1)])
def test_diff_cover_exige_80_por_cento_antes_do_arredondamento(
    faltam, exit_esperado, tmp_path
):
    relatorio = tmp_path / "diff.json"
    relatorio.write_text(
        json.dumps(
            {
                "total_percent_covered": 80.00,
                "total_num_lines": 50_000,
                "total_num_violations": faltam,
            }
        )
    )
    resultado = subprocess.run(  # noqa: S603 — Python e relatório sintético locais.
        [sys.executable, str(CATRACA), "diff", str(relatorio)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == exit_esperado, resultado.stdout + resultado.stderr
