# 0011 · Armazenamento do Beta: transacional, catálogo e snapshots

Status: Aceita

Data: 18/12/2026. Atualizações: 19/12/2026 (status Aceita); 19/12/2026 (#117, o texto sobre a garantia entre a referência e o conteúdo do Snapshot passa a descrever o que o código garante; a decisão e o status não mudam); 19/12/2026 (#142, o mesmo texto passa a descrever a retenção do conteúdo sem referência, que a #122 implementou, e a limpeza da carga única da #140; a decisão e o status não mudam); 22/12/2026 (#255, nota sobre `workspace_id` no catálogo e referências de linha a `sqlite.py` trocadas por nomes; a decisão e o status não mudam).

Esta ADR registra o contexto, as opções, os números do spike da issue #10 e a decisão. A decisão do mantenedor está registrada na [issue #10](https://github.com/RafaelMKn/Sift/issues/10#issuecomment-7858260118), em comentário do Tech Lead (agente de IA); o registro não é texto do mantenedor.

## Contexto

O Beta guarda o estado em JSON (`saida/`), com a política da [ADR 0008](0008-persistencia-e-isolamento.md): migração imutável, backup antes de migrar e `workspace_id` em toda entidade nova. O Postgres da [ADR 0003](0003-banco-de-dados-postgres.md) segue adiado para a Fase 2, e a [ADR 0005](0005-portfolio-configuravel-e-design-atelie.md) (item 4) mantém o Beta em armazenamento local simples. Três necessidades pedem uma escolha:

- **Transacional:** empresas, estabelecimentos, apelidos, identidade de recurso, ocorrências de fonte, snapshots e observações de campo, com origem, política, versão e datas. A raiz do CNPJ relaciona e o CNPJ completo identifica a unidade. Critérios adotados nesta ADR para avaliar a opção: migração em dry-run com contagens e rollback; importação repetida idempotente; homônimos e filiais não fundidos; histórico e dados antigos preservados; e teste de restore.
- **Catálogo RFB/OSM:** importação de um recorte com staging, validação, partições e publicação atômica com rollback. Exige consultas determinísticas por região, CNAE e categoria, e que o catálogo anterior seja preservado quando uma carga falha.
- **Snapshots:** o conteúdo coletado de cada fonte, versionado e auditável.

Opções avaliadas no spike:

| Opção | Papel avaliado | Forma |
| --- | --- | --- |
| A · SQLite (WAL) | Transacional e, para comparação, catálogo | Um arquivo; `workspace_id` no início de toda chave; upsert com `ON CONFLICT` |
| B · DuckDB (arquivo) | Catálogo | Um arquivo; recarga integral com `CREATE OR REPLACE TABLE` |
| C · Parquet por UF + DuckDB em memória | Catálogo | Versões imutáveis em `versoes/<sequência>-<hash da entrada>/`, uma por publicação, com sequência crescente sob trava de arquivo; manifesto SHA-256 e ponteiro `ATUAL` trocado com `os.replace` |
| S1 · BLOB zlib num SQLite próprio | Snapshots | Conteúdo endereçado por SHA-256. No spike, o conteúdo e a referência ficaram no mesmo arquivo e na mesma transação (`opcao_snapshots.py`, `gravar_blobs`). No produto, o conteúdo fica em arquivo separado do transacional, e a referência fica no transacional (ver a decisão 3) |
| S2 · Arquivos `.md.gz` por SHA-256 | Snapshots | Um arquivo por conteúdo, gravado com temporário e `os.replace`; a referência fica no SQLite |

O Postgres não foi medido, porque está fora do Beta.

## Medições

O código e o método estão em [`experiments/armazenamento/`](../../experiments/armazenamento/README.md), e a saída completa está em [`RESULTADOS.md`](../../experiments/armazenamento/resultados/RESULTADOS.md) e no `resultados.json`. Todos os números abaixo vêm dessa execução, feita com o código desta ADR, e são sintéticos: 100 mil estabelecimentos de 67.587 empresas, com semente fixa e o mesmo SHA-256 em duas gerações, além de 10 mil snapshots (8.360 conteúdos únicos). O ambiente foi Linux x86_64 com 2 CPUs lógicas e 7,8 GiB de RAM, Python 3.12.3, SQLite 3.45.1 e DuckDB 2.0.1. Os tempos estão em ms, como `p50 / p95` (nearest-rank), com 5 repetições nas escritas, reimportações, backups e restores e 50 execuções em cada consulta. As três opções devolveram as mesmas linhas em todas as consultas e o mesmo checksum de conteúdo.

**A máquina estava compartilhada e carregada.** Outros processos usaram 25,6% da capacidade de CPU durante as medições (SQLite 39,5%, DuckDB 15,5%, Parquet 9,7% e snapshots 12,9%), acima da meta de 10% do README do spike nos blocos de SQLite, DuckDB e snapshots; o load average foi de 3,30 no início a 2,28 no fim. Por isso os valores absolutos, principalmente do SQLite, estão inflados. Compare as opções entre si, na mesma execução, e repita a medição numa máquina ociosa antes de fixar qualquer limite.

O restore verificado tem o mesmo escopo de cronômetro em todas as opções: cópia do backup mais verificação completa (contagem e checksum de todas as linhas com a mesma função, mais a integridade estrutural quando o formato oferece). A cópia e a verificação também aparecem separadas. Em A, o arquivo restaurado é o transacional completo, de 80,5 MiB com 300 mil observações; em B e C, só o catálogo. Por isso a verificação de A não é comparável em volume à de B e C.

| Medida | A · SQLite | B · DuckDB | C · Parquet versionado |
| --- | --- | --- | --- |
| Escrita do catálogo (100 mil) | 3.943,0 / 6.195,0 | 555,3 / 692,0 | 696,1 / 779,8 (inclui validação e manifesto) |
| Escrita transacional (+300 mil observações) | 6.095,5 / 7.435,6 | não medido | não medido |
| Consulta UF + CNAE + ativas | 1,1 / 1,8 | 3,9 / 12,1 | 5,9 / 7,4 |
| Consulta município + CNAE (contagem) | 0,0 / 0,0 | 3,3 / 13,7 | 10,4 / 14,0 |
| Consulta UF agrupada por CNAE | 0,8 / 3,2 | 3,3 / 24,5 | 5,4 / 8,0 |
| Mesma consulta UF + CNAE sem `ANALYZE` | 29,5 / 66,4 (`ANALYZE` levou 157,6 ms) | não se aplica | não se aplica |
| Reimportação da mesma entrada | 3.327,3 / 3.738,6; 0 linhas alteradas | 636,9 / 944,3; conteúdo igual | 19,5 / 22,3; nenhum arquivo regravado |
| Disco | 43,0 MiB só com o catálogo; 80,5 MiB com observações | 5,0 MiB; 9,8 MiB após 5 reimportações | 3,5 MiB em 27 arquivos |
| Backup | 250,3 / 271,1 (API online); `VACUUM INTO` 351,4 / 466,1 | 38,4 / 39,6 (CHECKPOINT, fechar e copiar) | 13,3 / 14,1 (cópia da versão) |
| Restore verificado | 1.178,3 / 1.386,6 (`integrity_check`, contagens e checksum) | 324,8 / 330,4 (contagem e checksum) | 338,1 / 381,5 (manifesto, contagem e checksum) |
| Restore: só a cópia / só a verificação (p50) | 94,9 / 1.094,3 | 11,5 / 309,7 | 14,7 / 324,6 |
| Carga inválida (CNPJ duplicado) | não medido (o CSV duplicado só foi entregue a C); o upsert da importação aceita a linha e sobrescreve o registro | não medido | recusada; `ATUAL` preservado; rollback por ponteiro em 1,32 ms |

Concorrência com 1 escritor e N leitores em processos separados, em ensaios de 10 s. No Parquet, cada publicação grava uma versão nova; a gravação e a troca do ponteiro são medidas em separado:

| Opção | N | Leitura p50 / p95 | Leituras/s | Erros | Escritor |
| --- | --- | --- | --- | --- | --- |
| A · SQLite WAL | 1 | 1,0 / 2,3 | 859,9 | 0 | 143,3 commits/s de 100 linhas; commit 4,7 / 20,0; 0 ocupado |
| A · SQLite WAL | 4 | 1,3 / 7,3 | 1.548,7 | 0 | 60,1 commits/s; commit 15,6 / 25,1; 0 ocupado |
| B · DuckDB | 1 / 4 | 2,1 / 3,0 · 4,7 / 10,2 | 448,1 · 774,2 | 0 | Só leitores. Com um processo escritor aberto, o leitor de outro processo falha com `IOException` (trava do arquivo) |
| C · Parquet | 1 | 4,4 / 10,7 | 192,3 | 0 | 12 versões novas; gravação 802,5 / 915,9; troca de ponteiro 1,6 / 3,9 |
| C · Parquet | 4 | 13,8 / 43,6 | 210,0 | 0 | 4 versões novas; gravação 2.246,8 / 4.539,8; troca de ponteiro 7,0 / 15,4 |

No bloco do Parquet foram publicadas 18 versões, todas novas, sem repetição e em sequência crescente. Os leitores nunca encontraram versão incompleta. Nos ensaios de concorrência, o leitor lê só os arquivos listados no manifesto da versão apontada por `ATUAL`; sem manifesto ou com arquivo faltando, ele resolve o ponteiro de novo e, esgotadas as tentativas, a consulta falha. O SHA-256 dos arquivos é conferido uma vez por versão, e esse custo está na latência. As consultas isoladas da primeira tabela continuam lendo a versão por glob, então as duas latências do Parquet não são comparáveis entre si.

Snapshots (10 mil documentos e 32,5 MiB de texto). O S1 medido grava o conteúdo e a referência no mesmo arquivo SQLite e na mesma transação (`BEGIN IMMEDIATE` até `COMMIT` em `gravar_blobs`, `experiments/armazenamento/opcao_snapshots.py`). A decisão 3 coloca o conteúdo em arquivo separado do transacional, arranjo que o spike não mediu: os números abaixo não cobrem o par de arquivos. O restore verificado exige a mesma contagem e o mesmo conjunto de SHA-256 do original, o rehash de cada conteúdo, as mesmas referências, nenhuma referência sem conteúdo e, nos arquivos, cada referência apontando para o conteúdo do próprio SHA-256:

| Medida | S1 · BLOB no SQLite | S2 · Arquivos por SHA-256 |
| --- | --- | --- |
| Escrita | 821,9 / 843,9 | 2.174,6 / 2.225,6 |
| Reimportação (0 conteúdos novos) | 674,2 / 703,4 | 277,9 / 306,8 |
| Disco | 9,9 MiB | 8,4 MiB em 8.360 arquivos |
| Backup | 37,1 / 44,1 | 1.426,4 / 1.488,2 |
| Restore verificado | 165,3 / 174,7 | 2.451,1 / 2.768,8 |
| Restore: só a cópia / só a verificação (p50) | 10,2 / 155,3 | 1.431,5 / 1.012,7 |

## Decisão

Decisão do mantenedor, registrada na issue #10: vale a recomendação do spike, nos três itens abaixo. A medição que a sustenta foi exploratória (ver Medições), e repeti-la numa máquina ociosa continua pendente.

1. **Transacional: A, SQLite em modo WAL.** Dos cinco critérios, o spike mediu dois em A, sem servidor. Importação repetida idempotente: a reimportação da mesma entrada alterou 0 linhas. Teste de restore: o restore verificado passou em 1.178 ms, quase todo na verificação (`integrity_check`, contagens e checksum: 1.094 ms). Ficam sem medição a migração em dry-run com contagens e rollback, a não fusão de homônimos e filiais e a preservação de histórico e dados antigos após mudança de dado. O backup online levou 250 ms em 80,5 MiB. Com 4 leitores e 1 escritor, a leitura ficou em p95 de 7,3 ms, sem erro de trava, mas, em relação a 1 leitor, o escritor caiu de 143,3 para 60,1 commits/s e o p95 do commit foi de 20,0 para 25,1 ms. A configuração mínima usa WAL, `busy_timeout`, `BEGIN IMMEDIATE` nas escritas e `ANALYZE` (ou `PRAGMA optimize`) depois de importar e migrar. Sem as estatísticas, a mesma consulta levou 29,5 ms contra 1,1 ms, cerca de 27 vezes mais.
2. **Catálogo: C, Parquet particionado e publicado em versões imutáveis, consultado com DuckDB como biblioteca.** É a única opção em que o spike testou dois critérios do catálogo, e ela os cumpre por construção: a carga com CNPJ duplicado foi recusada sem mudar o catálogo vigente, e o rollback troca apenas o ponteiro. A carga inválida não foi medida em A nem em B. Em A, a importação atual é um upsert, que aceita a linha repetida e sobrescreve o registro; faltaria validar antes de gravar. Uma transação SQLite com essa validação também preservaria o catálogo anterior; o que só C mostrou foi o rollback por ponteiro. C também não bloqueia leitores durante a publicação: em 16 publicações concorrentes (12 com 1 leitor e 4 com 4 leitores), houve 0 erros e 0 leituras de versão incompleta. O catálogo ocupa 3,5 MiB. O custo é uma consulta mais lenta (p50 de 5,4 a 10,4 ms, contra até 3,9 ms em A e B) e uma dependência nova no produto (DuckDB). Decisão sobre a dependência: o DuckDB entra no produto como biblioteca, pelo `uv.lock`, quando o catálogo for implementado; o PR que registra esta ADR não altera `pyproject.toml` nem `uv.lock`. Alternativa medida e não adotada: manter o catálogo no próprio SQLite: as consultas são mais rápidas, mas a escrita leva 3,9 s (p50), o arquivo ocupa 43,0 MiB e seria preciso construir a validação antes do upsert e a publicação atômica com rollback (por exemplo, um arquivo por versão). B não é recomendada: com um processo escritor, os outros processos não conseguem nem abrir o arquivo para leitura, e o arquivo cresceu de 5,0 para 9,8 MiB em 5 recargas.
3. **Snapshots: S1, BLOB num arquivo SQLite separado do transacional**, enquanto o volume for o do Beta. No volume medido (com conteúdo e referência num único arquivo, ver Medições), o backup e o restore verificado de S1 foram cerca de 38 e 15 vezes mais rápidos que os de S2. A diferença de disco é pequena (9,9 contra 8,4 MiB). S2 vale ser revisitado quando o volume tornar caro o backup integral de um arquivo único, porque permite cópia incremental. Essa vantagem não foi medida.

   **Garantia entre a referência e o conteúdo.** Como o conteúdo (`snapshots.sqlite3`) e a referência (`sift.sqlite3`) ficam em arquivos separados, e dois arquivos em modo WAL não têm commit atômico conjunto, eles **não** entram na mesma transação de `registrar_snapshot`. O que o código garante, conferido contra `src/raio_x/observacoes.py`, `src/raio_x/db/sqlite_observacoes.py`, `src/raio_x/db/sqlite.py` e `docs/engenharia/persistencia-sqlite.md`:

   - **Ordem das gravações:** `ServicoObservacoes.registrar_snapshot` confere a origem antes de qualquer gravação e chama `gravar_snapshot` do adaptador. Este, com a trava de escrita do transacional (`BEGIN IMMEDIATE`) aberta, grava o conteúdo (`gravar_conteudo`) e só então a referência (`inserir_snapshot`); o conteúdo é confirmado no arquivo de snapshots antes de a referência ser confirmada no transacional (`src/raio_x/db/sqlite_observacoes.py:157-167`).
   - **Referência sem conteúdo não é produzida pelo código de gravação:** como a referência só é gravada depois do conteúdo, uma falha entre as duas gravações não deixa referência sem conteúdo. O armazenamento tem dois pontos que apagam conteúdo (`DELETE FROM conteudo`: `src/raio_x/db/sqlite_observacoes.py:199` e `ArmazenamentoSqlite._apagar_conteudo`, em `src/raio_x/db/sqlite.py`), e nenhum atinge conteúdo com referência. A retenção (abaixo) só apaga conteúdo cujo `sha256` não consta em nenhum Snapshot do Workspace, lido sob a trava de escrita do transacional (`src/raio_x/db/sqlite_observacoes.py:181-197`); a linha do Snapshot não pode ser apagada nem alterada, por gatilho do próprio banco (`snapshot_imutavel_delete`, `src/raio_x/db/migrations/sqlite/transacional/0001_fundacao.sql:152`). A carga única (`ArmazenamentoSqlite.transacao_unica`, em `src/raio_x/db/sqlite.py`) só tenta apagar o conteúdo que ela mesma criou, quando a confirmação das referências falha: a limpeza é tentada com a transação das referências ainda aberta, e só depois essa transação é desfeita (em `transacao_unica`, o bloco que confirma as referências). A garantia vale para as gravações por `registrar_snapshot` e para as feitas dentro de `transacao_unica`; chamar as portas `gravar_conteudo` e `inserir_snapshot` em separado não a oferece. O backup e o restore dos dois arquivos são da #103 ([persistência local](../engenharia/persistencia.md)) e esta ADR não os verifica.
   - **`registrar_snapshot` não apaga o conteúdo quando a referência falha:** duas gravações com o mesmo conteúdo compartilham a mesma linha, e a outra pode estar prestes a publicar a sua referência; uma decisão de apagar tomada num arquivo não enxerga uma publicação ainda pendente no outro (`src/raio_x/db/sqlite_observacoes.py:150-156`). Na carga única, a trava de escrita do transacional fica com o bloco até o fim, e é por isso que ela pode apagar o conteúdo que criou.
   - **Conteúdo sem referência é possível quando nenhuma referência o usa:** uma falha entre as duas gravações de `registrar_snapshot`, uma queda do processo entre as duas confirmações da carga única, ou uma falha da própria limpeza da carga única depois de a confirmação das referências falhar (o erro do SQLite na limpeza é suprimido e as referências são desfeitas, em `ArmazenamentoSqlite.transacao_unica`, a limpeza quando a confirmação falha; teste em `tests/persistencia_sqlite/test_sqlite_transacao_unica.py:103-121`), deixa conteúdo órfão apenas se nenhuma referência do Workspace usa aquele conteúdo (`workspace_id`, `sha256`). Se o mesmo conteúdo já tem referência, a gravação reaproveita a linha existente (`ON CONFLICT DO NOTHING`); se a gravação seguinte falha, a referência existente continua válida e nada fica órfão (só a nova referência deixa de ser publicada). O conteúdo órfão ocupa espaço no arquivo de snapshots até a retenção removê-lo.
   - **Retenção do conteúdo sem referência (#118, implementada na #122):** `ServicoObservacoes.coletar_conteudo_sem_referencia` (`src/raio_x/observacoes.py:334`) remove, no Workspace informado, o conteúdo que nenhum Snapshot referencia e cujo `criado_em` é anterior ao corte, que é o instante da coleta menos o prazo mínimo (`PRAZO_MINIMO_PADRAO`, 24 h, `src/raio_x/observacoes.py:40`; o chamador pode informar outro). Conteúdo com `criado_em` ilegível ou sem fuso horário não é removido (`src/raio_x/db/sqlite_observacoes.py:33-38`). A conferência das referências e a remoção acontecem sob a mesma trava de escrita da gravação, e a remoção é uma transação só (`src/raio_x/db/sqlite_observacoes.py:169-206`). A execução é explícita: no código de `src/`, a única referência a essa função fora da definição é o comentário de `registrar_snapshot`, e nada a agenda nem a chama; o comando de CLI não existe. A rotina não executa `VACUUM` (`git grep -i vacuum -- src` não acha nada), então o arquivo só encolhe com um `VACUUM` feito à parte.
   - **Leitura:** `ServicoObservacoes.ler_conteudo` confere o SHA-256 e o tamanho e recusa conteúdo ausente ou adulterado (`src/raio_x/db/sqlite_observacoes.py:228-254`).

## Como as políticas da ADR 0008 se aplicam

As cinco opções medidas, inclusive as não recomendadas:

| Política | A · SQLite | B · DuckDB (arquivo) | C · Parquet versionado | S1 · BLOB em SQLite | S2 · Arquivos `.md.gz` |
| --- | --- | --- | --- | --- | --- |
| Migração imutável | Mesmo mecanismo do EF.15: `.sql` numerados, `schema_migracao` com SHA-256 e forward-only, reimplementados para `sqlite3` | O mesmo mecanismo de `.sql` numerados e forward-only, com `schema_migracao` dentro do arquivo DuckDB. Como o arquivo admite um único processo escritor, a migração exige parar leitores e escritores de outros processos. No spike, a recarga substitui a tabela inteira (`CREATE OR REPLACE`) | Sem migração no lugar. Mudança de esquema gera versão nova, com `versao_esquema` no manifesto, e as versões antigas não mudam | Igual a A: o esquema da referência e do conteúdo migra como o transacional, e o conteúdo é imutável por hash | O esquema da tabela de referências migra como A. Os arquivos são imutáveis e endereçados por conteúdo: mudar o formato (por exemplo, a compressão) grava arquivos novos em outro caminho, sem reescrever os existentes |
| Backup antes de migrar | `Connection.backup()` online ou `VACUUM INTO` no lugar do `pg_dump` | Só offline no spike: `CHECKPOINT`, fechar e copiar o arquivo, com os outros processos parados. `EXPORT DATABASE` não foi medido | A versão anterior continua no disco. O rollback é a troca de `ATUAL`, e o backup é a cópia da pasta imutável com o manifesto | Igual a A, no arquivo próprio | Backup online da tabela de referências antes da cópia dos arquivos, nessa ordem, para que toda referência copiada tenha o arquivo. Como os arquivos não mudam, a cópia pode ser incremental (não medido) |
| `workspace_id` | Coluna em toda tabela, no início de toda PK e de todo índice (como no spike) | Coluna na tabela e filtro em toda consulta, como no spike. Sem PK nem índice medidos | Coluna em todo arquivo e filtro em toda consulta. Particionar também por `workspace_id` fica para a Fase 2 (não medido) | No início da chave do conteúdo (`UNIQUE (workspace_id, sha256)`) e da referência | Na PK da referência. O caminho do arquivo no spike (`ab/<sha256>.md.gz`) não tem `workspace_id`, então o conteúdo idêntico seria compartilhado entre workspaces. Para isolar, o caminho teria de começar por `workspace_id` (não medido) |

**Nota de 22/12/2026 (#255):** na linha `workspace_id`, a coluna C registra a avaliação do spike. O catálogo público é compartilhado entre Workspaces, somente leitura e versionado, sem `workspace_id`, conforme o [registro na #25](https://github.com/RafaelMKn/Sift/issues/25#issuecomment-7858260106) e a [ADR 0010](0010-glossario-e-fronteiras-de-dominio.md) ("Catálogo público (decidido)").

O backup de `saida/` (`sift backup`) continua valendo para os arquivos. Os bancos SQLite devem entrar no backup pela API online, não pela cópia do arquivo com o WAL aberto.

## Consequências e riscos

- **Volume.** Só foram medidos 100 mil estabelecimentos. O recorte real da RFB e o extrato OSM são muito maiores e não foram medidos. A frente do catálogo deve repetir as medições no recorte real antes de fixar o desenho.
- **Ambiente.** A máquina é compartilhada e tem 2 CPUs. A execução registrada teve 25,6% da CPU usada por outros processos (ver Medições), então a latência de cauda (p95) e a vazão de escrita com 4 leitores refletem disputa de CPU. Compare as opções entre si, não em valores absolutos, e repita a execução numa máquina ociosa.
- **SQLite:** há um único escritor por vez, e transações longas atrasam os outros escritores. Ele depende de `ANALYZE` para usar os índices e não deve ser copiado como arquivo com o WAL ativo.
- **Parquet versionado:** as versões antigas se acumulam e exigem uma política de retenção. O spike serializa os publicadores com `fcntl.flock` num arquivo local, o que vale só para processos do mesmo host, não para disco de rede. Com 4 leitores, a gravação de uma versão subiu de 0,8 para 2,2 s (p50) por disputa de CPU. O particionamento gera muitos arquivos pequenos (27 em 100 mil linhas).
- **Dependência nova (DuckDB):** decidida; entra no produto pelo `uv.lock` (OSV e Dependabot) quando o catálogo for implementado. O spike a isola em `experiments/armazenamento/requirements.txt`, que o plugin OSV padrão não varre. Uma varredura manual do arquivo com o `osv-scanner` (1 pacote, sem resolver dependências) não encontrou achados.
- **Snapshots em BLOB:** o arquivo cresce com o volume, e o backup é integral. Remover conteúdo por retenção exige `VACUUM` para devolver espaço.
- **Dois arquivos, sem commit conjunto:** o conteúdo dos Snapshots e as referências ficam em arquivos SQLite distintos. Uma falha entre as duas gravações deixa conteúdo sem referência quando nenhuma referência usa aquele conteúdo; só nesse caso o arquivo de snapshots acumula conteúdo órfão até a retenção ([#118](https://github.com/RafaelMKn/Sift/issues/118), implementada na #122) removê-lo; ela é de execução explícita, e nenhum código de `src/` a chama. Se o conteúdo já tem referência, ela continua válida e nada fica órfão. O backup e o restore dos dois arquivos são da #103.
- **Fase 2:** o SQL de A (`ON CONFLICT`, chaves compostas) é próximo do Postgres, o que reduz o custo da migração prevista na ADR 0003. Esse custo não foi medido.

Para verificar, rode o comando do README do spike. Ele sai com código 1 se algum invariante falhar. Revisite a decisão quando o recorte real do catálogo for medido ou quando a Fase 2 trouxer o Postgres.
