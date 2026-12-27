-- Listas, entrada e saída, entregas e bloqueios de contato (#320, parte 2 da #48; contrato em
-- docs/engenharia/listas.md e docs/engenharia/persistencia-sqlite.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA tabelas, índice e gatilhos; não toca em tabela nem em dado existente.
-- O valor de um contato só existe em `contact_block`. Lista, entrada, saída e entrega guardam
-- referências e códigos.
-- Nada se apaga nem muda, fora desfazer um bloqueio, que só preenche quem desfez e quando. As tabelas
-- são `WITHOUT ROWID`, e os gatilhos de INSERT recusam a chave repetida para que `INSERT OR REPLACE`
-- não troque a linha com `recursive_triggers` desligado. Eles conferem também o alvo e as
-- referências, porque uma conexão externa pode estar com `foreign_keys` desligado.
-- Instantes são texto ISO 8601 em UTC, na forma de `datetime.isoformat()`.

CREATE TABLE lead_list (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    list_id TEXT NOT NULL CHECK (list_id <> ''),
    oferta_id TEXT NOT NULL CHECK (oferta_id <> ''),
    nome TEXT NOT NULL CHECK (nome <> '' AND length(nome) <= 200),
    criada_em TEXT NOT NULL CHECK (criada_em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, list_id)
) WITHOUT ROWID;

-- O vínculo não diz se o Lead está na lista: isso é o último evento dele.
CREATE TABLE list_membership (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    membership_id TEXT NOT NULL CHECK (membership_id <> ''),
    list_id TEXT NOT NULL,
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    oferta_id TEXT NOT NULL,
    escopo TEXT NOT NULL CHECK (escopo <> '' AND length(escopo) <= 200),
    PRIMARY KEY (workspace_id, membership_id),
    UNIQUE (workspace_id, list_id, alvo_tipo, alvo_id, escopo),
    FOREIGN KEY (workspace_id, list_id) REFERENCES lead_list (workspace_id, list_id)
) WITHOUT ROWID;

CREATE TABLE list_membership_evento (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    membership_id TEXT NOT NULL,
    sequencia INTEGER NOT NULL CHECK (typeof(sequencia) = 'integer' AND sequencia >= 1),
    presente INTEGER NOT NULL CHECK (presente IN (0, 1)),
    motivo TEXT NOT NULL,
    em TEXT NOT NULL CHECK (em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, membership_id, sequencia),
    CHECK (
        (presente = 1 AND motivo IN ('selecao', 'resultado_congelado', 'inclusao_manual'))
        OR (presente = 0 AND motivo IN ('retirada_manual', 'correcao'))
    ),
    FOREIGN KEY (workspace_id, membership_id) REFERENCES list_membership (workspace_id, membership_id)
) WITHOUT ROWID;

-- Uma entrega por alvo, oferta e escopo: fica a primeira.
CREATE TABLE delivery_history (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    oferta_id TEXT NOT NULL CHECK (oferta_id <> ''),
    escopo TEXT NOT NULL CHECK (escopo <> '' AND length(escopo) <= 200),
    entregue_em TEXT NOT NULL CHECK (entregue_em GLOB '????-??-??T??:??:??*+00:00'),
    PRIMARY KEY (workspace_id, alvo_tipo, alvo_id, oferta_id, escopo)
) WITHOUT ROWID;

-- `valor` é o id da Company ou da Establishment, ou o contato já normalizado.
CREATE TABLE contact_block (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    bloqueio_id TEXT NOT NULL CHECK (bloqueio_id <> ''),
    tipo TEXT NOT NULL CHECK (tipo IN ('company', 'establishment', 'dominio', 'telefone', 'email')),
    valor TEXT NOT NULL CHECK (valor <> ''),
    motivo TEXT NOT NULL CHECK (
        motivo IN ('pedido_do_contato', 'reclamacao', 'exigencia_legal', 'contato_errado', 'decisao_do_operador') -- bloqueio
    ),
    criado_em TEXT NOT NULL CHECK (criado_em GLOB '????-??-??T??:??:??*+00:00'),
    criado_por TEXT NOT NULL CHECK (criado_por <> '' AND length(criado_por) <= 200),
    desfeito_em TEXT CHECK (desfeito_em IS NULL OR (desfeito_em GLOB '????-??-??T??:??:??*+00:00' AND desfeito_em >= criado_em)),
    desfeito_por TEXT CHECK (desfeito_por IS NULL OR (desfeito_por <> '' AND length(desfeito_por) <= 200)),
    PRIMARY KEY (workspace_id, bloqueio_id),
    CHECK ((desfeito_em IS NULL) = (desfeito_por IS NULL))
) WITHOUT ROWID;

CREATE UNIQUE INDEX contact_block_ativo ON contact_block (workspace_id, tipo, valor)
    WHERE desfeito_em IS NULL;

CREATE TRIGGER lead_list_nova BEFORE INSERT ON lead_list
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM lead_list WHERE workspace_id = NEW.workspace_id AND list_id = NEW.list_id
    );
