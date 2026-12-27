-- Pesos versionados e ranking gravado com histórico (#433, parte B da #327; contrato em
-- docs/engenharia/ranking.md). Depende da 0013 e não depende da 0014.
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA tabelas e gatilhos; não toca em tabela nem em dado existente.
-- Nenhum valor de Claim, trecho ou contato é copiado: o item guarda números e ids, e cada id citado é
-- conferido como Claim ou Evidence do Workspace.
-- Um ranking é escrito inteiro numa transação: primeiro os itens, por último a linha de
-- `ranking_result`, que os fecha. Depois disso nada nele muda, some ou se acrescenta, nem por
-- `INSERT OR REPLACE` com `recursive_triggers` desligado. Os gatilhos conferem também o que as chaves
-- estrangeiras conferem, porque uma conexão externa pode estar com `foreign_keys` desligado.
-- Oferta sem chave estrangeira (o Portfólio fica em arquivo): ela vale se o Workspace tem
-- qualificação dela.

CREATE TABLE ranking_policy (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    policy_id TEXT NOT NULL CHECK (policy_id <> ''),
    versao INTEGER NOT NULL CHECK (typeof(versao) = 'integer' AND versao >= 1),
    fit INTEGER NOT NULL CHECK (typeof(fit) = 'integer' AND fit BETWEEN 0 AND 100),
    icp_opcional INTEGER NOT NULL CHECK (typeof(icp_opcional) = 'integer' AND icp_opcional BETWEEN 0 AND 100),
    forca_da_oportunidade INTEGER NOT NULL
        CHECK (typeof(forca_da_oportunidade) = 'integer' AND forca_da_oportunidade BETWEEN 0 AND 100),
    cobertura INTEGER NOT NULL CHECK (typeof(cobertura) = 'integer' AND cobertura BETWEEN 0 AND 100),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, policy_id, versao),
    CHECK (fit + icp_opcional + forca_da_oportunidade + cobertura = 100)
) WITHOUT ROWID;

-- A ativa no Workspace é a de maior `sequencia`. Voltar a uma versão antiga é outra linha.
CREATE TABLE ranking_policy_ativacao (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    sequencia INTEGER NOT NULL CHECK (typeof(sequencia) = 'integer' AND sequencia >= 1),
    policy_id TEXT NOT NULL,
    versao INTEGER NOT NULL,
    autor TEXT NOT NULL CHECK (autor <> '' AND length(autor) <= 200),
    em TEXT NOT NULL CHECK (em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, sequencia),
    FOREIGN KEY (workspace_id, policy_id, versao)
        REFERENCES ranking_policy (workspace_id, policy_id, versao)
) WITHOUT ROWID;

