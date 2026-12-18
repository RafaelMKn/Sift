-- Sift · 0001 schema inicial (ADR 0003). Postgres 16.
-- gen_random_uuid() é nativo desde o Postgres 13. A tabela schema_migracao é criada por migracoes.py.

-- --------------------------------------------------------------- identidade
CREATE TABLE lote (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tipo       text NOT NULL CHECK (tipo IN ('planilha_kit', 'consulta_ao_vivo', 'reprocessamento_hil')),
    descricao  text NOT NULL,             -- ex.: nome do arquivo da planilha
    criado_em  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tipo, descricao)
);

CREATE TABLE parceiro (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dominio_normalizado text,            -- loja com domínio próprio
    plataforma          text,            -- rede social ou marketplace
    handle_vendedor     text,
    nome                text,
    criado_em           timestamptz NOT NULL DEFAULT now(),
    CHECK (dominio_normalizado IS NOT NULL OR (plataforma IS NOT NULL AND handle_vendedor IS NOT NULL))
);
CREATE UNIQUE INDEX parceiro_dominio_uq ON parceiro (dominio_normalizado) WHERE dominio_normalizado IS NOT NULL;
CREATE UNIQUE INDEX parceiro_handle_uq  ON parceiro (plataforma, handle_vendedor) WHERE handle_vendedor IS NOT NULL;

CREATE TABLE entrada (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    lote_id             uuid NOT NULL REFERENCES lote(id),
    id_origem           text NOT NULL,   -- id da planilha, preservado
    url_bruta           text NOT NULL,   -- entrada original, preservada
    origem              text NOT NULL CHECK (origem IN ('planilha', 'consulta_ao_vivo', 'hil')),
    parceiro_id         uuid REFERENCES parceiro(id),
    entrada_anterior_id uuid REFERENCES entrada(id),  -- origem = hil: entrada corrigida
    duplicada_de_id     uuid REFERENCES entrada(id),
    execucao_vigente_id uuid,            -- FK adicionada depois de execucao
    criado_em           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (lote_id, id_origem)
);

CREATE TABLE revisor (
    id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    nome  text NOT NULL UNIQUE,
    ativo boolean NOT NULL DEFAULT true
);

-- --------------------------------------------------------------- execução
CREATE TABLE execucao (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entrada_id      uuid NOT NULL REFERENCES entrada(id),
    rodada_id       uuid NOT NULL,       -- carimbado pelo pipeline no JSON
    iniciada_em     timestamptz NOT NULL,
    versao_codigo   text,
    markdown        text,
    markdown_sha256 text,
    importada_em    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (rodada_id, entrada_id)
);
ALTER TABLE entrada ADD CONSTRAINT entrada_execucao_vigente_fk
    FOREIGN KEY (execucao_vigente_id) REFERENCES execucao(id);

CREATE TABLE etapa (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id      uuid NOT NULL REFERENCES execucao(id),
    tipo             text NOT NULL CHECK (tipo IN ('guardrails_url', 'coleta', 'guardrails_crawl',
                                                   'verificacao', 'liberacao', 'analise', 'validade', 'fit')),
    status_cru       text,               -- valor do módulo (REVISAR, HITL, ok, recuperada_pela_raiz...)
    decisao          text CHECK (decisao IN ('aprovada', 'hil', 'bloqueada', 'duplicada')),
    modelo           text,
    versao           text,
    payload          jsonb NOT NULL DEFAULT '{}'::jsonb,
    iniciada_em      timestamptz,
    terminada_em     timestamptz,
    UNIQUE (execucao_id, tipo)
);

-- liberação: colunas consultadas pelo front
CREATE TABLE liberacao (
    execucao_id uuid PRIMARY KEY REFERENCES execucao(id),
    liberadas   text[] NOT NULL DEFAULT '{}',
    chamar_ia   boolean NOT NULL
);

-- --------------------------------------------------------------- evidência e fatos
CREATE TABLE evidencia (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id    uuid NOT NULL REFERENCES execucao(id),
    fonte_url      text NOT NULL,
    trecho         text NOT NULL,
    trecho_sha256  text NOT NULL,
    coletado_em    timestamptz NOT NULL,
    natureza       text NOT NULL DEFAULT 'observado' CHECK (natureza IN ('observado', 'estimado')),
    base_estimativa text,
    CHECK (natureza = 'observado' OR base_estimativa IS NOT NULL),
    UNIQUE (execucao_id, fonte_url, trecho_sha256)
);

CREATE TABLE fato (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id uuid NOT NULL REFERENCES execucao(id),
    campo       text NOT NULL,           -- checkout_proprio, meios_pagamento, segmento...
    valor       jsonb,
    natureza    text NOT NULL DEFAULT 'observado' CHECK (natureza IN ('observado', 'estimado')),
    UNIQUE (execucao_id, campo)
);
CREATE TABLE fato_evidencia (
    fato_id      uuid REFERENCES fato(id),
    evidencia_id uuid REFERENCES evidencia(id),
    PRIMARY KEY (fato_id, evidencia_id)
);

