"""Migrações 0011 e snapshots/0002 (#262): o banco recusa o SQL direto que reescreve registro.

Só dados sintéticos.
"""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from gatilhos_da_0020 import sem_os_trocados

from raio_x.db import sqlite as banco
from raio_x.db.sqlite_orcamento import OrcamentoSqlite
from raio_x.erros import ErroPersistencia, ExecucaoInvalida

PASTA = Path(banco.__file__).parent / "migrations" / "sqlite" / "transacional"
ARQUIVO = "0011_gatilhos_do_orcamento.sql"
MAIOR = 2**63 - 1
TABELAS = (
    "orcamento",
    "orcamento_reserva",
    "orcamento_gasto",
    "orcamento_violacao",
    "investigation_run",
    "work_item",
)

_RUN = (
    "INTO investigation_run (workspace_id, investigation_run_id, estado, tipo_origem, criada_em)"
    " VALUES ('ws-a', '{run}', 'na_fila', 'avulsa', '{em}')"
)
_ITEM = (
    "INTO work_item (workspace_id, work_item_id, investigation_run_id, acao, recurso, escopo,"
    " estado, tentativas, limite_tentativas, criado_em, atualizado_em)"
    " VALUES ('ws-a', '{item}', '{run}', 'coletar', '{recurso}', 'home', 'pendente', 0, 3, 'x', 'x')"
)
_RESERVA = (
    "INTO orcamento_reserva (workspace_id, orcamento_id, reserva_id, dono, estimativa_acoes,"
    " estimativa_ms, estimativa_bytes, estimativa_tokens, expira_em, work_item_id,"
    " dono_do_lease, tentativa, criada_em) VALUES ('ws-a', 'o', {n}, 'run-1', 1, 0, 0, 0, 'x',"
    " {item}, {lease}, {tentativa}, 'x')"
)
_GASTO = "INTO orcamento_gasto VALUES ('ws-a', 'o', 1, 'run-1', 'i-1', 1, 0, 0, 0, 'x')"
_VIOLACAO = "INTO orcamento_violacao VALUES ('ws-a', 'o', 1, 'acoes', 0, 1, 'x')"
_ORCAMENTO = "INTO orcamento VALUES ('ws-a', 'o', 99, 99, 99, 99, 0, 0, 0, 0, 0, 'x')"


def _reserva(n: int, item: str | None = None) -> str:
    valores = ("NULL",) * 3 if item is None else (f"'{item}'", "'proc'", "1")
    return _RESERVA.format(n=n, item=valores[0], lease=valores[1], tentativa=valores[2])


def _popular(tx: sqlite3.Connection) -> None:
    for run in ("run-1", "run-2"):
        tx.execute("INSERT " + _RUN.format(run=run, em="x"))
    for item, run, recurso in (("i-1", "run-1", "a"), ("i-2", "run-2", "b")):
        tx.execute("INSERT " + _ITEM.format(item=item, run=run, recurso=recurso))
    tx.execute(
        "INSERT INTO orcamento (workspace_id, orcamento_id, limite_acoes, limite_ms,"
        " limite_bytes, limite_tokens, criado_em) VALUES ('ws-a', 'o', 10, 10, 10, 10, 'x')"
    )
    tx.execute(
        "UPDATE orcamento SET confirmado_acoes = 1, confirmado_ms = 1, confirmado_bytes = 1,"
        " confirmado_tokens = 1, admissoes = 2"
    )
    tx.execute("INSERT " + _GASTO)
    tx.execute("INSERT " + _VIOLACAO)
    tx.execute("INSERT " + _reserva(2))


def _linhas(tx: sqlite3.Connection) -> dict[str, list]:
    return {
        t: tx.execute(f"SELECT * FROM {t} ORDER BY 1, 2, 3").fetchall()  # noqa: S608
        for t in TABELAS
    }


def _ate_0010(tmp_path: Path, nome: str) -> Path:
    pasta = tmp_path / nome
    pasta.mkdir()
    for arquivo in PASTA.glob("*.sql"):
        if arquivo.name < ARQUIVO:
            (pasta / arquivo.name).write_bytes(arquivo.read_bytes())
    return pasta