-- `chave_da_coorte` é o hash da oferta, dos pesos, das versões que qualificaram e dos itens.
CREATE TABLE ranking_result (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    ranking_id TEXT NOT NULL CHECK (ranking_id <> ''),
    oferta_id TEXT NOT NULL CHECK (oferta_id <> ''),
    chave_da_coorte TEXT NOT NULL CHECK (length(chave_da_coorte) = 64 AND chave_da_coorte NOT GLOB '*[^0-9a-f]*'),
    policy_id TEXT NOT NULL,
    versao INTEGER NOT NULL,
    icp_id TEXT NOT NULL,
    icp_versao INTEGER NOT NULL,
    icp_tem_opcional INTEGER NOT NULL CHECK (icp_tem_opcional IN (0, 1)),
    qualificacao_policy_id TEXT NOT NULL,
    qualificacao_policy_versao INTEGER NOT NULL,
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    conteudo_sha256 TEXT NOT NULL CHECK (length(conteudo_sha256) = 64 AND conteudo_sha256 NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY (workspace_id, ranking_id),
    UNIQUE (workspace_id, oferta_id, chave_da_coorte),
    FOREIGN KEY (workspace_id, policy_id, versao)
        REFERENCES ranking_policy (workspace_id, policy_id, versao),
    FOREIGN KEY (workspace_id, icp_id, icp_versao) REFERENCES icp (workspace_id, icp_id, versao),
    FOREIGN KEY (workspace_id, qualificacao_policy_id, qualificacao_policy_versao)
        REFERENCES qualification_policy (workspace_id, policy_id, versao)
) WITHOUT ROWID;

-- Incompleto não tem posição, pontos nem nota. Pontos e nota são decimais em texto canônico.
CREATE TABLE ranking_item (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    ranking_id TEXT NOT NULL CHECK (ranking_id <> ''),
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    qualification_id TEXT NOT NULL,
    posicao INTEGER CHECK (posicao IS NULL OR (typeof(posicao) = 'integer' AND posicao >= 1)),
    incompleto INTEGER NOT NULL CHECK (incompleto IN (0, 1)),
    pontos TEXT CHECK (
        pontos GLOB '*[0-9].[0-9][0-9][0-9][0-9]' AND pontos NOT GLOB '*[^0-9.]*'
        AND pontos NOT GLOB '*.*.*' AND pontos NOT GLOB '0[0-9]*'
    ),
    nota TEXT CHECK (
        nota GLOB '*[0-9].[0-9][0-9]' AND nota NOT GLOB '*[^0-9.]*'
        AND nota NOT GLOB '*.*.*' AND nota NOT GLOB '0[0-9]*'
    ),
    contribuicoes TEXT NOT NULL CHECK (
        json_valid(contribuicoes) AND json_type(contribuicoes) = 'array' AND length(contribuicoes) <= 65536
    ),
    PRIMARY KEY (workspace_id, ranking_id, alvo_tipo, alvo_id),
    UNIQUE (workspace_id, ranking_id, posicao),
    CHECK ((posicao IS NULL) = (incompleto = 1)),
    CHECK ((pontos IS NULL) = (incompleto = 1)),
    CHECK ((nota IS NULL) = (incompleto = 1)),
    FOREIGN KEY (workspace_id, ranking_id)
        REFERENCES ranking_result (workspace_id, ranking_id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (workspace_id, qualification_id) REFERENCES qualification (workspace_id, qualification_id)
) WITHOUT ROWID;

-- O ranking vigente de uma oferta é o de maior `sequencia`: uma coorte que volta a valer (pesos
-- antigos reativados, por exemplo) ganha outra linha aqui em vez de um resultado repetido.
CREATE TABLE ranking_vigencia (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    sequencia INTEGER NOT NULL CHECK (typeof(sequencia) = 'integer' AND sequencia >= 1),
    ranking_id TEXT NOT NULL,
    em TEXT NOT NULL CHECK (em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, sequencia),
    FOREIGN KEY (workspace_id, ranking_id) REFERENCES ranking_result (workspace_id, ranking_id)
) WITHOUT ROWID;

CREATE TRIGGER ranking_policy_nova BEFORE INSERT ON ranking_policy
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM ranking_policy
        WHERE workspace_id = NEW.workspace_id AND policy_id = NEW.policy_id AND versao = NEW.versao
    );
END;

CREATE TRIGGER ranking_policy_ativacao_no_fim BEFORE INSERT ON ranking_policy_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NEW.sequencia IS NOT (
        SELECT COALESCE(MAX(sequencia), 0) + 1 FROM ranking_policy_ativacao
        WHERE workspace_id = NEW.workspace_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM ranking_policy
        WHERE workspace_id = NEW.workspace_id AND policy_id = NEW.policy_id AND versao = NEW.versao
    );
END;

-- Item: só antes de o ranking fechar, com qualificação `actionable` do mesmo alvo no Workspace.
CREATE TRIGGER ranking_item_novo BEFORE INSERT ON ranking_item
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM ranking_result
        WHERE workspace_id = NEW.workspace_id AND ranking_id = NEW.ranking_id
    ) OR EXISTS (
        SELECT 1 FROM ranking_item
        WHERE workspace_id = NEW.workspace_id AND ranking_id = NEW.ranking_id
          AND ((alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id) OR posicao = NEW.posicao)
    );
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM company
        WHERE NEW.alvo_tipo = 'company' AND workspace_id = NEW.workspace_id AND company_id = NEW.alvo_id
        UNION ALL
        SELECT 1 FROM establishment
        WHERE NEW.alvo_tipo = 'establishment' AND workspace_id = NEW.workspace_id AND establishment_id = NEW.alvo_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM qualification
        WHERE workspace_id = NEW.workspace_id AND qualification_id = NEW.qualification_id
          AND alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id AND estado = 'actionable'
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE EXISTS (
        SELECT 1 FROM json_each(NEW.contribuicoes) AS c, json_each(c.value, '$.referencias') AS r
        WHERE NOT EXISTS (
            SELECT 1 FROM claim
            WHERE json_extract(r.value, '$[0]') = 'claim' AND workspace_id = NEW.workspace_id
              AND claim_id = json_extract(r.value, '$[1]')
        ) AND NOT EXISTS (
            SELECT 1 FROM claim_evidence
            WHERE json_extract(r.value, '$[0]') = 'evidence' AND workspace_id = NEW.workspace_id
              AND evidence_id = json_extract(r.value, '$[1]')
        )
    );
