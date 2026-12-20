import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# Permite rodar `pytest` sem instalar o pacote (pyproject também define pythonpath).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


# ------------------------------------------------------------------ fases do pytest-xdist (#124)
FASES = ("paralela", "serie")


def filtrar_por_fase(fase, items):
    """Separa os testes da fase. Sem fase, tudo roda (o `pytest` simples não muda).

    `serie` marca os testes que medem tempo de relógio: rodam sozinhos, depois da fase
    paralela, porque a disputa por CPU atrasa o servidor sintético e quebra a folga.
    """
    if not fase:
        return list(items), []
    if fase not in FASES:
        raise pytest.UsageError(
            f"SIFT_PYTEST_FASE inválida: {fase!r} (use {' ou '.join(FASES)})."
        )
    mantidos, descartados = [], []
    for item in items:
        e_serie = item.get_closest_marker("serie") is not None
        (mantidos if e_serie == (fase == "serie") else descartados).append(item)
    return mantidos, descartados


def pytest_collection_modifyitems(config, items):
    mantidos, descartados = filtrar_por_fase(os.environ.get("SIFT_PYTEST_FASE"), items)
    if descartados:
        config.hook.pytest_deselected(items=descartados)
        items[:] = mantidos


# ------------------------------------------------------------------ banco (ADR 0003)
def pytest_configure(config):
    # Os canários do EF.03 exercitam este conftest sem o pyproject do projeto.
    if config.inipath is None:
        config.addinivalue_line("markers", "db: usa um banco de dados de teste")


def _reprovar_skip_db(report):
    if os.environ.get("SIFT_CI_DB_OBRIGATORIO") != "1" or not report.skipped:
        return
    if hasattr(report, "wasxfail"):
        return
    report.outcome = "failed"
    caminho, linha, motivo = report.longrepr
    report.longrepr = (
        f"{caminho}:{linha}: SIFT_CI_DB_OBRIGATORIO=1 proíbe skip de db: {motivo}"
    )


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_make_collect_report(collector):
    report = yield
    # Alguns módulos de banco importam psycopg antes de existirem itens ou marcadores.
    if isinstance(collector, pytest.Module) and collector.path.match("test_db_*.py"):
        _reprovar_skip_db(report)
    return report


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    report = yield
    usa_postgres = isinstance(item, pytest.Function) and "_pg_url" in item.fixturenames
    if usa_postgres or item.get_closest_marker("db") or item.path.match("test_db_*.py"):
        _reprovar_skip_db(report)
    return report


@pytest.fixture(scope="session")
def _pg_url():
    """Postgres para os testes: DATABASE_URL_TESTE, ou um Postgres embutido (pgserver)."""
    url = os.environ.get("DATABASE_URL_TESTE")
    if url:
        yield url
        return
    pgserver = pytest.importorskip(
        "pgserver", reason="instale pgserver ou defina DATABASE_URL_TESTE"
    )
    # `cleanup_mode="delete"` para o servidor e apaga a pasta de dados; o `finally` repete
    # a remoção para o caso de teste que falha, de erro ao subir o servidor ou de parada
    # que não chegou ao fim (#159). O modo `"stop"` deixava uma pasta `raio-x-pg-*` por sessão.
    pgdata = Path(tempfile.mkdtemp(prefix="raio-x-pg-"))
    try:
        servidor = pgserver.get_server(pgdata, cleanup_mode="delete")
        try:
            yield servidor.get_uri()
        finally:
            servidor.cleanup()
    finally:
        shutil.rmtree(pgdata, ignore_errors=True)


@pytest.fixture
def conn(_pg_url):
    """Conexão num schema vazio e descartável por teste."""
    psycopg = pytest.importorskip("psycopg")
    import uuid

    schema = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(_pg_url, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        c.execute(f"SET search_path TO {schema}, public")
        try:
            yield c
        finally:
            c.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def db_url(_pg_url, conn):
    """DATABASE_URL que aponta para o schema descartável de `conn`."""
    from urllib.parse import quote

    schema = conn.execute("SELECT current_schema()").fetchone()[0]
    sep = "&" if "?" in _pg_url else "?"
    return f"{_pg_url}{sep}options={quote(f'-csearch_path={schema}')}"
