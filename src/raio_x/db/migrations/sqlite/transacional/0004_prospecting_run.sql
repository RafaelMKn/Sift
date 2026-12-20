-- ProspectingRun (#154, parte 2 da #35): a execução de descoberta, o plano congelado, a prévia
-- persistida dos candidatos e a seleção (ADR 0010, linha ProspectingRun; contrato em
-- docs/engenharia/prospeccao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Não altera a 0001, a 0002 nem a 0003 (arquivos intactos) e não refaz nenhuma tabela:
-- só cria tabelas, índices, gatilhos e uma visão de auditoria novos e troca o gatilho
-- `run_event_execucao_existe` da 0003.
-- `workspace_id` é a primeira coluna de toda tabela, de toda chave primária, única e estrangeira.
-- Nenhuma coluna de qualificação (estado de execução não é estado de qualificação).
-- Por que não há chave estrangeira em `investigation_run.prospecting_run_id`: o SQLite não acrescenta
-- uma chave estrangeira a uma tabela que já existe, e refazer `investigation_run` (que é pai de
-- `work_item`) dentro da transação desta migração falha ao confirmar, porque a violação adiada
-- da exclusão implícita do DROP TABLE não é desfeita pela tabela renomeada. O vínculo é por gatilho,
-- como o do `run_event` na 0003: a execução de prospecção só nasce apontando para uma ProspectingRun
-- do mesmo Workspace, e a ProspectingRun não se apaga nem muda de identidade.

-- ProspectingRun. O plano congelado (`plano`, o JSON canônico do QueryPlan da parte 1) e o hash dele
-- (`plano_sha256`) nunca mudam; `impressao`, `versoes`, `contagens`, `recusas`, `avisos`,
-- `orcamento_esgotado` e os totais são o resultado congelado da descoberta. `estado` só vai de
-- `previa_pronta` para `selecionada`, uma vez: a seleção cria as InvestigationRun dos escolhidos.
-- `duplicada_de` aponta para a execução de onde o plano foi copiado (a duplicação é uma execução nova,
-- com descoberta nova). `modo_selecao` (automática ou manual) não é do plano: não entra no hash.
CREATE TABLE prospecting_run (
    workspace_id TEXT NOT NULL,
    prospecting_run_id TEXT NOT NULL CHECK (prospecting_run_id <> ''),
    estado TEXT NOT NULL CHECK (estado IN ('previa_pronta', 'selecionada')),
    plano_sha256 TEXT NOT NULL CHECK (length(plano_sha256) = 64 AND plano_sha256 NOT GLOB '*[^0-9a-f]*'),
    plano TEXT NOT NULL CHECK (json_valid(plano) AND json_type(plano) = 'object' AND length(plano) <= 262144),
    duplicada_de TEXT CHECK (duplicada_de IS NULL OR duplicada_de <> ''),
    impressao TEXT NOT NULL CHECK (length(impressao) = 16),
    versoes TEXT NOT NULL CHECK (json_valid(versoes) AND json_type(versoes) = 'array' AND length(versoes) <= 65536),
    contagens TEXT NOT NULL CHECK (json_valid(contagens) AND json_type(contagens) = 'object' AND length(contagens) <= 4096),
    recusas TEXT NOT NULL CHECK (json_valid(recusas) AND json_type(recusas) = 'array' AND length(recusas) <= 65536),
    avisos TEXT NOT NULL CHECK (json_valid(avisos) AND json_type(avisos) = 'array' AND length(avisos) <= 65536),
    orcamento_esgotado INTEGER NOT NULL CHECK (orcamento_esgotado IN (0, 1)),
    total_candidatos INTEGER NOT NULL CHECK (total_candidatos >= 0),
    total_ambiguos INTEGER NOT NULL CHECK (total_ambiguos >= 0),
    modo_selecao TEXT CHECK (modo_selecao IS NULL OR modo_selecao IN ('automatica', 'manual')),
    total_selecionados INTEGER CHECK (total_selecionados IS NULL OR total_selecionados >= 1),
    criada_em TEXT NOT NULL CHECK (criada_em <> ''),
    selecionada_em TEXT CHECK (selecionada_em IS NULL OR selecionada_em <> ''),
    PRIMARY KEY (workspace_id, prospecting_run_id),
    CHECK ((estado = 'selecionada') = (modo_selecao IS NOT NULL)),
    CHECK ((estado = 'selecionada') = (total_selecionados IS NOT NULL)),
    CHECK ((estado = 'selecionada') = (selecionada_em IS NOT NULL)),
    CHECK (total_selecionados IS NULL OR total_selecionados <= total_candidatos),
    FOREIGN KEY (workspace_id, duplicada_de)
        REFERENCES prospecting_run (workspace_id, prospecting_run_id)
);

-- O plano congelado e o resultado da descoberta não mudam depois de criados; só a seleção, uma vez.
CREATE TRIGGER prospecting_run_identidade_imutavel BEFORE UPDATE OF
    workspace_id, prospecting_run_id, plano_sha256, plano, duplicada_de, impressao, versoes, contagens,
    recusas, avisos, orcamento_esgotado, total_candidatos, total_ambiguos, criada_em
ON prospecting_run
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- A única transição é `previa_pronta -> selecionada`, e a seleção gravada tem de bater com os
-- candidatos marcados (o gatilho confere a contagem; os identificadores batem pela chave estrangeira).
CREATE TRIGGER prospecting_run_selecao BEFORE UPDATE OF estado, modo_selecao, total_selecionados, selecionada_em
ON prospecting_run
BEGIN
    SELECT RAISE(ABORT, 'transicao_invalida')
    WHERE OLD.estado <> 'previa_pronta' OR NEW.estado <> 'selecionada';
    SELECT RAISE(ABORT, 'selecao_incoerente') WHERE NEW.total_selecionados IS NOT (
        SELECT COUNT(*) FROM prospecting_candidate
        WHERE workspace_id = NEW.workspace_id AND prospecting_run_id = NEW.prospecting_run_id
          AND selecionado = 1
    );
END;

-- Uma ProspectingRun não se apaga: o RunEvent e as InvestigationRun dela dependem do registro.
CREATE TRIGGER prospecting_run_nao_apaga BEFORE DELETE ON prospecting_run
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- A prévia: os candidatos que a descoberta promoveu (`grupo` = `candidato`, na ordem dela) e os
-- ambíguos, que nunca são promovidos nem escolhidos. `dados` é o candidato resolvido (JSON, sem
-- segredo: só campos de catálogo). `selecionado` e `investigation_run_id` andam juntos e só mudam
-- uma vez, na seleção, que cria uma InvestigationRun por candidato escolhido.
CREATE TABLE prospecting_candidate (
    workspace_id TEXT NOT NULL,
    prospecting_run_id TEXT NOT NULL,
    grupo TEXT NOT NULL CHECK (grupo IN ('candidato', 'ambiguo')),
    posicao INTEGER NOT NULL CHECK (posicao >= 0),
    identidade TEXT NOT NULL CHECK (identidade <> '' AND length(identidade) <= 200),
    dados TEXT NOT NULL CHECK (json_valid(dados) AND json_type(dados) = 'object' AND length(dados) <= 16384),
    selecionado INTEGER NOT NULL DEFAULT 0 CHECK (selecionado IN (0, 1)),
    investigation_run_id TEXT CHECK (investigation_run_id IS NULL OR investigation_run_id <> ''),
    PRIMARY KEY (workspace_id, prospecting_run_id, grupo, posicao),
    UNIQUE (workspace_id, prospecting_run_id, identidade),
    UNIQUE (workspace_id, investigation_run_id),
    CHECK ((selecionado = 1) = (investigation_run_id IS NOT NULL)),
    CHECK (grupo = 'candidato' OR selecionado = 0),
    FOREIGN KEY (workspace_id, prospecting_run_id)
        REFERENCES prospecting_run (workspace_id, prospecting_run_id),
    FOREIGN KEY (workspace_id, investigation_run_id)
        REFERENCES investigation_run (workspace_id, investigation_run_id)
);

-- Candidato só entra junto com a ProspectingRun (na criação, antes da seleção).
CREATE TRIGGER prospecting_candidate_so_na_previa BEFORE INSERT ON prospecting_candidate
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE NOT EXISTS (
        SELECT 1 FROM prospecting_run
        WHERE workspace_id = NEW.workspace_id AND prospecting_run_id = NEW.prospecting_run_id
          AND estado = 'previa_pronta'
    );
END;

-- A identidade e o conteúdo do candidato não mudam.
CREATE TRIGGER prospecting_candidate_identidade_imutavel BEFORE UPDATE OF
    workspace_id, prospecting_run_id, grupo, posicao, identidade, dados
ON prospecting_candidate
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- A marca de seleção vai de 0 para 1 uma vez, enquanto a ProspectingRun está em `previa_pronta`, e
-- nunca volta. A nova InvestigationRun tem de ser da mesma ProspectingRun.
CREATE TRIGGER prospecting_candidate_selecao BEFORE UPDATE OF selecionado, investigation_run_id
ON prospecting_candidate
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel')
    WHERE OLD.selecionado <> 0 OR NEW.selecionado <> 1 OR NOT EXISTS (
        SELECT 1 FROM prospecting_run
        WHERE workspace_id = NEW.workspace_id AND prospecting_run_id = NEW.prospecting_run_id
          AND estado = 'previa_pronta'
    );
    SELECT RAISE(ABORT, 'selecao_incoerente') WHERE NOT EXISTS (
        SELECT 1 FROM investigation_run
        WHERE workspace_id = NEW.workspace_id AND investigation_run_id = NEW.investigation_run_id
          AND tipo_origem = 'prospeccao' AND prospecting_run_id = NEW.prospecting_run_id
    );
END;

CREATE TRIGGER prospecting_candidate_nao_apaga BEFORE DELETE ON prospecting_candidate
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- A listagem da prévia e a busca de uma identidade escolhida usam a chave única e a primária.

-- O vínculo da execução de investigação com a prospecção de onde nasceu (no lugar da chave
-- estrangeira, veja o cabeçalho): a execução NOVA de prospecção só nasce apontando para uma
-- ProspectingRun que existe no mesmo Workspace.
-- A 0003 deixava gravar `tipo_origem = 'prospeccao'` sem ProspectingRun (a tabela nem existia): essas
-- execuções legadas continuam no banco, intactas (a migração não apaga nem inventa ProspectingRun).
-- O gatilho só vale para a linha que ainda não existe: repetir a inserção de uma execução que já está
-- gravada é decidido por `ON CONFLICT DO NOTHING` e pela comparação do adaptador (igual: nada muda;
-- diferente: ConflitoDeIdentidade), como para qualquer outra origem, e não vira `alvo_inexistente`.
CREATE TRIGGER investigation_run_prospeccao_existe BEFORE INSERT ON investigation_run
WHEN NEW.tipo_origem = 'prospeccao' AND NOT EXISTS (
    SELECT 1 FROM investigation_run
    WHERE workspace_id = NEW.workspace_id AND investigation_run_id = NEW.investigation_run_id
)
BEGIN
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM prospecting_run
        WHERE workspace_id = NEW.workspace_id AND prospecting_run_id = NEW.prospecting_run_id
    );
END;

-- Auditoria das execuções legadas de prospecção que não têm ProspectingRun (a consulta que o
-- `PRAGMA foreign_key_check` não faz, porque o vínculo é por gatilho): vazia num banco que nasceu na
-- 0004; num banco que veio da 0003, lista o que ficou sem origem, para o dono decidir.
CREATE VIEW investigation_run_prospeccao_orfa AS
SELECT i.workspace_id, i.investigation_run_id, i.prospecting_run_id
FROM investigation_run AS i
WHERE i.tipo_origem = 'prospeccao' AND NOT EXISTS (
    SELECT 1 FROM prospecting_run AS p
    WHERE p.workspace_id = i.workspace_id AND p.prospecting_run_id = i.prospecting_run_id
);

-- O RunEvent passa a aceitar a execução de prospecção: o gatilho da 0003 só conferia a
-- InvestigationRun e recusava `prospecting_run` (a 0003 já dizia que a #154 o trocaria).
DROP TRIGGER run_event_execucao_existe;

CREATE TRIGGER run_event_execucao_existe BEFORE INSERT ON run_event
BEGIN
    SELECT RAISE(ABORT, 'alvo_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM investigation_run
        WHERE NEW.tipo_execucao = 'investigation_run'
          AND workspace_id = NEW.workspace_id AND investigation_run_id = NEW.execucao_id
    ) AND NOT EXISTS (
        SELECT 1 FROM prospecting_run
        WHERE NEW.tipo_execucao = 'prospecting_run'
          AND workspace_id = NEW.workspace_id AND prospecting_run_id = NEW.execucao_id
    );
END;
