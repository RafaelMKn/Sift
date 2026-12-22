-- Claims, evidências, vínculos e revisões persistidos (#217, parte 2 da #41): Claim, Evidence,
-- EvidenceRef e Revisao da ADR 0010, no contrato de `raio_x.evidencias` (docs/engenharia/evidencias.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA: cria quatro tabelas, índices e gatilhos novos. Não altera a 0001 a
-- 0005 (arquivos intactos), não refaz nenhuma tabela, não toca em dado existente e não cria
-- índice em tabela antiga.
-- `workspace_id` é a primeira coluna de toda tabela, de toda chave primária e de toda chave
-- estrangeira: uma linha só aponta para linhas do mesmo Workspace.
-- Tudo só se acrescenta: nenhuma linha muda nem se apaga (gatilhos `registro_imutavel`). A revisão
-- de um Claim é uma linha nova (a versão 1 é o próprio Claim), e o Claim, o Snapshot e a
-- FieldObservation nunca são alterados por ela.
-- O estado do Claim (observado, estimado, desconhecido, conflitante, restrito, desatualizado) NÃO é
-- coluna: é derivado das evidências, do relógio e do prazo de frescor a cada leitura
-- (`raio_x.evidencias.estado`), então gravá-lo o deixaria velho. Os domínios fechados que o contrato
-- grava (natureza, dimensão, tipo, relevância e método) têm `CHECK`, e um teste os compara com os enums.
-- A tabela `evidence` da 0002 é a da migração do Beta (trecho obrigatório, sem hash nem restrição de
-- fonte) e continua como está: a Evidence do contrato de `evidencias`, que pode não guardar o trecho
-- (fonte restrita), fica em `claim_evidence`.

-- Claim: afirmação sobre um alvo. O valor original nunca muda; as correções são `claim_revision`.
-- O alvo é polimórfico (tipo e id) e a existência da Company ou da Establishment é de quem liga
-- `empresas` a `evidencias` (docs/engenharia/evidencias.md, "Fora desta parte"): sem gatilho aqui.
CREATE TABLE claim (
    workspace_id TEXT NOT NULL,
    claim_id TEXT NOT NULL CHECK (claim_id <> ''),
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    campo TEXT NOT NULL CHECK (campo <> '' AND length(campo) <= 200),
    valor TEXT NOT NULL CHECK (valor <> '' AND length(valor) <= 2000),
    dimensao TEXT NOT NULL CHECK (dimensao IN ('comercial', 'cs', 'suporte', 'risco')),
    natureza TEXT NOT NULL CHECK (natureza IN ('fato', 'relato_de_terceiro', 'hipotese')),
    criado_em TEXT NOT NULL CHECK (criado_em <> ''),
    PRIMARY KEY (workspace_id, claim_id)
);

-- "Claims do alvo, na ordem de criação" (`listar_claims_do_alvo`): Workspace, alvo e campo.
CREATE INDEX claim_alvo ON claim (workspace_id, alvo_tipo, alvo_id, campo);

-- Evidence: trecho literal de um Snapshot. Numa fonte restrita (`restrita = 1`) o trecho NÃO é
-- guardado: ficam a referência (`snapshot_id`, `observation_id`) e o hash (`trecho_sha256`). O banco
-- é a última barreira: `restrita = 1` com trecho é recusado pelo `CHECK` (L-103). `coletada_em` é a
-- data do Snapshot. A observação, quando existe, é do mesmo Snapshot (gatilho abaixo).
CREATE TABLE claim_evidence (
    workspace_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL CHECK (evidence_id <> ''),
    snapshot_id TEXT NOT NULL,
    observation_id TEXT,
    url_origem TEXT NOT NULL CHECK (url_origem <> '' AND length(url_origem) <= 2048),
    coletada_em TEXT NOT NULL CHECK (coletada_em <> ''),
    tipo TEXT NOT NULL CHECK (tipo IN ('observado', 'estimado')),
    trecho TEXT CHECK (trecho IS NULL OR (trecho <> '' AND length(trecho) <= 4000)),
    trecho_sha256 TEXT NOT NULL CHECK (length(trecho_sha256) = 64 AND trecho_sha256 NOT GLOB '*[^0-9a-f]*'),
    restrita INTEGER NOT NULL CHECK (restrita IN (0, 1)),
    criado_em TEXT NOT NULL CHECK (criado_em <> ''),
    PRIMARY KEY (workspace_id, evidence_id),
    CHECK ((restrita = 1 AND trecho IS NULL) OR (restrita = 0 AND trecho IS NOT NULL)),
    FOREIGN KEY (workspace_id, snapshot_id) REFERENCES snapshot (workspace_id, snapshot_id),
    FOREIGN KEY (workspace_id, observation_id) REFERENCES field_observation (workspace_id, observation_id)
);

CREATE INDEX claim_evidence_snapshot ON claim_evidence (workspace_id, snapshot_id);

-- EvidenceRef: ligação de muitos para muitos entre Claim e Evidence, com a decisão de relevância
-- gravada uma vez. `valor_sha256` é o hash do valor normalizado e serve para comparar valores sem
-- guardá-los. Numa Evidence de fonte restrita o vínculo guarda SÓ o hash: `valor_evidenciado` é NULL
-- (o gatilho `claim_evidence_ref_fonte_restrita` recusa o contrário), como o `trecho` da Evidence (L-103).
CREATE TABLE claim_evidence_ref (
    workspace_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    relevancia TEXT NOT NULL CHECK (relevancia IN ('sustenta', 'nao_sustenta', 'inconclusivo')),
    metodo TEXT NOT NULL CHECK (metodo IN ('campo', 'valor_no_trecho', 'validador_semantico', 'nenhum')),
    valor_evidenciado TEXT CHECK (valor_evidenciado IS NULL OR valor_evidenciado <> ''),
    valor_sha256 TEXT CHECK (valor_sha256 IS NULL OR (length(valor_sha256) = 64 AND valor_sha256 NOT GLOB '*[^0-9a-f]*')),
    criado_em TEXT NOT NULL CHECK (criado_em <> ''),
    PRIMARY KEY (workspace_id, claim_id, evidence_id),
    CHECK (valor_evidenciado IS NULL OR valor_sha256 IS NOT NULL),
    FOREIGN KEY (workspace_id, claim_id) REFERENCES claim (workspace_id, claim_id),
    FOREIGN KEY (workspace_id, evidence_id) REFERENCES claim_evidence (workspace_id, evidence_id)
);

-- "Em que Claims esta Evidence é usada" (a chave primária cobre o caminho Claim -> Evidence).
CREATE INDEX claim_evidence_ref_evidencia ON claim_evidence_ref (workspace_id, evidence_id);

-- Revisao: correção humana do valor de um Claim, só de acréscimo. A chave é a versão (a 1 é o
-- Claim original, então a primeira revisão é a 2): de duas gravações da mesma versão, o banco
-- confirma uma e a outra devolve "já existia" (L-105).
CREATE TABLE claim_revision (
    workspace_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    versao INTEGER NOT NULL CHECK (versao >= 2),
    revisor TEXT NOT NULL CHECK (revisor <> '' AND length(revisor) <= 200),
    motivo TEXT NOT NULL CHECK (motivo <> '' AND length(motivo) <= 2000),
    valor_corrigido TEXT NOT NULL CHECK (valor_corrigido <> '' AND length(valor_corrigido) <= 2000),
    revisado_em TEXT NOT NULL CHECK (revisado_em <> ''),
    PRIMARY KEY (workspace_id, claim_id, versao),
    FOREIGN KEY (workspace_id, claim_id) REFERENCES claim (workspace_id, claim_id)
);

-- A FieldObservation de uma Evidence é do Snapshot dela, no mesmo Workspace. A chave estrangeira só
-- confere que a observação existe; o gatilho confere o Snapshot (sem alterar a tabela antiga).
CREATE TRIGGER claim_evidence_observacao_do_snapshot BEFORE INSERT ON claim_evidence
WHEN NEW.observation_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM field_observation
        WHERE workspace_id = NEW.workspace_id
          AND observation_id = NEW.observation_id
          AND snapshot_id = NEW.snapshot_id
    );
END;

-- Fonte restrita sem payload derivado: o vínculo de uma Evidence restrita não guarda o valor.
CREATE TRIGGER claim_evidence_ref_fonte_restrita BEFORE INSERT ON claim_evidence_ref
WHEN NEW.valor_evidenciado IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'fonte_restrita') WHERE EXISTS (
        SELECT 1 FROM claim_evidence
        WHERE workspace_id = NEW.workspace_id AND evidence_id = NEW.evidence_id AND restrita = 1
    );
END;

-- Só de acréscimo: nenhuma das quatro tabelas muda nem apaga linha.
CREATE TRIGGER claim_imutavel_update BEFORE UPDATE ON claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER claim_imutavel_delete BEFORE DELETE ON claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER claim_evidence_imutavel_update BEFORE UPDATE ON claim_evidence
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER claim_evidence_imutavel_delete BEFORE DELETE ON claim_evidence
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER claim_evidence_ref_imutavel_update BEFORE UPDATE ON claim_evidence_ref
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER claim_evidence_ref_imutavel_delete BEFORE DELETE ON claim_evidence_ref
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER claim_revision_imutavel_update BEFORE UPDATE ON claim_revision
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER claim_revision_imutavel_delete BEFORE DELETE ON claim_revision
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
