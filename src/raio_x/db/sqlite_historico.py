"""Histórico de ganhos e perdidos no SQLite (#543, migração 0021).

Adaptador da porta `raio_x.icp_historico.armazenamento.ArmazenamentoDoHistorico`; não importa o
Domínio. Toda consulta e toda chave começam por `workspace_id`. Trocar e remover apagam linhas e
propostas numa transação só, com `secure_delete`, e depois compactam o arquivo: apagar pode deixar
sobras no espaço livre das páginas divididas com outro Workspace. Nenhuma mensagem de erro nem
registro de log traz valor gravado.
"""

import json
import logging
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.observabilidade import NOME_LOGGER

_LOG = logging.getLogger(f"{NOME_LOGGER}.historico")
_CAMPOS = (
    "linha",
    "referencia_tipo",
    "referencia",
    "resultado",
    "oferta",
    "data",
    "codigo",
)
_SECURE_DELETE = {0: "OFF", 1: "ON", 2: "FAST"}


def compactar(conexao: sqlite3.Connection) -> bool:
    """Reescreve o arquivo e zera o WAL: o que foi apagado não fica em nenhum dos dois.

    `False` se outra conexão segura uma foto antiga: o checkpoint volta ocupado, sem erro, e o
    SQLite o termina quando a última conexão fecha.
    """
    conexao.execute("VACUUM")
    ocupado = conexao.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()[0][0]
    return not ocupado


def _compactar_se_der(conexao: sqlite3.Connection) -> None:
    """A remoção já foi confirmada: com o banco em uso, a compactação fica para depois."""
    try:
        feita = compactar(conexao)
    except sqlite3.OperationalError:
        feita = False
    if not feita:
        _LOG.warning("historico_compactacao_adiada")


@contextmanager
def _apagando(conexao: sqlite3.Connection) -> Iterator[None]:
    """`secure_delete` ligado enquanto se apaga; depois volta ao que era."""
    anterior = conexao.execute("PRAGMA secure_delete").fetchone()[0]
    conexao.execute("PRAGMA secure_delete = ON")
    try:
        yield
    finally:
        conexao.execute(f"PRAGMA secure_delete = {_SECURE_DELETE[anterior]}")


def _apagar(conexao: sqlite3.Connection, workspace_id: str, historico_id: str) -> None:
    for tabela in ("icp_historico_proposta", "icp_historico_linha", "icp_historico"):
        conexao.execute(
            f"DELETE FROM {tabela} WHERE workspace_id = ? AND historico_id = ?",  # noqa: S608 — tabela fixa.
            (workspace_id, historico_id),
        )


class HistoricoSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    def _atual(self, workspace_id: str) -> str | None:
        linha = um(
            self._c.tx.execute(
                "SELECT historico_id FROM icp_historico WHERE workspace_id = ?",
                (workspace_id,),
            )
        )
        return None if linha is None else linha["historico_id"]

    @traduzindo
    def ler_historico(self, workspace_id: str) -> Linha | None:
        """O histórico e as linhas em ordem, numa consulta só (uma foto do banco)."""
        lidas = todos(
            self._c.tx.execute(
                "SELECT h.historico_id, h.criado_em, l.linha, l.referencia_tipo,"
                " l.referencia, l.resultado, l.oferta, l.data, l.codigo"
                " FROM icp_historico AS h LEFT JOIN icp_historico_linha AS l"
                " ON l.workspace_id = h.workspace_id AND l.historico_id = h.historico_id"
                " WHERE h.workspace_id = ? ORDER BY l.linha",
                (workspace_id,),
            )
        )
        if not lidas:
            return None
        return {
            "historico_id": lidas[0]["historico_id"],
            "criado_em": lidas[0]["criado_em"],
            "linhas": [
                {campo: x[campo] for campo in _CAMPOS}
                for x in lidas
                if x["linha"] is not None
            ],
        }

    @traduzindo
    def gravar_historico(
        self,
        workspace_id: str,
        historico_id: str,
        criado_em: str,
        linhas: Sequence[Mapping[str, Any]],
        *,
        substitui: str | None,
    ) -> bool:
        """Grava o histórico; `False`, sem mudar nada, se já há um e `substitui` não é o dele."""
        conexao = self._c.tx
        with _apagando(conexao), escrita(conexao):
            atual = self._atual(workspace_id)
            if atual is not None:
                if atual != substitui:
                    return False
                _apagar(conexao, workspace_id, atual)
            conexao.execute(
                "INSERT INTO icp_historico (workspace_id, historico_id, criado_em)"
                " VALUES (?, ?, ?)",
                (workspace_id, historico_id, criado_em),
            )
            conexao.executemany(
                "INSERT INTO icp_historico_linha (workspace_id, historico_id, linha,"
                " referencia_tipo, referencia, resultado, oferta, data, codigo)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    (workspace_id, historico_id, *(x[campo] for campo in _CAMPOS))
                    for x in linhas
                ),
            )
        if atual is not None:
            _compactar_se_der(conexao)
        return True

    @traduzindo
    def remover_historico(self, workspace_id: str, historico_id: str) -> bool:
        """Apaga o histórico, as linhas e as propostas; `False` se não é o atual."""
        conexao = self._c.tx
        with _apagando(conexao), escrita(conexao):
            if self._atual(workspace_id) != historico_id:
                return False
            _apagar(conexao, workspace_id, historico_id)
        _compactar_se_der(conexao)
        return True

    @traduzindo
    def gravar_proposta(
        self,
        workspace_id: str,
        historico_id: str,
        oferta: str | None,
        *,
        criado_em: str,
        modelo: str,
        parametros_versao: str,
        criterios: Sequence[Mapping[str, str | None]],
    ) -> bool:
        """Confere o histórico e numera a proposta na mesma transação que a grava."""
        conexao = self._c.tx
        with escrita(conexao):
            if self._atual(workspace_id) != historico_id:
                return False
            conexao.execute(
                "INSERT INTO icp_historico_proposta (workspace_id, historico_id, numero,"
                " oferta, criado_em, modelo, parametros_versao, criterios)"
                " SELECT ?, ?, COALESCE(MAX(numero), 0) + 1, ?, ?, ?, ?, ?"
                " FROM icp_historico_proposta"
                " WHERE workspace_id = ? AND historico_id = ?",
                (
                    workspace_id,
                    historico_id,
                    oferta,
                    criado_em,
                    modelo,
                    parametros_versao,
                    json.dumps(list(criterios), ensure_ascii=False),
                    workspace_id,
                    historico_id,
                ),
            )
        return True

    @traduzindo
    def ler_ultima_proposta(
        self, workspace_id: str, historico_id: str, oferta: str | None
    ) -> Linha | None:
        linha = um(
            self._c.tx.execute(
                "SELECT criado_em, modelo, parametros_versao, criterios"
                " FROM icp_historico_proposta"
                " WHERE workspace_id = ? AND historico_id = ? AND oferta IS ?"
                " ORDER BY numero DESC LIMIT 1",
                (workspace_id, historico_id, oferta),
            )
        )
        if linha is None:
            return None
        return {
            "criado_em": linha["criado_em"],
            "modelo": linha["modelo"],
            "parametros_versao": linha["parametros_versao"],
            "criterios": json.loads(linha["criterios"]),
        }