-- --------------------------------------------------------------- avaliação por dimensão
CREATE TABLE avaliacao_dimensao (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id     uuid NOT NULL REFERENCES execucao(id),
    dimensao        text NOT NULL CHECK (dimensao IN ('comercial', 'cs', 'suporte', 'risco')),
    origem          text NOT NULL DEFAULT 'llm' CHECK (origem IN ('llm', 'regras')),
    status          text NOT NULL CHECK (status IN ('liberada', 'pendente', 'nao_validada')),
    motivo          text,
    nota            numeric,
    escala          text,                -- ex.: '0-10'
    criterio_versao text,
    squad           text CHECK (squad IN ('enterprise', 'growth', 'digital', 'long_tail')),
    justificativa   text,
    CHECK (squad IS NULL OR dimensao = 'cs'),
    CHECK (nota IS NULL OR (escala IS NOT NULL AND criterio_versao IS NOT NULL)),
    UNIQUE (execucao_id, dimensao, origem)
);
CREATE TABLE avaliacao_dimensao_evidencia (
    avaliacao_id uuid REFERENCES avaliacao_dimensao(id),
    evidencia_id uuid REFERENCES evidencia(id),
    PRIMARY KEY (avaliacao_id, evidencia_id)
);

-- --------------------------------------------------------------- validade (decisão binária)
CREATE TABLE validade (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id     uuid NOT NULL UNIQUE REFERENCES execucao(id),
    canal_avaliado  text NOT NULL,
    estado          text NOT NULL CHECK (estado IN ('concluido', 'pendente')),
    decisao         text CHECK (decisao IN ('sim', 'nao')),
    motivo          text NOT NULL,
    regra_aplicada  text,
    prova_necessaria text,
    CHECK ((estado = 'concluido' AND decisao IS NOT NULL)
        OR (estado = 'pendente' AND decisao IS NULL))
);
CREATE TABLE validade_evidencia (
    validade_id  uuid REFERENCES validade(id),
    evidencia_id uuid REFERENCES evidencia(id),
    PRIMARY KEY (validade_id, evidencia_id)
);

-- --------------------------------------------------------------- achados e pendências
CREATE TABLE achado (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id uuid NOT NULL REFERENCES execucao(id),
    tipo        text NOT NULL CHECK (tipo IN ('alerta_risco', 'ponto_atencao', 'divergencia',
                                              'sinal_reputacao', 'conteudo_hostil')),
    dimensao    text CHECK (dimensao IN ('comercial', 'cs', 'suporte', 'risco')),
    texto       text NOT NULL,
    gravidade   text CHECK (gravidade IN ('info', 'atencao', 'bloqueio')),
    origem      text                     -- G21, verificacao, analise...
);
CREATE TABLE achado_evidencia (
    achado_id    uuid REFERENCES achado(id),
    evidencia_id uuid REFERENCES evidencia(id),
    PRIMARY KEY (achado_id, evidencia_id)
);

CREATE TABLE pendencia (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id uuid NOT NULL REFERENCES execucao(id),
    -- linha: pendência da linha inteira (ex.: trava de conteúdo hostil da verificação)
    dimensao    text CHECK (dimensao IN ('comercial', 'cs', 'suporte', 'risco', 'validade', 'linha')),
    motivo      text NOT NULL,
    origem      text NOT NULL CHECK (origem IN ('guardrail', 'verificacao', 'trava', 'pontuacao', 'fit')),
    achado_id   uuid REFERENCES achado(id),
    tag         text DEFAULT 'não foi possível validar'
);

CREATE TABLE decisao_hil (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    escopo       text NOT NULL CHECK (escopo IN ('pendencia', 'parceiro_guardrail')),
    pendencia_id uuid REFERENCES pendencia(id),
    parceiro_id  uuid REFERENCES parceiro(id),
    guardrail    text,                   -- G10, G11...
    -- sinalizar: falha observada por pessoa (evidencias_hitl.csv), sempre força HIL
    decisao      text NOT NULL CHECK (decisao IN ('aprovar', 'descartar', 'corrigir_url', 'acrescentar_fonte', 'sinalizar')),
    justificativa text,
    evidencia_texto text,
    fonte        text,
    revisor_id   uuid REFERENCES revisor(id),
    decidido_em  timestamptz NOT NULL DEFAULT now(),
    valida_ate   timestamptz,
    entrada_gerada_id uuid REFERENCES entrada(id),  -- correção que dispara reprocessamento
    CHECK (revisor_id IS NOT NULL OR fonte IS NOT NULL),
    CHECK (decisao IN ('sinalizar') OR justificativa IS NOT NULL OR evidencia_texto IS NOT NULL),
    CHECK ((escopo = 'pendencia' AND pendencia_id IS NOT NULL)
        OR (escopo = 'parceiro_guardrail' AND parceiro_id IS NOT NULL AND guardrail IS NOT NULL))
);

CREATE UNIQUE INDEX decisao_hil_parceiro_uq ON decisao_hil (parceiro_id, guardrail, decisao, decidido_em)
    WHERE escopo = 'parceiro_guardrail';

