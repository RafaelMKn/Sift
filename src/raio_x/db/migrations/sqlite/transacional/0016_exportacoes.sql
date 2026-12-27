-- Registro da entrega de uma lista (#331, parte 1 da #49; contrato em docs/engenharia/exportacao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA tabelas e gatilhos; não toca em tabela nem em dado existente.
-- Nenhuma coluna guarda valor exportado: só ids, códigos, versões e contagens.
-- Nada se apaga nem muda. As tabelas são `WITHOUT ROWID`, e os gatilhos de INSERT recusam a chave
-- repetida para que `INSERT OR REPLACE` não troque a linha com `recursive_triggers` desligado.
-- Instantes são texto ISO 8601 em UTC, na forma de `datetime.isoformat()`.

CREATE TABLE export_run (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    export_id TEXT NOT NULL CHECK (export_id <> ''),
    finalidade TEXT NOT NULL CHECK (finalidade IN ('prospeccao_comercial', 'revisao_interna')),
    direitos TEXT NOT NULL CHECK (direitos = 'contato_institucional'),
    versao_das_colunas INTEGER NOT NULL CHECK (versao_das_colunas >= 1),
    incluidos INTEGER NOT NULL CHECK (incluidos >= 0),
    excluidos INTEGER NOT NULL CHECK (excluidos >= 0),
    campos_omitidos INTEGER NOT NULL CHECK (campos_omitidos >= 0),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    criado_por TEXT NOT NULL CHECK (criado_por <> '' AND length(criado_por) <= 200),
    PRIMARY KEY (workspace_id, export_id)
) WITHOUT ROWID;

CREATE TABLE export_member (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    export_id TEXT NOT NULL,
    ordem INTEGER NOT NULL CHECK (ordem >= 1),
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    oferta_id TEXT NOT NULL CHECK (oferta_id <> ''),
    motivo TEXT CHECK (motivo IN ('sem_qualificacao', 'nao_acionavel', 'qualificacao_desatualizada', 'bloqueado', 'nao_conferido')),
    detalhe TEXT CHECK (detalhe IS NULL OR (detalhe <> '' AND length(detalhe) <= 40 AND detalhe NOT GLOB '*[^a-z_]*')),
    qualification_id TEXT,
    ranking_id TEXT,
    posicao INTEGER CHECK (posicao >= 1),
    ranking_versao INTEGER CHECK (ranking_versao >= 1),
    PRIMARY KEY (workspace_id, export_id, ordem),
    UNIQUE (workspace_id, export_id, alvo_tipo, alvo_id, oferta_id),
    CHECK ((ranking_id IS NULL) = (posicao IS NULL) AND (ranking_id IS NULL) = (ranking_versao IS NULL)),
    FOREIGN KEY (workspace_id, export_id) REFERENCES export_run (workspace_id, export_id)
) WITHOUT ROWID;

CREATE TABLE export_member_campo (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    export_id TEXT NOT NULL,
    ordem INTEGER NOT NULL,
    sequencia INTEGER NOT NULL CHECK (sequencia >= 1),
    campo TEXT NOT NULL CHECK (campo IN ('nome', 'cnpj', 'segmento', 'telefone', 'email', 'fit', 'posicao', 'hipotese', 'pergunta', 'evidencia', 'fonte')),
    claim_id TEXT,
    claim_versao INTEGER CHECK (claim_versao >= 1),
    evidence_id TEXT,
    politica_fonte TEXT,
    motivo TEXT CHECK (motivo IN ('fonte_restrita', 'sem_origem_confirmada', 'desatualizado', 'contato_no_texto', 'dado_vedado_no_texto', 'sem_posicao', 'ranking_de_outra_qualificacao')),
    PRIMARY KEY (workspace_id, export_id, ordem, sequencia),
    FOREIGN KEY (workspace_id, export_id, ordem) REFERENCES export_member (workspace_id, export_id, ordem)
) WITHOUT ROWID;

CREATE TRIGGER export_run_sem_troca BEFORE INSERT ON export_run
WHEN EXISTS (SELECT 1 FROM export_run WHERE workspace_id = NEW.workspace_id AND export_id = NEW.export_id)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER export_run_sem_update BEFORE UPDATE ON export_run
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER export_run_imutavel_delete BEFORE DELETE ON export_run
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER export_member_sem_troca BEFORE INSERT ON export_member
WHEN EXISTS (
    SELECT 1 FROM export_member WHERE workspace_id = NEW.workspace_id AND export_id = NEW.export_id
    AND (ordem = NEW.ordem OR (alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id AND oferta_id = NEW.oferta_id))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
-- O alvo e a entrega são conferidos aqui, porque uma conexão externa pode estar sem `foreign_keys`.
CREATE TRIGGER export_member_referencias BEFORE INSERT ON export_member
WHEN NOT EXISTS (SELECT 1 FROM export_run WHERE workspace_id = NEW.workspace_id AND export_id = NEW.export_id)
  OR (NEW.alvo_tipo = 'company' AND NOT EXISTS (
        SELECT 1 FROM company WHERE workspace_id = NEW.workspace_id AND company_id = NEW.alvo_id))
  OR (NEW.alvo_tipo = 'establishment' AND NOT EXISTS (
        SELECT 1 FROM establishment WHERE workspace_id = NEW.workspace_id AND establishment_id = NEW.alvo_id))
BEGIN SELECT RAISE(ABORT, 'referencia_inexistente'); END;
CREATE TRIGGER export_member_sem_update BEFORE UPDATE ON export_member
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER export_member_imutavel_delete BEFORE DELETE ON export_member
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER export_member_campo_sem_troca BEFORE INSERT ON export_member_campo
WHEN EXISTS (
    SELECT 1 FROM export_member_campo WHERE workspace_id = NEW.workspace_id
    AND export_id = NEW.export_id AND ordem = NEW.ordem AND sequencia = NEW.sequencia
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER export_member_campo_referencias BEFORE INSERT ON export_member_campo
WHEN NOT EXISTS (
    SELECT 1 FROM export_member WHERE workspace_id = NEW.workspace_id
    AND export_id = NEW.export_id AND ordem = NEW.ordem
)
BEGIN SELECT RAISE(ABORT, 'referencia_inexistente'); END;
CREATE TRIGGER export_member_campo_sem_update BEFORE UPDATE ON export_member_campo
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER export_member_campo_imutavel_delete BEFORE DELETE ON export_member_campo
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