@pytest.fixture
def antiga(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(tmp_path / "x.db", isolation_level=None)) as tx:
        tx.execute("PRAGMA foreign_keys = ON")
        banco.aplicar_migracoes(tx, _ate_0010(tmp_path, "ate-0010"))
        _popular(tx)
        yield tx


@pytest.fixture
def conexao(antiga: sqlite3.Connection) -> sqlite3.Connection:
    assert banco.aplicar_migracoes(antiga, PASTA) == [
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
    return antiga


def _recusado(tx: sqlite3.Connection, sql: str, motivo: str) -> None:
    antes = _linhas(tx)
    with pytest.raises(sqlite3.IntegrityError, match=motivo):
        tx.execute(sql)
    assert _linhas(tx) == antes


# Sem `recursive_triggers` é a conexão de quem abre o arquivo por fora do Sift.
@pytest.mark.parametrize("recursivos", ["ON", "OFF"])
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE orcamento_reserva SET estimativa_acoes = 1000",
        "UPDATE orcamento_reserva SET estimativa_ms = 1000",
        "UPDATE orcamento_reserva SET estimativa_bytes = 1000",
        "UPDATE orcamento_reserva SET estimativa_tokens = 1000",
        "UPDATE orcamento_reserva SET dono = 'run-2'",
        "UPDATE orcamento SET confirmado_acoes = 0",
        "UPDATE orcamento SET confirmado_ms = 0",
        "UPDATE orcamento SET confirmado_bytes = 0",
        "UPDATE orcamento SET confirmado_tokens = 0",
        "UPDATE orcamento SET confirmado_acoes = 'muito'",
        f"INSERT OR REPLACE {_ORCAMENTO}",
        f"REPLACE {_ORCAMENTO}",
        "INSERT OR REPLACE INTO orcamento (rowid, workspace_id, orcamento_id, limite_acoes,"
        " limite_ms, limite_bytes, limite_tokens, criado_em)"
        " VALUES (1, 'ws-b', 'z', 1, 1, 1, 1, 'x')",
        f"INSERT OR REPLACE {_GASTO}",
        f"INSERT OR REPLACE {_VIOLACAO}",
        f"INSERT OR REPLACE {_reserva(2)}",
        # Só o rowid coincide.
        "INSERT OR REPLACE INTO orcamento_reserva (rowid, workspace_id, orcamento_id,"
        " reserva_id, dono, estimativa_acoes, estimativa_ms, estimativa_bytes,"
        " estimativa_tokens, expira_em, criada_em)"
        " VALUES (1, 'ws-a', 'o', 9, 'run-1', 1, 0, 0, 0, 'x', 'x')",
        "INSERT OR REPLACE INTO orcamento_gasto (rowid, workspace_id, orcamento_id,"
        " reserva_id, dono, gasto_acoes, gasto_ms, gasto_bytes, gasto_tokens, confirmado_em)"
        " VALUES (1, 'ws-a', 'o', 9, 'run-1', 1, 0, 0, 0, 'x')",
        "INSERT OR REPLACE INTO orcamento_violacao (rowid, workspace_id, orcamento_id,"
        " reserva_id, dimensao, reservado, gasto, registrada_em)"
        " VALUES (1, 'ws-a', 'o', 1, 'ms', 0, 1, 'x')",
        # Só o item coincide.
        "INSERT OR REPLACE INTO orcamento_gasto VALUES"
        " ('ws-a', 'o', 9, 'run-1', 'i-1', 1, 0, 0, 0, 'x')",
        "UPDATE orcamento_reserva SET criada_em = 'z'",
    ],
)
def test_issue_262_sql_direto_no_orcamento_e_recusado(conexao, sql, recursivos) -> None:
    conexao.execute(f"PRAGMA recursive_triggers = {recursivos}")
    _recusado(conexao, sql, "registro_imutavel")


