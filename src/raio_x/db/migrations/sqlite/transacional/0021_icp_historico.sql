-- Histórico de ganhos e perdidos para o ICP (#543; contrato em docs/engenharia/icp-historico.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA três tabelas e gatilhos; não toca em tabela nem em dado existente.
-- Um histórico por Workspace, as linhas dele e as propostas de critérios (#544). Nada muda depois de
-- gravado: UPDATE é recusado, e os gatilhos de INSERT recusam a chave repetida para que
-- `INSERT OR REPLACE` não troque a linha. Apagar é permitido, porque trocar e remover o histórico
-- apagam as linhas e as propostas dele. As tabelas são `WITHOUT ROWID`. As referências são
-- conferidas também por gatilho, porque uma conexão externa pode estar sem `foreign_keys`.
-- Instantes são texto ISO 8601 em UTC, na forma de `datetime.isoformat()`.

CREATE TABLE icp_historico (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    historico_id TEXT NOT NULL CHECK (historico_id <> ''),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id),
    UNIQUE (workspace_id, historico_id)
) WITHOUT ROWID;

-- Linha aceita na leitura: a referência e o resultado. Linha recusada: só o número e o código.
-- O arquivo e as outras colunas não têm onde ficar.
CREATE TABLE icp_historico_linha (
    workspace_id TEXT NOT NULL,
    historico_id TEXT NOT NULL,
    linha INTEGER NOT NULL CHECK (typeof(linha) = 'integer' AND linha >= 1),
    referencia_tipo TEXT CHECK (referencia_tipo IN ('cnpj', 'dominio')),
    referencia TEXT CHECK (referencia <> ''),
    resultado TEXT CHECK (resultado IN ('ganho', 'perdido')),
    oferta TEXT CHECK (oferta <> ''),
    data TEXT CHECK (data GLOB '????-??-??'),
    codigo TEXT CHECK (codigo <> '' AND codigo NOT GLOB '*[^a-z_]*'),
    PRIMARY KEY (workspace_id, historico_id, linha),
    FOREIGN KEY (workspace_id, historico_id) REFERENCES icp_historico (workspace_id, historico_id),
    CHECK (
        (codigo IS NULL AND referencia_tipo IS NOT NULL AND referencia IS NOT NULL
            AND resultado IS NOT NULL)
        OR (codigo IS NOT NULL AND referencia_tipo IS NULL AND referencia IS NULL
            AND resultado IS NULL AND oferta IS NULL AND data IS NULL)
    )
) WITHOUT ROWID;

CREATE TABLE icp_historico_proposta (
    workspace_id TEXT NOT NULL,
    historico_id TEXT NOT NULL,
    numero INTEGER NOT NULL CHECK (typeof(numero) = 'integer' AND numero >= 1),
    oferta TEXT CHECK (oferta <> ''),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    modelo TEXT CHECK (modelo <> ''),
    parametros_versao TEXT NOT NULL CHECK (parametros_versao <> ''),
    criterios TEXT NOT NULL CHECK (json_valid(criterios) AND json_type(criterios) = 'array'),
    PRIMARY KEY (workspace_id, historico_id, numero),
    FOREIGN KEY (workspace_id, historico_id) REFERENCES icp_historico (workspace_id, historico_id)
) WITHOUT ROWID;

CREATE TRIGGER icp_historico_sem_troca BEFORE INSERT ON icp_historico
WHEN EXISTS (SELECT 1 FROM icp_historico WHERE workspace_id = NEW.workspace_id)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER icp_historico_sem_update BEFORE UPDATE ON icp_historico
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER icp_historico_linha_sem_troca BEFORE INSERT ON icp_historico_linha
WHEN EXISTS (
    SELECT 1 FROM icp_historico_linha
    WHERE workspace_id = NEW.workspace_id AND historico_id = NEW.historico_id AND linha = NEW.linha
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER icp_historico_linha_referencias BEFORE INSERT ON icp_historico_linha
WHEN NOT EXISTS (
    SELECT 1 FROM icp_historico
    WHERE workspace_id = NEW.workspace_id AND historico_id = NEW.historico_id
)
BEGIN SELECT RAISE(ABORT, 'referencia_inexistente'); END;

CREATE TRIGGER icp_historico_linha_sem_update BEFORE UPDATE ON icp_historico_linha
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER icp_historico_proposta_sem_troca BEFORE INSERT ON icp_historico_proposta
WHEN EXISTS (
    SELECT 1 FROM icp_historico_proposta
    WHERE workspace_id = NEW.workspace_id AND historico_id = NEW.historico_id
        AND numero = NEW.numero
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER icp_historico_proposta_referencias BEFORE INSERT ON icp_historico_proposta
WHEN NOT EXISTS (
    SELECT 1 FROM icp_historico
    WHERE workspace_id = NEW.workspace_id AND historico_id = NEW.historico_id
)
BEGIN SELECT RAISE(ABORT, 'referencia_inexistente'); END;

CREATE TRIGGER icp_historico_proposta_sem_update BEFORE UPDATE ON icp_historico_proposta
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
