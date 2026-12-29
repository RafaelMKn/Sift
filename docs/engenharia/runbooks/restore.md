# Runbook: backup e restore

Duas coisas têm backup: a pasta `saida/` (dado real do Beta, com os dois bancos SQLite em `saida/banco/`, quando existirem) e, quando existir, o banco Postgres. Decisão e motivos: [ADR 0008](../../adr/0008-persistencia-e-isolamento.md).

## Backup de `saida/`

Feche a aplicação (`./subir.sh`) antes: o backup não é uma fotografia atômica do diretório.

```bash
sift backup saida/ ~/backups-sift/          # nome automático sift-backup-<UTC>.tar.gz
sift backup saida/ ~/backups-sift/hoje.tar.gz
```

Os bancos SQLite de `saida/banco/` entram pela API de backup online do SQLite, nunca como cópia do arquivo aberto, e são conferidos antes de entrar no backup (`integrity_check`, contagens e checksum; detalhes em [persistência local](../persistencia.md#bancos-sqlite-do-beta-local-backup-e-restore-103)). O comando recusa, com o motivo, um banco com integridade comprometida, um só dos dois bancos e qualquer outro arquivo SQLite dentro de `saida/`. O comando imprime o caminho do arquivo. Ele recusa destino dentro de `saida/` e link simbólico dentro de `saida/`; ignora os temporários `.*.tmp` da escrita atômica; só renomeia o arquivo final depois de gravado e `fsync`ado, então uma queda não deixa um backup truncado com nome válido. O arquivo contém `dados/…` e `MANIFESTO.json` (SHA-256 e tamanho de cada arquivo). Guarde-o fora da máquina: ele contém URLs e análises de clientes e **não é criptografado**.

## Cópias com páginas de site

O backup pode guardar páginas já excluídas do banco ativo até o descarte da cópia. Registre o instante de criação em UTC. Descarte manualmente cada cópia com conteúdo bruto até completar sete dias (168 horas), inclusive cópias de implantação, pastas anteriores e cópias de ensaio. A restauração não reinicia o prazo da cópia de origem.

Antes do limite, gere uma cópia mais recente e valide a restauração em diretório isolado com uma versão compatível com a reversão, a migração `snapshots/0003` e a [retenção](../persistencia-sqlite.md#descarte-de-páginas-de-site). Confirme a integridade, os comprovantes e a leitura dos Claims. Se faltar uma cópia recente, validada e compatível, bloqueie o uso real e avise a condução antes do vencimento. O Sift não apaga backups automaticamente.

Para reverter, suspenda o serviço e o agendamento, restaure em área isolada e só retome após as verificações. Preserve comprovantes e prazos. Voltar o código não recupera conteúdo descartado. Uma versão que desconheça esses comprovantes não serve para a reversão.

## Restaurar `saida/`

```bash
sift restaurar ~/backups-sift/hoje.tar.gz saida/
```

- Destino inexistente ou vazio: restaura direto.
- Destino com conteúdo: o comando recusa. Com `--substituir`, a pasta atual é preservada como `saida.anterior-<UTC>-<id>` (ao lado de `saida/`) e a restaurada ocupa o lugar. Nada é apagado; descarte a `.anterior-*` à mão depois de conferir.
- A extração acontece numa pasta de preparo (`.saida.restaurando-*`) e só vira `saida/` depois de cada arquivo bater com o manifesto. O gzip é lido inteiro, até o rodapé (CRC e tamanho), antes de extrair qualquer arquivo. Arquivo adulterado, truncado (inclusive só no rodapé gzip), sem manifesto ou com caminho fora de `dados/` é recusado e o destino fica intocado (exit 1). Com banco no backup, a restauração refaz `integrity_check`, contagens por tabela e checksum nos bancos extraídos e recusa, antes de trocar o destino, o banco que não confere com a seção `bancos` do manifesto, que falta ou que tem Snapshot sem conteúdo e sem comprovante coerente. A retenção roda por Workspace ainda na área isolada, depois da conferência do manifesto e antes de trocar o destino. A cópia de origem permanece intacta.
- No POSIX, a restauração preserva as permissões ordinárias, mas descarta setuid, setgid e sticky: o conteúdo do tar não deve conceder privilégios especiais aos arquivos ou diretórios restaurados.
- O backup não tem os pedidos de [exclusão de contato](operacao-beta.md#apagar-um-contato) feitos depois dele. Se ele for anterior a um pedido, repita a exclusão antes de subir a aplicação.

O resultado esperado é `Restaurado em:`, e ele basta para a restauração: o comando só mostra essa linha depois de conferir cada arquivo com o manifesto. Com bancos, rode também `sift retencao-paginas --saida saida/ --workspace beta --simular` no destino isolado. Repita para cada Workspace. Se houver pendências, não libere acesso até regularizar.

A comparação integral abaixo é opcional, só no Linux e só para cópia sem página de site vencida; nela, imprime `igual`. Com página vencida na cópia, a restauração a descarta depois de conferir o manifesto, e `snapshots.sqlite3` deixa de ter os mesmos bytes: a diferença é o descarte, e a conferência é o `--simular` acima. Sem página vencida, os dois bancos ficam idênticos ao manifesto.

```bash
(
  set -euo pipefail
  BACKUP=${BACKUP:-$HOME/backups-sift/hoje.tar.gz}
  SAIDA=${SAIDA:-saida}
  [ -f "$BACKUP" ] || { echo "ERRO: backup ausente: $BACKUP" >&2; exit 1; }
  [ -d "$SAIDA" ] || { echo "ERRO: pasta restaurada ausente: $SAIDA" >&2; exit 1; }
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  python3 -c 'import gzip, json, sys, tarfile
with open(sys.argv[1], "rb") as f:
    with gzip.GzipFile(fileobj=f) as gz:
        while gz.read(1 << 20):
            pass
    f.seek(0)
    with tarfile.open(fileobj=f, mode="r:gz") as tar:
        arquivos = json.load(tar.extractfile("MANIFESTO.json"))["arquivos"]
for rel in sorted(arquivos):
    sys.stdout.write(arquivos[rel]["sha256"] + "  ./" + rel + "\0")' "$BACKUP" > "$tmp/esperado.sha"
  (cd "$SAIDA" && find . -type f -regextype posix-extended ! -regex '.*/\.[^/]+\.[0-9a-f]{32}\.tmp' -print0 | LC_ALL=C sort -z | xargs -r0 sha256sum -z) > "$tmp/restaurado.sha"
  cmp -s "$tmp/esperado.sha" "$tmp/restaurado.sha" || { echo "ERRO: $SAIDA difere do manifesto de $BACKUP" >&2; exit 1; }
  echo igual
)
```

O bloco só compara depois que as duas leituras terminam com sucesso: backup ausente, backup truncado ou ilegível, pasta restaurada ausente, arquivo a mais, arquivo faltando ou com bytes diferentes saem com código 1 e não imprimem `igual`. A referência é o manifesto do backup, não a pasta anterior (que pode ter conteúdo posterior ao backup). O `find` deixa de fora só os temporários da escrita atômica (`.<nome>.<32 hex>.tmp`), os mesmos que o backup não grava; arquivo comum `.tmp` entra na conferência. O bloco usa GNU findutils e coreutils.

Depois da validação, abra o app e confira a fila e o histórico de lotes.

## Banco Postgres

`sift db migrar` já grava um `pg_dump` (formato custom) antes de migrar um banco existente, por padrão em `~/.sift/backups/sift-db-<UTC>.dump` (`--backup-dir` muda a pasta). Para voltar atrás, restaure o dump; não existe migração `down`:

```bash
pg_restore --clean --if-exists --no-owner --dbname "$DATABASE_URL" ~/.sift/backups/sift-db-<UTC>.dump
```

Rode em banco descartável primeiro se houver dúvida. `pg_restore --clean` apaga os objetos antes de recriá-los.

## Migração recusada por checksum

`Migração <versão> foi editada depois de aplicada`: alguém alterou um `.sql` já aplicado. Restaure o arquivo original (`git checkout <ref> -- src/raio_x/db/migrations/<versão>.sql`) e coloque a correção numa migração nova. Não atualize `schema_migracao.checksum` à mão sem entender a divergência: o banco e o arquivo deixaram de descrever o mesmo esquema.

## O que este runbook não cobre

Backup remoto/agendado, criptografia do arquivo e restore parcial (um arquivo só). Para um arquivo só, extraia com `tar -xzf <backup> dados/<caminho>` e confira o hash no `MANIFESTO.json`.
