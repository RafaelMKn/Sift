"""Consulta de leituras de sites (#395). Só metadados, sem abrir o banco de conteúdo."""

from raio_x.db.sqlite_base import Conexoes, Linha, todos, traduzindo

# Escolher antes de verificar o checkpoint. Um vínculo incompleto da última
# captura não autoriza buscar uma execução mais antiga. O horário só ordena
# as capturas candidatas, nunca identifica as páginas da tentativa.
_ULTIMA = """
WITH alvo AS MATERIALIZED (
    SELECT rowid AS id FROM source_occurrence
    WHERE workspace_id = :ws AND recurso_tipo = 'dominio' AND recurso_valor = :dominio
), ultima AS MATERIALIZED (
    SELECT o.execucao, i.tentativas, i.checkpoint
    FROM alvo CROSS JOIN source_occurrence AS o ON o.rowid = alvo.id
    CROSS JOIN snapshot AS s ON s.workspace_id = o.workspace_id AND s.occurrence_id = o.occurrence_id
    CROSS JOIN work_item AS i ON i.workspace_id = o.workspace_id AND i.investigation_run_id = o.execucao
      AND i.acao = 'ler_site' AND i.recurso = 'dominio:' || o.recurso_valor
      AND i.escopo = 'completo'
    CROSS JOIN investigation_run AS r ON r.workspace_id = i.workspace_id
      AND r.investigation_run_id = i.investigation_run_id
    WHERE o.fonte = :fonte AND o.politica_fonte = :politica
      AND i.estado = 'concluido' AND r.estado NOT IN ('cancelando', 'cancelada')
      AND json_extract(i.resultado_parcial, '$.falha') IS NULL
    ORDER BY s.capturado_em DESC, s.rowid DESC LIMIT 1
)
SELECT s.snapshot_id, o.referencia_de_origem, s.capturado_em
FROM ultima AS u JOIN json_each(u.checkpoint, '$.leitura_site.snapshot_ids') AS j
LEFT JOIN snapshot AS s ON j.type = 'text' AND j.value <> ''
  AND s.workspace_id = :ws AND s.snapshot_id = j.value
LEFT JOIN source_occurrence AS o ON o.workspace_id = :ws AND o.occurrence_id = s.occurrence_id
  AND o.execucao = u.execucao AND o.recurso_tipo = 'dominio' AND o.recurso_valor = :dominio
  AND o.fonte = :fonte AND o.politica_fonte = :politica
WHERE json_type(u.checkpoint, '$.passo') = 'integer' AND json_extract(u.checkpoint, '$.passo') > 0
  AND json_type(u.checkpoint, '$.leitura_site.snapshot_ids') = 'array'
  AND json_type(u.checkpoint, '$.leitura_site.tentativa') = 'integer'
  AND u.tentativas > 0 AND json_extract(u.checkpoint, '$.leitura_site.tentativa') = u.tentativas
ORDER BY j.key
"""


class LeiturasSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    @traduzindo
    def ultima(
        self, workspace_id: str, dominio: str, *, fonte: str, politica: str
    ) -> list[Linha]:
        paginas = todos(
            self._c.tx.execute(
                _ULTIMA,
                dict(ws=workspace_id, dominio=dominio, fonte=fonte, politica=politica),
            )
        )
        # Os LEFT JOIN conservam uma linha vazia para cada referência inválida.
        urls = {p["referencia_de_origem"] for p in paginas}
        if None in urls or len(urls) != len(paginas):
            return []
        return paginas
