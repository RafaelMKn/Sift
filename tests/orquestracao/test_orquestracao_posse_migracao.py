"""Migração 0010 (#257): aplica sobre a 0001 a 0009 com dados, desfaz em falha e guarda a chave."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from gatilhos_da_0020 import sem_os_trocados

from raio_x.db import sqlite as banco

PASTA = Path(banco.__file__).parent / "migrations" / "sqlite" / "transacional"
ARQUIVO = "0010_posse_do_orquestrador.sql"
INSERIR = "INTO posse_orquestrador VALUES ('ws-a', 'run-1', 1, 0)"


def _ate_0009(tmp_path: Path, nome: str) -> Path:
    pasta = tmp_path / nome
    pasta.mkdir()
    for arquivo in PASTA.glob("000[1-9]_*.sql"):
        (pasta / arquivo.name).write_bytes(arquivo.read_bytes())
    return pasta


@pytest.fixture
def conexao(tmp_path: Path):
    with closing(sqlite3.connect(tmp_path / "x.db", isolation_level=None)) as tx:
        tx.execute("PRAGMA foreign_keys = ON")
        banco.aplicar_migracoes(tx, _ate_0009(tmp_path, "ate-0009"))
        tx.execute(
            "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado,"
            " tipo_origem, criada_em) VALUES ('ws-a', 'run-1', 'na_fila', 'avulsa', 'x')"
        )
        yield tx


def test_issue_257_0010_preserva_esquema_e_dados_e_nao_reaplica(conexao) -> None:
    antes = set(conexao.iterdump())
    assert banco.aplicar_migracoes(conexao, PASTA) == [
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


def test_issue_257_falha_no_meio_da_0010_desfaz_tudo(conexao, tmp_path) -> None:
    pasta = _ate_0009(tmp_path, "quebrada")
    texto = (PASTA / ARQUIVO).read_text(encoding="utf-8")
    inicio, resto = texto.split("CREATE TRIGGER posse_orquestrador_sem_delete", 1)
    (pasta / ARQUIVO).write_text(
        inicio
        + "CREATE TABLE posse_orquestrador (x);\n"
        + "CREATE TRIGGER posse_orquestrador_sem_delete"
        + resto,
        encoding="utf-8",
    )
    antes = list(conexao.iterdump())
    with pytest.raises(banco.ErroPersistencia, match="0010_posse_do_orquestrador"):
        banco.aplicar_migracoes(conexao, pasta)
    assert list(conexao.iterdump()) == antes


@pytest.mark.parametrize("triggers", ["ON", "OFF"])
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE posse_orquestrador SET investigation_run_id = 'outra'",
        "UPDATE posse_orquestrador SET workspace_id = 'ws-b'",
        "DELETE FROM posse_orquestrador",
        f"INSERT OR REPLACE {INSERIR}",
        f"REPLACE {INSERIR}",
    ],
)
def test_issue_257_0010_chave_e_linha_imutaveis(conexao, sql, triggers) -> None:
    banco.aplicar_migracoes(conexao, PASTA)
    conexao.execute(f"PRAGMA recursive_triggers = {triggers}")
    conexao.execute(f"INSERT {INSERIR}")
    antes = conexao.execute("SELECT * FROM posse_orquestrador").fetchall()
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        conexao.execute(sql)
    assert conexao.execute("SELECT * FROM posse_orquestrador").fetchall() == antes


@pytest.mark.parametrize(
    "valores",
    [
        "('ws-a', 'run-1', 0, 0)",
        "('ws-a', 'run-1', 1, -1)",
        "('ws-a', 'run-1', 'um', 0)",
        "('ws-a', 'run-1', 1, NULL)",
        "('ws-a', 'run-inexistente', 1, 0)",
        "('', 'run-1', 1, 0)",
    ],
)
def test_issue_257_0010_recusa_valor_invalido(conexao, valores) -> None:
    banco.aplicar_migracoes(conexao, PASTA)
    with pytest.raises(sqlite3.IntegrityError):
        conexao.execute(f"INSERT INTO posse_orquestrador VALUES {valores}")  # noqa: S608
    assert conexao.execute("SELECT * FROM posse_orquestrador").fetchall() == []
