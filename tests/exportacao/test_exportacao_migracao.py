"""Migração 0016 (#331): sobe de um banco anterior com dados, num banco novo, e volta do backup."""

import shutil
import sqlite3

import pytest
from exportacao_suporte import TELEFONE, WS_A
from checks_da_0022 import com_os_checks_da_0022
from gatilhos_da_0020 import sem_os_trocados

from raio_x import cli
from raio_x.db import sqlite as sqlite_db
from raio_x.erros import ErroPersistencia

PASTA = sqlite_db.PASTA_MIGRACOES / "transacional"
ARQUIVO = PASTA / "0016_exportacoes.sql"
TABELAS = ("export_run", "export_member", "export_member_campo")


def _anteriores(tmp_path):
    pasta = tmp_path / "anteriores"
    pasta.mkdir()
    for arquivo in PASTA.glob("*.sql"):
        if arquivo.name < ARQUIVO.name:
            shutil.copyfile(arquivo, pasta / arquivo.name)
    return pasta


def test_banco_anterior_com_dados_chega_ao_esquema_do_banco_novo(tmp_path):
    antigo = sqlite3.connect(":memory:", isolation_level=None)
    novo = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(antigo, _anteriores(tmp_path))
    antigo.execute(
        "INSERT INTO company (workspace_id, company_id, nome, criado_em) VALUES (?, 'c', 'N', 'x')",
        (WS_A,),
    )
    antes = set(antigo.iterdump())
    assert sqlite_db.aplicar_migracoes(antigo, PASTA)[0] == ARQUIVO.stem
    sqlite_db.aplicar_migracoes(novo, PASTA)
    consulta = "SELECT type, name, tbl_name, sql FROM sqlite_master"
    assert set(antigo.execute(consulta)) == set(novo.execute(consulta))
    assert com_os_checks_da_0022(sem_os_trocados(antes)) <= set(antigo.iterdump())
    assert antigo.execute("PRAGMA foreign_key_check").fetchall() == []


def test_falha_no_meio_da_0016_desfaz_tudo(tmp_path):
    pasta = _anteriores(tmp_path)
    conexao = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(conexao, pasta)
    antes = tuple(conexao.iterdump())
    (pasta / ARQUIVO.name).write_text(
        ARQUIVO.read_text(encoding="utf-8") + "\nCREATE TABLE company (x TEXT);\n",
        encoding="utf-8",
    )
    with pytest.raises(ErroPersistencia, match=ARQUIVO.stem):
        sqlite_db.aplicar_migracoes(conexao, pasta)
    assert tuple(conexao.iterdump()) == antes


@pytest.mark.parametrize(
    ("tabela", "troca", "motivo"),
    [
        (
            "export_member",
            {"alvo_id": "empresa-ws-b", "ordem": 9},
            "referencia_inexistente",
        ),
        ("export_member", {"export_id": "outra", "ordem": 9}, "referencia_inexistente"),
        ("export_member_campo", {"ordem": 9}, "referencia_inexistente"),
        ("export_member", {}, "registro_imutavel"),
        ("export_run", {}, "registro_imutavel"),
    ],
)
def test_sql_direto_sem_pragmas_nao_troca_nem_aponta_para_fora(
    banco, tabela, troca, motivo
):
    banco.gerar()
    cursor = banco.arm.tx.execute(f"SELECT * FROM {tabela} LIMIT 1")  # noqa: S608 — nome fixo.
    linha = dict(
        zip([c[0] for c in cursor.description], cursor.fetchone(), strict=True)
    )
    linha |= troca
    conexao = sqlite3.connect(
        banco.pasta / sqlite_db.ARQUIVO_TRANSACIONAL, isolation_level=None
    )
    try:
        with pytest.raises(sqlite3.IntegrityError, match=motivo):
            conexao.execute(
                f"INSERT OR REPLACE INTO {tabela} ({', '.join(linha)})"  # noqa: S608
                f" VALUES ({', '.join('?' * len(linha))})",
                tuple(linha.values()),
            )
    finally:
        conexao.close()


def test_backup_e_restauracao_preservam_a_entrega(banco, tmp_path):
    entrega = banco.gerar()
    saida = banco.pasta.parent
    banco.arm.fechar()
    copias = tmp_path / "copias"
    copias.mkdir()
    assert cli.main(["backup", str(saida), str(copias)]) == 0
    (arquivo,) = copias.iterdir()
    destino = tmp_path / "restaurado"
    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 0

    conexao = sqlite3.connect(destino / "banco" / sqlite_db.ARQUIVO_TRANSACIONAL)
    try:
        assert conexao.execute("SELECT export_id FROM export_run").fetchall() == [
            (entrega.export_id,)
        ]
        registro = "\n".join(
            linha for linha in conexao.iterdump() if 'INTO "export_' in linha
        )
        assert registro and TELEFONE not in registro
    finally:
        conexao.close()


class _Fechado:
    def write(self, _):
        raise ValueError("fluxo fechado")

    def flush(self):
        raise ValueError("fluxo fechado")


@pytest.mark.parametrize("stderr", [None, _Fechado()])
def test_aviso_que_nao_sai_nao_vira_erro_da_restauracao(
    banco, tmp_path, monkeypatch, stderr
):
    from raio_x.db import restaurar_backup

    saida = banco.pasta.parent
    banco.arm.fechar()
    copias = tmp_path / "copias"
    copias.mkdir()
    assert cli.main(["backup", str(saida), str(copias)]) == 0
    (arquivo,) = copias.iterdir()
    monkeypatch.setattr("sys.stderr", stderr)

    destino = restaurar_backup(arquivo, tmp_path / "restaurado")

    assert (destino / "banco").is_dir()
