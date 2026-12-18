# Persistência local (EF.15)

Decisão em [ADR 0008](../adr/0008-persistencia-e-isolamento.md); operação em [restore](runbooks/restore.md).

## Escrita de JSON

Use `raio_x.arquivos.gravar_json_atomico(caminho, dados, versao_esquema=N)`. Não chame `json.dump` nem `write_text(json.dumps(...))` em `src/raio_x`: `tests/engenharia/test_ef_15_persistencia.py` varre o AST e reprova. Desvios herdados ficam em `LINHA_DE_BASE` (arquivo, função, motivo); a lista só encolhe. O helper também serve a quem precisa de bytes (`gravar_bytes_atomico`). Em POSIX, novos arquivos nascem com permissão 0600 (ou mais restrita pelo umask); substituições preservam a permissão existente. O backup e o restore preservam os bits de permissão ordinários de arquivos e diretórios, incluindo a raiz.

Arquivos de `saida/` e o que carregam hoje:

| Arquivo | Campo de versão | Observação |
| --- | --- | --- |
| `lotes/historico.json` | `versao_esquema: 1` | Arquivo sem o campo (legado) é lido como 1 e ganha o campo na próxima escrita. Versão diferente de 1 é recusada como histórico corrompido, sem sobrescrever. |
| `workspace/portfolio.json` | `versao_schema: 1` | Nome legado, fixado por testes e dados existentes. Renomear exige migrar o arquivo e atualizar `tests/test_portfolio.py`. |
| `workspace/config_ia.json` | nenhum | Contrato de chaves fechado (`provedor_ativo`, `modelos`), afirmado por `tests/test_provedores_ia.py` e `tests/test_web_config_ia.py`. Pendente. |
| `resultado.json` (e `<lote>/resultado.json`) | nenhum | Lista JSON na raiz; versionar muda o formato lido por pipeline, web e banco. Pendente. |

A escrita atômica vale para os quatro. A leitura de `lotes/historico.json` é o único ponto que valida a versão.

## Migrações

`src/raio_x/db/migracoes.py`: checksum SHA-256 por arquivo, política forward-only, `pendentes()` sem efeito colateral e `fazer_dump()`. O CLI adota checksums legados em transação mesmo sem SQL pendente; essa adoção não exige dump. O comando é `sift db migrar [--backup-dir DIR] [--sem-backup]`. Códigos de saída: 0 ok, 1 migração editada ou `pg_dump` falhou, 2 `pg_dump` ausente ou `DATABASE_URL` ausente.

Migração nova: arquivo `NNNN_nome.sql` com número maior que o último; nunca edite um aplicado. Tabela nova leva `workspace_id` (teste de engenharia).

### Migração publicada é imutável no PR (EF.21)

O checksum acima só age ao aplicar a migração num banco que já rodou a versão anterior. No PR, o [plugin `py-migracoes-imutaveis`](../../verificar.d/py-migracoes-imutaveis.sh) roda `scripts/checar-migracoes-imutaveis.py` no grupo `py` do `./verificar.sh` (job `python` do CI). Ele lê, com Git local, cada arquivo de `src/raio_x/db/migrations/` presente na base (`SIFT_DIFF_BASE`: no CI, o SHA base do PR ou o `before` do push; localmente, `origin/main`) e compara com a árvore de trabalho:

- conteúdo diferente: `Migração publicada editada`;
- arquivo ausente: `Migração publicada removida ou renomeada`;
- link simbólico ou diretório no lugar: `Migração publicada virou outro tipo de arquivo`;
- arquivo que não existe na base (migração nova) passa;
- diferença só de CRLF passa, como no checksum.

Não usa rede. A base precisa estar no clone: o job `python` faz checkout com `fetch-depth: 0`. Base ausente reprova (falha fechada); localmente, rode `git fetch origin main`. Base sem a pasta é bootstrap e passa.

```bash
bash verificar.d/py-migracoes-imutaveis.sh
.venv/bin/pytest -q tests/engenharia/test_ef_21_migracoes_imutaveis.py
```

## Backup de `saida/`

`sift backup <saida> <destino>` e `sift restaurar <arquivo> <saida> [--substituir]`, em `raio_x.db` (`criar_backup`, `restaurar_backup`). Formato: `.tar.gz` com `dados/…` e `MANIFESTO.json` (`versao_backup: 1`).

No POSIX, a restauração descarta os bits especiais setuid, setgid e sticky mesmo quando constam no tar, para não reaplicar privilégios especiais a partir do arquivo.

## Verificação

```bash
.venv/bin/pytest -q tests/engenharia/test_ef_15_persistencia.py \
  tests/test_persistencia_atomica.py tests/test_persistencia_workspace.py \
  tests/test_persistencia_backup.py tests/test_db_migracoes_checksum.py tests/test_db_migrar_backup.py
```

Os canários ficam em `tests/engenharia/fixtures/ef_15/` (`.txt`, fora do alcance de Ruff): escrita direta de JSON e tabela sem `workspace_id` falham; as versões conformes passam. Os testes `test_db_*` usam o Postgres embutido (`pgserver`) e dependem do `pg_dump` que ele traz.
