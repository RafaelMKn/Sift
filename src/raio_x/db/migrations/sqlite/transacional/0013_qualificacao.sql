-- ICP, política, qualificação e gates gravados com histórico (#319, parte 2 da #46; contrato em
-- docs/engenharia/qualificacao.md e docs/engenharia/persistencia-sqlite.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA tabelas, índices e gatilhos; não toca em tabela nem em dado existente.
-- Nenhum valor de Claim, trecho ou contato é copiado: o gate guarda um código e referências, e cada
-- referência é um id que existe no Workspace e uma `marca` SHA-256.
-- Uma qualificação é escrita inteira numa transação: primeiro os oito GateResult e as referências
-- deles, por último a linha de `qualification`, que os fecha. O gatilho dela confere os gates, então
-- não existe linha `actionable` sem os oito `passou`. Depois disso nada nela muda, some ou se
-- acrescenta, nem por `INSERT OR REPLACE` com `recursive_triggers` desligado.
-- As tabelas são `WITHOUT ROWID`, então não há `rowid` por onde trocar uma linha.
-- Os gatilhos conferem também o que as chaves estrangeiras conferem, porque uma conexão externa
-- pode estar com `foreign_keys` desligado.
-- Oferta sem chave estrangeira: o Portfólio fica em arquivo e não preenche a tabela `oferta`.
-- Instantes são texto ISO 8601 em UTC, na forma de `datetime.isoformat()`; nela, a ordem do texto é a
-- do tempo.

-- Cliente ideal. Mudar é criar outra versão. Os critérios são listas JSON de textos, sem repetição
-- entre as três (gatilho `icp_novo`).
CREATE TABLE icp (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    icp_id TEXT NOT NULL CHECK (icp_id <> ''),
    versao INTEGER NOT NULL CHECK (typeof(versao) = 'integer' AND versao >= 1),
    obrigatorios TEXT NOT NULL CHECK (
        json_valid(obrigatorios) AND json_type(obrigatorios) = 'array'
        AND json_array_length(obrigatorios) >= 1 AND length(obrigatorios) <= 65536
    ),
    impeditivos TEXT NOT NULL CHECK (
        json_valid(impeditivos) AND json_type(impeditivos) = 'array' AND length(impeditivos) <= 65536
    ),
    opcionais TEXT NOT NULL CHECK (
        json_valid(opcionais) AND json_type(opcionais) = 'array' AND length(opcionais) <= 65536
    ),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, icp_id, versao)
) WITHOUT ROWID;

-- Os gates são sempre os oito; o que a política versiona é o limiar. O 0 liberaria o Fit proibido.
CREATE TABLE qualification_policy (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    policy_id TEXT NOT NULL CHECK (policy_id <> ''),
    versao INTEGER NOT NULL CHECK (typeof(versao) = 'integer' AND versao >= 1),
    limiar_de_fit INTEGER NOT NULL CHECK (limiar_de_fit IN (1, 3, 7, 10)),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, policy_id, versao)
) WITHOUT ROWID;

-- Quem pôs cada versão em uso, e quando. A ativa no Workspace é a de maior `sequencia`, não a de data
-- mais nova. Voltar a uma versão antiga é outra linha.
CREATE TABLE icp_ativacao (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    sequencia INTEGER NOT NULL CHECK (typeof(sequencia) = 'integer' AND sequencia >= 1),
    icp_id TEXT NOT NULL,
    versao INTEGER NOT NULL,
    autor TEXT NOT NULL CHECK (autor <> '' AND length(autor) <= 200),
    em TEXT NOT NULL CHECK (em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, sequencia),
    FOREIGN KEY (workspace_id, icp_id, versao) REFERENCES icp (workspace_id, icp_id, versao)
) WITHOUT ROWID;

