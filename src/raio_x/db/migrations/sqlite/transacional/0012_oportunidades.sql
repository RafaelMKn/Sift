-- Oportunidade, Fit, proposição e briefing gravados com histórico (#315, parte 3 da #44; contrato em
-- docs/engenharia/oportunidades.md e docs/engenharia/persistencia-sqlite.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA tabelas, índice e gatilhos; não toca em tabela nem em dado existente.
-- Nenhum valor de Claim, trecho ou contato é copiado: sinal e fato guardam `claim_id` e `marca`
-- (SHA-256 do campo e do valor), e a leitura busca o valor no Claim. Os textos daqui são os da
-- proposta e os que uma pessoa escreve ao editar o briefing.
-- A análise é escrita inteira numa transação e fecha com a linha de `oportunidade_vigencia`. Depois
-- disso nada nela muda, some ou se acrescenta, nem por `INSERT OR REPLACE` com
-- `recursive_triggers` desligado: os gatilhos são de INSERT, UPDATE e DELETE. As tabelas são
-- `WITHOUT ROWID`, então não há `rowid` por onde trocar uma linha.
-- Os gatilhos conferem também o que as chaves estrangeiras conferem, porque uma conexão externa
-- pode estar com `foreign_keys` desligado.
-- Oferta sem chave estrangeira: o Portfólio fica em arquivo e não preenche a tabela `oferta`.

-- Uma análise de um alvo para uma oferta. `chave_da_ia` é `sem_ia` ou um SHA-256: a mesma entrada
-- analisada sem e com IA são duas linhas. `conteudo_sha256` cobre a análise inteira.
CREATE TABLE oportunidade (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    oferta_id TEXT NOT NULL CHECK (oferta_id <> ''),
    oferta_sha256 TEXT NOT NULL CHECK (length(oferta_sha256) = 64 AND oferta_sha256 NOT GLOB '*[^0-9a-f]*'),
    chave_de_entrada TEXT NOT NULL CHECK (length(chave_de_entrada) = 64 AND chave_de_entrada NOT GLOB '*[^0-9a-f]*'),
    chave_da_ia TEXT NOT NULL CHECK (chave_da_ia = 'sem_ia' OR (length(chave_da_ia) = 64 AND chave_da_ia NOT GLOB '*[^0-9a-f]*')),
    versao_regras TEXT NOT NULL CHECK (versao_regras <> ''),
    estado TEXT NOT NULL CHECK (estado IN ('fundamentada', 'pendente', 'contraindicada')),
    motivos TEXT NOT NULL CHECK (json_valid(motivos) AND json_type(motivos) = 'array'),
    criada_em TEXT NOT NULL CHECK (criada_em <> ''),
    conteudo_sha256 TEXT NOT NULL CHECK (length(conteudo_sha256) = 64 AND conteudo_sha256 NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY (workspace_id, oportunidade_id),
    UNIQUE (workspace_id, alvo_tipo, alvo_id, oferta_id, chave_de_entrada, chave_da_ia)
) WITHOUT ROWID;

-- O Fit que a análise usou. `codigo` é o resultado do cálculo: o banco confere só a forma dele.
-- O `instr` existe porque `GLOB` e `length` param no caractere nulo.
CREATE TABLE oportunidade_fit (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    estado TEXT NOT NULL,
    nota INTEGER,
    chave_do_fit TEXT NOT NULL CHECK (length(chave_do_fit) = 64 AND chave_do_fit NOT GLOB '*[^0-9a-f]*'),
    codigo TEXT NOT NULL CHECK (length(codigo) <= 60 AND codigo GLOB '[a-z]*' AND codigo NOT GLOB '*[^a-z0-9_]*' AND instr(codigo, char(0)) = 0),
    PRIMARY KEY (workspace_id, oportunidade_id),
    CHECK (
        (estado = 'pontuado' AND nota IS NOT NULL AND nota IN (1, 3, 7, 10))
        OR (estado = 'proibido' AND nota IS NOT NULL AND nota = 0)
        OR (estado IN ('revisao', 'sem_dados') AND nota IS NULL)
    ),
    FOREIGN KEY (workspace_id, oportunidade_id) REFERENCES oportunidade (workspace_id, oportunidade_id)
) WITHOUT ROWID;

CREATE TABLE oportunidade_fit_evidencia (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (workspace_id, oportunidade_id, evidence_id),
    FOREIGN KEY (workspace_id, oportunidade_id) REFERENCES oportunidade (workspace_id, oportunidade_id),
    FOREIGN KEY (workspace_id, evidence_id) REFERENCES claim_evidence (workspace_id, evidence_id)
) WITHOUT ROWID;

-- O que veio de fora das regras (IA ou pessoa). Vazia, com o código, é o caso sem IA ou recusado.
CREATE TABLE oportunidade_proposicao (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    codigo TEXT NOT NULL CHECK (length(codigo) <= 60 AND codigo GLOB '[a-z]*' AND codigo NOT GLOB '*[^a-z0-9_]*' AND instr(codigo, char(0)) = 0),
    hipotese TEXT CHECK (hipotese IS NULL OR (hipotese <> '' AND length(hipotese) <= 20000)),
    pergunta TEXT CHECK (pergunta IS NULL OR (pergunta <> '' AND length(pergunta) <= 20000)),
    condicoes TEXT NOT NULL CHECK (json_valid(condicoes) AND json_type(condicoes) = 'array'),
    PRIMARY KEY (workspace_id, oportunidade_id),
    FOREIGN KEY (workspace_id, oportunidade_id) REFERENCES oportunidade (workspace_id, oportunidade_id)
) WITHOUT ROWID;

-- Cada Claim da entrada, em um só papel. A lacuna leva o motivo e não leva marca. `citado` diz se a
-- proposição citou o Claim.
CREATE TABLE oportunidade_claim (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    claim_id TEXT NOT NULL,
    papel TEXT NOT NULL CHECK (papel IN ('sinal', 'contraindicacao', 'lacuna')),
    marca TEXT CHECK (marca IS NULL OR (length(marca) = 64 AND marca NOT GLOB '*[^0-9a-f]*')),
    motivo TEXT CHECK (motivo IS NULL OR motivo IN (
        'estimado', 'desconhecido', 'conflitante', 'restrito', 'desatualizado', 'relato_de_terceiro', 'hipotese'
    )),
    citado INTEGER NOT NULL CHECK (citado IN (0, 1)),
    PRIMARY KEY (workspace_id, oportunidade_id, claim_id),
    CHECK ((papel = 'lacuna') = (marca IS NULL)),
    CHECK ((papel = 'lacuna') = (motivo IS NOT NULL)),
    FOREIGN KEY (workspace_id, oportunidade_id) REFERENCES oportunidade (workspace_id, oportunidade_id),
    FOREIGN KEY (workspace_id, claim_id) REFERENCES claim (workspace_id, claim_id)
) WITHOUT ROWID;

-- As evidências que sustentavam o Claim na análise.
CREATE TABLE oportunidade_claim_evidencia (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    claim_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (workspace_id, oportunidade_id, claim_id, evidence_id),
    FOREIGN KEY (workspace_id, oportunidade_id, claim_id)
        REFERENCES oportunidade_claim (workspace_id, oportunidade_id, claim_id),
    FOREIGN KEY (workspace_id, claim_id, evidence_id)
        REFERENCES claim_evidence_ref (workspace_id, claim_id, evidence_id)
) WITHOUT ROWID;

CREATE TABLE oportunidade_contraindicacao (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    posicao INTEGER NOT NULL CHECK (posicao >= 0),
    descricao TEXT NOT NULL CHECK (descricao <> '' AND length(descricao) <= 20000),
    PRIMARY KEY (workspace_id, oportunidade_id, posicao),
    FOREIGN KEY (workspace_id, oportunidade_id) REFERENCES oportunidade (workspace_id, oportunidade_id)
) WITHOUT ROWID;

CREATE TABLE oportunidade_contraindicacao_claim (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    posicao INTEGER NOT NULL,
    claim_id TEXT NOT NULL,
    PRIMARY KEY (workspace_id, oportunidade_id, posicao, claim_id),
    FOREIGN KEY (workspace_id, oportunidade_id, posicao)
        REFERENCES oportunidade_contraindicacao (workspace_id, oportunidade_id, posicao),
    FOREIGN KEY (workspace_id, oportunidade_id, claim_id)
        REFERENCES oportunidade_claim (workspace_id, oportunidade_id, claim_id)
) WITHOUT ROWID;

-- A ordem de gravação no Workspace: a análise vigente de um alvo e oferta é a de maior `sequencia`,
-- não a de data mais nova. Uma análise antiga que volta a valer ganha outra linha aqui.
CREATE TABLE oportunidade_vigencia (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    sequencia INTEGER NOT NULL CHECK (sequencia >= 1),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    em TEXT NOT NULL CHECK (em <> ''),
    PRIMARY KEY (workspace_id, sequencia),
    FOREIGN KEY (workspace_id, oportunidade_id) REFERENCES oportunidade (workspace_id, oportunidade_id)
) WITHOUT ROWID;

CREATE INDEX oportunidade_vigencia_analise ON oportunidade_vigencia (workspace_id, oportunidade_id);

-- Edições do briefing. A versão 1 é a que as regras montam da análise e não é gravada, então a
-- primeira edição é a 2 (como em `claim_revision`).
CREATE TABLE briefing_versao (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    versao INTEGER NOT NULL CHECK (versao >= 2),
    autor TEXT NOT NULL CHECK (autor <> '' AND length(autor) <= 200),
    motivo TEXT NOT NULL CHECK (motivo <> '' AND length(motivo) <= 2000),
    texto_da_pessoa TEXT NOT NULL CHECK (texto_da_pessoa <> '' AND length(texto_da_pessoa) <= 20000),
    em TEXT NOT NULL CHECK (em <> ''),
    conteudo_sha256 TEXT NOT NULL CHECK (length(conteudo_sha256) = 64 AND conteudo_sha256 NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY (workspace_id, oportunidade_id, versao),
    FOREIGN KEY (workspace_id, oportunidade_id) REFERENCES oportunidade (workspace_id, oportunidade_id)
) WITHOUT ROWID;

CREATE TRIGGER oportunidade_nova BEFORE INSERT ON oportunidade
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade
        WHERE workspace_id = NEW.workspace_id
          AND (oportunidade_id = NEW.oportunidade_id
               OR (alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id AND oferta_id = NEW.oferta_id
                   AND chave_de_entrada = NEW.chave_de_entrada AND chave_da_ia = NEW.chave_da_ia))
    );
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM company
        WHERE NEW.alvo_tipo = 'company' AND workspace_id = NEW.workspace_id AND company_id = NEW.alvo_id
        UNION ALL
        SELECT 1 FROM establishment
        WHERE NEW.alvo_tipo = 'establishment' AND workspace_id = NEW.workspace_id AND establishment_id = NEW.alvo_id
    );
END;

-- A vigência fecha a análise e entra sempre no fim.
CREATE TRIGGER oportunidade_vigencia_no_fim BEFORE INSERT ON oportunidade_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NEW.sequencia IS NOT (
        SELECT COALESCE(MAX(sequencia), 0) + 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade AS o
        JOIN oportunidade_fit AS f USING (workspace_id, oportunidade_id)
        JOIN oportunidade_proposicao AS p USING (workspace_id, oportunidade_id)
        WHERE o.workspace_id = NEW.workspace_id AND o.oportunidade_id = NEW.oportunidade_id
    );
END;

CREATE TRIGGER briefing_versao_no_fim BEFORE INSERT ON briefing_versao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NEW.versao IS NOT (
        SELECT COALESCE(MAX(versao), 1) + 1 FROM briefing_versao
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
END;

-- Partes da análise: só entram antes de ela fechar, e cada referência é do mesmo Workspace.
CREATE TRIGGER oportunidade_fit_so_na_abertura BEFORE INSERT ON oportunidade_fit
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
END;

CREATE TRIGGER oportunidade_fit_evidencia_so_na_abertura BEFORE INSERT ON oportunidade_fit_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade_fit AS f
        JOIN claim_evidence AS e USING (workspace_id)
        WHERE f.workspace_id = NEW.workspace_id AND f.oportunidade_id = NEW.oportunidade_id
          AND e.evidence_id = NEW.evidence_id
    );
END;

CREATE TRIGGER oportunidade_proposicao_so_na_abertura BEFORE INSERT ON oportunidade_proposicao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
END;

-- O Claim é do mesmo alvo da análise.
CREATE TRIGGER oportunidade_claim_so_na_abertura BEFORE INSERT ON oportunidade_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade AS o
        JOIN claim AS c USING (workspace_id, alvo_tipo, alvo_id)
        WHERE o.workspace_id = NEW.workspace_id AND o.oportunidade_id = NEW.oportunidade_id
          AND c.claim_id = NEW.claim_id
    );