END;

-- Fecha o ranking: as versões existem, a oferta é do Workspace e cada item é dela, sob o mesmo ICP e
-- a mesma política de qualificação; as posições vão de 1 ao número de itens completos.
CREATE TRIGGER ranking_result_novo BEFORE INSERT ON ranking_result
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM ranking_result
        WHERE workspace_id = NEW.workspace_id
          AND (ranking_id = NEW.ranking_id
               OR (oferta_id = NEW.oferta_id AND chave_da_coorte = NEW.chave_da_coorte))
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM ranking_policy
        WHERE workspace_id = NEW.workspace_id AND policy_id = NEW.policy_id AND versao = NEW.versao
    ) OR NOT EXISTS (
        SELECT 1 FROM icp
        WHERE workspace_id = NEW.workspace_id AND icp_id = NEW.icp_id AND versao = NEW.icp_versao
    ) OR NOT EXISTS (
        SELECT 1 FROM qualification_policy
        WHERE workspace_id = NEW.workspace_id AND policy_id = NEW.qualificacao_policy_id
          AND versao = NEW.qualificacao_policy_versao
    ) OR NOT EXISTS (
        SELECT 1 FROM qualification
        WHERE workspace_id = NEW.workspace_id AND oferta_id = NEW.oferta_id
    ) OR EXISTS (
        SELECT 1 FROM ranking_item AS i
        JOIN qualification AS q USING (workspace_id, qualification_id)
        WHERE i.workspace_id = NEW.workspace_id AND i.ranking_id = NEW.ranking_id
          AND (q.oferta_id <> NEW.oferta_id
               OR q.icp_id <> NEW.icp_id OR q.icp_versao <> NEW.icp_versao
               OR q.policy_id <> NEW.qualificacao_policy_id
               OR q.policy_versao <> NEW.qualificacao_policy_versao)
    );
    SELECT RAISE(ABORT, 'posicoes_incoerentes') WHERE (
        SELECT COALESCE(MAX(posicao), 0) <> COUNT(posicao) FROM ranking_item
        WHERE workspace_id = NEW.workspace_id AND ranking_id = NEW.ranking_id
    );
END;

CREATE TRIGGER ranking_vigencia_no_fim BEFORE INSERT ON ranking_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NEW.sequencia IS NOT (
        SELECT COALESCE(MAX(sequencia), 0) + 1 FROM ranking_vigencia
        WHERE workspace_id = NEW.workspace_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM ranking_result
        WHERE workspace_id = NEW.workspace_id AND ranking_id = NEW.ranking_id
    );
END;

-- Só de acréscimo: nenhuma linha muda nem se apaga.
CREATE TRIGGER ranking_policy_imutavel_update BEFORE UPDATE ON ranking_policy
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_policy_imutavel_delete BEFORE DELETE ON ranking_policy
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_policy_ativacao_imutavel_update BEFORE UPDATE ON ranking_policy_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_policy_ativacao_imutavel_delete BEFORE DELETE ON ranking_policy_ativacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_result_imutavel_update BEFORE UPDATE ON ranking_result
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_result_imutavel_delete BEFORE DELETE ON ranking_result
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_item_imutavel_update BEFORE UPDATE ON ranking_item
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_item_imutavel_delete BEFORE DELETE ON ranking_item
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_vigencia_imutavel_update BEFORE UPDATE ON ranking_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER ranking_vigencia_imutavel_delete BEFORE DELETE ON ranking_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
