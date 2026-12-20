-- Execuções duráveis (#145, parte 1 da #34): estado de execução da InvestigationRun, WorkItem e RunEvent
-- (ADR 0010, linhas ProspectingRun a RunEvent; contrato em docs/engenharia/execucao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Não altera a 0001 nem a 0002 (arquivos intactos). A única tabela existente que muda de
-- forma é `investigation_run`, refeita abaixo porque a 0002 a criou com `origem` e `id_legado`
-- obrigatórios (só as execuções migradas os têm) e o SQLite não afrouxa `NOT NULL` no lugar.
-- `workspace_id` é a primeira coluna de toda tabela, de toda chave primária, única e estrangeira:
-- uma linha só aponta para linhas do mesmo Workspace.
-- Estado de execução e estado de qualificação são coisas separadas: nenhuma coluna de qualificação aqui.
-- `prospecting_run` não existe ainda (a #154 a cria); o `run_event` já aceita o tipo de execução dela.

-- InvestigationRun: a tabela da 0002 mais o estado de execução, o tipo de origem, o instante de
-- criação, o de término e o motivo do término. As linhas migradas (#140) viram `migrada` e
-- `concluida`, e `criada_em` recebe o `migrado_em`; nenhum campo existente se perde.
-- `iniciada_em` é o instante em que a execução saiu da fila pela primeira vez (nas migradas, o
-- carimbo da rodada legada). `terminada_em` fica nulo só enquanto a execução não terminou ou nas
-- migradas, cujo término o registro legado não traz. `motivo` é texto curto e só existe depois do
-- término; nunca carrega segredo nem conteúdo coletado.
CREATE TABLE investigation_run_nova (
    workspace_id TEXT NOT NULL,
    investigation_run_id TEXT NOT NULL CHECK (investigation_run_id <> ''),
    estado TEXT NOT NULL CHECK (estado IN (
        'na_fila', 'rodando', 'pausando', 'pausada', 'cancelando', 'cancelada', 'concluida', 'falhou'
    )),
    tipo_origem TEXT NOT NULL CHECK (tipo_origem IN ('avulsa', 'prospeccao', 'migrada')),
    prospecting_run_id TEXT CHECK (prospecting_run_id IS NULL OR prospecting_run_id <> ''),
    origem TEXT,
    id_legado TEXT,
    rodada_id TEXT CHECK (rodada_id IS NULL OR rodada_id <> ''),
    iniciada_em TEXT,
    versao_codigo TEXT,
    migrado_em TEXT,
    criada_em TEXT NOT NULL CHECK (criada_em <> ''),
    terminada_em TEXT CHECK (terminada_em IS NULL OR terminada_em <> ''),
    motivo TEXT CHECK (motivo IS NULL OR (motivo <> '' AND length(motivo) <= 500)),
    PRIMARY KEY (workspace_id, investigation_run_id),
    -- Só a execução migrada tem origem legada, e a tem inteira (origem e id juntos).
    CHECK ((tipo_origem = 'migrada') = (origem IS NOT NULL)),
    CHECK ((origem IS NULL) = (id_legado IS NULL)),
    CHECK ((tipo_origem = 'migrada') = (migrado_em IS NOT NULL)),
    -- Só a execução nascida de uma prospecção aponta para ela (sem chave estrangeira até a #154).
    CHECK ((tipo_origem = 'prospeccao') = (prospecting_run_id IS NOT NULL)),
    CHECK (tipo_origem <> 'migrada' OR estado = 'concluida'),
    CHECK (estado IN ('concluida', 'cancelada', 'falhou') OR (terminada_em IS NULL AND motivo IS NULL)),
    CHECK (estado NOT IN ('concluida', 'cancelada', 'falhou') OR terminada_em IS NOT NULL OR tipo_origem = 'migrada'),
    CHECK (estado <> 'falhou' OR motivo IS NOT NULL),
    FOREIGN KEY (workspace_id, origem, id_legado)
        REFERENCES migracao_lead (workspace_id, origem, id_legado)
);

INSERT INTO investigation_run_nova (
    workspace_id, investigation_run_id, estado, tipo_origem, prospecting_run_id, origem, id_legado,
    rodada_id, iniciada_em, versao_codigo, migrado_em, criada_em, terminada_em, motivo
)
SELECT
    workspace_id, investigation_run_id, 'concluida', 'migrada', NULL, origem, id_legado,
    rodada_id, iniciada_em, versao_codigo, migrado_em, migrado_em, NULL, NULL
FROM investigation_run;

DROP TABLE investigation_run;

ALTER TABLE investigation_run_nova RENAME TO investigation_run;

-- A chave de idempotência da migração (0002), igual. Execução sem origem legada tem `origem` nula,
-- e nulos não colidem no índice único.
CREATE UNIQUE INDEX investigation_run_chave
    ON investigation_run (workspace_id, origem, id_legado, COALESCE(rodada_id, ''));

-- A fila escolhe por estado e por ordem de criação.
CREATE INDEX investigation_run_estado ON investigation_run (workspace_id, estado, criada_em);

-- Máquina de estados do contrato (docs/engenharia/execucao.md; `raio_x.execucao.modelo.TRANSICOES`).
-- O banco recusa qualquer outro par, inclusive o de um estado para ele mesmo, e o estado terminal
-- não tem saída. O gatilho dispara em todo UPDATE que cite `estado`.
CREATE TRIGGER investigation_run_transicao BEFORE UPDATE OF estado ON investigation_run
BEGIN
    SELECT RAISE(ABORT, 'transicao_invalida') WHERE (OLD.estado || '>' || NEW.estado) NOT IN (
        'na_fila>rodando', 'na_fila>pausada', 'na_fila>cancelada',
        'rodando>pausando', 'rodando>cancelando', 'rodando>concluida', 'rodando>falhou',
        'pausando>pausada', 'pausando>cancelando', 'pausando>concluida', 'pausando>falhou',
        'pausada>na_fila', 'pausada>cancelada',
        'cancelando>cancelada'
    );
END;

-- A identidade e a origem da execução não mudam depois de criadas.
CREATE TRIGGER investigation_run_identidade_imutavel BEFORE UPDATE OF
    workspace_id, investigation_run_id, tipo_origem, prospecting_run_id, origem, id_legado,
    rodada_id, versao_codigo, migrado_em, criada_em
ON investigation_run
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- WorkItem (ADR 0010): unidade de trabalho de uma InvestigationRun. A idempotência é a tríade
-- ação, recurso e escopo dentro da execução: o mesmo trabalho pedido duas vezes é uma só linha.
-- Os estados do item são só o conjunto abaixo; as transições, o lease e as tentativas são da fila
-- (#146), que opera sobre estas colunas sem mudar a tabela. `dono` e `lease_expira_em` existem
-- juntos e só com o item em execução. `checkpoint` e `resultado_parcial` são JSON, com teto de 1 MiB.
-- Instantes são texto ISO 8601 em UTC, como no resto do banco.
CREATE TABLE work_item (
    workspace_id TEXT NOT NULL,
    work_item_id TEXT NOT NULL CHECK (work_item_id <> ''),
    investigation_run_id TEXT NOT NULL,
    acao TEXT NOT NULL CHECK (acao <> ''),
    recurso TEXT NOT NULL CHECK (recurso <> ''),
    escopo TEXT NOT NULL CHECK (escopo <> ''),
    estado TEXT NOT NULL CHECK (estado IN ('pendente', 'em_execucao', 'concluido', 'falhou', 'cancelado')),
    tentativas INTEGER NOT NULL CHECK (tentativas >= 0),
    limite_tentativas INTEGER NOT NULL CHECK (limite_tentativas >= 1),
    dono TEXT CHECK (dono IS NULL OR dono <> ''),
    lease_expira_em TEXT CHECK (lease_expira_em IS NULL OR lease_expira_em <> ''),
    checkpoint TEXT CHECK (checkpoint IS NULL OR (json_valid(checkpoint) AND length(checkpoint) <= 1048576)),
    resultado_parcial TEXT CHECK (
        resultado_parcial IS NULL OR (json_valid(resultado_parcial) AND length(resultado_parcial) <= 1048576)
    ),
    criado_em TEXT NOT NULL CHECK (criado_em <> ''),
    atualizado_em TEXT NOT NULL CHECK (atualizado_em <> ''),
    PRIMARY KEY (workspace_id, work_item_id),
    UNIQUE (workspace_id, investigation_run_id, acao, recurso, escopo),
    CHECK (tentativas <= limite_tentativas),
    CHECK ((dono IS NULL) = (lease_expira_em IS NULL)),
    CHECK ((estado = 'em_execucao') = (dono IS NOT NULL)),
    FOREIGN KEY (workspace_id, investigation_run_id)
        REFERENCES investigation_run (workspace_id, investigation_run_id)
);

CREATE INDEX work_item_execucao ON work_item (workspace_id, investigation_run_id, estado);

-- A fila procura os leases vencidos.
CREATE INDEX work_item_lease ON work_item (workspace_id, lease_expira_em) WHERE estado = 'em_execucao';

-- A chave de idempotência e a origem do item não mudam depois de criadas.
CREATE TRIGGER work_item_identidade_imutavel BEFORE UPDATE OF
    workspace_id, work_item_id, investigation_run_id, acao, recurso, escopo, limite_tentativas, criado_em
ON work_item
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- RunEvent (ADR 0010): evento de uma execução, só de acréscimo. `tipo_execucao` e `execucao_id`
-- formam o par que a ADR chama de `execucao`. A ordem é `(workspace_id, tipo_execucao, execucao_id,
-- sequencia)`, única; a sequência começa em 1 em cada execução e não tem buraco: o gatilho abaixo
-- só aceita a próxima. `carga` é um objeto JSON de até 64 KiB, sem segredo nem conteúdo coletado.
CREATE TABLE run_event (
    workspace_id TEXT NOT NULL,
    event_id TEXT NOT NULL CHECK (event_id <> ''),
    tipo_execucao TEXT NOT NULL CHECK (tipo_execucao IN ('prospecting_run', 'investigation_run')),
    execucao_id TEXT NOT NULL CHECK (execucao_id <> ''),
    sequencia INTEGER NOT NULL CHECK (sequencia >= 1),
    ts TEXT NOT NULL CHECK (ts <> ''),
    evento TEXT NOT NULL CHECK (evento <> '' AND length(evento) <= 100),
    carga TEXT NOT NULL CHECK (json_valid(carga) AND json_type(carga) = 'object' AND length(carga) <= 65536),
    PRIMARY KEY (workspace_id, event_id),
    UNIQUE (workspace_id, tipo_execucao, execucao_id, sequencia)
);

-- A execução é polimórfica (tipo e id): o gatilho faz o papel da chave estrangeira. Enquanto não
-- existe tabela de ProspectingRun (#154), um evento dessa execução não tem como ser conferido e é
-- recusado; a migração da #154 troca este gatilho.
CREATE TRIGGER run_event_execucao_existe BEFORE INSERT ON run_event
BEGIN
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM investigation_run
        WHERE NEW.tipo_execucao = 'investigation_run'
          AND workspace_id = NEW.workspace_id AND investigation_run_id = NEW.execucao_id
    );
END;

CREATE TRIGGER run_event_sequencia_seguinte BEFORE INSERT ON run_event
BEGIN
    SELECT RAISE(ABORT, 'sequencia_invalida') WHERE NEW.sequencia <> (
        SELECT COALESCE(MAX(sequencia), 0) + 1 FROM run_event
        WHERE workspace_id = NEW.workspace_id AND tipo_execucao = NEW.tipo_execucao
          AND execucao_id = NEW.execucao_id
    );
END;

CREATE TRIGGER run_event_imutavel_update BEFORE UPDATE ON run_event
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER run_event_imutavel_delete BEFORE DELETE ON run_event
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
