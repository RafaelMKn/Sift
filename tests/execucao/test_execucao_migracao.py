"""Migração 0003 (#145): aplica sobre um banco com a 0001 e a 0002 e preserva as execuções migradas.

Só dados sintéticos: ids, nomes e domínios reservados (RFC 2606).
"""

import sqlite3
from pathlib import Path

import pytest

from raio_x.db import migracoes
from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite

PASTA = Path(banco.__file__).parent / "migrations" / "sqlite" / "transacional"
AGORA = "2026-12-01T12:00:00+00:00"
# A 0001 e a 0002 já foram aplicadas em bancos de quem migrou: seus bytes não mudam.
CHECKSUM_0001 = "f6dcf73bae6fdc08bc6d16660ac62a4bf4fb9c7f463928f21715fd4f647a7c10"
CHECKSUM_0002 = "a2471bbd42f3353554a45bef30a8c714a4ab32844877b48e2f16abaffb6be088"
COLUNAS_ANTIGAS = (
    "workspace_id, investigation_run_id, origem, id_legado, rodada_id, iniciada_em,"
    " versao_codigo, migrado_em"
)


def _banco_com_0001_e_0002(tmp_path: Path) -> Path:
    """Um diretório de dados cujo banco só tem a 0001 e a 0002, com execuções migradas."""
    so_ate_0002 = tmp_path / "so-ate-0002"
    so_ate_0002.mkdir()
    for nome in ("0001_fundacao", "0002_migracao_beta"):
        (so_ate_0002 / f"{nome}.sql").write_text(
            (PASTA / f"{nome}.sql").read_text(encoding="utf-8"), encoding="utf-8"
        )
    dados = tmp_path / "dados"
    dados.mkdir()
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    banco.aplicar_migracoes(conexao, so_ate_0002)
    for ws in ("ws-a", "ws-b"):
        for n in ("1", "2"):
            company = f"c-{ws}-{n}"
            conexao.execute(
                "INSERT INTO company (workspace_id, company_id, nome, criado_em)"
                " VALUES (?, ?, 'Empresa Exemplo', ?)",
                (ws, company, AGORA),
            )
            conexao.execute(
                "INSERT INTO migracao_lead (workspace_id, origem, id_legado, tipo_origem,"
                " company_id, dominio_legado, migrado_em) VALUES (?, 'raiz', ?, 'raiz', ?,"
                " 'example.com', ?)",
                (ws, n, company, AGORA),
            )
    antigas = [
        ("ws-a", "r1", "1", "rodada-1", "2026-11-30T10:00:00+00:00", "v1", AGORA),
        ("ws-a", "r2", "2", None, None, None, AGORA),
        ("ws-a", "r3", "1", "rodada-2", "2026-11-30T11:00:00+00:00", "v1", AGORA),
        ("ws-b", "r1", "1", "rodada-1", "2026-11-30T10:00:00+00:00", "v1", AGORA),
    ]
    for ws, run, lead, rodada, iniciada, versao, migrado in antigas:
        conexao.execute(
            f"INSERT INTO investigation_run ({COLUNAS_ANTIGAS}) VALUES (?, ?, 'raiz', ?, ?, ?, ?, ?)",  # noqa: S608
            (ws, run, lead, rodada, iniciada, versao, migrado),
        )
    conexao.close()
    return dados


def _linhas(conexao: sqlite3.Connection, colunas: str) -> list[tuple[object, ...]]:
    return conexao.execute(
        f"SELECT {colunas} FROM investigation_run ORDER BY workspace_id, investigation_run_id"  # noqa: S608
    ).fetchall()


def test_a_0003_nao_toca_a_0001_nem_a_0002():
    assert migracoes.checksum(PASTA / "0001_fundacao.sql") == CHECKSUM_0001
    assert migracoes.checksum(PASTA / "0002_migracao_beta.sql") == CHECKSUM_0002
    # As migrações seguintes (a 0004 é da #154) só acrescentam: estas três não mudam.
    assert sorted(p.name for p in PASTA.glob("*.sql"))[:3] == [
        "0001_fundacao.sql",
        "0002_migracao_beta.sql",
        "0003_execucao_duravel.sql",
    ]