CREATE TABLE qualification_policy_ativacao (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    sequencia INTEGER NOT NULL CHECK (typeof(sequencia) = 'integer' AND sequencia >= 1),
    policy_id TEXT NOT NULL,
    versao INTEGER NOT NULL,
    autor TEXT NOT NULL CHECK (autor <> '' AND length(autor) <= 200),
    em TEXT NOT NULL CHECK (em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, sequencia),
    FOREIGN KEY (workspace_id, policy_id, versao)
        REFERENCES qualification_policy (workspace_id, policy_id, versao)
) WITHOUT ROWID;

-- Veredito de um alvo para uma oferta sob um ICP e uma política. `chave_da_entrada` é o hash de tudo
-- o que entrou na decisão, inclusive a validade: com evidência nova há linha nova, e a mesma entrada
-- não duplica. `estado` é o da gravação; `stale` depende do relógio e do que mudou depois, é
-- calculado na leitura e não entra aqui. `conteudo_sha256` cobre a qualificação inteira.
CREATE TABLE qualification (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    qualification_id TEXT NOT NULL CHECK (qualification_id <> ''),
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    oferta_id TEXT NOT NULL CHECK (oferta_id <> ''),
    icp_id TEXT NOT NULL,
    icp_versao INTEGER NOT NULL,
    policy_id TEXT NOT NULL,
    policy_versao INTEGER NOT NULL,
    chave_da_entrada TEXT NOT NULL CHECK (length(chave_da_entrada) = 64 AND chave_da_entrada NOT GLOB '*[^0-9a-f]*'),
    estado TEXT NOT NULL CHECK (estado IN ('actionable', 'pending', 'ineligible', 'blocked')),
    criada_em TEXT NOT NULL CHECK (criada_em GLOB '????-??-??T??:??:??*+00:00'),
    valida_ate TEXT NOT NULL CHECK (valida_ate GLOB '????-??-??T??:??:??*+00:00'),
    conteudo_sha256 TEXT NOT NULL CHECK (length(conteudo_sha256) = 64 AND conteudo_sha256 NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY (workspace_id, qualification_id),
    UNIQUE (workspace_id, alvo_tipo, alvo_id, oferta_id, policy_id, policy_versao, chave_da_entrada),
    CHECK (valida_ate >= criada_em),
    FOREIGN KEY (workspace_id, icp_id, icp_versao) REFERENCES icp (workspace_id, icp_id, versao),
    FOREIGN KEY (workspace_id, policy_id, policy_versao)
        REFERENCES qualification_policy (workspace_id, policy_id, versao)
) WITHOUT ROWID;

-- O banco confere a forma do `codigo` e os dois pares que decidem se o Lead sai; a lista completa é
-- das regras e pode crescer sem migração. A chave estrangeira é conferida no fim da transação porque
-- os gates entram antes da qualificação.
CREATE TABLE gate_result (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    gate_result_id TEXT NOT NULL CHECK (gate_result_id <> ''),
    qualification_id TEXT NOT NULL CHECK (qualification_id <> ''),
    gate TEXT NOT NULL CHECK (gate IN (
        'identidade', 'cadastro_ativo', 'icp', 'fit', 'oportunidade', 'contato', 'abordagem', 'bloqueios'
    )),
    resultado TEXT NOT NULL CHECK (resultado IN ('passou', 'falhou', 'desconhecido', 'bloqueado')),
    codigo TEXT NOT NULL CHECK (length(codigo) <= 60 AND codigo GLOB '[a-z]*' AND codigo NOT GLOB '*[^a-z_]*'),
    PRIMARY KEY (workspace_id, gate_result_id),
    UNIQUE (workspace_id, qualification_id, gate),
    CHECK ((resultado = 'passou') = (codigo = 'atendido')),
    CHECK ((resultado = 'bloqueado') = (codigo = 'bloqueado')),
    FOREIGN KEY (workspace_id, qualification_id)
        REFERENCES qualification (workspace_id, qualification_id) DEFERRABLE INITIALLY DEFERRED
) WITHOUT ROWID;

-- O que sustenta cada gate. `marca` é a versão do registro citado, escolhida por quem chama, e só entra
-- como SHA-256: o valor lido não cabe na coluna.
CREATE TABLE gate_result_claim (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    gate_result_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    marca TEXT NOT NULL CHECK (length(marca) = 64 AND marca NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY (workspace_id, gate_result_id, claim_id),
    FOREIGN KEY (workspace_id, gate_result_id) REFERENCES gate_result (workspace_id, gate_result_id),
    FOREIGN KEY (workspace_id, claim_id) REFERENCES claim (workspace_id, claim_id)
) WITHOUT ROWID;

CREATE TABLE gate_result_evidencia (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    gate_result_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    marca TEXT NOT NULL CHECK (length(marca) = 64 AND marca NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY (workspace_id, gate_result_id, evidence_id),
    FOREIGN KEY (workspace_id, gate_result_id) REFERENCES gate_result (workspace_id, gate_result_id),
    FOREIGN KEY (workspace_id, evidence_id) REFERENCES claim_evidence (workspace_id, evidence_id)
) WITHOUT ROWID;

-- A ordem de gravação no Workspace: a qualificação vigente de um alvo e oferta é a de maior
-- `sequencia`. Uma qualificação antiga que volta a valer ganha outra linha aqui.
CREATE TABLE qualification_vigencia (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    sequencia INTEGER NOT NULL CHECK (typeof(sequencia) = 'integer' AND sequencia >= 1),
    qualification_id TEXT NOT NULL,
    em TEXT NOT NULL CHECK (em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, sequencia),
    FOREIGN KEY (workspace_id, qualification_id) REFERENCES qualification (workspace_id, qualification_id)
) WITHOUT ROWID;

CREATE INDEX qualification_vigencia_qualificacao ON qualification_vigencia (workspace_id, qualification_id);

-- As execuções que chegaram a cada qualificação. Duas prospecções com a mesma entrada usam a mesma
-- linha de `qualification` e têm um vínculo cada uma: é por ele que cada meta conta a unidade.
CREATE TABLE qualification_execucao (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    investigation_run_id TEXT NOT NULL,
    qualification_id TEXT NOT NULL,
    em TEXT NOT NULL CHECK (em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, investigation_run_id, qualification_id),
    FOREIGN KEY (workspace_id, investigation_run_id)
        REFERENCES investigation_run (workspace_id, investigation_run_id),
    FOREIGN KEY (workspace_id, qualification_id) REFERENCES qualification (workspace_id, qualification_id)
) WITHOUT ROWID;

CREATE TRIGGER icp_novo BEFORE INSERT ON icp
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM icp
        WHERE workspace_id = NEW.workspace_id AND icp_id = NEW.icp_id AND versao = NEW.versao
    );
    SELECT RAISE(ABORT, 'criterio_invalido') WHERE EXISTS (
        SELECT 1 FROM (
            SELECT value, type FROM json_each(NEW.obrigatorios)
            UNION ALL SELECT value, type FROM json_each(NEW.impeditivos)
            UNION ALL SELECT value, type FROM json_each(NEW.opcionais)
        )
        GROUP BY value
        HAVING COUNT(*) > 1 OR MAX(type <> 'text') OR trim(value) = ''
    );
END;

CREATE TRIGGER qualification_policy_nova BEFORE INSERT ON qualification_policy
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM qualification_policy
        WHERE workspace_id = NEW.workspace_id AND policy_id = NEW.policy_id AND versao = NEW.versao
    );
END;

CREATE TRIGGER icp_ativacao_no_fim BEFORE INSERT ON icp_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NEW.sequencia IS NOT (
        SELECT COALESCE(MAX(sequencia), 0) + 1 FROM icp_ativacao WHERE workspace_id = NEW.workspace_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM icp
        WHERE workspace_id = NEW.workspace_id AND icp_id = NEW.icp_id AND versao = NEW.versao
    );
END;

CREATE TRIGGER qualification_policy_ativacao_no_fim BEFORE INSERT ON qualification_policy_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NEW.sequencia IS NOT (
        SELECT COALESCE(MAX(sequencia), 0) + 1 FROM qualification_policy_ativacao
        WHERE workspace_id = NEW.workspace_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM qualification_policy
        WHERE workspace_id = NEW.workspace_id AND policy_id = NEW.policy_id AND versao = NEW.versao
    );
END;

-- Gates e referências só entram antes de a qualificação fechar.
CREATE TRIGGER gate_result_so_na_abertura BEFORE INSERT ON gate_result
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM qualification
        WHERE workspace_id = NEW.workspace_id AND qualification_id = NEW.qualification_id
    ) OR EXISTS (
        SELECT 1 FROM gate_result
        WHERE workspace_id = NEW.workspace_id
          AND (gate_result_id = NEW.gate_result_id
               OR (qualification_id = NEW.qualification_id AND gate = NEW.gate))
    );
