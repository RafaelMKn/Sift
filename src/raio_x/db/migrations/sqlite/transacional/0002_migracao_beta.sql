-- Migração dos JSON e Lotes do Beta (#104, parte 3 da #32): tabelas que o plano de migração
-- (docs/engenharia/migracao-beta.md, seções 2 e 3) prevê e que a fundação (0001) não tem.
-- Só aditiva: não altera nenhuma tabela do 0001. Forward-only: não há `down`; o caminho de volta
-- é o backup tirado antes da migração (`sift backup`, ADR 0008).
-- `workspace_id` é a primeira coluna de toda tabela, de toda chave primária e única e de toda
-- chave estrangeira: uma linha só aponta para linhas do mesmo Workspace.

-- Agrupamento legado de lotes (plano, seção 2, linha "Lote"): a ADR 0010 não tem entidade Lote.
-- `registro` é a cópia fiel do lote em `lotes/historico.json`, sem o campo `ativo`, que o
-- arquivo deriva do índice e aqui fica na coluna própria. No máximo um lote ativo por Workspace.
CREATE TABLE lote_legado (
    workspace_id TEXT NOT NULL,
    lote_id TEXT NOT NULL CHECK (lote_id <> ''),
    registro TEXT NOT NULL CHECK (registro <> ''),
    ativo INTEGER NOT NULL CHECK (ativo IN (0, 1)),
    migrado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, lote_id)
);

CREATE UNIQUE INDEX lote_legado_ativo ON lote_legado (workspace_id) WHERE ativo = 1;

-- Oferta do portfólio (plano, seção 2, linha `workspace/portfolio.json`, e proposta 3 da seção 8):
-- o `id` atual vira `oferta_id`. `registro` é a cópia fiel da oferta em `workspace/portfolio.json`.
CREATE TABLE oferta (
    workspace_id TEXT NOT NULL,
    oferta_id TEXT NOT NULL CHECK (oferta_id <> ''),
    registro TEXT NOT NULL CHECK (registro <> ''),
    migrado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, oferta_id)
);

-- Tabela de correspondência de IDs (plano, passo 2 e passo 4): `(origem, id_legado)` resolve para a
-- Company. A origem é o `lote_id`, o id de consulta avulsa `C...` ou o literal `raiz`. Um Lead
-- vira uma Company, sem fusão por domínio (decisão da #105). Permanente: não se altera nem se apaga.
CREATE TABLE migracao_lead (
    workspace_id TEXT NOT NULL,
    origem TEXT NOT NULL CHECK (origem <> ''),
    id_legado TEXT NOT NULL CHECK (id_legado <> ''),
    tipo_origem TEXT NOT NULL CHECK (tipo_origem IN ('lote', 'consulta', 'raiz')),
    lote_id TEXT,
    company_id TEXT NOT NULL,
    dominio_legado TEXT,
    arquivo_markdown TEXT,
    migrado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, origem, id_legado),
    UNIQUE (workspace_id, company_id),
    CHECK ((tipo_origem = 'lote') = (lote_id IS NOT NULL)),
    FOREIGN KEY (workspace_id, company_id) REFERENCES company (workspace_id, company_id),
    FOREIGN KEY (workspace_id, lote_id) REFERENCES lote_legado (workspace_id, lote_id)
);

-- InvestigationRun avulsa (plano, seção 2, linha "Rodada"; ADR 0010, chave
-- `(workspace_id, investigation_run_id)`). A chave de idempotência é `(origem, id_legado, rodada_id)`:
-- `rodada_id` sozinho não serve, porque todos os Leads de uma coleta o compartilham. Registro sem
-- carimbo de rodada (raiz da coleta direta) tem `rodada_id` nulo, e o índice o trata como vazio.
CREATE TABLE investigation_run (
    workspace_id TEXT NOT NULL,
    investigation_run_id TEXT NOT NULL CHECK (investigation_run_id <> ''),
    origem TEXT NOT NULL,
    id_legado TEXT NOT NULL,
    rodada_id TEXT CHECK (rodada_id IS NULL OR rodada_id <> ''),
    iniciada_em TEXT,
    versao_codigo TEXT,
    migrado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, investigation_run_id),
    FOREIGN KEY (workspace_id, origem, id_legado)
        REFERENCES migracao_lead (workspace_id, origem, id_legado)
);

CREATE UNIQUE INDEX investigation_run_chave
    ON investigation_run (workspace_id, origem, id_legado, COALESCE(rodada_id, ''));

-- Registro legado (plano, seção 2): a cópia fiel do registro de `resultado.json`, guardada ao lado
-- da entidade nova, para o que a ADR 0010 não nomeia (análise, fit, liberação, dimensões, pendências)
-- e para a Evidence sem Snapshot. Uma cópia por rodada do Lead: a chave inclui `rodada_id`, como a
-- da `investigation_run`, e uma rodada nova grava a sua cópia sem tocar a anterior. Registro sem
-- carimbo de rodada guarda `rodada_id` vazio (`''`), a mesma normalização do índice da
-- `investigation_run`. `sha256` é o do texto de `registro` em UTF-8. Não se altera.
CREATE TABLE registro_legado (
    workspace_id TEXT NOT NULL,
    origem TEXT NOT NULL,
    id_legado TEXT NOT NULL,
    rodada_id TEXT NOT NULL,
    registro TEXT NOT NULL CHECK (registro <> ''),
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    migrado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, origem, id_legado, rodada_id),
    FOREIGN KEY (workspace_id, origem, id_legado)
        REFERENCES migracao_lead (workspace_id, origem, id_legado)
);

-- Evidence (ADR 0010; plano, seção 2, linha `verificacao.dimensoes[].evidencias[]`): trecho de um
-- Snapshot, com a URL de origem e a data da coleta. Só existe com Snapshot. O tipo é o da ADR:
-- `observado` ou `estimado`. A relação com Claim (EvidenceRef) fica para a #41.
CREATE TABLE evidence (
    workspace_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL CHECK (evidence_id <> ''),
    snapshot_id TEXT NOT NULL,
    trecho TEXT NOT NULL CHECK (trecho <> ''),
    tipo TEXT NOT NULL CHECK (tipo IN ('observado', 'estimado')),
    url_origem TEXT NOT NULL CHECK (url_origem <> ''),
    coletado_em TEXT NOT NULL,
    registrado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, evidence_id),
    UNIQUE (workspace_id, snapshot_id, tipo, trecho),
    FOREIGN KEY (workspace_id, snapshot_id) REFERENCES snapshot (workspace_id, snapshot_id)
);

-- A correspondência de IDs, o registro legado e a Evidence só se acrescentam.
CREATE TRIGGER migracao_lead_imutavel_update BEFORE UPDATE ON migracao_lead
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER migracao_lead_imutavel_delete BEFORE DELETE ON migracao_lead
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER registro_legado_imutavel_update BEFORE UPDATE ON registro_legado
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER registro_legado_imutavel_delete BEFORE DELETE ON registro_legado
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER evidence_imutavel_update BEFORE UPDATE ON evidence
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER evidence_imutavel_delete BEFORE DELETE ON evidence
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