@pytest.mark.parametrize("recursivos", ["ON", "OFF"])
def test_issue_262_replace_pela_chave_do_item_na_reserva(conexao, recursivos) -> None:
    conexao.execute("INSERT " + _reserva(4, "i-1"))
    conexao.execute(f"PRAGMA recursive_triggers = {recursivos}")
    _recusado(conexao, "INSERT OR REPLACE " + _reserva(5, "i-1"), "registro_imutavel")


@pytest.mark.parametrize("chaves", ["ON", "OFF"])
@pytest.mark.parametrize("apelido", ["rowid", "_rowid_", "oid"])
@pytest.mark.parametrize(("nome", "destino"), [("z", 1), ("o", 2)])
def test_issue_262_troca_de_rowid_no_orcamento_e_recusada(
    conexao, nome, destino, apelido, chaves
) -> None:
    conexao.execute("INSERT " + _outro_orcamento("ws-b", "z"))
    conexao.execute(f"PRAGMA foreign_keys = {chaves}")
    sql = f"UPDATE OR REPLACE orcamento SET {apelido} = {destino} WHERE orcamento_id = '{nome}'"  # noqa: S608
    _recusado(conexao, sql, "registro_imutavel")


def _outro_orcamento(workspace: str, nome: str, rowid: int | None = None) -> str:
    coluna, valor = ("", "") if rowid is None else ("rowid, ", f"{rowid}, ")
    return (
        f"INTO orcamento ({coluna}workspace_id, orcamento_id, limite_acoes, limite_ms,"
        f" limite_bytes, limite_tokens, criado_em) VALUES ({valor}'{workspace}', '{nome}',"
        " 1, 1, 1, 1, 'x')"
    )


def test_issue_262_linha_em_rowid_menos_um_nao_trava_as_novas(conexao) -> None:
    conexao.execute("INSERT " + _outro_orcamento("ws-b", "menos-um", -1))
    for workspace in ("ws-a", "ws-b", "ws-c"):
        conexao.execute("INSERT " + _outro_orcamento(workspace, "novo"))
    conexao.execute(
        "INSERT INTO orcamento_reserva (rowid, workspace_id, orcamento_id, reserva_id, dono,"
        " estimativa_acoes, estimativa_ms, estimativa_bytes, estimativa_tokens, expira_em,"
        " criada_em) VALUES (-1, 'ws-a', 'o', 7, 'run-1', 1, 0, 0, 0, 'x', 'x')"
    )
    conexao.execute("INSERT " + _reserva(8))
    conexao.execute(
        "INSERT INTO orcamento_gasto (rowid, workspace_id, orcamento_id, reserva_id, dono,"
        " gasto_acoes, gasto_ms, gasto_bytes, gasto_tokens, confirmado_em)"
        " VALUES (-1, 'ws-a', 'o', 7, 'run-1', 1, 0, 0, 0, 'x')"
    )
    conexao.execute(
        "INSERT INTO orcamento_gasto VALUES ('ws-a','o',8,'run-1',NULL,1,0,0,0,'x')"
    )
    conexao.execute(
        "INSERT INTO orcamento_violacao (rowid, workspace_id, orcamento_id, reserva_id,"
        " dimensao, reservado, gasto, registrada_em)"
        " VALUES (-1, 'ws-a', 'o', 7, 'acoes', 0, 1, 'x')"
    )
    conexao.execute(
        "INSERT INTO orcamento_violacao VALUES ('ws-a','o',8,'acoes',0,1,'x')"
    )


