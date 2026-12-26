"""Dois processos resolvendo ao mesmo tempo, cada um com a própria conexão (#355, critérios a e b).

Processos de verdade (`spawn`). A barreira os alinha a cada candidato, e a trava de escrita do
SQLite decide a ordem; nada espera por `sleep`. São várias empresas por teste, para a corrida ter
várias chances de aparecer.
"""

from pathlib import Path

import pytest
from alvo_sintetico import (
    Contagem,
    candidato_osm,
    candidato_rfb,
    contar,
    resolver_em_dois_processos,
)

from raio_x.db.sqlite import ArmazenamentoSqlite

pytestmark = pytest.mark.integracao
EMPRESAS = 20


@pytest.fixture
def pasta(tmp_path: Path) -> Path:
    destino = tmp_path / "dados"
    ArmazenamentoSqlite.abrir(destino).fechar()
    return destino


def _contar(pasta: Path) -> Contagem:
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        return contar(arm)
    finally:
        arm.fechar()


def test_mesmo_cnpj_em_dois_processos_da_uma_empresa_e_uma_unidade(pasta) -> None:
    candidatos = [candidato_rfb(n) for n in range(1, EMPRESAS + 1)]
    um, outro = resolver_em_dois_processos(pasta, candidatos, candidatos)
    assert um == outro
    assert len({company for company, _, _ in um}) == EMPRESAS
    assert _contar(pasta) == Contagem(EMPRESAS, EMPRESAS, EMPRESAS)


def test_duas_filiais_em_dois_processos_dao_uma_empresa_e_duas_unidades(pasta) -> None:
    matrizes = [candidato_rfb(n, 1) for n in range(1, EMPRESAS + 1)]
    filiais = [candidato_rfb(n, 2) for n in range(1, EMPRESAS + 1)]
    um, outro = resolver_em_dois_processos(pasta, matrizes, filiais)
    assert [c for c, _, _ in um] == [c for c, _, _ in outro]
    assert {i for _, _, i in um}.isdisjoint({i for _, _, i in outro})
    assert _contar(pasta) == Contagem(EMPRESAS, 2 * EMPRESAS, 2 * EMPRESAS)


def test_mesmo_ponto_sem_cnpj_em_dois_processos_da_uma_empresa(pasta) -> None:
    pontos = [candidato_osm(n) for n in range(1, EMPRESAS + 1)]
    um, outro = resolver_em_dois_processos(pasta, pontos, pontos)
    assert um == outro
    assert {tipo for _, tipo, _ in um} == {"company"}
    assert _contar(pasta) == Contagem(EMPRESAS, 0, EMPRESAS)
