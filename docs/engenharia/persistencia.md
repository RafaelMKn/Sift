# Persistência local (EF.15)

Decisão em [ADR 0008](../adr/0008-persistencia-e-isolamento.md); operação em [restore](runbooks/restore.md).

## Escrita de JSON

Use `raio_x.arquivos.gravar_json_atomico(caminho, dados, versao_esquema=N)`. Não chame `json.dump` nem `write_text(json.dumps(...))` em `src/raio_x`: `tests/engenharia/test_ef_15_persistencia.py` varre o AST e reprova. Desvios herdados ficam em `LINHA_DE_BASE` (arquivo, função, motivo); a lista só encolhe. O helper também serve a quem precisa de bytes (`gravar_bytes_atomico`). Em POSIX, novos arquivos nascem com permissão 0600 (ou mais restrita pelo umask); substituições preservam a permissão existente. O backup e o restore preservam os bits de permissão ordinários de arquivos e diretórios, incluindo a raiz.

Arquivos de `saida/` e o que carregam hoje:

| Arquivo | Campo de versão | Observação |
| --- | --- | --- |
| `lotes/historico.json` | `versao_esquema: 1` | Arquivo sem o campo (legado) é lido como 1 e ganha o campo na próxima escrita. Versão diferente de 1 é recusada como histórico corrompido, sem sobrescrever. |
| `workspace/portfolio.json` | `versao_esquema: 1` | A leitura aceita o nome legado `versao_schema`; se os dois campos vierem com valores diferentes, o arquivo é recusado. A próxima escrita grava só `versao_esquema`. Versão diferente de 1 é recusada sem sobrescrever: a versão mais nova (ou menor que 1) vira `PortfolioVersaoNaoSuportada` (subclasse de `PortfolioCorrompido`), com a mensagem de versão; o resto, portfólio corrompido. |
| `workspace/config_ia.json` | envelope, versão 2 | `{"versao_esquema": 2, "dados": {"provedor_ativo": ..., "modelos": ...}}`. O objeto sem envelope é a versão 1 legada: continua legível e ganha o envelope na próxima escrita. As chaves de `dados` seguem fechadas (`tests/test_provedores_ia.py`, `tests/test_web_config_ia.py`). |
| `resultado.json` (e `<lote>/resultado.json`, `consultas/<id>/resultado.json`) | envelope, versão 2 | `{"versao_esquema": 2, "dados": [registros]}`. A lista na raiz é a versão 1 legada e continua legível em pipeline, web e `sift db importar`. |

### Envelope de esquema (#5)

Use `gravar_json_versionado(caminho, dados, versao_esquema=N)` e `ler_json_versionado(caminho, versao_suportada=N)`; para `resultado.json`, `gravar_json_resultado` e `ler_json_resultado`. A versão 1 é sempre o formato anterior, sem envelope; por isso o envelope começa na versão 2. O leitor:

- devolve o conteúdo inteiro quando não há envelope (raiz que não é objeto ou objeto sem `versao_esquema`); o chamador valida a estrutura;
- recusa com `VersaoEsquemaNaoSuportada` (subclasse de `ValueError`) a versão maior que a suportada, com a mensagem `<arquivo> usa a versão de esquema N, mais nova que a suportada (M). Atualize o Sift; o arquivo não foi alterado.`, e a versão menor que a suportada declarada em envelope;
- recusa com `ValueError` o campo não inteiro e o envelope com chaves diferentes de `versao_esquema` e `dados`.
- trata como JSON inválido (`ValueError`, como o JSON malformado) o arquivo aninhado além do limite de recursão do interpretador, com a mensagem `<arquivo>: JSON inválido (aninhamento excessivo).`; `conferir_resultado_gravavel` o considera ilegível e, portanto, substituível.

