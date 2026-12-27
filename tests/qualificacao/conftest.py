"""Banco semeado uma vez e copiado para cada teste de gravação (#319)."""

import shutil

import pytest
from qualificacao_gravada_suporte import Banco


@pytest.fixture(scope="session")
def pasta_semeada(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("semeado") / "banco"
    b = Banco(pasta)
    b.semear()
    b.arm.fechar()
    return pasta


@pytest.fixture
def banco(pasta_semeada, tmp_path):
    pasta = tmp_path / "saida" / "banco"
    shutil.copytree(pasta_semeada, pasta)
    b = Banco(pasta)
    yield b
    b.arm.fechar()
