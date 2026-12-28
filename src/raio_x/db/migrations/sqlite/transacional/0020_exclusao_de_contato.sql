-- Apagar os contatos de um alvo a pedido (#477): o registro da exclusão e a única mudança que os
-- gatilhos de imutabilidade passam a aceitar.
-- Forward-only: não há `down`. O caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008); sem o comando, as tabelas novas ficam sem uso. O que já foi apagado não volta.

-- Registro da exclusão (item 7): nasce antes de qualquer mudança e nunca guarda o contato. Enquanto
-- `desfeita_em` está vazio, o alvo não aceita leitura nova nem contato vindo do cadastro.
CREATE TABLE exclusao_de_contato (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    exclusao_id TEXT NOT NULL CHECK (exclusao_id <> ''),
    alvo_tipo TEXT NOT NULL CHECK (alvo_tipo IN ('company', 'establishment')),
    alvo_id TEXT NOT NULL CHECK (alvo_id <> ''),
    autor TEXT NOT NULL CHECK (trim(autor) <> '' AND length(autor) <= 200),
    criada_em TEXT NOT NULL CHECK (criada_em GLOB '????-??-??T??:??:??*+00:00'),
    concluida_em TEXT CHECK (concluida_em GLOB '????-??-??T??:??:??*+00:00'),
    desfeita_em TEXT CHECK (desfeita_em GLOB '????-??-??T??:??:??*+00:00'),
    desfeita_por TEXT CHECK (trim(desfeita_por) <> '' AND length(desfeita_por) <= 200),
    PRIMARY KEY (workspace_id, exclusao_id),
    CHECK ((desfeita_em IS NULL) = (desfeita_por IS NULL)),
    CHECK (desfeita_em IS NULL OR concluida_em IS NOT NULL)
);
-- Um registro em vigor por alvo: outro só entra depois que o anterior sai de vigor.
CREATE UNIQUE INDEX exclusao_de_contato_em_vigor
ON exclusao_de_contato (workspace_id, alvo_tipo, alvo_id) WHERE desfeita_em IS NULL;

