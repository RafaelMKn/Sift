# Execuções duráveis: esquema e contrato (#145, parte 1 da #34)

Fecha o esquema e o contrato que as partes 2, 3 e 4 da [#34](https://github.com/RafaelMKn/Sift/issues/34) usam para rodar em paralelo, cada uma em arquivos próprios. Os nomes e as chaves vêm da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md) (InvestigationRun, WorkItem, RunEvent) e o armazenamento da [ADR 0011](../adr/0011-armazenamento-beta.md) (SQLite em WAL). O banco e as migrações estão em [banco transacional SQLite](persistencia-sqlite.md).

O que esta parte entrega: a migração `0003_execucao_duravel.sql`, o módulo `raio_x.execucao` (tipos e máquina de estados pura), o adaptador `raio_x.db.sqlite_execucao` e os testes de `tests/execucao`. O que ela não entrega: fila e leases (entregues na [parte 2, #146](#fila-durável-146)), ciclo da execução e eventos (#147), tarefas, rotas e telas. A tabela da ProspectingRun é da [#154](https://github.com/RafaelMKn/Sift/issues/154) (migração `0004`, [prospecção](prospeccao.md)). Nenhuma rota, nenhum `tarefas.py` e nenhum `app.py` mudam, e nada liga o adaptador à `cli` ainda. A [parte 4 (#148)](execucao-tarefas.md) liga as tarefas da web e a `cli` a ele.

## Estado de execução não é estado de qualificação

As tabelas abaixo não têm coluna de qualificação, de Fit, de gate nem de ranking. O estado da execução diz se o trabalho está na fila, rodando, pausado ou terminado; o veredito sobre o Lead é de outra entidade (`Qualification`, ADR 0010).

## Tabelas e chaves

Toda tabela, chave primária, chave única e chave estrangeira começa por `workspace_id`; uma linha só aponta para linhas do mesmo Workspace (`tests/execucao/test_execucao_migracao.py` confere pelo `PRAGMA` do banco real).

| Tabela | Chave primária | Unicidade | Chave estrangeira |
| --- | --- | --- | --- |
| `investigation_run` | `(workspace_id, investigation_run_id)` | `(workspace_id, origem, id_legado, COALESCE(rodada_id, ''))`, a da migração dos JSON (#104) | `(workspace_id, origem, id_legado)` para `migracao_lead`, só nas migradas |
| `work_item` | `(workspace_id, work_item_id)` | `(workspace_id, investigation_run_id, acao, recurso, escopo)`: a idempotência da ADR 0010 | `(workspace_id, investigation_run_id)` para `investigation_run` |
| `run_event` | `(workspace_id, event_id)` | `(workspace_id, tipo_execucao, execucao_id, sequencia)`: a ordem | polimórfica: um gatilho confere que a execução existe no Workspace |

### `investigation_run`

A tabela da migração `0002`, com estas colunas a mais: `estado`, `tipo_origem`, `prospecting_run_id`, `criada_em`, `terminada_em` e `motivo`. `origem` e `id_legado` deixam de ser obrigatórios, porque só a execução migrada os tem.

- `tipo_origem`: `avulsa`, `prospeccao` ou `migrada`. Uma execução nova é `avulsa` ou `prospeccao`; `migrada` só nasce na migração dos JSON e Lotes. As linhas que a #140 já gravou ficam `migrada` e `concluida`, com `criada_em` igual ao `migrado_em` e nenhum outro campo alterado.
- `prospecting_run_id`: o id da prospecção de onde a execução nasceu, obrigatório em `prospeccao` e proibido nas outras. Não há chave estrangeira: o SQLite não acrescenta uma a tabela que já existe. A `0004` (#154) liga a coluna à ProspectingRun por gatilho (`investigation_run_prospeccao_existe`, no mesmo Workspace) e torna a prospecção imutável e sem exclusão, que é o que a chave estrangeira garantiria.
- `iniciada_em`: instante em que a execução saiu da fila pela primeira vez. É gravado na primeira entrada em `rodando` e não se reescreve numa retomada. Nas migradas é o carimbo da rodada legada.
- `terminada_em` e `motivo`: só existem nos estados terminais. `terminada_em` é obrigatório ao terminar (exceto nas migradas, cujo término o registro legado não traz). `motivo` é texto de 1 a 500 caracteres, obrigatório em `falhou` e opcional nos outros terminais; nunca leva segredo nem conteúdo coletado.
- Depois de criadas, a identidade e a origem não mudam (`tipo_origem`, `prospecting_run_id`, `origem`, `id_legado`, `rodada_id`, `versao_codigo`, `migrado_em`, `criada_em` e as chaves): um `UPDATE` delas é recusado por gatilho com `registro_imutavel`.

### `work_item`

- `acao`, `recurso`, `escopo`: texto não vazio. A tríade, dentro da execução, é a chave de idempotência. A ADR 0010 diz que é a mesma tríade que a #37 usa para deduplicar pistas; o formato dos valores é de quem os produz, e o banco só exige que não sejam vazios.
- `estado`: `pendente`, `em_execucao`, `concluido`, `falhou` ou `cancelado`. O banco só confere o conjunto; as transições entre eles são da fila (#146).
- `tentativas` (começa em 0) e `limite_tentativas` (1 em diante, fixado na criação): `tentativas` nunca passa do limite.
- `dono` e `lease_expira_em`: existem juntos e só com o item `em_execucao`. Os instantes são texto ISO 8601 em UTC, como no resto do banco.
- `checkpoint` e `resultado_parcial`: JSON válido de até 1 MiB cada, ou nulo. O adaptador os devolve já como objeto.
- `criado_em`, `atualizado_em`. A chave de idempotência, o `limite_tentativas`, o `criado_em` e as chaves não mudam depois de criados (`registro_imutavel`); o resto é o que a fila altera.
- Índices: `(workspace_id, investigation_run_id, estado)` e, só para itens `em_execucao`, `(workspace_id, lease_expira_em)`.

### `run_event`

- `tipo_execucao`: `prospecting_run` ou `investigation_run`, e `execucao_id` o id dela; o par é a `execucao` da ADR 0010. O esquema já aceita os dois valores. Um evento de `prospecting_run` só entra se a prospecção existe no Workspace (`ReferenciaInexistente` se não): a `0004` (#154) trocou o gatilho `run_event_execucao_existe` para conferir a tabela certa de cada tipo.
- `sequencia`: começa em 1 em cada execução, sem buraco, independente das outras execuções e dos outros Workspaces. O gatilho `run_event_sequencia_seguinte` só aceita a próxima; o adaptador a calcula sob a trava de escrita.
- `ts`, `evento` (1 a 100 caracteres) e `carga`: um objeto JSON de até 64 KiB (65.536 caracteres). A correlação com `request_id` e `rodada_id` da [observabilidade](observabilidade.md) vai na `carga`, e o alinhamento das linhas de log está em [ciclo, eventos e recuperação](execucao-ciclo.md) (#147). A `carga` não leva segredo nem conteúdo coletado.
- Só de acréscimo: `UPDATE` e `DELETE` são recusados por gatilho (`registro_imutavel`).

## Máquina de estados da InvestigationRun

`raio_x.execucao.modelo.TRANSICOES` é a tabela; o gatilho `investigation_run_transicao` da migração repete a mesma lista no banco, e `tests/execucao/test_execucao_maquina.py` confere os 64 pares nos dois lugares. O estado de um item e o de uma execução são coisas diferentes: esta tabela é só da execução.

| De | Para |
| --- | --- |
| `na_fila` | `rodando`, `pausada`, `cancelada` |
| `rodando` | `pausando`, `cancelando`, `concluida`, `falhou` |
| `pausando` | `pausada`, `cancelando`, `concluida`, `falhou` |
| `pausada` | `na_fila`, `cancelada` |
| `cancelando` | `cancelada` |
| `cancelada`, `concluida`, `falhou` | nenhum (terminais) |

Regras que decorrem da tabela:

- É a lista completa: 14 pares permitidos de 64. Qualquer outro, inclusive o de um estado para ele mesmo, é recusado (`TransicaoInvalida`), no modelo e no banco.
- `pausando` e `cancelando` são os estados cooperativos: o pedido muda o estado e quem executa fecha em `pausada` ou `cancelada` entre os itens. Uma execução em `pausando` pode terminar (`concluida`, `falhou`) se o último item acabou antes da pausa.
- Retomar uma execução pausada a devolve à fila (`pausada` para `na_fila`); `rodando` só se alcança saindo da fila.
- `na_fila` pode ir direto a `pausada` ou `cancelada`, porque nada está rodando.
- Esta tabela é uma escolha desta parte para o contrato; a #34 e a ADR 0010 listam os estados, mas não as transições. Mudar um par exige migração nova (o gatilho é parte do esquema) e a mesma mudança em `TRANSICOES`.

## Adaptador SQLite

`ArmazenamentoSqlite.execucao` (classe `ExecucaoSqlite`, em `src/raio_x/db/sqlite_execucao.py`) cumpre a porta `raio_x.execucao.modelo.ArmazenamentoExecucao`. O adaptador não importa o módulo de execução (a Infraestrutura não depende da Aplicação): satisfaz a porta por tipagem estrutural e repete as constantes fixas, e o teste confere que são as mesmas. Toda consulta e toda chave começam por `workspace_id`. Toda escrita roda em `BEGIN IMMEDIATE`. Nenhuma mensagem de erro traz caminho nem valor gravado.

| Operação | O que faz | Erros |
| --- | --- | --- |
| `inserir_execucao(ws, id, tipo_origem, prospecting_run_id, criada_em)` | Cria em `na_fila` e devolve `True`. O mesmo id com os mesmos dados (origem, `prospecting_run_id` e `criada_em`) devolve `False` e não altera nada. | `ExecucaoInvalida` (origem fora de `avulsa`/`prospeccao`, ou `prospecting_run_id` incoerente com a origem); `ConflitoDeIdentidade` (id já usado com qualquer dado diferente, inclusive outra `criada_em`) |
| `obter_execucao(ws, id)` | A linha ou `None`. | |
| `transicionar_execucao(ws, id, estado_anterior=, estado_novo=, em=, motivo=None)` | Sob a trava, confere que o estado gravado ainda é `estado_anterior` e grava o novo; devolve a linha nova. Ao entrar em terminal grava `terminada_em = em`. | `ReferenciaInexistente`; `EstadoAnteriorDivergente` (outro escritor já mudou o estado); `TransicaoInvalida` (par fora do contrato, inclusive estado desconhecido); `ExecucaoInvalida` (motivo fora de terminal, ausente em `falhou` ou fora de 1 a 500 caracteres). Em qualquer erro nada é gravado. |
| `inserir_work_item(ws, id, run_id, acao, recurso, escopo, limite_tentativas, criado_em)` | Cria `pendente` e devolve `(linha, True)`; para a mesma chave de idempotência devolve `(linha_existente, False)`, com o id que ela já tinha, e não altera nada (o limite da segunda chamada é ignorado). | `ReferenciaInexistente` (execução inexistente no Workspace); `ConflitoDeIdentidade` (o id do item já é de outro trabalho, inclusive quando a chave de idempotência pedida já é de um terceiro item; conferido sob a trava de escrita, na transação do `INSERT`); `ExecucaoInvalida` (campo vazio, limite que não seja inteiro de 1 em diante) |
| `obter_work_item`, `obter_work_item_por_chave`, `listar_work_items` | Leitura; a lista vem na ordem de criação. | |
| `acrescentar_evento(ws, tipo_execucao, execucao_id, event_id, ts, evento, carga)` | Acrescenta com a próxima sequência e devolve a linha, com `carga` como objeto. Uma recusa não consome sequência. | `ReferenciaInexistente` (execução ou prospecção inexistente no Workspace); `ExecucaoInvalida` (tipo, campo vazio, carga que não seja objeto JSON válido ou passe de 64 KiB) |
| `listar_eventos(ws, tipo_execucao, execucao_id, depois_de=0, limite=1000)` | Eventos em ordem de `sequencia`, a partir da seguinte a `depois_de`. `limite` de 1 a 10.000. | `ExecucaoInvalida` |
| `transacao()` | Gerenciador de contexto: o que for chamado dentro do bloco confirma junto ou é desfeito junto. | |

A leitura que decide e a gravação ficam sob a mesma trava: uma transição pedida com o estado anterior errado é recusada sem gravar, mesmo que a outra conexão tenha confirmado agora (a recusa lê a versão atual, inclusive o que ainda está só no WAL; `tests/execucao/test_execucao_concorrencia.py` usa duas conexões reais ao mesmo arquivo). O mesmo vale para a sequência do evento: duas conexões escrevendo na mesma execução recebem sequências distintas e contínuas.

Quem precisa de uma transição e do evento dela juntos usa `with armazenamento.execucao.transacao():`. É um bloco de escrita curto: nenhuma transação deve atravessar trabalho de rede ou de IA. O ciclo e os eventos de execução (#147) só se compõem com essa `transacao()` ou sem transação: dentro de uma transação aberta por outro caminho, como `ArmazenamentoSqlite.transacao_unica`, recusam com `ErroPersistencia` antes de gravar. A própria `transacao()` do adaptador também recusa assim quando seria o bloco de fora e já há uma transação aberta por outro caminho: ela só aderiria a essa transação, que o adaptador não confirma.

Erros novos, em `raio_x.erros`: `ExecucaoInvalida` (também `ValueError`), `TransicaoInvalida` (é uma `ExecucaoInvalida`) e `EstadoAnteriorDivergente` (é um `ErroPersistencia`). Nenhuma rota os usa ainda; o mapeamento para HTTP é da parte 4.

## O que cada parte pode chamar e acrescentar

Cada parte em arquivos próprios; nenhuma muda a migração `0003`, a máquina de estados nem as colunas.

| Parte | Arquivos | Pode chamar | Acrescenta |
| --- | --- | --- | --- |
| #146, fila e leases | `src/raio_x/execucao/fila.py`, `tests/execucao/test_fila*.py` | `inserir_work_item`, `obter_work_item*`, `listar_work_items`, `obter_execucao`, `transacao` | As operações de fila (tomar, renovar, gravar checkpoint, concluir, falhar, liberar leases vencidos), só por acréscimo ao adaptador, no bloco `# fila (#146)` ao fim de `sqlite_execucao.py`, e a porta `ArmazenamentoFila` em `fila.py`. Altera, em `work_item`, `estado`, `tentativas`, `dono`, `lease_expira_em`, `checkpoint`, `resultado_parcial` e `atualizado_em`; as colunas de identidade o banco não deixa mudar. Mais um erro, `LeaseInvalido`, em `raio_x.erros`. Detalhes em [Fila durável](#fila-durável-146). |
| #147, ciclo e eventos | `src/raio_x/execucao/ciclo.py`, `eventos.py`, `tests/execucao/test_ciclo*.py`, `test_eventos*.py`, seção de RunEvent de `observabilidade.md` | `inserir_execucao`, `obter_execucao`, `transicionar_execucao`, `acrescentar_evento`, `listar_eventos`, `transacao`, `raio_x.execucao.modelo` | O que faltar ao ciclo (por exemplo, listar execuções por estado para a recuperação), só por acréscimo, em seção própria no fim de `sqlite_execucao.py`. Usa `modelo.validar_transicao` para decidir antes de gravar; o banco recusa o resto. |
| #154, ProspectingRun | `0004_prospecting_run.sql` | `inserir_execucao` com `tipo_origem="prospeccao"` e `prospecting_run_id` | Entregue em [prospecção](prospeccao.md): as tabelas `prospecting_run` e `prospecting_candidate`, o vínculo de `investigation_run.prospecting_run_id` por gatilho (refazer a tabela, pai de `work_item`, falha ao confirmar no SQLite) e a troca do gatilho `run_event_execucao_existe` para aceitar `prospecting_run`. |
| #152, grafo de pistas | `0005_grafo_de_pistas.sql` | `obter_execucao`, `Fila.enfileirar`, `acrescentar_evento` (por `Eventos`), `transacao` | Entregue em [grafo de pistas](grafo-de-pistas.md): as tabelas `grafo_no`, `grafo_aresta`, `grafo_acao` e `grafo_descarte`, só por acréscimo, e o serviço que grava o `Roteamento` com os WorkItems e os RunEvents na mesma transação. Nenhuma coluna de `work_item` ou `run_event` muda. |
| #195, lotes no SQLite | `0006_lotes.sql` | `transacao`, `ao_confirmar` | Entregue em [tarefas da web](execucao-tarefas.md#lotes-no-banco-195-parte-b-da-148): as tabelas `lote` e `lote_ativo`, só por acréscimo. O estado da tarefa, a conclusão do lote e o lote ativo confirmam na mesma transação, e o `historico.json` vira arquivo derivado do banco. |
| Parte 4, tarefas e rotas | `web/tarefas.py`, `web/app.py` e rotas | `raio_x.execucao.modelo` (tipos, estados e a porta) | A ligação do adaptador por injeção na `cli`, como `ligar_persistencia`: `web` não importa `db`, direta ou indiretamente (contrato `web-sem-db` do `.importlinter`). O módulo `execucao.modelo` não importa `db`, e as partes #146 e #147 recebem o adaptador pela porta, sem importá-lo, para a `web` poder usá-las. |

`raio_x.execucao` fica na camada de Aplicação do contrato de camadas, ao lado de `pipeline`, `lotes` e `exportar` ([arquitetura de camadas](arquitetura-camadas.md)). O que a `0003` e o adaptador não resolvem, e que cada parte decide: o que acontece na subida depois de um reinício e o formato das linhas de log (#147, em [ciclo, eventos e recuperação](execucao-ciclo.md)). A #146 decidiu quando um item novo entra numa execução, a política de retry e o tempo de um lease (próxima seção).

## Fila durável (#146)

`raio_x.execucao.fila.Fila(armazenamento, workspace_id, relogio=None, gerar_id=None)` é a fila de um Workspace. O armazenamento é a porta `ArmazenamentoFila` (a `ArmazenamentoExecucao` da parte 1 mais seis operações); `ArmazenamentoSqlite.execucao` a cumpre. Toda operação da fila é uma transação curta em `BEGIN IMMEDIATE`: o consumidor toma o item, trabalha fora de qualquer transação e volta com uma operação nova. O relógio é injetado (`relogio`, que devolve um `datetime` com fuso); o padrão é `datetime.now(UTC)`. Os instantes que a fila grava são texto UTC canônico, `AAAA-MM-DDTHH:MM:SS.ffffff+00:00`. A porta recebe o relógio como função (`relogio`, que devolve esse texto) e a duração do lease em segundos, e o armazenamento o lê **depois** de obter a trava de escrita: a validade do lease, os leases a liberar e o prazo de uma tomada ou renovação contam desse instante, então uma espera pela trava que cruze o vencimento não deixa um dono vencido escrever. O adaptador recusa um instante em outro formato.

| Operação da `Fila` | O que faz | Erros |
| --- | --- | --- |
| `enfileirar(run, acao, recurso, escopo, limite_tentativas=3, work_item_id=None)` | Devolve `(item, criado)`. A mesma chave na mesma execução devolve o item que já existe, em qualquer estado (pendente, em andamento, concluído, falhou), e não grava nada. Item novo só entra em execução que existe e não está em `cancelando`, `cancelada`, `concluida` nem `falhou`. A decisão e a gravação ficam na mesma transação. | `ExecucaoInvalida` (campo vazio, limite que não seja inteiro de 1 em diante, execução terminada); `ReferenciaInexistente`; `ConflitoDeIdentidade` (id pedido já é de outro trabalho) |
| `tomar(consumidor, duracao_lease_s=60, investigation_run_id=None)` | Solta os leases vencidos e entrega o item pendente mais antigo (por `criado_em`) de uma execução `rodando`, com `dono`, `lease_expira_em` e uma tentativa a mais; sem item pronto devolve `None`. Item com lease válido nunca é entregue; o vencido volta a ser tomado, com o checkpoint e o resultado parcial que tinha. | `ExecucaoInvalida` (consumidor vazio ou com mais de 200 caracteres; duração que não seja um número de pelo menos 1 microssegundo a 3600 segundos; uma duração menor que a resolução do tempo, como `0.0000001`, é recusada antes de ler o relógio, porque viraria um lease já vencido) |
| `renovar(item, duracao_lease_s=60)` | Estende o lease a partir de agora (lido sob a trava); nunca o encurta. | `LeaseInvalido`, `ReferenciaInexistente`, `ExecucaoInvalida` |
| `gravar_checkpoint(item, checkpoint=, resultado_parcial=)` | Substitui os dois (JSON de até 1 MiB cada). O checkpoint é obrigatório; `resultado_parcial=None` o limpa. Não estende o lease. | idem, e `ExecucaoInvalida` para JSON inválido ou grande demais |
| `concluir(item, resultado=)` | `concluido`, sem dono nem lease. O resultado substitui o parcial (`None` o limpa): um só valor por item. | idem |
| `falhar(item)` | Se `tentativas < limite_tentativas`, o item volta a `pendente`; senão vai a `falhou`. Em ambos, sem dono nem lease, e o checkpoint e o resultado parcial ficam. | `LeaseInvalido`, `ReferenciaInexistente` |
| `liberar_vencidos(investigation_run_id=None)` | O mesmo que `tomar` faz antes de escolher: itens com lease vencido voltam a `pendente`, ou vão a `falhou` se as tentativas acabaram. Devolve os itens alterados. | `ExecucaoInvalida` |

Regras que decorrem daí:

- **Um só dono.** `tomar` escolhe e grava sob a mesma trava de escrita. Quem age depois é conferido na transação que grava: o item tem de ser do Workspace da fila (o `workspace_id` do item entregue; um item de outro Workspace é recusado antes de qualquer gravação, mesmo que o destino tenha um item de mesmo id), estar `em_execucao`, com o mesmo `dono`, a mesma `tentativa` (o `tentativas` que `tomar` devolveu) e o lease ainda válido (`lease_expira_em` posterior ao relógio lido sob a trava; no instante exato da validade ele já venceu). Quem não é recebe `LeaseInvalido` e nada é gravado, também depois de o lease vencer sem que outro tenha tomado o item. A tentativa impede que um processo antigo de mesmo nome escreva depois de uma retomada; use mesmo assim um `consumidor` único por processo.
- **Lease ilegível conta como vencido.** O lease gravado é interpretado como instante, não ordenado como texto. Um valor que não se lê como data e hora, ou sem fuso, vale como vencido. É a regra alinhada com a recuperação após reinício da #147, que conta o mesmo valor como lease vencido ao decidir se uma execução tem lease válido; assim, a execução recuperada e o item dela não ficam presos por causa do mesmo valor. `tomar` e `liberar_vencidos` o soltam (item `pendente`, ou `falhou` se as tentativas acabaram), e `renovar`, `gravar_checkpoint`, `concluir` e `falhar` o recusam. Um lease legível e com fuso vale pelo instante que representa, mesmo em outro deslocamento (`renovar` o regrava em UTC canônico). A fila grava sempre o formato canônico; o caso só aparece em linha escrita por outro caminho, e o banco só exige texto não vazio.
- **Tentativas.** Cada tomada soma uma tentativa e `tentativas` nunca passa de `limite_tentativas` (o banco também confere). Um lease que vence gasta a tentativa como uma falha. O limite padrão é 3 e o lease padrão é de 60 segundos; os dois são escolha desta parte, e o chamador pode passar outros valores. Não há espera entre as tentativas: o item que falhou volta a ser elegível na hora.
- **Só a execução `rodando` entrega itens.** Em `na_fila`, `pausando`, `pausada` e nas terminais, `tomar` devolve `None` e os itens ficam como estão; a pausa e o cancelamento são do ciclo (#147). `liberar_vencidos` e `enfileirar` não dependem disso.
- **Retomada.** O `WorkItem` que `tomar` devolve traz `checkpoint` e `resultado_parcial`. O que o consumidor grava com `gravar_checkpoint` é o estado inteiro (substitui, não acrescenta), então refazer um passo não duplica o resultado.
- **Recusa sem efeito.** Entrada inválida e posse inválida levantam antes de gravar; os testes comparam todas as tabelas de execução antes e depois (`tests/execucao/test_fila.py`). As mensagens não trazem dono, id nem valor gravado.
- **Dentro de uma transação do chamador.** Chamadas da fila dentro de `with armazenamento.execucao.transacao():` se juntam a ela, como as da parte 1.

Esta parte não cancela itens (`cancelado` continua sem operação que o grave), não limita o tamanho da fila e não emite RunEvent: o ciclo e os eventos são da #147.

## Migração 0003

`src/raio_x/db/migrations/sqlite/transacional/0003_execucao_duravel.sql`. Forward-only: não há `down`. A `0001` e a `0002` não mudam (`tests/execucao/test_execucao_migracao.py` confere o checksum delas). Cada migração roda numa transação e uma que falha é desfeita.

- Refaz `investigation_run`: cria a tabela nova, copia as linhas com `estado = concluida`, `tipo_origem = migrada` e `criada_em = migrado_em`, apaga a antiga e renomeia a nova, e recria o índice único da migração dos JSON. Foi preciso refazer porque a `0002` criou `origem` e `id_legado` como obrigatórios e o SQLite não afrouxa `NOT NULL` no lugar. O teste da migração parte de um banco com a `0001` e a `0002` e dados sintéticos, e confere que cada campo antigo continua igual, que `PRAGMA foreign_key_check` não acha nada e que o índice de idempotência da `0002` continua valendo.
- Cria `work_item`, `run_event` e os gatilhos descritos acima.
- O código da migração dos JSON (`sqlite_migracao.inserir_execucao`) passou a informar `estado`, `tipo_origem` e `criada_em` ao inserir, porque a tabela agora os exige.

**Caminho de volta.** Antes de abrir o banco com este código, faça `sift backup`; o retorno é `sift restaurar` desse backup e voltar o código anterior. Um banco já migrado pela `0003` não é aceito pelo código anterior (versão desconhecida, `MigracaoDivergente`), como na [ADR 0008](../adr/0008-persistencia-e-isolamento.md).

## Verificação

```bash
uv run pytest -q tests/execucao tests/persistencia_sqlite
bash verificar.d/py-importlinter.sh
uv run mypy
```
