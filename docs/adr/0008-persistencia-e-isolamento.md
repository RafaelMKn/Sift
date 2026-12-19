# 0008 · Persistência local, migrações e isolamento por workspace

Status: Aceita

## Contexto

O Beta guarda o estado em arquivos (`saida/resultado.json`, `saida/workspace/*.json`, `saida/lotes/historico.json`); o Postgres do [ADR 0003](0003-banco-de-dados-postgres.md) existe como importador e foi adiado para a Fase 2. Antes do EF.15, uma migração editada depois de aplicada passava em silêncio, não havia backup nem restore de `saida/` (o dado real do Beta) e metade das escritas de JSON não era atômica. A escolha do banco transacional **segue em issues posteriores**; este ADR não a antecipa.

## Decisão

- **Migração aplicada é imutável.** `schema_migracao.checksum` guarda o SHA-256 do `.sql` (com fim de linha normalizado). Arquivo diferente do registrado, ou aplicado e removido da pasta, aborta `db migrar` com `MigracaoAlterada` antes de aplicar qualquer outra. Linhas anteriores ao EF.15 (sem checksum) são adotadas uma vez com o checksum atual.
- **Forward-only.** Não há `down`. Correção de esquema é migração nova. O retorno é restaurar o backup.
- **Backup antes de migrar.** `sift db migrar` faz `pg_dump` (formato custom, modo 0600) quando o banco já tinha sido migrado e há migração pendente. Sem `pg_dump` ou com falha dele, a migração não roda (`--sem-backup` é a saída explícita, por conta e risco de quem a usa). Banco novo e "nada pendente" não geram dump.
- **JSON do workspace é gravado por `raio_x.arquivos.gravar_json_atomico`:** temporário na mesma pasta, `fsync`, `os.replace` e `fsync` da pasta. Falha antes do `replace` deixa o arquivo anterior intacto. Um teste de engenharia reprova `json.dump` ou `write_text(json.dumps(...))` novo em `src/raio_x`.
- **`versao_esquema`** é o campo de versão dos JSON de `saida/`. Os leitores de `config_ia.json`, `resultado.json`, `portfolio.json` e `lotes/historico.json` recusam versão não suportada (ver a "Atualização 18/12/2026 · Envelope versionado de esquema" abaixo). A gravação da coleta também confere a versão declarada no `resultado.json` existente antes de sobrescrevê-lo: recusa versão maior que a vigente, não inteira (texto, decimal, booleano ou nulo) ou menor que 1, e preserva o arquivo; arquivo ausente, legado, de versão inteira de 1 até a vigente ou ilegível segue gravável. A CLI recusa antes do primeiro efeito colateral: `sift db importar` lê o `resultado.json` antes de conectar ao banco e `sift rodar` lê o `config_ia.json` antes da coleta, ambos com o motivo no stderr, código 1 e sem traceback. O motivo cita só o nome do arquivo e a versão vigente, nunca a versão recebida. Ver [persistência](../engenharia/persistencia.md) para o estado de cada arquivo.
- **Backup de `saida/`:** `sift backup` / `sift restaurar`, um `.tar.gz` com manifesto SHA-256; a restauração confere tudo antes de trocar o destino.
- **Isolamento: toda entidade nova carrega `workspace_id`.** Vale para tabela criada em migração a partir da `0002` (um teste de engenharia reprova `CREATE TABLE` sem a coluna) e para arquivo ou documento novo de workspace. Chave única e consulta sempre incluem `workspace_id`. Hoje há um só workspace (a operação da FluxMind), então o valor é constante; o que se preserva é a possibilidade de multi-tenant na Fase 2 sem reescrever dado.

## Consequências

