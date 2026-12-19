-- Fundação transacional (#102): entidades da ADR 0010 em SQLite (ADR 0011).
-- Toda tabela começa por workspace_id e toda chave única também (ADR 0008).
-- O conteúdo dos Snapshots fica em outro arquivo (snapshots/0001_conteudo.sql); aqui só a referência.
-- Forward-only: não há `down`. O caminho de volta é restaurar o backup anterior à migração.

CREATE TABLE company (
    workspace_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    nome TEXT NOT NULL CHECK (nome <> ''),
    cnpj_raiz TEXT CHECK (cnpj_raiz IS NULL OR (length(cnpj_raiz) = 8 AND cnpj_raiz NOT GLOB '*[^0-9]*')),
    criado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, company_id)
);

-- O CNPJ raiz relaciona Companies; não é chave (várias Companies podem compartilhá-lo).
CREATE INDEX company_raiz ON company (workspace_id, cnpj_raiz) WHERE cnpj_raiz IS NOT NULL;

CREATE TABLE establishment (
    workspace_id TEXT NOT NULL,
    establishment_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    cnpj_completo TEXT CHECK (cnpj_completo IS NULL OR (length(cnpj_completo) = 14 AND cnpj_completo NOT GLOB '*[^0-9]*')),
    endereco TEXT,
    criado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, establishment_id),
    -- O CNPJ completo identifica a unidade; sem CNPJ é permitido (NULL não colide).
    UNIQUE (workspace_id, cnpj_completo),
    FOREIGN KEY (workspace_id, company_id) REFERENCES company (workspace_id, company_id)
);

CREATE INDEX establishment_company ON establishment (workspace_id, company_id);

CREATE TABLE alias (
    workspace_id TEXT NOT NULL,
    alias_id TEXT NOT NULL,
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL,
    nome TEXT NOT NULL CHECK (nome <> ''),
    nome_normalizado TEXT NOT NULL CHECK (nome_normalizado <> ''),
    origem TEXT NOT NULL CHECK (origem <> ''),
    criado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, alias_id),
    UNIQUE (workspace_id, alvo_tipo, alvo_id, nome_normalizado, origem)
);

CREATE TABLE resource_identity (
    workspace_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo <> ''),
    valor_canonico TEXT NOT NULL CHECK (valor_canonico <> ''),
    criado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, tipo, valor_canonico)
);

CREATE TABLE source_occurrence (
    workspace_id TEXT NOT NULL,
    occurrence_id TEXT NOT NULL,
    recurso_tipo TEXT NOT NULL,
    recurso_valor TEXT NOT NULL,
    fonte TEXT NOT NULL CHECK (fonte <> ''),
    referencia_de_origem TEXT NOT NULL CHECK (referencia_de_origem <> ''),
    execucao TEXT NOT NULL CHECK (execucao <> ''),
    politica_fonte TEXT NOT NULL CHECK (politica_fonte <> ''),
    criado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, occurrence_id),
    UNIQUE (workspace_id, fonte, referencia_de_origem, execucao),
    UNIQUE (workspace_id, occurrence_id, recurso_tipo, recurso_valor),
    FOREIGN KEY (workspace_id, recurso_tipo, recurso_valor)
        REFERENCES resource_identity (workspace_id, tipo, valor_canonico)
);

-- Referência do Snapshot. O conteúdo (BLOB) mora no arquivo separado, endereçado por
-- (workspace_id, sha256): ver snapshots/0001_conteudo.sql.
CREATE TABLE snapshot (
    workspace_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    occurrence_id TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    tamanho INTEGER NOT NULL CHECK (tamanho > 0),
    capturado_em TEXT NOT NULL,
    criado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, snapshot_id),
    UNIQUE (workspace_id, occurrence_id, sha256),
    UNIQUE (workspace_id, snapshot_id, occurrence_id),
    FOREIGN KEY (workspace_id, occurrence_id) REFERENCES source_occurrence (workspace_id, occurrence_id)
);

-- Só se acrescenta (ADR 0010). O alvo é opcional: os dois campos nulos, ou os dois preenchidos.
CREATE TABLE field_observation (
    workspace_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    occurrence_id TEXT NOT NULL,
    recurso_tipo TEXT NOT NULL,
    recurso_valor TEXT NOT NULL,
    alvo_tipo TEXT CHECK (alvo_tipo IS NULL OR alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT,
    campo TEXT NOT NULL CHECK (campo <> ''),
    valor TEXT NOT NULL CHECK (valor <> ''),
    politica_fonte TEXT NOT NULL CHECK (politica_fonte <> ''),
    versao_extracao TEXT NOT NULL CHECK (versao_extracao <> ''),
    lido_em TEXT NOT NULL,
    registrado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, observation_id),
    CHECK ((alvo_tipo IS NULL) = (alvo_id IS NULL)),
    FOREIGN KEY (workspace_id, snapshot_id, occurrence_id)
        REFERENCES snapshot (workspace_id, snapshot_id, occurrence_id),
    FOREIGN KEY (workspace_id, occurrence_id, recurso_tipo, recurso_valor)
        REFERENCES source_occurrence (workspace_id, occurrence_id, recurso_tipo, recurso_valor)
);

CREATE INDEX field_observation_campo ON field_observation (workspace_id, campo);

-- O alvo de Alias e de FieldObservation é polimórfico (tipo e id): o gatilho faz o papel da chave estrangeira.
CREATE TRIGGER alias_alvo_existe BEFORE INSERT ON alias
BEGIN
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM company
        WHERE NEW.alvo_tipo = 'company' AND workspace_id = NEW.workspace_id AND company_id = NEW.alvo_id
        UNION ALL
        SELECT 1 FROM establishment
        WHERE NEW.alvo_tipo = 'establishment' AND workspace_id = NEW.workspace_id AND establishment_id = NEW.alvo_id
    );
END;

CREATE TRIGGER field_observation_alvo_existe BEFORE INSERT ON field_observation
WHEN NEW.alvo_tipo IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM company
        WHERE NEW.alvo_tipo = 'company' AND workspace_id = NEW.workspace_id AND company_id = NEW.alvo_id
        UNION ALL
        SELECT 1 FROM establishment
        WHERE NEW.alvo_tipo = 'establishment' AND workspace_id = NEW.workspace_id AND establishment_id = NEW.alvo_id
    );
END;

CREATE TRIGGER field_observation_imutavel_update BEFORE UPDATE ON field_observation
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER field_observation_imutavel_delete BEFORE DELETE ON field_observation
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER snapshot_imutavel_update BEFORE UPDATE ON snapshot
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER snapshot_imutavel_delete BEFORE DELETE ON snapshot
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
