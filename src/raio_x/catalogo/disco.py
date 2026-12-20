"""Armazenamento temporário em disco das etapas da importação (#184).

A carga real do RJ tem milhões de linhas: o que uma etapa lê não pode ficar em listas ou
dicionários do arquivo inteiro, ou a memória cresce com a entrada e não volta no fim da
etapa. Cada etapa grava em lotes num banco SQLite de arquivo, numa pasta temporária, e a
etapa seguinte lê de lá, um registro por vez. A memória de cada etapa fica no tamanho do
lote e do cache do SQLite (`CACHE_KIB`), qualquer que seja o tamanho da entrada.

O banco é descartável: sem diário nem `fsync` (a importação recusada ou interrompida
apaga tudo), e vive só na pasta temporária (`TMPDIR`) que quem o criou apaga ao terminar.
Nada daqui toca a pasta do catálogo.
"""

from __future__ import annotations

import contextlib
import sqlite3
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

# Cache de páginas por conexão (o SQLite recebe o valor em KiB, negativo). Pequeno de
# propósito: o que não cabe fica no arquivo.
CACHE_KIB = 8 * 1024
# Linhas por `executemany`: o lote que passa pela memória ao gravar ou ler.
LOTE_DE_GRAVACAO = 5_000


def abrir(caminho: Path) -> sqlite3.Connection:
    """Banco novo e descartável em `caminho`, com transações explícitas (`BEGIN`)."""
    con = sqlite3.connect(caminho, isolation_level=None, check_same_thread=False)
    con.execute("PRAGMA journal_mode = OFF")
    con.execute("PRAGMA synchronous = OFF")
    con.execute("PRAGMA locking_mode = EXCLUSIVE")
    con.execute("PRAGMA temp_store = FILE")
    con.execute(f"PRAGMA cache_size = -{CACHE_KIB}")  # noqa: S608 — constante do módulo
    return con


@contextlib.contextmanager
def pasta_temporaria(prefixo: str) -> Iterator[Path]:
    """Pasta em `TMPDIR` que some ao sair, inclusive na recusa e em erro inesperado."""
    with tempfile.TemporaryDirectory(prefix=prefixo) as pasta:
        yield Path(pasta)


@contextlib.contextmanager
def banco(caminho: Path) -> Iterator[sqlite3.Connection]:
    """Abre o banco e o fecha ao sair (o arquivo sai com a pasta temporária)."""
    con = abrir(caminho)
    try:
        yield con
    finally:
        con.close()


def lotes(cursor: sqlite3.Cursor) -> Iterator[list[tuple[Any, ...]]]:
    """Lê o resultado de uma consulta em lotes de `LOTE_DE_GRAVACAO` linhas."""
    while lote := cursor.fetchmany(LOTE_DE_GRAVACAO):
        yield lote


def criar(con: sqlite3.Connection, esquema: str) -> None:
    """Cria uma tabela com o `CREATE TABLE` dado (constante do módulo que o chama)."""
    con.execute(esquema)


def gravar(
    con: sqlite3.Connection, comando: str, linhas: Sequence[tuple[Any, ...]]
) -> None:
    """Grava `linhas` com `comando` numa transação só (lote de uma etapa)."""
    if not linhas:
        return
    con.execute("BEGIN")
    try:
        con.executemany(comando, linhas)
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")
