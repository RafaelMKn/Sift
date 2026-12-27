"""Confirmações de site sem CNPJ (#372, migração 0018): só acréscimo.

Nome e motivo não vão a log, erro nem `repr`.
"""

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um

__all__ = ["ConfirmacoesDeSiteSqlite"]

_LEITURA = (
    "SELECT c.confirmacao_id, c.establishment_id, c.dominio, c.evidence_id,"
    " c.confirmado_por, c.motivo, c.criado_em, c.leitura, d.desfeito_por,"
    " d.motivo AS motivo_da_anulacao, d.criado_em AS desfeita_em"
    " FROM confirmacao_de_site c LEFT JOIN confirmacao_de_site_desfeita d"
    " USING (workspace_id, confirmacao_id) WHERE c.workspace_id = ?"
)


class ConfirmacoesDeSiteSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    @traduzindo
    def obter(self, workspace_id: str, confirmacao_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"{_LEITURA} AND c.confirmacao_id = ?",
                (workspace_id, confirmacao_id),
            )
        )

    @traduzindo
    def ultima(
        self, workspace_id: str, establishment_id: str, dominio: str
    ) -> Linha | None:
        """A mais nova da unidade neste domínio, desfeita ou não: as anteriores não voltam."""
        return um(
            self._c.tx.execute(
                f"{_LEITURA} AND c.establishment_id = ? AND c.dominio = ?"
                " ORDER BY c.ordem DESC LIMIT 1",
                (workspace_id, establishment_id, dominio),
            )
        )

    @traduzindo
    def listar_da_unidade(
        self, workspace_id: str, establishment_id: str
    ) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"{_LEITURA} AND c.establishment_id = ?"
                " ORDER BY c.criado_em, c.dominio, c.ordem",
                (workspace_id, establishment_id),
            )
        )

    @traduzindo
    def listar_da_evidencia(self, workspace_id: str, evidence_id: str) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"{_LEITURA} AND c.evidence_id = ?", (workspace_id, evidence_id)
            )
        )

    @traduzindo
    def inserir(
        self,
        workspace_id: str,
        *,
        confirmacao_id: str,
        establishment_id: str,
        dominio: str,
        evidence_id: str,
        confirmado_por: str,
        motivo: str,
        criado_em: str,
        leitura: str,
    ) -> None:
        with escrita(self._c.tx) as tx:
            tx.execute(
                "INSERT INTO confirmacao_de_site (workspace_id, establishment_id,"
                " dominio, ordem, confirmacao_id, evidence_id, confirmado_por,"
                " motivo, criado_em, leitura) SELECT ?, ?, ?,"
                " COALESCE(max(ordem), 0) + 1, ?, ?, ?, ?, ?, ? FROM confirmacao_de_site WHERE workspace_id = ?"
                " AND establishment_id = ? AND dominio = ?",
                (
                    workspace_id,
                    establishment_id,
                    dominio,
                    confirmacao_id,
                    evidence_id,
                    confirmado_por,
                    motivo,
                    criado_em,
                    leitura,
                    workspace_id,
                    establishment_id,
                    dominio,
                ),
            )

    @traduzindo
    def desfazer(
        self,
        workspace_id: str,
        confirmacao_id: str,
        *,
        desfeito_por: str,
        motivo: str,
        criado_em: str,
    ) -> None:
        with escrita(self._c.tx) as tx:
            tx.execute(
                "INSERT INTO confirmacao_de_site_desfeita (workspace_id,"
                " confirmacao_id, desfeito_por, motivo, criado_em)"
                " VALUES (?, ?, ?, ?, ?)",
                (workspace_id, confirmacao_id, desfeito_por, motivo, criado_em),
            )
