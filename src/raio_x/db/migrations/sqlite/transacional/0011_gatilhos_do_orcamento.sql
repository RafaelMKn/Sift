-- Gatilhos que protegem o orçamento compartilhado contra SQL direto (#262; contrato em
-- docs/engenharia/persistencia-sqlite.md e docs/engenharia/orquestracao.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008). Só ACRESCENTA gatilhos; não toca na 0001 a 0010 nem em dado existente.

-- Recusam o INSERT OR REPLACE antes de ele apagar a linha: valem com recursive_triggers ligado ou
-- desligado. Cada um cobre todas as chaves da tabela e o rowid informado. Sem rowid no comando, o
-- valor de NEW.rowid é indefinido (-1 nas versões atuais): o -1 não conta como coincidência.
CREATE TRIGGER orcamento_sem_substituir BEFORE INSERT ON orcamento
WHEN EXISTS (
    SELECT 1 FROM orcamento
    WHERE (workspace_id = NEW.workspace_id AND orcamento_id = NEW.orcamento_id)
       OR (NEW.rowid <> -1 AND rowid = NEW.rowid)
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER orcamento_reserva_sem_substituir BEFORE INSERT ON orcamento_reserva
WHEN EXISTS (
    SELECT 1 FROM orcamento_reserva
    WHERE (workspace_id = NEW.workspace_id AND orcamento_id = NEW.orcamento_id
           AND (reserva_id = NEW.reserva_id OR work_item_id = NEW.work_item_id))
       OR (NEW.rowid <> -1 AND rowid = NEW.rowid)
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER orcamento_gasto_sem_substituir BEFORE INSERT ON orcamento_gasto
WHEN EXISTS (
    SELECT 1 FROM orcamento_gasto
    WHERE (workspace_id = NEW.workspace_id AND orcamento_id = NEW.orcamento_id
           AND (reserva_id = NEW.reserva_id OR work_item_id = NEW.work_item_id))
       OR (NEW.rowid <> -1 AND rowid = NEW.rowid)
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER orcamento_violacao_sem_substituir BEFORE INSERT ON orcamento_violacao
WHEN EXISTS (
    SELECT 1 FROM orcamento_violacao
    WHERE (workspace_id = NEW.workspace_id AND orcamento_id = NEW.orcamento_id
           AND reserva_id = NEW.reserva_id AND dimensao = NEW.dimensao)
       OR (NEW.rowid <> -1 AND rowid = NEW.rowid)
)
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- O orçamento aberto não se apaga, mesmo sem reserva nem gasto.
CREATE TRIGGER orcamento_sem_delete BEFORE DELETE ON orcamento
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- O `UPDATE OR REPLACE` do rowid apagaria outro orçamento.
CREATE TRIGGER orcamento_rowid_imutavel BEFORE UPDATE ON orcamento
WHEN NEW.rowid <> OLD.rowid
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- O total confirmado não diminui.
CREATE TRIGGER orcamento_confirmado_nao_diminui BEFORE UPDATE OF
    confirmado_acoes, confirmado_ms, confirmado_bytes, confirmado_tokens
ON orcamento
WHEN NEW.confirmado_acoes < OLD.confirmado_acoes OR typeof(NEW.confirmado_acoes) NOT IN ('integer', 'real')
  OR NEW.confirmado_ms < OLD.confirmado_ms OR typeof(NEW.confirmado_ms) NOT IN ('integer', 'real')
  OR NEW.confirmado_bytes < OLD.confirmado_bytes OR typeof(NEW.confirmado_bytes) NOT IN ('integer', 'real')
  OR NEW.confirmado_tokens < OLD.confirmado_tokens OR typeof(NEW.confirmado_tokens) NOT IN ('integer', 'real')
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- A reserva só muda pelo vínculo ao lease; dono e estimativa são os da admissão.
CREATE TRIGGER orcamento_reserva_admissao_imutavel BEFORE UPDATE OF
    workspace_id, orcamento_id, reserva_id, dono,
    estimativa_acoes, estimativa_ms, estimativa_bytes, estimativa_tokens, criada_em
ON orcamento_reserva
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

-- O mesmo que `orcamento_reserva_item_do_dono` (0008), no INSERT.
CREATE TRIGGER orcamento_reserva_item_do_dono_ao_inserir BEFORE INSERT ON orcamento_reserva
WHEN NEW.work_item_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'vinculo_incoerente') WHERE NOT EXISTS (
        SELECT 1 FROM work_item
        WHERE workspace_id = NEW.workspace_id AND work_item_id = NEW.work_item_id
          AND investigation_run_id = NEW.dono
    );
END;

-- Execução e item não se apagam. Com recursive_triggers ligado (as conexões do Sift), isto também
-- recusa o INSERT OR REPLACE, por qualquer chave (#248). Um gatilho de INSERT recusaria junto o
-- `ON CONFLICT DO NOTHING` que o adaptador usa para repetir sem efeito.
CREATE TRIGGER investigation_run_sem_delete BEFORE DELETE ON investigation_run
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;

CREATE TRIGGER work_item_sem_delete BEFORE DELETE ON work_item
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
