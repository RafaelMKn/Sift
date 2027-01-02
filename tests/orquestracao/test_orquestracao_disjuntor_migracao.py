"""Migração 0009 (#216): aplica sobre a 0001 a 0008 com dados, desfaz em falha e guarda a chave."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from gatilhos_da_0020 import sem_os_trocados

from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite

PASTA = Path(banco.__file__).parent / "migrations" / "sqlite" / "transacional"
ARQUIVO = "0009_disjuntor_por_fonte.sql"


def _pasta(tmp_path: Path, nome: str, ate_0008: bool = True) -> Path:
    pasta = tmp_path / nome
    pasta.mkdir()
    for arquivo in PASTA.glob("000[1-8]_*.sql"):
        (pasta / arquivo.name).write_bytes(arquivo.read_bytes())
    return pasta


@pytest.fixture
def conexao(tmp_path: Path):
    with closing(sqlite3.connect(tmp_path / "x.db", isolation_level=None)) as tx:
        tx.execute("PRAGMA foreign_keys = ON")
        banco.aplicar_migracoes(tx, _pasta(tmp_path, "ate-0008"))
        tx.execute(
            "INSERT INTO orcamento (workspace_id, orcamento_id, limite_acoes, limite_ms,"
            " limite_bytes, limite_tokens, criado_em) VALUES ('ws-a', 'o', 1, 1, 1, 0, 'x')"
        )
        yield tx


def test_issue_216_0009_preserva_esquema_e_dados_e_nao_reaplica(conexao) -> None:
    antes = set(conexao.iterdump())
    assert banco.aplicar_migracoes(conexao, PASTA) == [
        "0009_disjuntor_por_fonte",
        "0010_posse_do_orquestrador",
        "0011_gatilhos_do_orcamento",
        "0012_oportunidades",
        "0013_qualificacao",
        "0014_listas",
        "0015_ranking",
        "0016_exportacoes",
        "0017_chave_de_marca",
        "0018_confirmacao_de_site",
        "0019_preparacao_por_empresa",
        "0020_exclusao_de_contato",
        "0021_icp_historico",
        "0022_escala_e_criterios_do_fit",
    ]
    assert sem_os_trocados(antes) <= set(conexao.iterdump())
    assert conexao.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conexao.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert banco.aplicar_migracoes(conexao, PASTA) == []


def test_issue_216_falha_no_meio_da_0009_desfaz_tudo(conexao, tmp_path) -> None:
    ruim = _pasta(tmp_path, "ruim")
    texto = (PASTA / ARQUIVO).read_text(encoding="utf-8")
    inicio, resto = texto.split("CREATE TRIGGER disjuntor_fonte_sem_delete", 1)
    (ruim / ARQUIVO).write_text(
        inicio
        + "CREATE TABLE orcamento (x TEXT);\n"
        + "CREATE TRIGGER disjuntor_fonte_sem_delete"
        + resto,
        encoding="utf-8",
    )
    antes = tuple(conexao.iterdump())
    with pytest.raises(banco.ErroPersistencia, match="0009_disjuntor_por_fonte"):
        banco.aplicar_migracoes(conexao, ruim)
    assert tuple(conexao.iterdump()) == antes


@pytest.mark.parametrize("recursivos", ["OFF", "ON"])
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE disjuntor_fonte SET fonte = 'outra'",
        "UPDATE disjuntor_fonte SET workspace_id = 'ws-b'",
        "UPDATE OR REPLACE disjuntor_fonte SET workspace_id = 'ws-b'",
        "DELETE FROM disjuntor_fonte",
        "INSERT OR REPLACE INTO disjuntor_fonte VALUES ('ws-a', 'f', 0, 0, NULL, NULL)",
        "REPLACE INTO disjuntor_fonte VALUES ('ws-a', 'f', 0, 0, NULL, NULL)",
        "INSERT INTO disjuntor_fonte VALUES ('ws-a', 'f', 0, 0, NULL, NULL)"
        " ON CONFLICT DO UPDATE SET falhas = 0",
    ],
)
def test_issue_216_chave_e_linha_resistem_a_sql_direto(
    tmp_path: Path, sql: str, recursivos: str
) -> None:
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    try:
        arm.tx.execute(f"PRAGMA recursive_triggers = {recursivos}")
        arm.tx.execute(
            "INSERT INTO disjuntor_fonte VALUES ('ws-a', 'f', 3, 1, 10, NULL)"
        )
        antes = arm.tx.execute("SELECT * FROM disjuntor_fonte").fetchall()
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            arm.tx.execute(sql)
        assert arm.tx.execute("SELECT * FROM disjuntor_fonte").fetchall() == antes
    finally:
        arm.fechar()


@pytest.mark.parametrize(
    "valores",
    [
        "('', 'f', 0, 0, NULL, NULL)",
        "('ws-a', '', 0, 0, NULL, NULL)",
        "('ws-a', 'f', -1, 0, NULL, NULL)",
        "('ws-a', 'f', 'x', 0, NULL, NULL)",
        "('ws-a', 'f', 0, 0, 'amanha', NULL)",
        "('ws-a', 'f', 0, 0, NULL, 5)",
        "(x'77', 'f', 0, 0, NULL, NULL)",
        "('ws-a', x'66', 0, 0, NULL, NULL)",
    ],
)
def test_issue_216_esquema_recusa_estado_invalido(tmp_path: Path, valores: str) -> None:
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            arm.tx.execute(f"INSERT INTO disjuntor_fonte VALUES {valores}")  # noqa: S608
    finally:
        arm.fechar()
