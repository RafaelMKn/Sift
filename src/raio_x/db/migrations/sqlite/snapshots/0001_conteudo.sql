-- Conteúdo dos Snapshots (#102, ADR 0011 opção S1): BLOB num arquivo SQLite separado do transacional.
-- Endereçado por SHA-256 dentro do Workspace: o mesmo conteúdo em dois Workspaces são duas linhas.
-- O conteúdo é comprimido com zlib; o SHA-256 é o do conteúdo original e é conferido na leitura.
-- Forward-only: não há `down`. O caminho de volta é restaurar o backup anterior à migração.

CREATE TABLE conteudo (
    workspace_id TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    tamanho INTEGER NOT NULL CHECK (tamanho > 0),
    dados BLOB NOT NULL,
    criado_em TEXT NOT NULL,
    PRIMARY KEY (workspace_id, sha256)
);

-- Conteúdo é imutável por hash: não se reescreve. A remoção existe só para desfazer uma
-- gravação sem referência e para a retenção futura.
CREATE TRIGGER conteudo_imutavel BEFORE UPDATE ON conteudo
BEGIN
    SELECT RAISE(ABORT, 'registro_imutavel');
END;