- As tabelas da `0001` **não** têm `workspace_id`. É dívida conhecida e isenta nominalmente no teste; uma migração nova a quita, sem editar a `0001`.
- O backup de `saida/` não é uma fotografia atômica do diretório: feche o app antes. Cada arquivo é lido íntegro porque as escritas são atômicas.
- `pg_dump` vira dependência operacional de quem roda `db migrar` em banco existente.
- Sem escolha de banco aqui: se outro armazenamento for escolhido, a política (imutabilidade, backup antes de migrar, `workspace_id`) permanece e os mecanismos são reimplementados.

## Atualização 18/12/2026 · Envelope versionado de esquema

Estende a Decisão acima; não muda os demais itens. Descreve o que o código e a [persistência](../engenharia/persistencia.md) fazem hoje (issues #5 e #28). Se código e documento divergirem, vale o código e a documentação deve ser corrigida.

- **Contrato do envelope.** `config_ia.json` e `resultado.json` (também `<lote>/resultado.json` e `consultas/<id>/resultado.json`) são gravados como `{"versao_esquema": 2, "dados": ...}`, de forma atômica (`gravar_json_versionado`; `gravar_json_resultado` para o resultado). Em `config_ia.json`, `dados` é o objeto de seleção de provedor e modelos; em `resultado.json`, é a lista de registros. O envelope tem só essas duas chaves.
- **Versão 1 é o formato sem envelope.** Por isso o envelope começa na versão 2.
- **Leitura (`ler_json_versionado`).** Raiz que não é objeto, ou objeto sem `versao_esquema`, é a versão 1 legada: o conteúdo volta inteiro e o chamador valida a estrutura. Com `versao_esquema` declarado, o leitor aceita só a versão vigente do arquivo. Versão maior, ou menor declarada em envelope, vira `VersaoEsquemaNaoSuportada`; campo não inteiro ou chaves diferentes de `versao_esquema` e `dados` viram `ValueError`. Para versão maior, a mensagem manda atualizar o Sift e informa que o arquivo não foi alterado. As mensagens citam só o nome do arquivo.
- **Compatibilidade com a versão 1.** Arquivo legado continua legível em pipeline, web e `sift db importar`, sem migração em lote nem passo manual, e ganha o envelope na próxima escrita.
- **Recusa sem sobrescrever.** Arquivo de versão mais nova nunca é sobrescrito. Quem lê antes de gravar (configuração de IA, portfólio, verificação, análise) não grava o arquivo recusado. A coleta chama `conferir_resultado_gravavel` antes da rede e antes de gravar `md/`; arquivo ausente, legado, vigente ou ilegível segue gravável. Na CLI a recusa sai como `Execução recusada: <mensagem>` no stderr, com código 1; na API, como erro 500 com a mensagem.
- **`portfolio.json` e `lotes/historico.json` não usam envelope.** Ambos guardam `versao_esquema: 1` como campo do próprio objeto. O portfólio aceita na leitura o nome legado `versao_schema`, recusa os dois campos com valores diferentes e grava só `versao_esquema`. O histórico sem o campo é lido como 1. Versão diferente de 1 é recusada nos dois, sem sobrescrever.
- **Rollback.** Depois que uma versão nova grava `config_ia.json`, `resultado.json` ou `portfolio.json`, uma versão anterior do Sift não os lê mais (no portfólio, porque a anterior só reconhece o nome `versao_schema`). Não há conversão de volta nem `down`: o caminho de retorno é restaurar o backup de `saida/` tirado antes da implantação e só então voltar o código, o que `scripts/reverter.sh` faz ([rollback](../engenharia/runbooks/rollback.md)). Fora dele, siga o [restore](../engenharia/runbooks/restore.md). O que foi gravado em `saida/` depois do backup não volta com a restauração; o rollback o preserva em `saida.anterior-*`.

Consequência: o leitor atual aceita exatamente uma versão de envelope por arquivo, além do formato legado sem envelope. Uma versão futura que precise ler também a anterior exige mudar o leitor e atualizar esta seção.

Verificação: `tests/test_versao_esquema.py` e `tests/test_coleta_envelope_versao.py`.

## Histórico

- **Aceita** — EF.15.
