-- Posse do orquestrador (#257, parte 3c da #39): por InvestigationRun, a geração vigente e o prazo
-- dela. Nenhuma coluna identifica o orquestrador (contrato em docs/engenharia/orquestracao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA uma tabela e três gatilhos; não toca na 0001 a 0009 nem em dado existente.
-- A geração cresce a cada posse assumida. `expira_us` em microssegundos desde 1970 (UTC); 0 é posse
-- solta. Nenhuma coluna guarda recurso, URL ou conteúdo coletado.
CREATE TABLE posse_orquestrador (
    workspace_id TEXT NOT NULL CHECK (
        typeof(workspace_id) = 'text' AND workspace_id <> '' AND length(workspace_id) <= 200
    ),
    investigation_run_id TEXT NOT NULL CHECK (
        typeof(investigation_run_id) = 'text' AND investigation_run_id <> ''
        AND length(investigation_run_id) <= 200
    ),
    geracao INTEGER NOT NULL CHECK (typeof(geracao) = 'integer' AND geracao >= 1),
    expira_us INTEGER NOT NULL CHECK (typeof(expira_us) = 'integer' AND expira_us >= 0),
    PRIMARY KEY (workspace_id, investigation_run_id),
    FOREIGN KEY (workspace_id, investigation_run_id)
        REFERENCES investigation_run (workspace_id, investigation_run_id)
) WITHOUT ROWID;

-- Imutáveis: a chave da linha e a existência dela. A geração e o prazo mudam.
CREATE TRIGGER posse_orquestrador_chave_imutavel
BEFORE UPDATE OF workspace_id, investigation_run_id ON posse_orquestrador
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER posse_orquestrador_sem_delete BEFORE DELETE ON posse_orquestrador
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- Recusa o INSERT OR REPLACE antes de ele apagar a linha: vale com recursive_triggers ligado ou
-- desligado.
CREATE TRIGGER posse_orquestrador_sem_substituir BEFORE INSERT ON posse_orquestrador
WHEN EXISTS (
    SELECT 1 FROM posse_orquestrador
    WHERE workspace_id = NEW.workspace_id AND investigation_run_id = NEW.investigation_run_id
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
