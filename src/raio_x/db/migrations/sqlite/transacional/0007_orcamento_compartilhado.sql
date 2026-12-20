-- Orçamento compartilhado da orquestração (#215, parte 3a da #39): o `BudgetLedger` persistido, que
-- vários processos usam ao mesmo tempo sobre o mesmo arquivo (contrato em docs/engenharia/orquestracao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA: cria tabelas, índices e gatilhos novos. Não altera a 0001 a 0006
-- (arquivos intactos), não refaz nenhuma tabela e não toca em dado existente.
-- `workspace_id` é a primeira coluna de toda tabela, de toda chave primária, única e estrangeira, e
-- `orcamento_id` vem logo depois: uma linha só aponta para linhas do mesmo Workspace e do mesmo orçamento.
-- As quatro dimensões são as de `raio_x.orquestracao.Dimensoes` (ações, ms, bytes e tokens), sempre
-- inteiros maiores ou iguais a 0. Nenhuma coluna guarda recurso, URL ou conteúdo coletado.

-- O orçamento: os limites (imutáveis), o total confirmado e o contador de admissões. O contador só
-- cresce: dá o número de cada reserva (nunca reaproveitado) e a ordem usada pelo rodízio entre donos.
CREATE TABLE orcamento (
    workspace_id TEXT NOT NULL,
    orcamento_id TEXT NOT NULL CHECK (orcamento_id <> '' AND length(orcamento_id) <= 200),
    limite_acoes INTEGER NOT NULL CHECK (limite_acoes >= 0),
    limite_ms INTEGER NOT NULL CHECK (limite_ms >= 0),
    limite_bytes INTEGER NOT NULL CHECK (limite_bytes >= 0),
    limite_tokens INTEGER NOT NULL CHECK (limite_tokens >= 0),
    confirmado_acoes INTEGER NOT NULL DEFAULT 0 CHECK (confirmado_acoes >= 0),
    confirmado_ms INTEGER NOT NULL DEFAULT 0 CHECK (confirmado_ms >= 0),
    confirmado_bytes INTEGER NOT NULL DEFAULT 0 CHECK (confirmado_bytes >= 0),
    confirmado_tokens INTEGER NOT NULL DEFAULT 0 CHECK (confirmado_tokens >= 0),
    admissoes INTEGER NOT NULL DEFAULT 0 CHECK (admissoes >= 0),
    criado_em TEXT NOT NULL CHECK (criado_em <> ''),
    PRIMARY KEY (workspace_id, orcamento_id)
);

-- Reserva em aberto: o direito de gastar até a estimativa. `reserva_id` é o número da admissão. Antes
-- do vínculo, a reserva vale até `expira_em`; vinculada, vale enquanto o lease do WorkItem vale (o
-- item `em_execucao`, com o mesmo `dono_do_lease` e a mesma `tentativa`). O adaptador apaga, sob a
-- trava de escrita, a reserva que deixou de valer antes de somar o que está reservado.
CREATE TABLE orcamento_reserva (
    workspace_id TEXT NOT NULL,
    orcamento_id TEXT NOT NULL,
    reserva_id INTEGER NOT NULL CHECK (reserva_id >= 1),
    dono TEXT NOT NULL CHECK (dono <> '' AND length(dono) <= 200),
    estimativa_acoes INTEGER NOT NULL CHECK (estimativa_acoes >= 0),
    estimativa_ms INTEGER NOT NULL CHECK (estimativa_ms >= 0),
    estimativa_bytes INTEGER NOT NULL CHECK (estimativa_bytes >= 0),
    estimativa_tokens INTEGER NOT NULL CHECK (estimativa_tokens >= 0),
    expira_em TEXT NOT NULL CHECK (expira_em <> ''),
    work_item_id TEXT CHECK (work_item_id IS NULL OR work_item_id <> ''),
    dono_do_lease TEXT CHECK (dono_do_lease IS NULL OR dono_do_lease <> ''),
    tentativa INTEGER CHECK (tentativa IS NULL OR tentativa >= 1),
    criada_em TEXT NOT NULL CHECK (criada_em <> ''),
    PRIMARY KEY (workspace_id, orcamento_id, reserva_id),
    -- O vínculo ao lease é inteiro ou não existe.
    CHECK ((work_item_id IS NULL) = (dono_do_lease IS NULL)),
    CHECK ((work_item_id IS NULL) = (tentativa IS NULL)),
    FOREIGN KEY (workspace_id, orcamento_id) REFERENCES orcamento (workspace_id, orcamento_id),
    FOREIGN KEY (workspace_id, work_item_id) REFERENCES work_item (workspace_id, work_item_id)
);

-- Um lease tem no máximo uma reserva.
CREATE UNIQUE INDEX orcamento_reserva_item
    ON orcamento_reserva (workspace_id, orcamento_id, work_item_id)
    WHERE work_item_id IS NOT NULL;

-- Gasto confirmado, um por admissão. O mesmo WorkItem só é cobrado uma vez (reprocesso não cobra de
-- novo). Só de acréscimo.
CREATE TABLE orcamento_gasto (
    workspace_id TEXT NOT NULL,
    orcamento_id TEXT NOT NULL,
    reserva_id INTEGER NOT NULL CHECK (reserva_id >= 1),
    dono TEXT NOT NULL CHECK (dono <> '' AND length(dono) <= 200),
    work_item_id TEXT CHECK (work_item_id IS NULL OR work_item_id <> ''),
    gasto_acoes INTEGER NOT NULL CHECK (gasto_acoes >= 0),
    gasto_ms INTEGER NOT NULL CHECK (gasto_ms >= 0),
    gasto_bytes INTEGER NOT NULL CHECK (gasto_bytes >= 0),
    gasto_tokens INTEGER NOT NULL CHECK (gasto_tokens >= 0),
    confirmado_em TEXT NOT NULL CHECK (confirmado_em <> ''),
    PRIMARY KEY (workspace_id, orcamento_id, reserva_id),
    FOREIGN KEY (workspace_id, orcamento_id) REFERENCES orcamento (workspace_id, orcamento_id),
    FOREIGN KEY (workspace_id, work_item_id) REFERENCES work_item (workspace_id, work_item_id)
);

CREATE UNIQUE INDEX orcamento_gasto_item
    ON orcamento_gasto (workspace_id, orcamento_id, work_item_id)
    WHERE work_item_id IS NOT NULL;

-- Gasto acima do reservado numa dimensão. Fecha a admissão do orçamento inteiro (para todos os
-- processos que o usam). Só de acréscimo.
CREATE TABLE orcamento_violacao (
    workspace_id TEXT NOT NULL,
    orcamento_id TEXT NOT NULL,
    reserva_id INTEGER NOT NULL CHECK (reserva_id >= 1),
    dimensao TEXT NOT NULL CHECK (dimensao IN ('acoes', 'ms', 'bytes', 'tokens')),
    reservado INTEGER NOT NULL CHECK (reservado >= 0),
    gasto INTEGER NOT NULL CHECK (gasto > reservado),
    registrada_em TEXT NOT NULL CHECK (registrada_em <> ''),
    PRIMARY KEY (workspace_id, orcamento_id, reserva_id, dimensao),
    FOREIGN KEY (workspace_id, orcamento_id, reserva_id)
        REFERENCES orcamento_gasto (workspace_id, orcamento_id, reserva_id)
);

-- Vez de cada dono (a InvestigationRun) no rodízio: `base` é o número da última admissão dele, ou o
-- contador no instante em que ele começou a pedir; a demanda vale até `ate` e é renovada a cada pedido.
CREATE TABLE orcamento_vez (
    workspace_id TEXT NOT NULL,
    orcamento_id TEXT NOT NULL,
    dono TEXT NOT NULL CHECK (dono <> '' AND length(dono) <= 200),
    base INTEGER NOT NULL CHECK (base >= 0),
    ate TEXT NOT NULL CHECK (ate <> ''),
    PRIMARY KEY (workspace_id, orcamento_id, dono),
    FOREIGN KEY (workspace_id, orcamento_id) REFERENCES orcamento (workspace_id, orcamento_id)
);

-- Última barreira: uma reserva nova só entra se o confirmado, as reservas em aberto e ela cabem no
-- limite, em cada dimensão. O adaptador já apagou as reservas que deixaram de valer.
CREATE TRIGGER orcamento_reserva_cabe BEFORE INSERT ON orcamento_reserva
BEGIN
    SELECT RAISE(ABORT, 'orcamento_excedido')
    FROM orcamento AS o
    WHERE o.workspace_id = NEW.workspace_id AND o.orcamento_id = NEW.orcamento_id AND (
        o.confirmado_acoes + NEW.estimativa_acoes + (SELECT COALESCE(SUM(r.estimativa_acoes), 0)
            FROM orcamento_reserva AS r
            WHERE r.workspace_id = NEW.workspace_id AND r.orcamento_id = NEW.orcamento_id)
            > o.limite_acoes
        OR o.confirmado_ms + NEW.estimativa_ms + (SELECT COALESCE(SUM(r.estimativa_ms), 0)
            FROM orcamento_reserva AS r
            WHERE r.workspace_id = NEW.workspace_id AND r.orcamento_id = NEW.orcamento_id)
            > o.limite_ms
        OR o.confirmado_bytes + NEW.estimativa_bytes + (SELECT COALESCE(SUM(r.estimativa_bytes), 0)
            FROM orcamento_reserva AS r
            WHERE r.workspace_id = NEW.workspace_id AND r.orcamento_id = NEW.orcamento_id)
            > o.limite_bytes
        OR o.confirmado_tokens + NEW.estimativa_tokens + (SELECT COALESCE(SUM(r.estimativa_tokens), 0)
            FROM orcamento_reserva AS r
            WHERE r.workspace_id = NEW.workspace_id AND r.orcamento_id = NEW.orcamento_id)
            > o.limite_tokens
    );
END;

-- O vínculo ao lease só aponta para um item da execução dona da reserva.
CREATE TRIGGER orcamento_reserva_item_do_dono BEFORE UPDATE OF work_item_id ON orcamento_reserva
WHEN NEW.work_item_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'vinculo_incoerente') WHERE NOT EXISTS (
        SELECT 1 FROM work_item
        WHERE workspace_id = NEW.workspace_id AND work_item_id = NEW.work_item_id
          AND investigation_run_id = NEW.dono
    );
END;

CREATE TRIGGER orcamento_limites_imutaveis BEFORE UPDATE OF
    workspace_id, orcamento_id, limite_acoes, limite_ms, limite_bytes, limite_tokens, criado_em
ON orcamento
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER orcamento_gasto_imutavel_update BEFORE UPDATE ON orcamento_gasto
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER orcamento_gasto_imutavel_delete BEFORE DELETE ON orcamento_gasto
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER orcamento_violacao_imutavel_update BEFORE UPDATE ON orcamento_violacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER orcamento_violacao_imutavel_delete BEFORE DELETE ON orcamento_violacao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