CREATE TRIGGER exclusao_de_contato_imutavel_delete BEFORE DELETE ON exclusao_de_contato
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
-- Só se preenche o que está vazio: a conclusão e, depois, quem desfez e quando.
CREATE TRIGGER exclusao_de_contato_imutavel_update BEFORE UPDATE ON exclusao_de_contato
WHEN NOT (
    (NEW.workspace_id, NEW.exclusao_id, NEW.alvo_tipo, NEW.alvo_id, NEW.autor, NEW.criada_em,
        NEW.rowid)
        IS (OLD.workspace_id, OLD.exclusao_id, OLD.alvo_tipo, OLD.alvo_id, OLD.autor, OLD.criada_em,
        OLD.rowid)
    AND (NEW.concluida_em IS OLD.concluida_em OR OLD.concluida_em IS NULL)
    AND (NEW.desfeita_em IS OLD.desfeita_em OR OLD.desfeita_em IS NULL)
    AND (NEW.desfeita_por IS OLD.desfeita_por OR OLD.desfeita_por IS NULL)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
-- Também segura o `INSERT OR REPLACE` numa conexão sem `recursive_triggers`, em que ele apagaria
-- sem disparar o gatilho de `DELETE`: a linha nova não toma o lugar de outra pela chave, pelo
-- registro em vigor do alvo nem pelo `rowid` (-1 é o que o SQLite mostra quando não informado).
CREATE TRIGGER exclusao_de_contato_nao_substitui BEFORE INSERT ON exclusao_de_contato
WHEN EXISTS (
    SELECT 1 FROM exclusao_de_contato
    WHERE workspace_id = NEW.workspace_id AND exclusao_id = NEW.exclusao_id
) OR EXISTS (
    SELECT 1 FROM exclusao_de_contato
    WHERE NEW.desfeita_em IS NULL AND desfeita_em IS NULL AND workspace_id = NEW.workspace_id
        AND alvo_tipo = NEW.alvo_tipo AND alvo_id = NEW.alvo_id
) OR EXISTS (
    SELECT 1 FROM exclusao_de_contato WHERE rowid = NEW.rowid AND NEW.rowid <> -1
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

-- Páginas com o contato. O nome de cada uma (SHA-256 do conteúdo) entra na mesma transação que
-- reescreve o banco principal; o conteúdo é apagado depois, no outro arquivo, e repetir o comando
-- usa esta lista para terminar. A conferência do comprovante do descarte antes dos 90 dias da
-- #353 não consulta a lista.
CREATE TABLE exclusao_de_contato_pagina (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    exclusao_id TEXT NOT NULL CHECK (exclusao_id <> ''),
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY (workspace_id, exclusao_id, sha256),
    FOREIGN KEY (workspace_id, exclusao_id)
        REFERENCES exclusao_de_contato (workspace_id, exclusao_id)
);
CREATE TRIGGER exclusao_de_contato_pagina_imutavel_delete BEFORE DELETE ON exclusao_de_contato_pagina
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER exclusao_de_contato_pagina_imutavel_update BEFORE UPDATE ON exclusao_de_contato_pagina
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
CREATE TRIGGER exclusao_de_contato_pagina_nao_substitui BEFORE INSERT ON exclusao_de_contato_pagina
WHEN EXISTS (
    SELECT 1 FROM exclusao_de_contato_pagina
    WHERE workspace_id = NEW.workspace_id AND exclusao_id = NEW.exclusao_id AND sha256 = NEW.sha256
) OR EXISTS (
    SELECT 1 FROM exclusao_de_contato_pagina WHERE rowid = NEW.rowid AND NEW.rowid <> -1
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

-- Cada gatilho trocado continua recusando tudo, salvo durante uma exclusão em andamento (registro
-- sem `concluida_em`) no Workspace. A condição vai repetida em cada um, sem view: no SQLite, uma
-- view no esquema pode fazer o `integrity_check`, que confere o backup, deixar de acusar página sem
-- uso. Mesmo então, cada coluna só muda assim: valor de contato, só para o marcador; texto
-- livre, só para um texto que contém o marcador; resumo do valor, só para um resumo apagado (48
-- zeros e 16 hexadecimais) ou para o resumo refeito do que ficou; trecho, só para vazio e restrito.
-- As demais colunas e a remoção de linha continuam como antes. Esvaziar uma coluna não é passagem,
-- salvo no trecho: `IS` e `ifnull` impedem que a comparação com um valor vazio vire `NULL` e deixe o
-- gatilho sem disparar.

DROP TRIGGER briefing_versao_imutavel_update;
CREATE TRIGGER briefing_versao_imutavel_update BEFORE UPDATE ON briefing_versao
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.oportunidade_id, NEW.versao, NEW.em)
        IS (OLD.workspace_id, OLD.oportunidade_id, OLD.versao, OLD.em)
    AND (NEW.autor IS OLD.autor OR ifnull(instr(NEW.autor, '[contato apagado]'), 0) > 0)
    AND (NEW.motivo IS OLD.motivo OR ifnull(instr(NEW.motivo, '[contato apagado]'), 0) > 0)
    AND (NEW.texto_da_pessoa IS OLD.texto_da_pessoa OR ifnull(instr(NEW.texto_da_pessoa, '[contato apagado]'), 0) > 0)
    AND (NEW.conteudo_sha256 IS OLD.conteudo_sha256 OR (ifnull(length(NEW.conteudo_sha256), 0) = 64 AND NEW.conteudo_sha256 NOT GLOB '*[^0-9a-f]*'))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER claim_imutavel_update;
CREATE TRIGGER claim_imutavel_update BEFORE UPDATE ON claim
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.claim_id, NEW.alvo_tipo, NEW.alvo_id, NEW.campo, NEW.dimensao,
        NEW.natureza, NEW.criado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.claim_id, OLD.alvo_tipo, OLD.alvo_id, OLD.campo, OLD.dimensao,
        OLD.natureza, OLD.criado_em, OLD.rowid)
    AND (NEW.valor IS OLD.valor OR NEW.valor IS '[contato apagado]')
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER claim_evidence_imutavel_update;
CREATE TRIGGER claim_evidence_imutavel_update BEFORE UPDATE ON claim_evidence
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.evidence_id, NEW.snapshot_id, NEW.observation_id,
        NEW.coletada_em, NEW.tipo, NEW.criado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.evidence_id, OLD.snapshot_id, OLD.observation_id,
        OLD.coletada_em, OLD.tipo, OLD.criado_em, OLD.rowid)
    AND (NEW.url_origem IS OLD.url_origem OR ifnull(instr(NEW.url_origem, '[contato apagado]'), 0) > 0)
    AND (NEW.trecho_sha256 IS OLD.trecho_sha256 OR ifnull(NEW.trecho_sha256 GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
    AND (NEW.trecho IS OLD.trecho OR NEW.trecho IS NULL)
    AND (NEW.restrita IS OLD.restrita OR NEW.restrita IS 1)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER claim_evidence_ref_imutavel_update;
CREATE TRIGGER claim_evidence_ref_imutavel_update BEFORE UPDATE ON claim_evidence_ref
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.claim_id, NEW.evidence_id, NEW.relevancia, NEW.metodo,
        NEW.criado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.claim_id, OLD.evidence_id, OLD.relevancia, OLD.metodo,
        OLD.criado_em, OLD.rowid)
    AND (NEW.valor_evidenciado IS OLD.valor_evidenciado OR NEW.valor_evidenciado IS '[contato apagado]')
    AND (NEW.valor_sha256 IS OLD.valor_sha256 OR ifnull(NEW.valor_sha256 GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER claim_revision_imutavel_update;
CREATE TRIGGER claim_revision_imutavel_update BEFORE UPDATE ON claim_revision
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.claim_id, NEW.versao, NEW.revisado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.claim_id, OLD.versao, OLD.revisado_em, OLD.rowid)
    AND (NEW.valor_corrigido IS OLD.valor_corrigido OR NEW.valor_corrigido IS '[contato apagado]')
    AND (NEW.revisor IS OLD.revisor OR ifnull(instr(NEW.revisor, '[contato apagado]'), 0) > 0)
    AND (NEW.motivo IS OLD.motivo OR ifnull(instr(NEW.motivo, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER confirmacao_de_site_sem_update;
CREATE TRIGGER confirmacao_de_site_sem_update BEFORE UPDATE ON confirmacao_de_site
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.establishment_id, NEW.dominio, NEW.ordem, NEW.confirmacao_id,
        NEW.evidence_id, NEW.criado_em)
        IS (OLD.workspace_id, OLD.establishment_id, OLD.dominio, OLD.ordem, OLD.confirmacao_id,
        OLD.evidence_id, OLD.criado_em)
    AND (NEW.confirmado_por IS OLD.confirmado_por OR ifnull(instr(NEW.confirmado_por, '[contato apagado]'), 0) > 0)
    AND (NEW.motivo IS OLD.motivo OR ifnull(instr(NEW.motivo, '[contato apagado]'), 0) > 0)
    AND (NEW.leitura IS OLD.leitura OR ifnull(instr(NEW.leitura, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER confirmacao_de_site_desfeita_sem_update;
CREATE TRIGGER confirmacao_de_site_desfeita_sem_update BEFORE UPDATE ON confirmacao_de_site_desfeita
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.confirmacao_id, NEW.criado_em)
        IS (OLD.workspace_id, OLD.confirmacao_id, OLD.criado_em)
    AND (NEW.desfeito_por IS OLD.desfeito_por OR ifnull(instr(NEW.desfeito_por, '[contato apagado]'), 0) > 0)
    AND (NEW.motivo IS OLD.motivo OR ifnull(instr(NEW.motivo, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER delivery_history_imutavel_update;
CREATE TRIGGER delivery_history_imutavel_update BEFORE UPDATE ON delivery_history
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.alvo_tipo, NEW.alvo_id, NEW.oferta_id, NEW.entregue_em)
        IS (OLD.workspace_id, OLD.alvo_tipo, OLD.alvo_id, OLD.oferta_id, OLD.entregue_em)
    AND (NEW.escopo IS OLD.escopo OR ifnull(instr(NEW.escopo, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER evidence_imutavel_update;
CREATE TRIGGER evidence_imutavel_update BEFORE UPDATE ON evidence
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.evidence_id, NEW.snapshot_id, NEW.tipo, NEW.coletado_em,
        NEW.registrado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.evidence_id, OLD.snapshot_id, OLD.tipo, OLD.coletado_em,
        OLD.registrado_em, OLD.rowid)
    AND (NEW.trecho IS OLD.trecho OR ifnull(instr(NEW.trecho, '[contato apagado]'), 0) > 0)
    AND (NEW.url_origem IS OLD.url_origem OR ifnull(instr(NEW.url_origem, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER export_run_sem_update;
CREATE TRIGGER export_run_sem_update BEFORE UPDATE ON export_run
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.export_id, NEW.finalidade, NEW.direitos, NEW.versao_das_colunas,
        NEW.incluidos, NEW.excluidos, NEW.campos_omitidos, NEW.criado_em)
        IS (OLD.workspace_id, OLD.export_id, OLD.finalidade, OLD.direitos, OLD.versao_das_colunas,
        OLD.incluidos, OLD.excluidos, OLD.campos_omitidos, OLD.criado_em)
    AND (NEW.criado_por IS OLD.criado_por OR ifnull(instr(NEW.criado_por, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER field_observation_imutavel_update;
CREATE TRIGGER field_observation_imutavel_update BEFORE UPDATE ON field_observation
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.observation_id, NEW.snapshot_id, NEW.occurrence_id,
        NEW.recurso_tipo, NEW.alvo_tipo, NEW.alvo_id, NEW.campo, NEW.politica_fonte,
        NEW.versao_extracao, NEW.lido_em, NEW.registrado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.observation_id, OLD.snapshot_id, OLD.occurrence_id,
        OLD.recurso_tipo, OLD.alvo_tipo, OLD.alvo_id, OLD.campo, OLD.politica_fonte,
        OLD.versao_extracao, OLD.lido_em, OLD.registrado_em, OLD.rowid)
    AND (NEW.valor IS OLD.valor OR NEW.valor IS '[contato apagado]')
    AND (NEW.recurso_valor IS OLD.recurso_valor OR ifnull(instr(NEW.recurso_valor, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER gate_result_claim_imutavel_update;
CREATE TRIGGER gate_result_claim_imutavel_update BEFORE UPDATE ON gate_result_claim
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.gate_result_id, NEW.claim_id)
        IS (OLD.workspace_id, OLD.gate_result_id, OLD.claim_id)
    AND (NEW.marca IS OLD.marca OR ifnull(NEW.marca GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER gate_result_evidencia_imutavel_update;
CREATE TRIGGER gate_result_evidencia_imutavel_update BEFORE UPDATE ON gate_result_evidencia
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.gate_result_id, NEW.evidence_id)
        IS (OLD.workspace_id, OLD.gate_result_id, OLD.evidence_id)
    AND (NEW.marca IS OLD.marca OR ifnull(NEW.marca GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER grafo_acao_imutavel_update;
CREATE TRIGGER grafo_acao_imutavel_update BEFORE UPDATE ON grafo_acao
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.investigation_run_id, NEW.acao, NEW.recurso_tipo, NEW.escopo,
        NEW.adaptador, NEW.work_item_id, NEW.criada_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.investigation_run_id, OLD.acao, OLD.recurso_tipo, OLD.escopo,
        OLD.adaptador, OLD.work_item_id, OLD.criada_em, OLD.rowid)
    AND (NEW.recurso_valor IS OLD.recurso_valor OR ifnull(instr(NEW.recurso_valor, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER grafo_aresta_imutavel_update;
CREATE TRIGGER grafo_aresta_imutavel_update BEFORE UPDATE ON grafo_aresta
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.investigation_run_id, NEW.relacao, NEW.de_tipo, NEW.para_tipo,
        NEW.origem_adaptador, NEW.origem_fonte, NEW.origem_recurso_tipo, NEW.escopo,
        NEW.criada_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.investigation_run_id, OLD.relacao, OLD.de_tipo, OLD.para_tipo,
        OLD.origem_adaptador, OLD.origem_fonte, OLD.origem_recurso_tipo, OLD.escopo,
        OLD.criada_em, OLD.rowid)
    AND (NEW.de_valor IS OLD.de_valor OR ifnull(instr(NEW.de_valor, '[contato apagado]'), 0) > 0)
    AND (NEW.para_valor IS OLD.para_valor OR ifnull(instr(NEW.para_valor, '[contato apagado]'), 0) > 0)
    AND (NEW.origem_recurso_valor IS OLD.origem_recurso_valor OR ifnull(instr(NEW.origem_recurso_valor, '[contato apagado]'), 0) > 0)
    AND (NEW.evidence_id IS OLD.evidence_id OR ifnull(instr(NEW.evidence_id, '[contato apagado]'), 0) > 0)
    AND (NEW.identidades IS OLD.identidades OR ifnull(instr(NEW.identidades, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER grafo_descarte_imutavel_update;
CREATE TRIGGER grafo_descarte_imutavel_update BEFORE UPDATE ON grafo_descarte
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.investigation_run_id, NEW.decisao, NEW.codigo, NEW.recurso_tipo,
        NEW.criado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.investigation_run_id, OLD.decisao, OLD.codigo, OLD.recurso_tipo,
        OLD.criado_em, OLD.rowid)
    AND (NEW.recurso_sha256 IS OLD.recurso_sha256 OR ifnull(NEW.recurso_sha256 GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER grafo_no_imutavel_update;
CREATE TRIGGER grafo_no_imutavel_update BEFORE UPDATE ON grafo_no
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.investigation_run_id, NEW.tipo, NEW.criado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.investigation_run_id, OLD.tipo, OLD.criado_em, OLD.rowid)
    AND (NEW.valor IS OLD.valor OR ifnull(instr(NEW.valor, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER icp_ativacao_imutavel_update;
CREATE TRIGGER icp_ativacao_imutavel_update BEFORE UPDATE ON icp_ativacao
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.sequencia, NEW.icp_id, NEW.versao, NEW.em)
        IS (OLD.workspace_id, OLD.sequencia, OLD.icp_id, OLD.versao, OLD.em)
    AND (NEW.autor IS OLD.autor OR ifnull(instr(NEW.autor, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER investigation_run_identidade_imutavel;
CREATE TRIGGER investigation_run_identidade_imutavel BEFORE UPDATE OF
    workspace_id, investigation_run_id, tipo_origem, prospecting_run_id, origem, id_legado,
    rodada_id, versao_codigo, migrado_em, criada_em
ON investigation_run
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.investigation_run_id, NEW.tipo_origem, NEW.prospecting_run_id,
        NEW.origem, NEW.rodada_id, NEW.versao_codigo, NEW.migrado_em, NEW.criada_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.investigation_run_id, OLD.tipo_origem, OLD.prospecting_run_id,
        OLD.origem, OLD.rodada_id, OLD.versao_codigo, OLD.migrado_em, OLD.criada_em, OLD.rowid)
    AND (NEW.id_legado IS OLD.id_legado OR ifnull(instr(NEW.id_legado, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER lead_list_imutavel_update;
CREATE TRIGGER lead_list_imutavel_update BEFORE UPDATE ON lead_list
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.list_id, NEW.oferta_id, NEW.criada_em)
        IS (OLD.workspace_id, OLD.list_id, OLD.oferta_id, OLD.criada_em)
    AND (NEW.nome IS OLD.nome OR ifnull(instr(NEW.nome, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER list_membership_imutavel_update;
CREATE TRIGGER list_membership_imutavel_update BEFORE UPDATE ON list_membership
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.membership_id, NEW.list_id, NEW.alvo_tipo, NEW.alvo_id,
        NEW.oferta_id)
        IS (OLD.workspace_id, OLD.membership_id, OLD.list_id, OLD.alvo_tipo, OLD.alvo_id,
        OLD.oferta_id)
    AND (NEW.escopo IS OLD.escopo OR ifnull(instr(NEW.escopo, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER migracao_lead_imutavel_update;
CREATE TRIGGER migracao_lead_imutavel_update BEFORE UPDATE ON migracao_lead
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.origem, NEW.tipo_origem, NEW.lote_id, NEW.company_id,
        NEW.migrado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.origem, OLD.tipo_origem, OLD.lote_id, OLD.company_id,
        OLD.migrado_em, OLD.rowid)
    AND (NEW.id_legado IS OLD.id_legado OR ifnull(instr(NEW.id_legado, '[contato apagado]'), 0) > 0)
    AND (NEW.dominio_legado IS OLD.dominio_legado OR ifnull(instr(NEW.dominio_legado, '[contato apagado]'), 0) > 0)
    AND (NEW.arquivo_markdown IS OLD.arquivo_markdown OR ifnull(instr(NEW.arquivo_markdown, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER oportunidade_imutavel_update;
CREATE TRIGGER oportunidade_imutavel_update BEFORE UPDATE ON oportunidade
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.oportunidade_id, NEW.alvo_tipo, NEW.alvo_id, NEW.oferta_id,
        NEW.oferta_sha256, NEW.chave_da_ia, NEW.versao_regras, NEW.estado, NEW.motivos,
        NEW.criada_em)
        IS (OLD.workspace_id, OLD.oportunidade_id, OLD.alvo_tipo, OLD.alvo_id, OLD.oferta_id,
        OLD.oferta_sha256, OLD.chave_da_ia, OLD.versao_regras, OLD.estado, OLD.motivos,
        OLD.criada_em)
    AND (NEW.chave_de_entrada IS OLD.chave_de_entrada OR ifnull(NEW.chave_de_entrada GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
    AND (NEW.conteudo_sha256 IS OLD.conteudo_sha256 OR (ifnull(length(NEW.conteudo_sha256), 0) = 64 AND NEW.conteudo_sha256 NOT GLOB '*[^0-9a-f]*'))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER oportunidade_claim_imutavel_update;
CREATE TRIGGER oportunidade_claim_imutavel_update BEFORE UPDATE ON oportunidade_claim
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.oportunidade_id, NEW.claim_id, NEW.papel, NEW.citado)
        IS (OLD.workspace_id, OLD.oportunidade_id, OLD.claim_id, OLD.papel, OLD.citado)
    AND (NEW.motivo IS OLD.motivo OR ifnull(instr(NEW.motivo, '[contato apagado]'), 0) > 0)
    AND (NEW.marca IS OLD.marca OR (ifnull(length(NEW.marca), 0) = 64 AND NEW.marca NOT GLOB '*[^0-9a-f]*'))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER oportunidade_contraindicacao_imutavel_update;
CREATE TRIGGER oportunidade_contraindicacao_imutavel_update BEFORE UPDATE ON oportunidade_contraindicacao
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.oportunidade_id, NEW.posicao)
        IS (OLD.workspace_id, OLD.oportunidade_id, OLD.posicao)
    AND (NEW.descricao IS OLD.descricao OR ifnull(instr(NEW.descricao, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER oportunidade_fit_imutavel_update;
CREATE TRIGGER oportunidade_fit_imutavel_update BEFORE UPDATE ON oportunidade_fit
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.oportunidade_id, NEW.estado, NEW.nota, NEW.codigo)
        IS (OLD.workspace_id, OLD.oportunidade_id, OLD.estado, OLD.nota, OLD.codigo)
    AND (NEW.chave_do_fit IS OLD.chave_do_fit OR ifnull(NEW.chave_do_fit GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER oportunidade_proposicao_imutavel_update;
CREATE TRIGGER oportunidade_proposicao_imutavel_update BEFORE UPDATE ON oportunidade_proposicao
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.oportunidade_id, NEW.codigo)
        IS (OLD.workspace_id, OLD.oportunidade_id, OLD.codigo)
    AND (NEW.hipotese IS OLD.hipotese OR ifnull(instr(NEW.hipotese, '[contato apagado]'), 0) > 0)
    AND (NEW.pergunta IS OLD.pergunta OR ifnull(instr(NEW.pergunta, '[contato apagado]'), 0) > 0)
    AND (NEW.condicoes IS OLD.condicoes OR ifnull(instr(NEW.condicoes, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER prospecting_candidate_identidade_imutavel;
CREATE TRIGGER prospecting_candidate_identidade_imutavel BEFORE UPDATE OF
    workspace_id, prospecting_run_id, grupo, posicao, identidade, dados
ON prospecting_candidate
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.prospecting_run_id, NEW.grupo, NEW.posicao, NEW.rowid)
        IS (OLD.workspace_id, OLD.prospecting_run_id, OLD.grupo, OLD.posicao, OLD.rowid)
    AND (NEW.identidade IS OLD.identidade OR ifnull(instr(NEW.identidade, '[contato apagado]'), 0) > 0)
    AND (NEW.dados IS OLD.dados OR ifnull(instr(NEW.dados, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER prospecting_run_identidade_imutavel;
CREATE TRIGGER prospecting_run_identidade_imutavel BEFORE UPDATE OF
    workspace_id, prospecting_run_id, plano_sha256, plano, duplicada_de, impressao, versoes,
    contagens, recusas, avisos, orcamento_esgotado, total_candidatos, total_ambiguos, criada_em
ON prospecting_run
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.prospecting_run_id, NEW.duplicada_de, NEW.versoes,
        NEW.orcamento_esgotado, NEW.total_candidatos, NEW.total_ambiguos, NEW.criada_em,
        NEW.rowid)
        IS (OLD.workspace_id, OLD.prospecting_run_id, OLD.duplicada_de, OLD.versoes,
        OLD.orcamento_esgotado, OLD.total_candidatos, OLD.total_ambiguos, OLD.criada_em,
        OLD.rowid)
    AND (NEW.plano IS OLD.plano OR ifnull(instr(NEW.plano, '[contato apagado]'), 0) > 0)
    AND (NEW.contagens IS OLD.contagens OR ifnull(instr(NEW.contagens, '[contato apagado]'), 0) > 0)
    AND (NEW.recusas IS OLD.recusas OR ifnull(instr(NEW.recusas, '[contato apagado]'), 0) > 0)
    AND (NEW.avisos IS OLD.avisos OR ifnull(instr(NEW.avisos, '[contato apagado]'), 0) > 0)
    AND (NEW.plano_sha256 IS OLD.plano_sha256 OR (ifnull(length(NEW.plano_sha256), 0) = 64 AND NEW.plano_sha256 NOT GLOB '*[^0-9a-f]*'))
    AND (NEW.impressao IS OLD.impressao OR NEW.impressao IS '0000000000000000')
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER qualification_imutavel_update;
CREATE TRIGGER qualification_imutavel_update BEFORE UPDATE ON qualification
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.qualification_id, NEW.alvo_tipo, NEW.alvo_id, NEW.oferta_id,
        NEW.icp_id, NEW.icp_versao, NEW.policy_id, NEW.policy_versao, NEW.estado,
        NEW.criada_em, NEW.valida_ate)
        IS (OLD.workspace_id, OLD.qualification_id, OLD.alvo_tipo, OLD.alvo_id, OLD.oferta_id,
        OLD.icp_id, OLD.icp_versao, OLD.policy_id, OLD.policy_versao, OLD.estado,
        OLD.criada_em, OLD.valida_ate)
    AND (NEW.chave_da_entrada IS OLD.chave_da_entrada OR ifnull(NEW.chave_da_entrada GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
    AND (NEW.conteudo_sha256 IS OLD.conteudo_sha256 OR (ifnull(length(NEW.conteudo_sha256), 0) = 64 AND NEW.conteudo_sha256 NOT GLOB '*[^0-9a-f]*'))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER qualification_policy_ativacao_imutavel_update;
CREATE TRIGGER qualification_policy_ativacao_imutavel_update BEFORE UPDATE ON qualification_policy_ativacao
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.sequencia, NEW.policy_id, NEW.versao, NEW.em)
        IS (OLD.workspace_id, OLD.sequencia, OLD.policy_id, OLD.versao, OLD.em)
    AND (NEW.autor IS OLD.autor OR ifnull(instr(NEW.autor, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER ranking_policy_ativacao_imutavel_update;
CREATE TRIGGER ranking_policy_ativacao_imutavel_update BEFORE UPDATE ON ranking_policy_ativacao
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.sequencia, NEW.policy_id, NEW.versao, NEW.em)
        IS (OLD.workspace_id, OLD.sequencia, OLD.policy_id, OLD.versao, OLD.em)
    AND (NEW.autor IS OLD.autor OR ifnull(instr(NEW.autor, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER registro_legado_imutavel_update;
CREATE TRIGGER registro_legado_imutavel_update BEFORE UPDATE ON registro_legado
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.origem, NEW.rodada_id, NEW.migrado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.origem, OLD.rodada_id, OLD.migrado_em, OLD.rowid)
    AND (NEW.id_legado IS OLD.id_legado OR ifnull(instr(NEW.id_legado, '[contato apagado]'), 0) > 0)
    AND (NEW.registro IS OLD.registro OR ifnull(instr(NEW.registro, '[contato apagado]'), 0) > 0)
    AND (NEW.sha256 IS OLD.sha256 OR ifnull(NEW.sha256 GLOB '000000000000000000000000000000000000000000000000[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]', 0))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER run_event_imutavel_update;
CREATE TRIGGER run_event_imutavel_update BEFORE UPDATE ON run_event
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.event_id, NEW.tipo_execucao, NEW.execucao_id, NEW.sequencia,
        NEW.ts, NEW.evento, NEW.rowid)
        IS (OLD.workspace_id, OLD.event_id, OLD.tipo_execucao, OLD.execucao_id, OLD.sequencia,
        OLD.ts, OLD.evento, OLD.rowid)
    AND (NEW.carga IS OLD.carga OR ifnull(instr(NEW.carga, '[contato apagado]'), 0) > 0 OR ifnull(instr(NEW.carga, '000000000000000000000000000000000000000000000000'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

DROP TRIGGER work_item_identidade_imutavel;
CREATE TRIGGER work_item_identidade_imutavel BEFORE UPDATE OF
    workspace_id, work_item_id, investigation_run_id, acao, recurso, escopo, limite_tentativas,
    criado_em
ON work_item
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.work_item_id, NEW.investigation_run_id, NEW.acao,
        NEW.limite_tentativas, NEW.criado_em, NEW.rowid)
        IS (OLD.workspace_id, OLD.work_item_id, OLD.investigation_run_id, OLD.acao,
        OLD.limite_tentativas, OLD.criado_em, OLD.rowid)
    AND (NEW.recurso IS OLD.recurso OR ifnull(instr(NEW.recurso, '[contato apagado]'), 0) > 0)
    AND (NEW.escopo IS OLD.escopo OR ifnull(instr(NEW.escopo, '[contato apagado]'), 0) > 0)
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
