-- Conteúdo não se substitui (#262; contrato em docs/engenharia/persistencia-sqlite.md).
-- Forward-only: não há `down`; o caminho de volta é restaurar o backup anterior à migração.
-- Só ACRESCENTA um gatilho; não toca na 0001 nem em dado existente.

-- Recusa todo INSERT sobre linha existente, inclusive o OR REPLACE, antes de ele apagar a antiga:
-- vale com recursive_triggers ligado ou desligado. O DELETE continua livre (retenção e desfazer).
-- O gatilho dispara antes do ON CONFLICT: quem grava consulta a chave antes, sob a mesma trava.
CREATE TRIGGER conteudo_sem_substituir BEFORE INSERT ON conteudo
WHEN EXISTS (
    SELECT 1 FROM conteudo
    WHERE (workspace_id = NEW.workspace_id AND sha256 = NEW.sha256) OR (NEW.rowid <> -1 AND rowid = NEW.rowid)
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
