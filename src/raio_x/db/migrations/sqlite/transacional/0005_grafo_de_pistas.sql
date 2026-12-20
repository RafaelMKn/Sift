-- Grafo de pistas persistido (#152, parte 3 da #37): nós e arestas com evidência e origem por aresta,
-- a ligação de cada Action aprovada ao WorkItem dela e o registro das pistas descartadas e negadas
-- (ADR 0010, linhas InvestigationRun e WorkItem; contrato em docs/engenharia/grafo-de-pistas.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA: cria tabelas, índices e gatilhos novos. Não altera a 0001 a
-- 0004 (arquivos intactos), não refaz nenhuma tabela e não toca em dado existente.
-- `workspace_id` é a primeira coluna de toda tabela, de toda chave primária, única e estrangeira, e
-- `investigation_run_id` vem logo depois: o grafo é da InvestigationRun, e uma linha só aponta para
-- linhas do mesmo Workspace e da mesma execução.
-- O grafo é só de acréscimo: nenhuma linha muda nem se apaga (repetir a gravação é no-op). Nenhuma
-- coluna de qualificação (estado de execução não é estado de qualificação) e nenhuma coluna guarda
-- conteúdo de página: só o recurso (domínio, URL canônica, perfil ou CNPJ), a relação, a origem e a
-- referência opaca da Evidência.

-- Nó do grafo: um recurso ligado ao alvo da investigação. A chave é o próprio recurso (tipo e valor
-- canônicos de `raio_x.pistas.Node`): o mesmo recurso numa execução é um só nó. `tipo` repete
-- `raio_x.pistas.TIPOS_DE_NO` (um teste confere). O CNPJ guarda os 14 dígitos, sem pontuação.
CREATE TABLE grafo_no (
    workspace_id TEXT NOT NULL,
    investigation_run_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('dominio', 'url_canonica', 'perfil_plataforma', 'cnpj')),
    valor TEXT NOT NULL CHECK (valor <> '' AND length(valor) <= 2048),
    criado_em TEXT NOT NULL CHECK (criado_em <> ''),
    PRIMARY KEY (workspace_id, investigation_run_id, tipo, valor),
    CHECK (tipo <> 'cnpj' OR (length(valor) = 14 AND valor NOT GLOB '*[^0-9]*')),
    FOREIGN KEY (workspace_id, investigation_run_id)
        REFERENCES investigation_run (workspace_id, investigation_run_id)
);

-- Aresta do grafo (`raio_x.pistas.Edge`): relação entre dois nós, SEMPRE com origem (adaptador, fonte
-- e recurso consultado) e evidência (referência opaca). A chave é a aresta inteira: duas fontes que
-- afirmam a mesma relação são duas arestas (cada uma com a sua origem e a sua evidência), e repetir
-- a mesma aresta é no-op. `relacao` repete `raio_x.pistas.Relacao` (um teste confere). `identidades`
-- é o array JSON canônico (ordenado) dos alvos que o nó `para` resolve; `[]` não afirma nenhum.
-- `evidence_id` é referência opaca a `evidence (workspace_id, evidence_id)`, sem chave estrangeira:
-- quem coleta a Evidência (conector, #186 em diante) ainda não a persiste antes do grafo. A consulta
-- que uma chave estrangeira faria está em docs/engenharia/grafo-de-pistas.md.
CREATE TABLE grafo_aresta (
    workspace_id TEXT NOT NULL,
    investigation_run_id TEXT NOT NULL,
    relacao TEXT NOT NULL CHECK (relacao IN ('declara', 'links_to', 'corroborates', 'conflicts')),
    de_tipo TEXT NOT NULL,
    de_valor TEXT NOT NULL,
    para_tipo TEXT NOT NULL,
    para_valor TEXT NOT NULL,
    origem_adaptador TEXT NOT NULL CHECK (
        length(origem_adaptador) BETWEEN 1 AND 64 AND origem_adaptador GLOB '[a-z]*'
        AND origem_adaptador NOT GLOB '*[^a-z0-9_]*'
    ),
    origem_fonte TEXT NOT NULL CHECK (origem_fonte <> '' AND length(origem_fonte) <= 200),
    origem_recurso_tipo TEXT NOT NULL,
    origem_recurso_valor TEXT NOT NULL,
    evidence_id TEXT NOT NULL CHECK (evidence_id <> '' AND length(evidence_id) <= 200),
    escopo TEXT NOT NULL CHECK (
        length(escopo) BETWEEN 1 AND 64 AND escopo GLOB '[a-z]*' AND escopo NOT GLOB '*[^a-z0-9_]*'
    ),
    identidades TEXT NOT NULL CHECK (
        json_valid(identidades) AND json_type(identidades) = 'array' AND length(identidades) <= 4096
    ),
    criada_em TEXT NOT NULL CHECK (criada_em <> ''),
    PRIMARY KEY (
        workspace_id, investigation_run_id, relacao, de_tipo, de_valor, para_tipo, para_valor,
        origem_adaptador, origem_fonte, origem_recurso_tipo, origem_recurso_valor, evidence_id,
        escopo, identidades
    ),
    CHECK (NOT (de_tipo = para_tipo AND de_valor = para_valor)),
    FOREIGN KEY (workspace_id, investigation_run_id, de_tipo, de_valor)
        REFERENCES grafo_no (workspace_id, investigation_run_id, tipo, valor),
    FOREIGN KEY (workspace_id, investigation_run_id, para_tipo, para_valor)
        REFERENCES grafo_no (workspace_id, investigation_run_id, tipo, valor),
    FOREIGN KEY (workspace_id, investigation_run_id, origem_recurso_tipo, origem_recurso_valor)
        REFERENCES grafo_no (workspace_id, investigation_run_id, tipo, valor)
);

-- As arestas que chegam a um nó (a consulta "quem aponta para este recurso").
CREATE INDEX grafo_aresta_para ON grafo_aresta (workspace_id, investigation_run_id, para_tipo, para_valor);

-- Action aprovada (`raio_x.pistas.Action`) ligada ao WorkItem dela. A chave é a tríade de
-- idempotência da ADR 0010 (`acao`, recurso, `escopo`), a mesma de `work_item`: a Action aprovada
-- duas vezes é uma só linha e um só WorkItem. `adaptador` é o que o roteador escolheu (o WorkItem não
-- o guarda, e quem retoma a execução precisa dele). O recurso do WorkItem é `tipo:valor` do nó.
CREATE TABLE grafo_acao (
    workspace_id TEXT NOT NULL,
    investigation_run_id TEXT NOT NULL,
    acao TEXT NOT NULL CHECK (
        length(acao) BETWEEN 1 AND 64 AND acao GLOB '[a-z]*' AND acao NOT GLOB '*[^a-z0-9_]*'
    ),
    recurso_tipo TEXT NOT NULL,
    recurso_valor TEXT NOT NULL,
    escopo TEXT NOT NULL CHECK (
        length(escopo) BETWEEN 1 AND 64 AND escopo GLOB '[a-z]*' AND escopo NOT GLOB '*[^a-z0-9_]*'
    ),
    adaptador TEXT NOT NULL CHECK (
        length(adaptador) BETWEEN 1 AND 64 AND adaptador GLOB '[a-z]*' AND adaptador NOT GLOB '*[^a-z0-9_]*'
    ),
    work_item_id TEXT NOT NULL CHECK (work_item_id <> ''),
    criada_em TEXT NOT NULL CHECK (criada_em <> ''),
    PRIMARY KEY (workspace_id, investigation_run_id, acao, recurso_tipo, recurso_valor, escopo),
    UNIQUE (workspace_id, work_item_id),
    FOREIGN KEY (workspace_id, investigation_run_id, recurso_tipo, recurso_valor)
        REFERENCES grafo_no (workspace_id, investigation_run_id, tipo, valor),
    FOREIGN KEY (workspace_id, work_item_id)
        REFERENCES work_item (workspace_id, work_item_id)
);

-- O WorkItem ligado tem de ser o desta execução, desta ação, deste recurso e deste escopo: a chave
-- estrangeira sozinha ligaria a Action a qualquer item do mesmo Workspace.
CREATE TRIGGER grafo_acao_item_coerente BEFORE INSERT ON grafo_acao
BEGIN
    SELECT RAISE(ABORT, 'vinculo_incoerente') WHERE NOT EXISTS (
        SELECT 1 FROM work_item
        WHERE workspace_id = NEW.workspace_id AND work_item_id = NEW.work_item_id
          AND investigation_run_id = NEW.investigation_run_id AND acao = NEW.acao
          AND recurso = NEW.recurso_tipo || ':' || NEW.recurso_valor AND escopo = NEW.escopo
    );
END;

-- Pista que o roteador descartou ou que a política negou, uma linha por decisão distinta. Só código e
-- hash: `codigo` é o motivo do descarte (`raio_x.pistas.Motivo`) ou o código da negação
-- (`MotivoNegacao`), sempre `[a-z0-9_]` (vocabulário fechado, nunca texto livre), e `recurso_sha256`
-- é o SHA-256 de `tipo:valor` do recurso. Nunca o recurso, a URL, o motivo em texto livre nem
-- conteúdo de página. É a chave que faz o RunEvent da decisão sair uma única vez.
CREATE TABLE grafo_descarte (
    workspace_id TEXT NOT NULL,
    investigation_run_id TEXT NOT NULL,
    decisao TEXT NOT NULL CHECK (decisao IN ('descartada', 'negada')),
    codigo TEXT NOT NULL CHECK (
        length(codigo) BETWEEN 1 AND 100 AND codigo GLOB '[a-z]*' AND codigo NOT GLOB '*[^a-z0-9_]*'
    ),
    recurso_tipo TEXT NOT NULL CHECK (recurso_tipo IN ('dominio', 'url_canonica', 'perfil_plataforma', 'cnpj')),
    recurso_sha256 TEXT NOT NULL CHECK (length(recurso_sha256) = 64 AND recurso_sha256 NOT GLOB '*[^0-9a-f]*'),
    criado_em TEXT NOT NULL CHECK (criado_em <> ''),
    PRIMARY KEY (workspace_id, investigation_run_id, decisao, codigo, recurso_tipo, recurso_sha256),
    FOREIGN KEY (workspace_id, investigation_run_id)
        REFERENCES investigation_run (workspace_id, investigation_run_id)
);

-- O grafo só se acrescenta: nada muda nem se apaga depois de gravado.
CREATE TRIGGER grafo_no_imutavel_update BEFORE UPDATE ON grafo_no
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER grafo_no_imutavel_delete BEFORE DELETE ON grafo_no
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER grafo_aresta_imutavel_update BEFORE UPDATE ON grafo_aresta
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER grafo_aresta_imutavel_delete BEFORE DELETE ON grafo_aresta
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER grafo_acao_imutavel_update BEFORE UPDATE ON grafo_acao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER grafo_acao_imutavel_delete BEFORE DELETE ON grafo_acao
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER grafo_descarte_imutavel_update BEFORE UPDATE ON grafo_descarte
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER grafo_descarte_imutavel_delete BEFORE DELETE ON grafo_descarte
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
