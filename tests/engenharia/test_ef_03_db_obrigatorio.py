import os
import subprocess
import sys
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "ef_03" / "db"
CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"


@pytest.mark.parametrize(
    ("caso", "codigo_ci", "resultado_ci", "motivo"),
    [
        ("sem_pgserver", 1, "1 error", "instale pgserver"),
        ("sem_psycopg", 2, "1 error", "instale o extra [db]"),
        ("skip_db", 1, "1 failed", "canário db"),
        ("skip_nao_db", 0, "1 skipped", "canário não db"),
    ],
)
@pytest.mark.parametrize("modo_ci", [False, True], ids=["local", "ci"])
def test_pytest_converte_so_skip_de_db_em_falha(
    tmp_path, caso, codigo_ci, resultado_ci, motivo, modo_ci
):
    (tmp_path / "conftest.py").write_bytes(CONFTEST.read_bytes())
    nome = "test_db_canario.py" if caso == "sem_psycopg" else "test_canario.py"
    (tmp_path / nome).write_bytes((FIXTURES / f"{caso}.py.txt").read_bytes())
    if caso == "sem_psycopg":
        # Sem outro item coletado, o pytest retorna 5 (nenhum teste executado) mesmo no modo local.
        (tmp_path / "test_ambiente.py").write_text(
            "def test_ambiente():\n    pass\n", encoding="utf-8"
        )
    if caso.startswith("sem_"):
        modulo = caso.removeprefix("sem_")
        (tmp_path / f"{modulo}.py").write_text(
            f"raise ModuleNotFoundError('dependência ausente (canário)', name={modulo!r})\n",
            encoding="utf-8",
        )

    env = os.environ.copy()
    for variavel in (
        "DATABASE_URL_TESTE",
        "SIFT_CI_DB_OBRIGATORIO",
        "PYTEST_ADDOPTS",
        "PYTEST_PLUGINS",
    ):
        env.pop(variavel, None)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    if modo_ci:
        env["SIFT_CI_DB_OBRIGATORIO"] = "1"
    processo = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs"],
        check=False,
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    saida = processo.stdout + processo.stderr
    assert motivo in saida, saida
    assert processo.returncode == (codigo_ci if modo_ci else 0), saida
    assert (resultado_ci if modo_ci else "1 skipped") in saida, saida
    assert ("SIFT_CI_DB_OBRIGATORIO=1" in saida) == (modo_ci and codigo_ci != 0), saida
