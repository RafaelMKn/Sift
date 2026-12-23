"""Peças comuns do adaptador SQLite: transação de escrita, tradução de erros e leitura de linhas.

Nenhuma mensagem de erro daqui traz caminho de arquivo nem valor gravado.
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import wraps
from typing import Any, Protocol

from raio_x.erros import (
    BancoOcupado,
    ErroPersistencia,
    ReferenciaInexistente,
    RegistroImutavel,
)

Linha = dict[str, Any]


class Conexoes(Protocol):
    """O que os repositórios precisam do armazenamento: as duas conexões abertas."""

    @property
    def tx(self) -> sqlite3.Connection: ...

    @property
    def snap(self) -> sqlite3.Connection: ...


def traduzir_erro(erro: sqlite3.Error) -> ErroPersistencia:
    """Erro do SQLite -> erro do Sift, com mensagem fixa (sem caminho nem valor)."""
    texto = str(erro)
    if isinstance(erro, sqlite3.IntegrityError):
        if "registro_imutavel" in texto:
            return RegistroImutavel(
                "Registro imutável: o banco recusou alterar ou apagar."
            )
        if (
            "FOREIGN KEY" in texto
            or "alvo_inexistente" in texto
            or "referencia_inexistente" in texto
        ):
            return ReferenciaInexistente(
                "A referência não existe neste Workspace; nada foi gravado."
            )
        return ErroPersistencia("O banco recusou a gravação por violar uma restrição.")
    if isinstance(erro, sqlite3.OperationalError) and (
        "locked" in texto or "busy" in texto
    ):
        return BancoOcupado(
            "Banco ocupado por outro escritor; nada foi gravado. Tente de novo."
        )
    return ErroPersistencia("Falha no banco de dados.")


def traduzindo[**P, R](funcao: Callable[P, R]) -> Callable[P, R]:
    """Decorador: converte `sqlite3.Error` em `ErroPersistencia` e deixa passar os erros do Sift."""

    @wraps(funcao)
    def interna(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return funcao(*args, **kwargs)
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro

    return interna


@contextmanager
def escrita(conexao: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Transação de escrita com `BEGIN IMMEDIATE` (ADR 0011): confirma ao sair, desfaz em erro.

    Se a conexão já está numa transação de escrita, esta se junta a ela: quem a abriu confirma
    ou desfaz tudo. É assim que uma operação mantém a mesma trava por vários passos (#118).
    """
    if conexao.in_transaction:
        yield conexao
        return
    conexao.execute("BEGIN IMMEDIATE")
    try:
        yield conexao
        conexao.execute("COMMIT")
    except BaseException:
        if conexao.in_transaction:
            conexao.execute("ROLLBACK")
        raise


_MARCA = "sift_marca_de_conexao"


def marcar(conexao: sqlite3.Connection) -> None:
    """SAVEPOINT que serve para saber se duas peças usam a mesma conexão (#257)."""
    conexao.execute(f"SAVEPOINT {_MARCA}")


def marca_desfeita(conexao: sqlite3.Connection) -> bool:
    """`True` se um rollback já levou a marca; senão a solta, sem gravar nada, e devolve `False`."""
    try:
        conexao.execute(f"RELEASE {_MARCA}")
    except sqlite3.OperationalError as erro:
        if "no such savepoint" in str(erro):
            return True
        raise
    return False


def um(cursor: sqlite3.Cursor) -> Linha | None:
    linha = cursor.fetchone()
    if linha is None:
        return None
    return dict(zip([c[0] for c in cursor.description], linha, strict=True))


def todos(cursor: sqlite3.Cursor) -> list[Linha]:
    nomes = [c[0] for c in cursor.description]
    return [dict(zip(nomes, linha, strict=True)) for linha in cursor.fetchall()]
