-- Escala do Fit de 0 a 10 e resultado por critério (#584; contrato na #583 e em
-- docs/engenharia/oportunidades.md e docs/engenharia/persistencia-sqlite.md).
-- Forward-only: não há `down`; o caminho de volta é o backup tirado antes da migração (`sift backup`,
-- ADR 0008).
-- Os dois `CHECK` antigos só ganham valores, então nenhuma linha gravada muda. Reconstruir as duas
-- tabelas exigiria desligar as chaves estrangeiras e copiar o histórico. Em vez disso, o texto de
-- cada `CHECK` é trocado no catálogo (`writable_schema`), que o SQLite documenta para mudanças que
-- não afetam o que está gravado. O executor (`raio_x.db.sqlite`) só deixa o catálogo gravável nesta
-- migração, e desfaz tudo se algo falhar.
-- A troca vem antes da tabela nova: criar a tabela muda a versão do esquema, e as conexões que já
-- estavam abertas releem o catálogo inteiro.

-- Cada texto antigo precisa existir exatamente uma vez; do contrário nada muda.
CREATE TEMP TABLE texto_antigo (
    vezes INTEGER NOT NULL CONSTRAINT texto_antigo_uma_vez CHECK (vezes = 1)
);
INSERT INTO texto_antigo SELECT coalesce((
    SELECT (length(sql) - length(replace(sql, 'nota IN (1, 3, 7, 10)', '')))
        / length('nota IN (1, 3, 7, 10)')
    FROM sqlite_master WHERE type = 'table' AND name = 'oportunidade_fit'
), 0);
INSERT INTO texto_antigo SELECT coalesce((
    SELECT (length(sql) - length(replace(sql, 'limiar_de_fit IN (1, 3, 7, 10)', '')))
        / length('limiar_de_fit IN (1, 3, 7, 10)')
    FROM sqlite_master WHERE type = 'table' AND name = 'qualification_policy'
), 0);
DROP TABLE texto_antigo;

PRAGMA writable_schema = ON;
UPDATE sqlite_master
SET sql = replace(sql, 'nota IN (1, 3, 7, 10)', 'nota IN (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10)')
WHERE type = 'table' AND name = 'oportunidade_fit';
UPDATE sqlite_master
SET sql = replace(sql, 'limiar_de_fit IN (1, 3, 7, 10)', 'limiar_de_fit IN (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)')
WHERE type = 'table' AND name = 'qualification_policy';
PRAGMA writable_schema = RESET;

-- O resultado de cada critério do Fit, na ordem em que a análise o recebeu. `sem_informacao` é o
-- único sem evidência; os outros dois apontam para uma evidência do próprio Fit.
CREATE TABLE oportunidade_fit_criterio (
    workspace_id TEXT NOT NULL CHECK (workspace_id <> ''),
    oportunidade_id TEXT NOT NULL CHECK (oportunidade_id <> ''),
    posicao INTEGER NOT NULL CHECK (typeof(posicao) = 'integer' AND posicao BETWEEN 1 AND 10),
    criterio TEXT NOT NULL CHECK (typeof(criterio) = 'text' AND criterio <> '' AND length(criterio) <= 2000),
    situacao TEXT NOT NULL CHECK (situacao IN ('atende', 'nao_atende', 'sem_informacao')),
    evidence_id TEXT,
    PRIMARY KEY (workspace_id, oportunidade_id, posicao),
    CHECK ((situacao = 'sem_informacao') = (evidence_id IS NULL)),
    FOREIGN KEY (workspace_id, oportunidade_id) REFERENCES oportunidade_fit (workspace_id, oportunidade_id),
    FOREIGN KEY (workspace_id, oportunidade_id, evidence_id)
        REFERENCES oportunidade_fit_evidencia (workspace_id, oportunidade_id, evidence_id)
) WITHOUT ROWID;

CREATE TRIGGER oportunidade_fit_criterio_so_na_abertura BEFORE INSERT ON oportunidade_fit_criterio
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel') WHERE EXISTS (
        SELECT 1 FROM oportunidade_vigencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    );
    SELECT RAISE(ABORT, 'referencia_inexistente') WHERE NOT EXISTS (
        SELECT 1 FROM oportunidade_fit
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
    ) OR (NEW.evidence_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM oportunidade_fit_evidencia
        WHERE workspace_id = NEW.workspace_id AND oportunidade_id = NEW.oportunidade_id
          AND evidence_id = NEW.evidence_id
    ));
END;

-- A única mudança aceita é a da exclusão de contato (#477): o marcador no texto do critério.
CREATE TRIGGER oportunidade_fit_criterio_imutavel_update BEFORE UPDATE ON oportunidade_fit_criterio
WHEN NOT (
    EXISTS (SELECT 1 FROM exclusao_de_contato AS e WHERE e.workspace_id = OLD.workspace_id AND e.concluida_em IS NULL)
    AND (NEW.workspace_id, NEW.oportunidade_id, NEW.posicao, NEW.situacao, NEW.evidence_id)
        IS (OLD.workspace_id, OLD.oportunidade_id, OLD.posicao, OLD.situacao, OLD.evidence_id)
    AND (NEW.criterio IS OLD.criterio
        OR (typeof(NEW.criterio) = 'text' AND instr(NEW.criterio, '[contato apagado]') > 0))
)
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;

CREATE TRIGGER oportunidade_fit_criterio_imutavel_delete BEFORE DELETE ON oportunidade_fit_criterio
BEGIN SELECT RAISE(ABORT, 'registro_imutavel'); END;