def test_a_0003_aplica_sobre_0001_e_0002_e_preserva_as_execucoes_migradas(tmp_path):
    dados = _banco_com_0001_e_0002(tmp_path)
    previo = sqlite3.connect(dados / "sift.sqlite3")
    antes = _linhas(previo, COLUNAS_ANTIGAS)
    previo.close()
    assert len(antes) == 4

    arm = ArmazenamentoSqlite.abrir(dados)
    try:
        tx = arm.tx
        versoes = [
            r[0]
            for r in tx.execute("SELECT versao FROM schema_migracao ORDER BY versao")
        ]
        assert versoes[:3] == [
            "0001_fundacao",
            "0002_migracao_beta",
            "0003_execucao_duravel",
        ]
        # Nenhum campo se perdeu, nenhuma linha sumiu.
        assert _linhas(tx, COLUNAS_ANTIGAS) == antes
        # Todas viram migrada e concluida; criada_em recebe o migrado_em; sem término nem motivo.
        novas = _linhas(
            tx,
            "estado, tipo_origem, criada_em, migrado_em, terminada_em, motivo, prospecting_run_id",
        )
        assert novas == [("concluida", "migrada", AGORA, AGORA, None, None, None)] * 4
        assert tx.execute("PRAGMA foreign_key_check").fetchall() == []
        assert tx.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        arm.fechar()


def test_a_chave_de_idempotencia_da_0002_continua_valendo_depois_da_0003(tmp_path):
    arm = ArmazenamentoSqlite.abrir(_banco_com_0001_e_0002(tmp_path))
    try:
        tx = arm.tx
        mesma_chave = (
            f"INSERT INTO investigation_run ({COLUNAS_ANTIGAS}, estado, tipo_origem, criada_em)"  # noqa: S608
            " VALUES ('ws-a', ?, 'raiz', '1', ?, NULL, NULL, ?, 'concluida', 'migrada', ?)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            tx.execute(mesma_chave, ("r9", "rodada-1", AGORA, AGORA))
        with pytest.raises(sqlite3.IntegrityError):  # rodada vazia vale como nula
            tx.execute(mesma_chave, ("r9", "", AGORA, AGORA))
        # Outro Workspace com a mesma chave legada é outra execução.
        tx.execute(
            mesma_chave.replace("'ws-a'", "'ws-b'"), ("r9", "rodada-2", AGORA, AGORA)
        )
    finally:
        arm.fechar()


def test_banco_novo_aplica_as_tres_migracoes_e_a_0003_tem_workspace_id_primeiro(
    tmp_path,
):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "novo")
    try:
        tx = arm.tx
        for tabela in ("investigation_run", "work_item", "run_event"):
            colunas = tx.execute(f"PRAGMA table_info({tabela})").fetchall()  # noqa: S608 — nomes fixos.
            assert colunas[0][1] == "workspace_id", tabela
            pk = [
                r[1] for r in sorted((r for r in colunas if r[5]), key=lambda r: r[5])
            ]
            assert pk[0] == "workspace_id", tabela
            for _, nome, unico, *_ in tx.execute(
                f"PRAGMA index_list({tabela})"
            ).fetchall():  # noqa: S608
                if unico:
                    assert (
                        tx.execute(f"PRAGMA index_info({nome})").fetchall()[0][2]
                        == "workspace_id"
                    ), nome  # noqa: S608
            for grupo in {
                r[0]: []
                for r in tx.execute(f"PRAGMA foreign_key_list({tabela})")  # noqa: S608
            }:
                colunas_fk = [
                    (r[3], r[4])
                    for r in tx.execute(f"PRAGMA foreign_key_list({tabela})")  # noqa: S608
                    if r[0] == grupo
                ]
                assert colunas_fk[0] == ("workspace_id", "workspace_id"), tabela
    finally:
        arm.fechar()


def test_nenhuma_coluna_das_tabelas_novas_e_de_qualificacao(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "novo")
    try:
        proibidas = ("qualific", "fit", "gate", "score", "ranking", "icp", "veredito")
        for tabela in (
            "investigation_run",
            "work_item",
            "run_event",
            "prospecting_run",
            "prospecting_candidate",
        ):
            for coluna in arm.tx.execute(f"PRAGMA table_info({tabela})"):  # noqa: S608
                assert not any(p in coluna[1] for p in proibidas), (tabela, coluna[1])
    finally:
        arm.fechar()