# O -1 é o único `rowid` que os gatilhos ignoram: os outros negativos contam.
@pytest.mark.parametrize("recursivos", ["ON", "OFF"])
@pytest.mark.parametrize(
    ("sql", "gravada", "nova"),
    [
        (
            "INTO orcamento (rowid, workspace_id, orcamento_id, limite_acoes, limite_ms,"
            " limite_bytes, limite_tokens, criado_em)"
            " VALUES ({rowid}, 'ws-b', '{chave}', 1, 1, 1, 1, 'x')",
            "y",
            "z",
        ),
        (
            "INTO orcamento_reserva (rowid, workspace_id, orcamento_id, reserva_id, dono,"
            " estimativa_acoes, estimativa_ms, estimativa_bytes, estimativa_tokens,"
            " expira_em, criada_em)"
            " VALUES ({rowid}, 'ws-a', 'o', {chave}, 'run-1', 1, 0, 0, 0, 'x', 'x')",
            7,
            8,
        ),
        (
            "INTO orcamento_gasto (rowid, workspace_id, orcamento_id, reserva_id, dono,"
            " gasto_acoes, gasto_ms, gasto_bytes, gasto_tokens, confirmado_em)"
            " VALUES ({rowid}, 'ws-a', 'o', {chave}, 'run-1', 1, 0, 0, 0, 'x')",
            7,
            8,
        ),
        (
            "INTO orcamento_violacao (rowid, workspace_id, orcamento_id, reserva_id,"
            " dimensao, reservado, gasto, registrada_em)"
            " VALUES ({rowid}, 'ws-a', 'o', 1, '{chave}', 0, 1, 'x')",
            "ms",
            "bytes",
        ),
    ],
)
def test_issue_262_replace_sobre_rowid_negativo_e_recusado(
    conexao, sql, gravada, nova, recursivos
) -> None:
    conexao.execute("INSERT " + sql.format(rowid=-2, chave=gravada))
    conexao.execute(f"PRAGMA recursive_triggers = {recursivos}")
    ocupado = "INSERT OR REPLACE " + sql.format(rowid=-2, chave=nova)
    _recusado(conexao, ocupado, "registro_imutavel")
    conexao.execute("INSERT OR REPLACE " + sql.format(rowid=-3, chave=nova))


@pytest.mark.parametrize("recursivos", ["ON", "OFF"])
def test_issue_262_replace_de_conteudo_sobre_rowid_negativo_e_recusado(
    arm, recursivos
) -> None:
    sql = (
        "INTO conteudo (rowid, workspace_id, sha256, tamanho, dados, criado_em)"  # noqa: S608
        f" VALUES ({{}}, '{{}}', '{SHA}', 1, x'00', 'x')"
    )
    arm.snap.execute("INSERT " + sql.format(-2, "ws-a"))
    arm.snap.execute(f"PRAGMA recursive_triggers = {recursivos}")
    antes = _conteudo(arm.snap)
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        arm.snap.execute("INSERT OR REPLACE " + sql.format(-2, "ws-b"))
    assert _conteudo(arm.snap) == antes
    arm.snap.execute("INSERT OR REPLACE " + sql.format(-3, "ws-b"))


def test_issue_262_conteudo_em_rowid_menos_um_nao_trava_os_novos(arm) -> None:
    arm.snap.execute(
        "INSERT INTO conteudo (rowid, workspace_id, sha256, tamanho, dados, criado_em)"  # noqa: S608
        f" VALUES (-1, 'ws-b', '{SHA}', 1, x'00', 'x')"
    )
    assert arm.observacoes.gravar_conteudo("ws-a", SHA, b"pagina", "um") is True
    assert arm.observacoes.gravar_conteudo("ws-a", SHA, b"pagina", "um") is False


def test_issue_262_insert_com_item_de_outra_execucao_e_recusado(conexao) -> None:
    _recusado(conexao, "INSERT " + _reserva(3, "i-2"), "vinculo_incoerente")
    conexao.execute("INSERT " + _reserva(3, "i-1"))


