"""Banco semeado uma vez e copiado para cada teste de gravação das listas (#320)."""

import shutil

import pytest
from listas_gravadas_suporte import Banco, semear


@pytest.fixture(scope="session")
def pasta_de_listas(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("listas") / "banco"
    semear(pasta)
    return pasta


@pytest.fixture
def banco(pasta_de_listas, tmp_path):
    pasta = tmp_path / "saida" / "banco"
    shutil.copytree(pasta_de_listas, pasta)
    b = Banco(pasta)
    yield b
    b.arm.fechar()
