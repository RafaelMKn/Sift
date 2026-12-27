"""A chave da marca de contato de cada alvo (#327, migração 0017).

A chave não vai a resposta, log, erro nem `repr`: só o serviço de qualificação a lê.
"""

import secrets

from raio_x.db.sqlite_base import Conexoes, escrita, traduzindo, um

__all__ = ["ChavesDeMarcaSqlite"]


class ChavesDeMarcaSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    @traduzindo
    def obter(self, workspace_id: str, alvo_tipo: str, alvo_id: str) -> bytes | None:
        linha = um(
            self._c.tx.execute(
                "SELECT chave FROM chave_de_marca"
                " WHERE workspace_id = ? AND alvo_tipo = ? AND alvo_id = ?",
                (workspace_id, alvo_tipo, alvo_id),
            )
        )
        return None if linha is None else bytes(linha["chave"])

    @traduzindo
    def obter_ou_criar(self, workspace_id: str, alvo_tipo: str, alvo_id: str) -> bytes:
        """A chave do alvo; na primeira vez, cria. Duas chamadas simultâneas criam uma só."""
        with escrita(self._c.tx) as tx:
            atual = self.obter(workspace_id, alvo_tipo, alvo_id)
            if atual is not None:
                return atual
            nova = secrets.token_bytes(32)
            tx.execute(
                "INSERT INTO chave_de_marca (workspace_id, alvo_tipo, alvo_id, chave)"
                " VALUES (?, ?, ?, ?)",
                (workspace_id, alvo_tipo, alvo_id, nova),
            )
            return nova

    @traduzindo
    def apagar(self, workspace_id: str, alvo_tipo: str, alvo_id: str) -> None:
        """Quem apaga o contato de um alvo chama isto. Sem chave, nada muda."""
        with escrita(self._c.tx) as tx:
            tx.execute(
                "DELETE FROM chave_de_marca"
                " WHERE workspace_id = ? AND alvo_tipo = ? AND alvo_id = ?",
                (workspace_id, alvo_tipo, alvo_id),
            )