def test_issue_262_orcamento_sem_filhos_nao_se_apaga(conexao) -> None:
    conexao.execute(
        "INSERT INTO orcamento (workspace_id, orcamento_id, limite_acoes, limite_ms,"
        " limite_bytes, limite_tokens, criado_em) VALUES ('ws-a', 'vazio', 1, 1, 1, 1, 'x')"
    )
    _recusado(
        conexao,
        "DELETE FROM orcamento WHERE orcamento_id = 'vazio'",
        "registro_imutavel",
    )


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT OR REPLACE " + _RUN.format(run="run-2", em="outra"),
        "INSERT OR REPLACE " + _ITEM.format(item="i-2", run="run-2", recurso="z"),
        # Pela chave alternativa (execução, ação, recurso, escopo), com outro id.
        "INSERT OR REPLACE " + _ITEM.format(item="i-9", run="run-2", recurso="b"),
    ],
)
def test_issue_262_replace_de_execucao_e_item_e_recusado(conexao, sql) -> None:
    conexao.execute("DELETE FROM orcamento_reserva")
    conexao.execute("PRAGMA recursive_triggers = ON")
    _recusado(conexao, sql, "registro_imutavel")


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT " + _RUN.format(run="run-2", em="x") + " ON CONFLICT DO NOTHING",
        "INSERT "
        + _ITEM.format(item="i-2", run="run-2", recurso="b")
        + " ON CONFLICT DO NOTHING",
    ],
)
def test_issue_262_repeticao_idempotente_continua_sem_efeito(conexao, sql) -> None:
    conexao.execute("PRAGMA recursive_triggers = ON")
    assert conexao.execute(sql).rowcount == 0