END;

CREATE TRIGGER gate_result_claim_so_na_abertura BEFORE INSERT ON gate_result_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM gate_result AS g
        JOIN qualification AS q USING (workspace_id, qualification_id)
        WHERE g.workspace_id = NEW.workspace_id AND g.gate_result_id = NEW.gate_result_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM gate_result AS g
        JOIN claim AS c USING (workspace_id)
        WHERE g.workspace_id = NEW.workspace_id AND g.gate_result_id = NEW.gate_result_id
          AND c.claim_id = NEW.claim_id
    );
END;

CREATE TRIGGER gate_result_evidencia_so_na_abertura BEFORE INSERT ON gate_result_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM gate_result AS g
        JOIN qualification AS q USING (workspace_id, qualification_id)
        WHERE g.workspace_id = NEW.workspace_id AND g.gate_result_id = NEW.gate_result_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM gate_result AS g
        JOIN claim_evidence AS e USING (workspace_id)
        WHERE g.workspace_id = NEW.workspace_id AND g.gate_result_id = NEW.gate_result_id
          AND e.evidence_id = NEW.evidence_id
    );
END;

-- Fecha a qualificação: os oito gates existem, o estado é o que eles dão, quem passou cita alguma
-- referência (menos `bloqueios`) e cada Claim citado é do mesmo alvo.
CREATE TRIGGER qualification_nova BEFORE INSERT ON qualification
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM qualification
        WHERE workspace_id = NEW.workspace_id
          AND (qualification_id = NEW.qualification_id
               OR (alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id AND oferta_id = NEW.oferta_id
                   AND policy_id = NEW.policy_id AND policy_versao = NEW.policy_versao
                   AND chave_da_entrada = NEW.chave_da_entrada))
    );
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM company
        WHERE NEW.alvo_tipo = 'company' AND workspace_id = NEW.workspace_id AND company_id = NEW.alvo_id
        UNION ALL
        SELECT 1 FROM establishment
        WHERE NEW.alvo_tipo = 'establishment' AND workspace_id = NEW.workspace_id AND establishment_id = NEW.alvo_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM icp
        WHERE workspace_id = NEW.workspace_id AND icp_id = NEW.icp_id AND versao = NEW.icp_versao
    ) OR NOT EXISTS (
        SELECT 1 FROM qualification_policy
        WHERE workspace_id = NEW.workspace_id AND policy_id = NEW.policy_id AND versao = NEW.policy_versao
    );
    SELECT RAISE(ABORT, 'gates_incoerentes') WHERE NEW.estado IS NOT (
        SELECT CASE
            WHEN COUNT(*) <> 8 THEN NULL
            WHEN SUM(resultado = 'bloqueado') > 0 THEN 'blocked'
            WHEN SUM(resultado = 'falhou') > 0 THEN 'ineligible'
            WHEN SUM(resultado = 'desconhecido') > 0 THEN 'pending'
            WHEN SUM(resultado = 'passou') = 8 THEN 'actionable'
        END
        FROM gate_result
        WHERE workspace_id = NEW.workspace_id AND qualification_id = NEW.qualification_id
    );
    SELECT RAISE(ABORT, 'gates_incoerentes') WHERE EXISTS (
        SELECT 1 FROM gate_result AS g
        WHERE g.workspace_id = NEW.workspace_id AND g.qualification_id = NEW.qualification_id
          AND g.resultado = 'passou' AND g.gate <> 'bloqueios'
          AND NOT EXISTS (
              SELECT 1 FROM gate_result_claim
              WHERE workspace_id = g.workspace_id AND gate_result_id = g.gate_result_id
          )
          AND NOT EXISTS (
              SELECT 1 FROM gate_result_evidencia
              WHERE workspace_id = g.workspace_id AND gate_result_id = g.gate_result_id
          )
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE EXISTS (
        SELECT 1 FROM gate_result AS g
        JOIN gate_result_claim AS r USING (workspace_id, gate_result_id)
        JOIN claim AS c USING (workspace_id, claim_id)
        WHERE g.workspace_id = NEW.workspace_id AND g.qualification_id = NEW.qualification_id
          AND (c.alvo_tipo <> NEW.alvo_tipo OR c.alvo_id <> NEW.alvo_id)
    );
END;

CREATE TRIGGER qualification_vigencia_no_fim BEFORE INSERT ON qualification_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NEW.sequencia IS NOT (
        SELECT COALESCE(MAX(sequencia), 0) + 1 FROM qualification_vigencia
        WHERE workspace_id = NEW.workspace_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM qualification
        WHERE workspace_id = NEW.workspace_id AND qualification_id = NEW.qualification_id
    );
END;

CREATE TRIGGER qualification_execucao_nova BEFORE INSERT ON qualification_execucao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM qualification_execucao
        WHERE workspace_id = NEW.workspace_id AND investigation_run_id = NEW.investigation_run_id
          AND qualification_id = NEW.qualification_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM qualification
        WHERE workspace_id = NEW.workspace_id AND qualification_id = NEW.qualification_id
    ) OR NOT EXISTS (
        SELECT 1 FROM investigation_run
        WHERE workspace_id = NEW.workspace_id AND investigation_run_id = NEW.investigation_run_id
    );