-- --------------------------------------------------------------- produto e fit
CREATE TABLE produto (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    nome          text NOT NULL UNIQUE,  -- nome único da oferta no portfólio
    card_kit      text NOT NULL,         -- categoria do portfólio; nome legado mantido por compatibilidade
    descricao     text,
    matriz        jsonb NOT NULL DEFAULT '{}'::jsonb,  -- necessidades, sinais, restrições, critérios 3 e 7
    versao_matriz text NOT NULL
);

CREATE TABLE fit (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id        uuid NOT NULL REFERENCES execucao(id),
    produto_id         uuid NOT NULL REFERENCES produto(id),
    estado             text NOT NULL CHECK (estado IN ('pontuado', 'proibido', 'revisao', 'sem_dados')),
    nota               smallint CHECK (nota IN (0, 1, 3, 7, 10)),
    criterio_alcancado text,
    versao_matriz      text NOT NULL,
    por_que            text,
    por_que_nao        text,
    o_que_falta        text,
    lacunas            jsonb NOT NULL DEFAULT '[]'::jsonb,
    comprovado_3       boolean,         -- validação sim/não da frente de compatibilidade
    comprovado_7       boolean,
    comprovado_10      boolean,
    CHECK ((estado = 'proibido' AND nota = 0)
        OR (estado = 'pontuado' AND nota IS NOT NULL)
        OR (estado IN ('revisao', 'sem_dados') AND nota IS NULL)),
    UNIQUE (execucao_id, produto_id)
);
CREATE TABLE fit_evidencia (
    fit_id       uuid REFERENCES fit(id),
    evidencia_id uuid REFERENCES evidencia(id),
    PRIMARY KEY (fit_id, evidencia_id)
);

-- --------------------------------------------------------------- reputação e reviews
CREATE TABLE fonte_externa (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    execucao_id uuid NOT NULL REFERENCES execucao(id),
    tipo        text NOT NULL,           -- reclame_aqui, procon, google...
    url         text,
    estado      text NOT NULL CHECK (estado IN ('consultada', 'sem_dados', 'erro')),
    consultada_em timestamptz,
    resumo      jsonb NOT NULL DEFAULT '{}'::jsonb   -- temas e tendências até o método existir
);

CREATE TABLE review (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fonte_externa_id uuid NOT NULL REFERENCES fonte_externa(id),
    texto            text NOT NULL,
    nota             numeric,
    publicada_em     date,
    autenticidade    text CHECK (autenticidade IN ('provavel', 'suspeita', 'indeterminada')),
    sinais_autenticidade jsonb NOT NULL DEFAULT '{}'::jsonb
);

-- --------------------------------------------------------------- fila
CREATE TABLE snapshot_fila (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    gerado_em       timestamptz NOT NULL DEFAULT now(),
    criterio_versao text NOT NULL,
    descricao       text
);
CREATE TABLE snapshot_fila_item (
    snapshot_id uuid REFERENCES snapshot_fila(id),
    entrada_id  uuid REFERENCES entrada(id),
    execucao_id uuid REFERENCES execucao(id),
    posicao     integer NOT NULL,
    status_fila text NOT NULL,
    PRIMARY KEY (snapshot_id, entrada_id)
);

-- --------------------------------------------------------------- views
CREATE VIEW aprovacao_hil_vigente AS
SELECT p.dominio_normalizado, d.guardrail, r.nome AS revisor, d.decidido_em, d.valida_ate, d.evidencia_texto
FROM decisao_hil d
JOIN parceiro p ON p.id = d.parceiro_id
JOIN revisor r  ON r.id = d.revisor_id
WHERE d.escopo = 'parceiro_guardrail' AND d.decisao = 'aprovar'
  AND (d.valida_ate IS NULL OR d.valida_ate > now());

CREATE VIEW fit_com_squad AS
SELECT f.*, en.id_origem, en.url_bruta, pr.nome AS produto,
       COALESCE(cs.squad, 'squad_pendente') AS squad
FROM fit f
JOIN execucao ex ON ex.id = f.execucao_id
JOIN entrada en  ON en.execucao_vigente_id = ex.id
JOIN produto pr  ON pr.id = f.produto_id
LEFT JOIN avaliacao_dimensao cs
       ON cs.execucao_id = f.execucao_id AND cs.dimensao = 'cs' AND cs.origem = 'llm';

-- leads por produto: WHERE produto = ? AND squad = ? AND estado = 'pontuado'
--                    ORDER BY nota DESC, id_origem
-- produtos por lead: WHERE id_origem = ? ORDER BY nota DESC NULLS LAST, produto

-- Conferência literal (ADR 0001, opção c): evidências que não estão no markdown da execução.
CREATE VIEW evidencia_fora_do_markdown AS
SELECT ev.*
FROM evidencia ev
JOIN execucao ex ON ex.id = ev.execucao_id
WHERE position(lower(regexp_replace(ev.trecho, '\s+', ' ', 'g'))
               IN lower(regexp_replace(coalesce(ex.markdown, ''), '\s+', ' ', 'g'))) = 0;

-- A view `fila` (status derivado e posição) depende do critério de priorização ainda em aberto.
