"""Regressão da #159: o Postgres embutido dos testes não deixa o cluster no TMPDIR.

Cada teste roda uma sessão de pytest num subprocesso, com o `tests/conftest.py` real
e um TMPDIR próprio, e conta as pastas `raio-x-pg-` que sobram depois dela.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.db

CONFTEST = Path(__file__).resolve().parent / "conftest.py"
PREFIXO = "raio-x-pg-"

TESTE_QUE_PASSA = """
def test_usa_postgres(conn):
    assert conn.execute("SELECT 1").fetchone() == (1,)
"""

TESTE_QUE_FALHA = """
def test_usa_postgres_e_falha(conn):
    conn.execute("SELECT 1")
    assert False, "falha proposital da sessão de teste"
"""


def _processos_com(trecho: str) -> list[str]:
    """Linhas de comando de processos vivos que citam `trecho` (só em Linux)."""
    achados = []
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            texto = cmdline.read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if trecho in texto:
            achados.append(texto)
    return achados


def _sessao_isolada(tmp_path: Path, testes: str):
    """Roda `pytest` num projeto mínimo com o conftest real e TMPDIR isolado."""
    projeto = tmp_path / "projeto"
    tmpdir = tmp_path / "tmpdir"
    projeto.mkdir()
    tmpdir.mkdir()
    shutil.copy(CONFTEST, projeto / "conftest.py")
    (projeto / "test_amostra.py").write_text(testes, encoding="utf-8")
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"DATABASE_URL_TESTE", "SIFT_PYTEST_FASE", "SIFT_CI_DB_OBRIGATORIO"}
        and not k.startswith(("PYTEST_", "COV_CORE_", "COVERAGE_"))
    }
    env.update(TMPDIR=str(tmpdir), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    resultado = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "test_amostra.py",
        ],
        cwd=projeto,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return resultado, sorted(p.name for p in tmpdir.glob(f"{PREFIXO}*")), tmpdir


def test_issue_159_sessao_com_postgres_nao_deixa_cluster_no_tmpdir(tmp_path):
    pytest.importorskip("pgserver")
    pytest.importorskip("psycopg")
    resultado, sobras, tmpdir = _sessao_isolada(tmp_path, TESTE_QUE_PASSA)

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "1 passed" in resultado.stdout
    assert sobras == [], f"clusters que sobraram no TMPDIR: {sobras}"
    assert _processos_com(str(tmpdir)) == []


def test_issue_159_sessao_com_falha_tambem_remove_o_cluster(tmp_path):
    pytest.importorskip("pgserver")
    pytest.importorskip("psycopg")
    resultado, sobras, tmpdir = _sessao_isolada(
        tmp_path, TESTE_QUE_PASSA + TESTE_QUE_FALHA
    )

    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "1 failed, 1 passed" in resultado.stdout
    assert sobras == [], f"clusters que sobraram no TMPDIR: {sobras}"
    assert _processos_com(str(tmpdir)) == []
