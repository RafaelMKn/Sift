"""Consulta de leituras de sites (#395). Só metadados, sem abrir o banco de conteúdo."""

from raio_x.db.sqlite_base import Conexoes, Linha, todos, traduzindo

# A chave da ocorrência contém a URL final. O recurso e o item identificam o
# domínio pedido. Uma repetição na mesma execução pode acrescentar um Snapshot
# à mesma ocorrência: vale a última gravação dela. As datas são ISO em UTC.
_ULTIMA = """
-- Filtrar primeiro pelo índice que já cobre o Workspace e o recurso.
-- Buscar por fonte antes disso acessaria a tabela para cada URL da fonte.
WITH alvo AS MATERIALIZED (
    SELECT rowid AS id FROM source_occurrence
    WHERE workspace_id = :ws AND recurso_tipo = 'dominio' AND recurso_valor = :dominio
), paginas AS MATERIALIZED (
    SELECT o.execucao, o.referencia_de_origem, s.snapshot_id, s.capturado_em,
           s.rowid AS ordem
    FROM alvo JOIN source_occurrence AS o ON o.rowid = alvo.id
    JOIN snapshot AS s ON s.rowid = (
        SELECT u.rowid FROM snapshot AS u
        WHERE u.workspace_id = o.workspace_id AND u.occurrence_id = o.occurrence_id
        ORDER BY u.rowid DESC LIMIT 1
    )
    WHERE o.fonte = :fonte
      AND o.politica_fonte = :politica
      AND EXISTS (
          SELECT 1 FROM work_item AS i
          JOIN investigation_run AS r USING (workspace_id, investigation_run_id)
          WHERE i.workspace_id = o.workspace_id AND i.investigation_run_id = o.execucao
            AND i.acao = 'ler_site' AND i.recurso = 'dominio:' || o.recurso_valor
            AND i.estado = 'concluido' AND r.estado NOT IN ('cancelando', 'cancelada')
            AND json_extract(i.resultado_parcial, '$.falha') IS NULL
      )
)
SELECT snapshot_id, referencia_de_origem, capturado_em FROM paginas
WHERE execucao = (SELECT execucao FROM paginas ORDER BY capturado_em DESC, ordem DESC LIMIT 1)
ORDER BY ordem
"""


class LeiturasSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    @traduzindo
    def ultima(
        self, workspace_id: str, dominio: str, *, fonte: str, politica: str
    ) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                _ULTIMA,
                dict(ws=workspace_id, dominio=dominio, fonte=fonte, politica=politica),
            )
        )
