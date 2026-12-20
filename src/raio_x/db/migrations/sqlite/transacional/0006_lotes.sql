-- Lotes no banco (#195, parte B da #148): o histórico dos lotes e o ponteiro do lote ativo passam a
-- ter no SQLite a fonte única; o arquivo `lotes/historico.json` vira derivado, regravado a partir
-- do banco (docs/engenharia/execucao-tarefas.md, seção "Lotes no banco").
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA: cria duas tabelas novas e um índice. Não altera a 0001 a 0005 (arquivos
-- intactos), não refaz tabela e não toca em dado existente. A `lote_legado` (0002) segue como é:
-- é a cópia que a migração do Beta (#104) faz para ligar os Leads migrados ao lote de origem, e a
-- contagem de paridade dela não pode misturar lotes vivos.
-- `workspace_id` é a primeira coluna de toda tabela, de toda chave primária e de toda chave
-- estrangeira: uma linha só aponta para linhas do mesmo Workspace.

-- Um lote por linha, com os mesmos onze campos que o histórico em JSON sempre guardou. A coluna
-- `tarefa_id` é o id da tarefa da web (o `investigation_run_id` na execução durável) e não tem chave
-- estrangeira: lotes de antes da execução durável trazem ids de tarefas que nunca existiram aqui.
-- Os instantes são texto ISO 8601 em UTC com precisão de segundos, como o arquivo os gravava.
-- `importado` marca a linha que veio do histórico em JSON (1) e a distingue do lote registrado
-- depois (0, o padrão). O validador legado aceita `tarefa_id` vazio (`""`); um lote novo nunca o
-- traz. Por isso só a linha importada pode ter `tarefa_id = ''`: a garantia de `tarefa_id` não
-- vazio segue valendo para todo lote registrado pelo código novo. A coluna não sai nas consultas.
CREATE TABLE lote (
    workspace_id TEXT NOT NULL,
    lote_id TEXT NOT NULL CHECK (lote_id <> ''),
    arquivo_original TEXT NOT NULL,
    criado_em TEXT NOT NULL CHECK (criado_em <> ''),
    terminado_em TEXT CHECK (terminado_em IS NULL OR terminado_em <> ''),
    total_urls INTEGER NOT NULL CHECK (total_urls >= 0),
    ignoradas INTEGER NOT NULL CHECK (ignoradas >= 0),
    coluna_url TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('na_fila', 'rodando', 'concluido', 'falhou')),
    erro TEXT,
    tarefa_id TEXT CHECK (tarefa_id IS NULL OR tarefa_id <> '' OR importado = 1),
    pasta TEXT NOT NULL CHECK (pasta = 'lotes/' || lote_id),
    importado INTEGER NOT NULL DEFAULT 0 CHECK (importado IN (0, 1)),
    PRIMARY KEY (workspace_id, lote_id)
);

CREATE INDEX lote_ordem ON lote (workspace_id, criado_em, lote_id);

-- O ponteiro do lote ativo, uma linha por Workspace. A linha existe desde a importação do JSON
-- (`importado_em`), mesmo sem lote ativo (`lote_id` nulo): a falta dela diz que o histórico em JSON
-- ainda não foi importado. Trocar o ponteiro e concluir o lote acontecem na mesma transação que muda
-- o estado da tarefa, e é isso que fecha a janela que o arquivo deixava entre ler e gravar.
CREATE TABLE lote_ativo (
    workspace_id TEXT NOT NULL,
    lote_id TEXT,
    importado_em TEXT NOT NULL CHECK (importado_em <> ''),
    PRIMARY KEY (workspace_id),
    FOREIGN KEY (workspace_id, lote_id) REFERENCES lote (workspace_id, lote_id)
);
