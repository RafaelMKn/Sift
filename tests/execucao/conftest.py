"""Fixtures das execuções duráveis (#145)."""

import pytest

from raio_x.db.sqlite import ArmazenamentoSqlite


@pytest.fixture
def arm(tmp_path):
    armazenamento = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    yield armazenamento
    armazenamento.fechar()
