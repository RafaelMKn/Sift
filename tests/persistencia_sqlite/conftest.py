"""Fixtures da fundação transacional (#102)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import count

import pytest

from sinteticos import INICIO

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import ServicoEmpresas
from raio_x.observacoes import ServicoObservacoes


@dataclass
class Servicos:
    armazenamento: ArmazenamentoSqlite
    empresas: ServicoEmpresas
    observacoes: ServicoObservacoes


@pytest.fixture
def servicos(tmp_path):
    relogio = count()
    ids = count(1)

    def agora() -> datetime:
        return INICIO + timedelta(seconds=next(relogio))

    def novo_id() -> str:
        return f"id{next(ids):04d}"

    armazenamento = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    yield Servicos(
        armazenamento,
        ServicoEmpresas(armazenamento.empresas, agora=agora, novo_id=novo_id),
        ServicoObservacoes(armazenamento.observacoes, agora=agora, novo_id=novo_id),
    )
    armazenamento.fechar()
