-- Investigações da empresa no dossiê (#511): índice para achar, por `company_id`, as preparações de
-- análise concluídas, sem varrer os itens de todas as empresas do Workspace.
-- Forward-only: não há `down`; o índice sai por uma migração nova (`DROP INDEX`), e o caminho de volta
-- dos dados é o backup tirado antes da migração (`sift backup`, ADR 0008). Só ACRESCENTA um índice
-- parcial; não toca em tabela nem em dado existente.
-- A consulta precisa repetir a expressão e as duas condições do `WHERE` para o SQLite usar o índice.

CREATE INDEX work_item_preparacao_empresa ON work_item (
    workspace_id, json_extract(resultado_parcial, '$.conteudo.resolucao.company_id')
)
WHERE acao = 'preparar_analise' AND estado = 'concluido';
