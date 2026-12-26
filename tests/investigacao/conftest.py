"""Os testes da investigação reaproveitam o site falso do conector e o orquestrador durável (#350)."""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

TESTES = Path(__file__).resolve().parent.parent
sys.path[:0] = [
    str(TESTES / "execucao"),
    str(TESTES / "site"),
    str(TESTES / "orquestracao"),
]

from raio_x.db.sqlite import ArmazenamentoSqlite  # noqa: E402


@pytest.fixture
def arm(tmp_path: Path) -> Iterator[ArmazenamentoSqlite]:
    armazenamento = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    yield armazenamento
    armazenamento.fechar()
