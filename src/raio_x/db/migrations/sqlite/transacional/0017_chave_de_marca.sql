-- Chave da marca de contato (#327, parte C; contrato em docs/engenharia/gates-da-qualificacao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA uma tabela e um gatilho; não toca em tabela nem em dado existente.
-- Uma chave aleatória por alvo e Workspace, usada no HMAC-SHA256 de telefone e e-mail. Ela fica fora
-- das tabelas só de acréscimo: apagar a linha é permitido (vai junto com o contato); trocar a chave
-- de uma linha que existe, não. Um backup antigo ainda tem a chave até ele ser apagado.

CREATE TABLE chave_de_marca (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    chave BLOB NOT NULL CHECK (typeof(chave) = 'blob' AND length(chave) = 32),
    PRIMARY KEY (workspace_id, alvo_tipo, alvo_id)
) WITHOUT ROWID;

-- Também segura o `INSERT OR REPLACE`, que apagaria sem disparar gatilho de DELETE.
CREATE TRIGGER chave_de_marca_nao_substitui BEFORE INSERT ON chave_de_marca
WHEN EXISTS (
    SELECT 1 FROM chave_de_marca WHERE workspace_id = NEW.workspace_id
        AND alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER chave_de_marca_nao_muda BEFORE UPDATE ON chave_de_marca
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
