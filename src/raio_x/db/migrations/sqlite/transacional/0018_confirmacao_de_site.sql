-- Confirmação, por uma pessoa, de um site sem CNPJ (#372; contrato em docs/engenharia/gates-da-qualificacao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA duas tabelas e gatilhos; não toca em tabela nem em dado existente.
-- Nada se apaga nem muda: desfazer é uma linha na segunda tabela. As tabelas são `WITHOUT ROWID`, e
-- os gatilhos de INSERT recusam a chave repetida para que `INSERT OR REPLACE` não troque a linha.
-- A unidade e a Evidence são conferidas por gatilho, porque uma conexão externa pode estar sem
-- `foreign_keys`. Instantes são texto ISO 8601 em UTC, na forma de `datetime.isoformat()`.

CREATE TABLE confirmacao_de_site (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    establishment_id TEXT NOT NULL CHECK (establishment_id <> ''),
    dominio TEXT NOT NULL CHECK (dominio <> ''),
    ordem INTEGER NOT NULL CHECK (ordem >= 1),
    confirmacao_id TEXT NOT NULL CHECK (confirmacao_id <> ''),
    evidence_id TEXT NOT NULL CHECK (evidence_id <> ''),
    confirmado_por TEXT NOT NULL CHECK (confirmado_por <> '' AND length(confirmado_por) <= 200),
    motivo TEXT NOT NULL CHECK (motivo <> '' AND length(motivo) <= 2000),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    -- A análise vigente ao confirmar: as leituras do site depois dela podem encerrar a confirmação.
    leitura TEXT NOT NULL CHECK (leitura <> ''),
    PRIMARY KEY (workspace_id, establishment_id, dominio, ordem),
    UNIQUE (workspace_id, confirmacao_id),
    FOREIGN KEY (workspace_id, establishment_id) REFERENCES establishment (workspace_id, establishment_id),
    FOREIGN KEY (workspace_id, evidence_id) REFERENCES claim_evidence (workspace_id, evidence_id)
) WITHOUT ROWID;

CREATE TABLE confirmacao_de_site_desfeita (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    confirmacao_id TEXT NOT NULL CHECK (confirmacao_id <> ''),
    desfeito_por TEXT NOT NULL CHECK (desfeito_por <> '' AND length(desfeito_por) <= 200),
    motivo TEXT NOT NULL CHECK (motivo <> '' AND length(motivo) <= 2000),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, confirmacao_id),
    FOREIGN KEY (workspace_id, confirmacao_id) REFERENCES confirmacao_de_site (workspace_id, confirmacao_id)
) WITHOUT ROWID;

CREATE TRIGGER confirmacao_de_site_sem_troca BEFORE INSERT ON confirmacao_de_site
WHEN EXISTS (
    SELECT 1 FROM confirmacao_de_site WHERE workspace_id = NEW.workspace_id AND (
        confirmacao_id = NEW.confirmacao_id
        OR (establishment_id = NEW.establishment_id AND dominio = NEW.dominio AND ordem = NEW.ordem))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER confirmacao_de_site_referencias BEFORE INSERT ON confirmacao_de_site
WHEN NOT EXISTS (
        SELECT 1 FROM establishment WHERE workspace_id = NEW.workspace_id AND establishment_id = NEW.establishment_id)
  OR NOT EXISTS (
        SELECT 1 FROM claim_evidence WHERE workspace_id = NEW.workspace_id AND evidence_id = NEW.evidence_id)
BEGIN SELECT RAISE(ABORT, 'referencia_inexistente'); END;
CREATE TRIGGER confirmacao_de_site_sem_update BEFORE UPDATE ON confirmacao_de_site
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER confirmacao_de_site_sem_delete BEFORE DELETE ON confirmacao_de_site
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER confirmacao_de_site_desfeita_sem_troca BEFORE INSERT ON confirmacao_de_site_desfeita
WHEN EXISTS (
    SELECT 1 FROM confirmacao_de_site_desfeita
    WHERE workspace_id = NEW.workspace_id AND confirmacao_id = NEW.confirmacao_id
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER confirmacao_de_site_desfeita_referencias BEFORE INSERT ON confirmacao_de_site_desfeita
WHEN NOT EXISTS (
    SELECT 1 FROM confirmacao_de_site WHERE workspace_id = NEW.workspace_id AND confirmacao_id = NEW.confirmacao_id
)
BEGIN SELECT RAISE(ABORT, 'referencia_inexistente'); END;
CREATE TRIGGER confirmacao_de_site_desfeita_sem_update BEFORE UPDATE ON confirmacao_de_site_desfeita
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER confirmacao_de_site_desfeita_sem_delete BEFORE DELETE ON confirmacao_de_site_desfeita
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
