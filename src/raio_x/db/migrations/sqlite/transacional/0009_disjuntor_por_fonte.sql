-- Disjuntor por fonte da orquestração (#216, parte 3b da #39): o estado que vários processos leem e
-- gravam sobre o mesmo arquivo (contrato em docs/engenharia/orquestracao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA uma tabela e três gatilhos; não toca na 0001 a 0008 nem em dado existente.
-- A fonte é `Manifesto.politica`. Instantes em microssegundos desde 1970 (UTC). Nenhuma coluna guarda
-- recurso, URL ou conteúdo coletado.
CREATE TABLE disjuntor_fonte (
    workspace_id TEXT NOT NULL CHECK (
        typeof(workspace_id) = 'text' AND workspace_id <> '' AND length(workspace_id) <= 200
    ),
    fonte TEXT NOT NULL CHECK (typeof(fonte) = 'text' AND fonte <> '' AND length(fonte) <= 200),
    falhas INTEGER NOT NULL CHECK (typeof(falhas) = 'integer' AND falhas >= 0),
    geracao INTEGER NOT NULL CHECK (typeof(geracao) = 'integer' AND geracao >= 0),
    -- NULL: fechado. No futuro: aberto. No passado: meio-aberto.
    aberto_ate_us INTEGER CHECK (aberto_ate_us IS NULL OR typeof(aberto_ate_us) = 'integer'),
    sonda_ate_us INTEGER CHECK (sonda_ate_us IS NULL OR typeof(sonda_ate_us) = 'integer'),
    CHECK (sonda_ate_us IS NULL OR aberto_ate_us IS NOT NULL),
    PRIMARY KEY (workspace_id, fonte)
) WITHOUT ROWID;

-- Imutáveis: a chave da linha e a existência dela. O estado (falhas, geração e prazos) muda.
CREATE TRIGGER disjuntor_fonte_chave_imutavel BEFORE UPDATE OF workspace_id, fonte ON disjuntor_fonte
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER disjuntor_fonte_sem_delete BEFORE DELETE ON disjuntor_fonte
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- Recusa o INSERT OR REPLACE antes de ele apagar a linha: vale com recursive_triggers ligado ou
-- desligado.
CREATE TRIGGER disjuntor_fonte_sem_substituir BEFORE INSERT ON disjuntor_fonte
WHEN EXISTS (
    SELECT 1 FROM disjuntor_fonte WHERE workspace_id = NEW.workspace_id AND fonte = NEW.fonte
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
