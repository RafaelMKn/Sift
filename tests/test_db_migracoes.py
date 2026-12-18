"""Migrações do banco (ADR 0003): SQL numerado, aplicado em ordem e uma vez só."""

import pytest

from raio_x.db.migracoes import migrar

pytestmark = [pytest.mark.db, pytest.mark.integracao]


def _tabelas(conn):
    return {
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
        )
    }


def test_migrar_cria_as_tabelas_do_adr_0003(conn):
    migrar(conn)
    esperadas = {
        "lote",
        "parceiro",
        "entrada",
        "revisor",
        "execucao",
        "etapa",
        "liberacao",
        "evidencia",
        "fato",
        "avaliacao_dimensao",
        "validade",
        "achado",
        "pendencia",
        "decisao_hil",
        "produto",
        "fit",
        "fonte_externa",
        "review",
        "snapshot_fila",
    }
    assert esperadas <= _tabelas(conn)


def test_migrar_de_novo_nao_reaplica_nada(conn):
    assert migrar(conn) == ["0001_schema"]
    assert migrar(conn) == []