def test_issue_262_0011_preserva_esquema_e_dados_e_nao_reaplica(antiga) -> None:
    antes = set(antiga.iterdump())
    assert banco.aplicar_migracoes(antiga, PASTA) == [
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
    assert sem_os_trocados(antes) <= set(antiga.iterdump())
    assert antiga.execute("PRAGMA foreign_key_check").fetchall() == []
    assert antiga.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert banco.aplicar_migracoes(antiga, PASTA) == []


def test_issue_262_falha_no_meio_da_0011_desfaz_tudo(antiga, tmp_path) -> None:
    pasta = _ate_0010(tmp_path, "quebrada")
    texto = (PASTA / ARQUIVO).read_text(encoding="utf-8")
    inicio, resto = texto.split("CREATE TRIGGER work_item_sem_delete", 1)
    (pasta / ARQUIVO).write_text(
        inicio
        + "CREATE TABLE orcamento (x);\nCREATE TRIGGER work_item_sem_delete"
        + resto,
        encoding="utf-8",
    )
    antes = list(antiga.iterdump())
    with pytest.raises(banco.ErroPersistencia, match="0011_gatilhos_do_orcamento"):
        banco.aplicar_migracoes(antiga, pasta)
    assert list(antiga.iterdump()) == antes


def _limites(valor: int) -> dict[str, int]:
    return dict.fromkeys(("acoes", "ms", "bytes", "tokens"), valor)


def test_issue_262_limite_acima_do_inteiro_do_sqlite_e_recusado(tmp_path) -> None:
    arm = banco.ArmazenamentoSqlite.abrir(tmp_path / "dados")
    try:
        livro = OrcamentoSqlite(arm, workspace_id="ws-a", orcamento_id="o")
        with pytest.raises(ExecucaoInvalida, match="limites.acoes"):
            livro.abrir(_limites(MAIOR + 1))
        assert arm.tx.execute("SELECT * FROM orcamento").fetchall() == []
        livro.abrir(_limites(MAIOR))
        assert livro.estado()["limites"] == _limites(MAIOR)
    finally:
        arm.fechar()


# ---------------------------------------------------------------- snapshots/0002: conteúdo
SNAPSHOTS = PASTA.parent / "snapshots"
SHA = "a" * 64
_CONTEUDO = f"INTO conteudo (workspace_id,sha256,tamanho,dados,criado_em) VALUES ('ws-a', '{SHA}', 5, x'00', 'outra')"  # noqa: S608


def _conteudo(tx: sqlite3.Connection) -> list:
    return tx.execute("SELECT rowid, * FROM conteudo").fetchall()


@pytest.fixture
def arm(tmp_path: Path) -> Iterator[banco.ArmazenamentoSqlite]:
    armazenamento = banco.ArmazenamentoSqlite.abrir(tmp_path / "dados")
    yield armazenamento
    armazenamento.fechar()


def test_issue_262_gravar_duas_vezes_nao_muda_a_linha(arm) -> None:
    assert arm.observacoes.gravar_conteudo("ws-a", SHA, b"pagina", "um") is True
    antes = _conteudo(arm.snap)
    assert arm.observacoes.gravar_conteudo("ws-a", SHA, b"pagina", "dois") is False
    assert _conteudo(arm.snap) == antes


def test_issue_262_gravacoes_concorrentes_dao_um_true_e_um_false(tmp_path) -> None:
    pasta = tmp_path / "dados"
    banco.ArmazenamentoSqlite.abrir(pasta).fechar()
    for rodada in range(25):
        barreira = threading.Barrier(2)
        saidas: list[object] = []

        def gravar(
            chave: str = f"{rodada:064x}",
            barreira: threading.Barrier = barreira,
            saidas: list[object] = saidas,
        ) -> None:
            armazenamento = banco.ArmazenamentoSqlite.abrir(pasta)
            try:
                barreira.wait(timeout=30)
                saidas.append(
                    armazenamento.observacoes.gravar_conteudo("ws-a", chave, b"p", "x")
                )
            except ErroPersistencia as erro:
                saidas.append(erro)
            finally:
                armazenamento.fechar()

        threads = [threading.Thread(target=gravar) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert sorted(saidas, key=repr) == [False, True]


@pytest.mark.parametrize("recursivos", ["ON", "OFF"])
@pytest.mark.parametrize(
    "sql",
    [
        f"INSERT OR REPLACE {_CONTEUDO}",
        f"REPLACE {_CONTEUDO}",
        "INSERT OR REPLACE INTO conteudo (rowid, workspace_id, sha256, tamanho, dados,"  # noqa: S608
        f" criado_em) VALUES (1, 'ws-b', '{SHA}', 1, x'00', 'x')",
    ],
)
def test_issue_262_replace_de_conteudo_e_recusado(arm, sql, recursivos) -> None:
    arm.observacoes.gravar_conteudo("ws-a", SHA, b"pagina", "um")
    arm.snap.execute(f"PRAGMA recursive_triggers = {recursivos}")
    antes = _conteudo(arm.snap)
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        arm.snap.execute(sql)
    assert _conteudo(arm.snap) == antes


def test_issue_262_conteudo_continua_podendo_ser_apagado_e_regravado(arm) -> None:
    arm.observacoes.gravar_conteudo("ws-a", SHA, b"pagina", "um")
    arm.snap.execute("DELETE FROM conteudo")
    assert arm.observacoes.gravar_conteudo("ws-a", SHA, b"pagina", "dois") is True


def test_issue_262_0002_preserva_dados_e_falha_desfaz_tudo(tmp_path) -> None:
    so_0001 = tmp_path / "so-0001"
    quebrada = tmp_path / "quebrada"
    for pasta in (so_0001, quebrada):
        pasta.mkdir()
        original = SNAPSHOTS / "0001_conteudo.sql"
        (pasta / original.name).write_bytes(original.read_bytes())
    nova = "0002_conteudo_sem_substituir.sql"
    texto = (SNAPSHOTS / nova).read_text(encoding="utf-8")
    (quebrada / nova).write_text(
        texto + "\nCREATE TABLE conteudo (x);\n", encoding="utf-8"
    )
    with closing(sqlite3.connect(tmp_path / "s.db", isolation_level=None)) as snap:
        banco.aplicar_migracoes(snap, so_0001)
        snap.execute(f"INSERT {_CONTEUDO}")
        antes = list(snap.iterdump())
        with pytest.raises(banco.ErroPersistencia, match="0002_conteudo"):
            banco.aplicar_migracoes(snap, quebrada)
        assert list(snap.iterdump()) == antes
        (so_0001 / nova).write_text(texto, encoding="utf-8")
        assert banco.aplicar_migracoes(snap, so_0001) == [nova.removesuffix(".sql")]
        assert set(antes) <= set(snap.iterdump())
        existentes = _conteudo(snap)
        assert banco.aplicar_migracoes(snap, SNAPSHOTS) == ["0003_descarte_pagina"]
        assert _conteudo(snap) == [(*linha, None) for linha in existentes]
        assert snap.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert banco.aplicar_migracoes(snap, SNAPSHOTS) == []