END;

CREATE TRIGGER oportunidade_claim_evidencia_so_na_abertura BEFORE INSERT ON oportunidade_claim_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade_claim AS c
        JOIN claim_evidence_ref AS r USING (workspace_id, claim_id)
        WHERE c.workspace_id = NEW.workspace_id AND c.oportunidade_id = NEW.oportunidade_id
          AND c.claim_id = NEW.claim_id AND r.evidence_id = NEW.evidence_id AND r.relevancia = 'sustenta'
    );
END;

CREATE TRIGGER oportunidade_contraindicacao_so_na_abertura BEFORE INSERT ON oportunidade_contraindicacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
END;

CREATE TRIGGER oportunidade_contraindicacao_claim_so_na_abertura BEFORE INSERT ON oportunidade_contraindicacao_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade_contraindicacao AS d
        JOIN oportunidade_claim AS c USING (workspace_id, oportunidade_id)
        WHERE d.workspace_id = NEW.workspace_id AND d.oportunidade_id = NEW.oportunidade_id
          AND d.posicao = NEW.posicao AND c.claim_id = NEW.claim_id AND c.papel = 'contraindicacao'
    );
END;

-- Só de acréscimo: nenhuma linha muda nem se apaga.
CREATE TRIGGER oportunidade_imutavel_update BEFORE UPDATE ON oportunidade
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_imutavel_delete BEFORE DELETE ON oportunidade
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_fit_imutavel_update BEFORE UPDATE ON oportunidade_fit
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_fit_imutavel_delete BEFORE DELETE ON oportunidade_fit
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_fit_evidencia_imutavel_update BEFORE UPDATE ON oportunidade_fit_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_fit_evidencia_imutavel_delete BEFORE DELETE ON oportunidade_fit_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_proposicao_imutavel_update BEFORE UPDATE ON oportunidade_proposicao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_proposicao_imutavel_delete BEFORE DELETE ON oportunidade_proposicao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_claim_imutavel_update BEFORE UPDATE ON oportunidade_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_claim_imutavel_delete BEFORE DELETE ON oportunidade_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_claim_evidencia_imutavel_update BEFORE UPDATE ON oportunidade_claim_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_claim_evidencia_imutavel_delete BEFORE DELETE ON oportunidade_claim_evidencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_contraindicacao_imutavel_update BEFORE UPDATE ON oportunidade_contraindicacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_contraindicacao_imutavel_delete BEFORE DELETE ON oportunidade_contraindicacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_contraindicacao_claim_imutavel_update BEFORE UPDATE ON oportunidade_contraindicacao_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_contraindicacao_claim_imutavel_delete BEFORE DELETE ON oportunidade_contraindicacao_claim
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_vigencia_imutavel_update BEFORE UPDATE ON oportunidade_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER oportunidade_vigencia_imutavel_delete BEFORE DELETE ON oportunidade_vigencia
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER briefing_versao_imutavel_update BEFORE UPDATE ON briefing_versao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER briefing_versao_imutavel_delete BEFORE DELETE ON briefing_versao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
