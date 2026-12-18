# 0008 · Persistência local, migrações e isolamento por workspace

Status: Aceita

## Contexto

O Beta guarda o estado em arquivos (`saida/resultado.json`, `saida/workspace/*.json`, `saida/lotes/historico.json`); o Postgres do [ADR 0003](0003-banco-de-dados-postgres.md) existe como importador e foi adiado para a Fase 2. Antes do EF.15, uma migração editada depois de aplicada passava em silêncio, não havia backup nem restore de `saida/` (o dado real do Beta) e metade das escritas de JSON não era atômica. A escolha do banco transacional **segue em issues posteriores**; este ADR não a antecipa.

## Decisão

- **Migração aplicada é imutável.** `schema_migracao.checksum` guarda o SHA-256 do `.sql` (com fim de linha normalizado). Arquivo diferente do registrado, ou aplicado e removido da pasta, aborta `db migrar` com `MigracaoAlterada` antes de aplicar qualquer outra. Linhas anteriores ao EF.15 (sem checksum) são adotadas uma vez com o checksum atual.
- **Forward-only.** Não há `down`. Correção de esquema é migração nova. O retorno é restaurar o backup.
- **Backup antes de migrar.** `sift db migrar` faz `pg_dump` (formato custom, modo 0600) quando o banco já tinha sido migrado e há migração pendente. Sem `pg_dump` ou com falha dele, a migração não roda (`--sem-backup` é a saída explícita, por conta e risco de quem a usa). Banco novo e "nada pendente" não geram dump.
- **JSON do workspace é gravado por `raio_x.arquivos.gravar_json_atomico`:** temporário na mesma pasta, `fsync`, `os.replace` e `fsync` da pasta. Falha antes do `replace` deixa o arquivo anterior intacto. Um teste de engenharia reprova `json.dump` ou `write_text(json.dumps(...))` novo em `src/raio_x`.
- **`versao_esquema`** é o campo de versão dos JSON de workspace, e o leitor do histórico de lotes recusa versão desconhecida (hoje o único que valida). Ver [persistência](../engenharia/persistencia.md) para o estado de cada arquivo.
- **Backup de `saida/`:** `sift backup` / `sift restaurar`, um `.tar.gz` com manifesto SHA-256; a restauração confere tudo antes de trocar o destino.
- **Isolamento: toda entidade nova carrega `workspace_id`.** Vale para tabela criada em migração a partir da `0002` (um teste de engenharia reprova `CREATE TABLE` sem a coluna) e para arquivo ou documento novo de workspace. Chave única e consulta sempre incluem `workspace_id`. Hoje há um só workspace (a operação da FluxMind), então o valor é constante; o que se preserva é a possibilidade de multi-tenant na Fase 2 sem reescrever dado.

## Consequências

- As tabelas da `0001` **não** têm `workspace_id`. É dívida conhecida e isenta nominalmente no teste; uma migração nova a quita, sem editar a `0001`.
- O backup de `saida/` não é uma fotografia atômica do diretório: feche o app antes. Cada arquivo é lido íntegro porque as escritas são atômicas.
- `pg_dump` vira dependência operacional de quem roda `db migrar` em banco existente.
- Sem escolha de banco aqui: se outro armazenamento for escolhido, a política (imutabilidade, backup antes de migrar, `workspace_id`) permanece e os mecanismos são reimplementados.

## Histórico

- **Aceita** — EF.15.
