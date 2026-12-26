-- #353. Sem página, trecho ou URL. Reversão por restauração isolada compatível.
-- Uma reativação só pode ser lida depois de confirmada a referência indicada.
ALTER TABLE conteudo ADD COLUMN reativado_por TEXT;

CREATE TABLE descarte_pagina (
    workspace_id TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    tamanho INTEGER NOT NULL CHECK (tamanho > 0),
    ultima_coleta TEXT NOT NULL,
    descartado_em TEXT NOT NULL,
    comprovante TEXT NOT NULL CHECK (length(comprovante) = 64),
    PRIMARY KEY (workspace_id, sha256)
);

-- Uma nova gravação invalida o comprovante no mesmo commit, inclusive por SQL.
CREATE TRIGGER invalidar_descarte AFTER INSERT ON conteudo
BEGIN
    DELETE FROM descarte_pagina
    WHERE workspace_id = NEW.workspace_id AND sha256 = NEW.sha256;
END;