END;

CREATE TRIGGER list_membership_novo BEFORE INSERT ON list_membership
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM list_membership
        WHERE workspace_id = NEW.workspace_id
          AND (membership_id = NEW.membership_id
               OR (list_id = NEW.list_id AND alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id
                   AND escopo = NEW.escopo))
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM lead_list
        WHERE workspace_id = NEW.workspace_id AND list_id = NEW.list_id AND oferta_id = NEW.oferta_id
    );
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM company
        WHERE NEW.alvo_tipo = 'company' AND workspace_id = NEW.workspace_id AND company_id = NEW.alvo_id
        UNION ALL
        SELECT 1 FROM establishment
        WHERE NEW.alvo_tipo = 'establishment' AND workspace_id = NEW.workspace_id AND establishment_id = NEW.alvo_id
    );
END;

CREATE TRIGGER list_membership_evento_no_fim BEFORE INSERT ON list_membership_evento
BEGIN
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM list_membership
        WHERE workspace_id = NEW.workspace_id AND membership_id = NEW.membership_id
    );
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NEW.sequencia IS NOT (
        SELECT COALESCE(MAX(sequencia), 0) + 1 FROM list_membership_evento
        WHERE workspace_id = NEW.workspace_id AND membership_id = NEW.membership_id
    );
END;

CREATE TRIGGER delivery_history_nova BEFORE INSERT ON delivery_history
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM delivery_history
        WHERE workspace_id = NEW.workspace_id AND alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id
          AND oferta_id = NEW.oferta_id AND escopo = NEW.escopo
    );
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM company
        WHERE NEW.alvo_tipo = 'company' AND workspace_id = NEW.workspace_id AND company_id = NEW.alvo_id
        UNION ALL
        SELECT 1 FROM establishment
        WHERE NEW.alvo_tipo = 'establishment' AND workspace_id = NEW.workspace_id AND establishment_id = NEW.alvo_id
    );
END;

CREATE TRIGGER contact_block_novo BEFORE INSERT ON contact_block
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM contact_block
        WHERE workspace_id = NEW.workspace_id AND bloqueio_id = NEW.bloqueio_id
    ) OR EXISTS (
        SELECT 1 FROM contact_block
        WHERE NEW.desfeito_em IS NULL AND workspace_id = NEW.workspace_id AND tipo = NEW.tipo
          AND valor = NEW.valor AND desfeito_em IS NULL
    );
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE
        (NEW.tipo = 'company' AND NOT EXISTS (
            SELECT 1 FROM company WHERE workspace_id = NEW.workspace_id AND company_id = NEW.valor
        ))
        OR (NEW.tipo = 'establishment' AND NOT EXISTS (
            SELECT 1 FROM establishment
            WHERE workspace_id = NEW.workspace_id AND establishment_id = NEW.valor
        ));
END;

-- A única mudança aceita: desfazer um bloqueio ativo, sem mexer em mais nada.
CREATE TRIGGER contact_block_so_desfaz BEFORE UPDATE ON contact_block
WHEN NOT (
    OLD.desfeito_em IS NULL AND NEW.desfeito_em IS NOT NULL AND NEW.desfeito_por IS NOT NULL
    AND NEW.workspace_id IS OLD.workspace_id AND NEW.bloqueio_id IS OLD.bloqueio_id
    AND NEW.tipo IS OLD.tipo AND NEW.valor IS OLD.valor AND NEW.motivo IS OLD.motivo
    AND NEW.criado_em IS OLD.criado_em AND NEW.criado_por IS OLD.criado_por
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER contact_block_imutavel_delete BEFORE DELETE ON contact_block
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER lead_list_imutavel_update BEFORE UPDATE ON lead_list
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER lead_list_imutavel_delete BEFORE DELETE ON lead_list
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER list_membership_imutavel_update BEFORE UPDATE ON list_membership
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER list_membership_imutavel_delete BEFORE DELETE ON list_membership
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER list_membership_evento_imutavel_update BEFORE UPDATE ON list_membership_evento
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER list_membership_evento_imutavel_delete BEFORE DELETE ON list_membership_evento
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER delivery_history_imutavel_update BEFORE UPDATE ON delivery_history
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER delivery_history_imutavel_delete BEFORE DELETE ON delivery_history
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
