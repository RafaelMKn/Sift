"""Migração 0015 (#433): banco anterior, falha no meio e independência da 0014."""

import shutil
import sqlite3

import pytest

from raio_x.db import sqlite as sqlite_db
from raio_x.erros import ErroPersistencia

PASTA = sqlite_db.PASTA_MIGRACOES / "transacional"
ARQUIVO = PASTA / "0015_ranking.sql"


def _ate_a_0013(tmp_path):
    pasta = tmp_path / "ate-0013"
    pasta.mkdir()
    for arquivo in PASTA.glob("*.sql"):
        if arquivo.name[:4] <= "0013":
            shutil.copyfile(arquivo, pasta / arquivo.name)
    return pasta


def _esquema(conexao):
    return set(conexao.execute("SELECT type, name, tbl_name, sql FROM sqlite_master"))


def test_issue_433_banco_da_0013_recebe_a_0015_sem_mudar_o_que_tinha(tmp_path):
    pasta = _ate_a_0013(tmp_path)
    antigo = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(antigo, pasta)
    antes = set(antigo.iterdump())
    esquema = _esquema(antigo)
    shutil.copyfile(ARQUIVO, pasta / ARQUIVO.name)
    assert sqlite_db.aplicar_migracoes(antigo, pasta) == [ARQUIVO.stem]
    assert antes <= set(antigo.iterdump())
    assert esquema <= _esquema(antigo)
    assert antigo.execute("PRAGMA foreign_key_check").fetchall() == []
    assert sqlite_db.aplicar_migracoes(antigo, pasta) == []


def test_issue_433_falha_no_meio_da_0015_desfaz_tudo(tmp_path):
    pasta = _ate_a_0013(tmp_path)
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