END;

-- Só de acréscimo: nenhuma linha muda nem se apaga.
CREATE TRIGGER icp_imutavel_update BEFORE UPDATE ON icp
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER icp_imutavel_delete BEFORE DELETE ON icp
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_policy_imutavel_update BEFORE UPDATE ON qualification_policy
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_policy_imutavel_delete BEFORE DELETE ON qualification_policy
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER icp_ativacao_imutavel_update BEFORE UPDATE ON icp_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER icp_ativacao_imutavel_delete BEFORE DELETE ON icp_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_policy_ativacao_imutavel_update BEFORE UPDATE ON qualification_policy_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_policy_ativacao_imutavel_delete BEFORE DELETE ON qualification_policy_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_imutavel_update BEFORE UPDATE ON qualification
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_imutavel_delete BEFORE DELETE ON qualification
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER gate_result_imutavel_update BEFORE UPDATE ON gate_result
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER gate_result_imutavel_delete BEFORE DELETE ON gate_result
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER gate_result_claim_imutavel_update BEFORE UPDATE ON gate_result_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER gate_result_claim_imutavel_delete BEFORE DELETE ON gate_result_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER gate_result_evidencia_imutavel_update BEFORE UPDATE ON gate_result_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER gate_result_evidencia_imutavel_delete BEFORE DELETE ON gate_result_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_vigencia_imutavel_update BEFORE UPDATE ON qualification_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_vigencia_imutavel_delete BEFORE DELETE ON qualification_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_execucao_imutavel_update BEFORE UPDATE ON qualification_execucao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER qualification_execucao_imutavel_delete BEFORE DELETE ON qualification_execucao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