As mensagens citam só o nome do arquivo, nunca o caminho. Na API, `config_ia.json` de versão mais nova vira `ConfigIAVersaoNaoSuportada` (subclasse de `ConfigIACorrompida`) e `resultado.json` de versão mais nova vira `VersaoEsquemaNaoSuportada`; `portfolio.json` de versão mais nova vira `PortfolioVersaoNaoSuportada`; os três respondem 500 com essa mensagem. Quem lê antes de gravar (configuração de IA, portfólio, verificação e análise) não sobrescreve o arquivo recusado. A coleta (`sift coletar`, `sift rodar` e o lote da web) não lê o `resultado.json` anterior, mas chama `conferir_resultado_gravavel` antes da rede e antes de gravar `md/`: com versão mais nova, levanta `VersaoEsquemaNaoSuportada` e não toca na pasta; arquivo ausente, legado, vigente ou ilegível segue substituível. Na CLI a conferência vem antes de abrir o navegador, e no lote da web vem antes do portfólio seed e de `metricas_rodada.json`. Em `coletar`, `rodar`, `verificar`, `analisar` e `db importar`, a CLI mostra `Execução recusada: <motivo>` no stderr e sai com código 1, sem traceback. Versão declarada que não é inteira em `resultado.json` (`VersaoEsquemaInvalida`) ou em `portfolio.json` (`PortfolioVersaoInvalida`, subclasse de `PortfolioCorrompido`) segue a mesma recusa em `verificar`, `analisar` e `rodar`, com o motivo `<arquivo>: versão de esquema inválida.`, sem o valor e sem o caminho completo. O motivo da CLI não repete a versão recebida: para versão inteira diferente da suportada ele é `<arquivo>: versão de esquema não suportada por esta versão do Sift (suportada: M). O arquivo não foi alterado.`, e a guarda de gravação (`conferir_resultado_gravavel`) usa essa mesma mensagem já na exceção. A mensagem de `VersaoEsquemaNaoSuportada` do leitor, acima, com a versão N, segue valendo para a API e a web.

Depois que uma versão nova grava `config_ia.json`, `resultado.json` ou `portfolio.json`, uma versão do Sift anterior ao envelope não os lê mais, por dois motivos diferentes. `lotes/historico.json` não entra:

- **Envelope** (`config_ia.json`, `resultado.json`): a versão anterior espera o formato sem envelope. Em `config_ia.json`, ela exige exatamente as chaves `provedor_ativo` e `modelos`; o objeto `{"versao_esquema": 2, "dados": ...}` tem outras, e o arquivo vira configuração corrompida (`ConfigIACorrompida`). Em `resultado.json`, ela espera uma lista de registros na raiz; o envelope é um objeto, e a verificação falha com erro de tipo, sem mensagem de versão.
- **Campo renomeado** (`portfolio.json`): não há envelope, só o nome do campo de versão. A versão nova grava `versao_esquema` e descarta `versao_schema`; a anterior só reconhece `versao_schema` e recusa o arquivo como portfólio corrompido (`PortfolioCorrompido`, motivo "versão de esquema inválida").
- **Sem efeito** (`lotes/historico.json`): o campo é `versao_esquema: 1` na versão anterior e na nova, e `lotes.py`, que lê e valida esse campo, não mudou entre elas.

O [rollback](runbooks/rollback.md) cobre isso: restaura o backup de `saida/` feito na implantação antes de voltar o código. Fora dele, restaure o backup à mão (veja [restore](runbooks/restore.md)).

A escrita atômica vale para os quatro. `python -m raio_x.coleta` grava `resultado.json` pelo mesmo helper (`gravar_json_resultado`: envelope versão 2, escrita atômica) e confere `conferir_resultado_gravavel` antes de abrir o navegador e de gravar os `.md`: com versão mais nova, mostra `Execução recusada: <mensagem>` no stderr, sai com código 1 e não altera a pasta; arquivo legado (versão 1, sem envelope), vigente ou ilegível é substituído. Planilha ausente ou sem a coluna `url_bruta` e argumentos errados saem com código 2, sem traceback.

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
