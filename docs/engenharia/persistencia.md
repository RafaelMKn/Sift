# Persistência local (EF.15)

Decisão em [ADR 0008](../adr/0008-persistencia-e-isolamento.md); operação em [restore](runbooks/restore.md).

## Escrita de JSON

Use `raio_x.arquivos.gravar_json_atomico(caminho, dados, versao_esquema=N)`. Não chame `json.dump` nem `write_text(json.dumps(...))` em `src/raio_x`: `tests/engenharia/test_ef_15_persistencia.py` varre o AST e reprova. Desvios herdados ficam em `LINHA_DE_BASE` (arquivo, função, motivo); a lista só encolhe. O helper também serve a quem precisa de bytes (`gravar_bytes_atomico`). Em POSIX, novos arquivos nascem com permissão 0600 (ou mais restrita pelo umask); substituições preservam a permissão existente. O backup e o restore preservam os bits de permissão ordinários de arquivos e diretórios, incluindo a raiz.

Arquivos de `saida/` e o que carregam hoje:

| Arquivo | Campo de versão | Observação |
| --- | --- | --- |
| `lotes/historico.json` | `versao_esquema: 1` | Arquivo sem o campo (legado) é lido como 1 e ganha o campo na próxima escrita. Versão diferente de 1 é recusada como histórico corrompido, sem sobrescrever. |
| `workspace/portfolio.json` | `versao_esquema: 2` | Cada oferta guarda `criterios`, de 1 a 10 textos sem repetição (#585). Repetido é o mesmo texto, sem contar maiúsculas nem espaços a mais; sinal, pontuação e acento contam. A versão 1, com o par `criterio_3` e `criterio_7`, é lida já convertida para a lista (se o segundo repetir o primeiro, fica um só) sem mudar o arquivo; a próxima escrita grava a versão 2. A leitura aceita o nome legado `versao_schema`; se os dois campos vierem com valores diferentes, o arquivo é recusado. A próxima escrita grava só `versao_esquema`. Outra versão é recusada sem sobrescrever: a mais nova que 2 (ou menor que 1) vira `PortfolioVersaoNaoSuportada` (subclasse de `PortfolioCorrompido`), com a mensagem de versão; o resto, portfólio corrompido. |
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

O mesmo vale para a versão 2 do `portfolio.json` (#585): um Sift anterior a ela recusa o arquivo como versão mais nova (`PortfolioVersaoNaoSuportada`), sem alterá-lo.

O [rollback](runbooks/rollback.md) cobre isso: restaura o backup de `saida/` feito na implantação antes de voltar o código. Fora dele, restaure o backup à mão (veja [restore](runbooks/restore.md)).

A escrita atômica vale para os quatro. `python -m raio_x.coleta` grava `resultado.json` pelo mesmo helper (`gravar_json_resultado`: envelope versão 2, escrita atômica) e confere `conferir_resultado_gravavel` antes de abrir o navegador e de gravar os `.md`: com versão mais nova, mostra `Execução recusada: <mensagem>` no stderr, sai com código 1 e não altera a pasta; arquivo legado (versão 1, sem envelope), vigente ou ilegível é substituído. Planilha ausente ou sem a coluna `url_bruta` e argumentos errados saem com código 2, sem traceback.

## Migrações

`src/raio_x/db/migracoes.py`: checksum SHA-256 por arquivo, política forward-only, `pendentes()` sem efeito colateral e `fazer_dump()`. O CLI adota checksums legados em transação mesmo sem SQL pendente; essa adoção não exige dump. O comando é `sift db migrar [--backup-dir DIR] [--sem-backup]`. Códigos de saída: 0 ok, 1 migração editada ou `pg_dump` falhou, 2 `pg_dump` ausente ou `DATABASE_URL` ausente.

Migração nova: arquivo `NNNN_nome.sql` com número maior que o último; nunca edite um aplicado. Tabela nova leva `workspace_id` (teste de engenharia).

### Migração publicada é imutável no PR

O checksum acima só age ao aplicar a migração num banco que já rodou a versão anterior. No PR, o [plugin `py-migracoes-imutaveis`](../../verificar.d/py-migracoes-imutaveis.sh) roda `scripts/checar-migracoes-imutaveis.py` no grupo `py` do `./verificar.sh` (job `python` do CI). Ele lê, com Git local, cada arquivo de `src/raio_x/db/migrations/` presente na base (`SIFT_DIFF_BASE`: no CI, o SHA base do PR ou o `before` do push; localmente, `origin/main`) e compara com a árvore de trabalho:

- conteúdo diferente: `Migração publicada editada`;
- arquivo ausente: `Migração publicada removida ou renomeada`;
- link simbólico ou diretório no lugar: `Migração publicada virou outro tipo de arquivo`;
- arquivo que não existe na base (migração nova) passa;
- diferença só de CRLF passa, como no checksum.

Não usa rede. A base precisa estar no clone: o job `python` faz checkout com `fetch-depth: 0`. Base ausente reprova (falha fechada); localmente, rode `git fetch origin main`. Base sem a pasta é bootstrap e passa.

```bash
bash verificar.d/py-migracoes-imutaveis.sh
.venv/bin/pytest -q tests/engenharia/test_migracoes_imutaveis.py
```

## Backup de `saida/`

`sift backup <saida> <destino>` e `sift restaurar <arquivo> <saida> [--substituir]`, em `raio_x.db` (`criar_backup`, `restaurar_backup`). Formato: `.tar.gz` com `dados/…` e `MANIFESTO.json` (`versao_backup: 1`).

No POSIX, a restauração descarta os bits especiais setuid, setgid e sticky mesmo quando constam no tar, para não reaplicar privilégios especiais a partir do arquivo.

### Bancos SQLite do Beta: local, backup e restore (#103)

**Local.** Os dois arquivos ficam na subpasta `banco/` de `saida/`: `saida/banco/sift.sqlite3` (banco transacional) e `saida/banco/snapshots.sqlite3` (conteúdo dos Snapshots), os nomes de [`persistencia-sqlite.md`](persistencia-sqlite.md). `raio_x.db.sqlite.pasta_do_banco(saida)` devolve a pasta. A escolha de `saida/` é por reaproveitar o que já cobre essa pasta: `sift backup`, `sift restaurar`, `scripts/implantar.sh` (que chama `sift backup`) e `scripts/reverter.sh` (que chama `sift restaurar`). Abrem o banco nesse local a migração dos JSON (`raio_x.migracao_beta.migrar`, #104), que faz o backup antes, e o `sift web` (tarefas, lotes e, com catálogo, prospecção), que abre e migra sem backup automático (ver [persistência SQLite](persistencia-sqlite.md)).

**Backup.** `sift backup <saida> <destino>` não ganhou opção nova. Se `saida/banco/` tem os dois arquivos:

- cada um é copiado pela API de backup online do SQLite (`sqlite3.Connection.backup`, em uma só passada, com o banco aberto e outro processo escrevendo) para uma pasta temporária ao lado do destino, nunca copiado como arquivo comum: um SQLite em WAL guarda parte do que foi confirmado no `-wal`. O `-wal`, o `-shm` e o `-journal` dos dois ficam de fora do tar, e a pasta temporária é apagada ao final, com sucesso ou não;
- o transacional é copiado antes do banco de snapshots: o conteúdo de um Snapshot é gravado antes da referência (ver `persistencia-sqlite.md`), e a conferência exige conteúdo íntegro ou [descarte comprovado](persistencia-sqlite.md#descarte-de-páginas-de-site) para cada referência;
- cada cópia é conferida antes de entrar no tar: `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, a contagem de linhas por tabela, um checksum SHA-256 de todas as linhas e a correspondência de cada referência com o conteúdo (tamanho e SHA-256) ou com o comprovante válido de descarte. A cópia entra como `dados/banco/<arquivo>`, em modo `0600`, sem `-wal` (modo de diário `DELETE`), e a conferência vai na seção `bancos` do `MANIFESTO.json`, com `integrity_check`, `contagens` e `checksum` por arquivo. O SHA-256 e o tamanho do arquivo ficam em `arquivos`, como nos demais;
- recusa, sem criar o arquivo de backup, quando falta um dos dois bancos, quando um existe sem o outro ou só com seus `-wal`/`-shm`/`-journal`, quando um deles não é arquivo regular, quando a cópia online falha e quando a cópia não passa na conferência acima. Recusa também qualquer outro arquivo SQLite dentro de `saida/` (é reconhecido pelos 16 primeiros bytes), porque seria copiado como arquivo comum.

Sem `saida/banco/`, o backup é o de antes: sem a seção `bancos`, `versao_backup: 1`.

**Restore.** `sift restaurar` extrai tudo na pasta de preparo, confere o SHA-256 e o tamanho de cada arquivo (como antes) e, com os bytes já extraídos, refaz a conferência dos bancos: `integrity_check`, `foreign_key_check`, contagens e checksum iguais aos de `bancos`, conteúdo de Snapshot presente e íntegro ou descarte comprovado. A seção `bancos` precisa listar exatamente os dois arquivos, cada entrada com `integrity_check: "ok"`, `contagens` e `checksum` válidos. Um arquivo SQLite fora da seção `bancos` ou um backup com banco e sem a seção é recusado. Qualquer falha recusa o backup antes de trocar o destino, que fica como estava (sem `.anterior-*` nem pasta de preparo), com a mensagem do motivo e exit 1. Como a restauração abre o arquivo do backup uma vez, a conferência dos bancos usa os mesmos bytes extraídos do que foi validado. Na pasta de preparo, a restauração simula a retenção em cada Workspace. Sem descarte, preserva os dois arquivos byte a byte. Havendo páginas vencidas, abre apenas o banco de conteúdo para escrita, aplica as migrações de snapshots pendentes e descarta as páginas antes da troca. O transacional conserva os bytes e a versão do backup. Descarte manualmente as cópias com páginas brutas em até sete dias da criação, inclusive as de implantação. Veja [reversão e descarte](runbooks/restore.md#cópias-com-páginas-de-site). Toda restauração concluída avisa no erro padrão que os [bloqueios de contato](listas.md#gravação-e-leitura-320) criados ou desfeitos depois do backup não estão na cópia e precisam ser refeitos; o exit continua 0.

**Limites.**

- Feche a aplicação antes do backup, como no restante de `saida/`. As cópias online dos dois arquivos ocorrem em instantes distintos. Se uma gravação concorrente tornar o par incoerente, a validação recusa a cópia. Repita com o serviço parado.
- A conferência detecta adulteração e corrupção em relação ao que o manifesto declara; o manifesto não é assinado, então quem refizer o arquivo inteiro, manifesto incluído, com um banco íntegro e coerente passa.
- `versao_backup` continua 1. Uma versão do Sift anterior a esta restaura um backup com bancos como arquivos comuns: confere o SHA-256 e o tamanho de cada arquivo, mas ignora a seção `bancos` e não refaz a conferência do banco. `scripts/reverter.sh` restaura com o código da versão anterior; para uma versão sem essa conferência, rode o ensaio de restore da versão nova antes (ver [migração do Beta, seção 7](migracao-beta.md)).
- O backup não é criptografado e contém os dados das empresas.

## Verificação

```bash
.venv/bin/pytest -q tests/engenharia/test_ef_15_persistencia.py \
  tests/test_persistencia_atomica.py tests/test_persistencia_workspace.py \
  tests/test_persistencia_backup.py tests/persistencia_sqlite/test_backup_restore_banco.py \
  tests/test_db_migracoes_checksum.py tests/test_db_migrar_backup.py
```

Os canários ficam em `tests/engenharia/fixtures/ef_15/` (`.txt`, fora do alcance de Ruff): escrita direta de JSON e tabela sem `workspace_id` falham; as versões conformes passam. Os testes `test_db_*` usam o Postgres embutido (`pgserver`) e dependem do `pg_dump` que ele traz.
