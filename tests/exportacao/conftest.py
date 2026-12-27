"""Banco semeado uma vez e copiado para cada teste da entrega (#331)."""

import pytest
from exportacao_suporte import WS_A, WS_B, Banco, copiar


@pytest.fixture(scope="session")
def pasta_da_entrega(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("entrega") / "banco"
    b = Banco(pasta, "semente")
    b.semear(WS_A)
    b.semear(WS_B)
    b.arm.fechar()
    return pasta


@pytest.fixture
def banco(pasta_da_entrega, tmp_path):
    b = copiar(pasta_da_entrega, tmp_path / "saida" / "banco")
    yield b
    b.arm.fechar()
