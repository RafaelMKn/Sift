"""Armazenamento temporário em disco das etapas da importação (#184).

A carga real do RJ tem milhões de linhas: o que uma etapa lê não pode ficar em listas ou
dicionários do arquivo inteiro, ou a memória cresce com a entrada e não volta no fim da
etapa. Cada etapa grava em lotes num banco SQLite de arquivo, numa pasta temporária, e a
etapa seguinte lê de lá, um registro por vez. A memória de cada etapa fica no tamanho do
lote e do cache do SQLite (`CACHE_KIB`), qualquer que seja o tamanho da entrada.

O banco é descartável: sem diário nem `fsync` (a importação recusada ou interrompida
apaga tudo), e vive só na pasta temporária (`TMPDIR`) que quem o criou apaga ao terminar.
Nada daqui toca a pasta do catálogo.

Interrupção (L-089): a pasta some também com SIGTERM e SIGINT. O Python não roda o `finally`
de um processo encerrado por SIGTERM, então enquanto a pasta existe o SIGTERM vira uma saída
normal (`SystemExit`), que desfaz o que cada `with` abriu. SIGKILL e queda da máquina não
passam por nenhum tratador: o que fica no disco nesses casos não pode ter dado sem máscara,
e é por isso que os bancos temporários da RFB só guardam nomes já mascarados.
"""

from __future__ import annotations

import contextlib
import signal
import sqlite3
import tempfile
import threading
from collections.abc import Iterator, Sequence
from pathlib import Path
from types import FrameType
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


def _sair_no_sigterm(numero: int, _quadro: FrameType | None) -> None:
    raise SystemExit(128 + numero)


@contextlib.contextmanager
def _sigterm_vira_saida() -> Iterator[None]:
    """Enquanto dentro do `with`, o SIGTERM encerra o processo por `SystemExit`.

    Só no fio principal (o Python só instala tratador nele) e só se o tratador ainda é o
    padrão: o de quem chamou, seja de um servidor ou de um `with` de fora que já instalou
    este, vale e é devolvido intacto na saída.
    """
    if (
        threading.current_thread() is not threading.main_thread()
        or signal.getsignal(signal.SIGTERM) is not signal.SIG_DFL
    ):
        yield
        return
    signal.signal(signal.SIGTERM, _sair_no_sigterm)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)


@contextlib.contextmanager
def pasta_temporaria(prefixo: str) -> Iterator[Path]:
    """Pasta em `TMPDIR` que some ao sair: recusa, erro inesperado, SIGINT e SIGTERM."""
    with _sigterm_vira_saida(), tempfile.TemporaryDirectory(prefix=prefixo) as pasta:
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
