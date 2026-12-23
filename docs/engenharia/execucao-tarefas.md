# Tarefas da web sobre a execução durável (#148, parte 4 da #34)

Liga as tarefas da web (consulta avulsa e lote) às InvestigationRun das partes [1](execucao.md), [2 (fila)](execucao.md#fila-durável-146) e [3 (ciclo e recuperação)](execucao-ciclo.md), sem mudar o esquema, a migração `0003` nem as 14 transições. Entrega `raio_x.web.tarefas_duraveis` (as tarefas sobre o banco), `raio_x.web.processamento` (os passos de coleta, verificação e análise, antes dentro de `tarefas.py` e agora compartilhados), três rotas novas e a ligação feita pela `cli`. Fica de fora: qualquer mudança na tela (a [#40](https://github.com/RafaelMKn/Sift/issues/40) cuida do monitor) e agendamento recorrente.

## O que muda e o que não muda

- **Não muda:** `GET /api/tarefas`, `GET /api/tarefas/{id}`, `POST /api/tarefas/consulta`, `POST /api/tarefas/lote`, `POST /api/tarefas/lote/upload` e as rotas de lote. Os campos (`id`, `tipo`, `estado`, `etapa`, `feitos`, `total`, `criada_em`, `terminada_em`, `erro`, e `arquivo` e `lote_id` ou `url` e `resultado_id`), os códigos e as mensagens são os de antes. O contrato OpenAPI só ganha as três rotas novas (`tests/engenharia/test_ef_13_contratos.py`, `docs/api/openapi.json` sem remoções).
- **Muda por trás:** com a execução durável ligada (`sift web` liga), cada tarefa é uma InvestigationRun avulsa e o `id` da tarefa é o `investigation_run_id` (10 caracteres hexadecimais, como antes). Sem ela (`criar_app` sem `execucao`, usado nos testes antigos), as tarefas continuam na memória, como eram, e só as três rotas novas respondem recusa.
- **Acréscimos nos campos da tarefa** (só por adição): `estado_execucao`, `investigation_run_id`, `tipo_origem`, `prospecting_run_id`, `iniciada_em` e `motivo`. Com eles a tarefa é um superconjunto da `Execucao` que o monitor da web já espera (`web/src/execucoes/tipos.ts`).

## Estados nas rotas de sempre

A execução tem 8 estados; o cliente de hoje (`web/src/api.ts`, `interface Tarefa`) só aceita `na_fila`, `rodando`, `concluida` e `falhou`. Um estado a mais derruba a tela de Consulta e mantém o polling de uma tarefa já parada (achado do QA na rodada 1). Por isso `GET /api/tarefas` e `GET /api/tarefas/{id}` traduzem o estado, e o estado completo vai ao lado em `estado_execucao`:

| `estado_execucao` (durável) | `estado` nas rotas de sempre | Por quê |
| --- | --- | --- |
| `na_fila`, `rodando`, `concluida`, `falhou` | o mesmo | já eram do contrato |
| `pausando`, `cancelando` | `rodando` | o item em curso ainda termina |
| `pausada` | `na_fila` | parada à espera de `retomar`: não é terminal, o cliente segue consultando e `terminada_em` fica vazio |
| `cancelada` | `falhou`, com `erro` = `Tarefa cancelada` | terminal, e é o que o histórico do lote já registra para ela |

`etapa` continua dizendo o estado real (`Pausada`, `Cancelada`). As rotas novas (pausar, cancelar, retomar) devolvem o estado durável completo em `estado`, porque quem as chama conhece os estados novos. O monitor da web lê `estado_execucao` desde a parte 2 da #40 (#207); a Consulta continua no `estado` das rotas de sempre; o teste `tests/tarefas_duraveis/test_contrato_legado.py` lê o `api.ts` e confere que as rotas de sempre só trazem os estados dele.

## Forma da execução

| Item (`acao`) | Quantos | `recurso` | `escopo` | Resultado guardado |
| --- | --- | --- | --- | --- |
| `preparar` | 1 | `lote` ou `consulta` | o `lote_id`, ou o id da consulta | o portfólio ativo e a rodada |
| `coletar` | 1 por linha | a URL bruta | `<n>:<id da linha>` | o registro coletado (o markdown vai para `md/`, como antes) |
| `verificar` | 1 por linha | a URL bruta | `<n>:<id da linha>` | o resultado da verificação |

Cada item tem no máximo 2 tentativas (`LIMITE_TENTATIVAS_ITEM`): um lease que vence também gasta uma. Os itens nascem na mesma transação que a execução (ou nasce tudo ou nada), e a conferência de que não há outro lote em aberto entra nessa mesma transação (L-041, L-047). Um item guarda até 1 MiB; uma linha com mais que isso falha o item.

### O que uma falha derruba

| Onde o item gasta as tentativas | A linha | A execução |
| --- | --- | --- |
| `coletar`, com erro inesperado na leitura do site | `inconclusiva`, com a pendência `erro_inesperado_no_site`, como na tarefa em memória | segue |
| `verificar`, com erro na verificação ou na análise da linha | o que foi coletado, sem verificação, com `motivo_sem_verificacao` | segue |
| `preparar`, gravação do resultado (arquivo ou banco), abertura do cliente HTTP ou outro erro fora da leitura e da verificação da linha | — | `falhou`, com o motivo `limite_de_tentativas` |

O item continua `falhou` no funil e em `GET /api/tarefas/{id}/itens`, e não conta em `feitos`. Um lease vencido gasta tentativa como um erro: o item de linha que se esgota assim também vira linha com falha, sem rodar de novo na retomada. O item e a execução que caem juntos confirmam na mesma transação; por isso um item `coletar` ou `verificar` `falhou` numa execução que segue é sempre uma linha com falha.

Depois da coleta, a tarefa que não terminou `falhou` leva em `aviso` a contagem de sites acessados que falharam (o mesmo texto da tarefa em memória). Se todos os sites acessados de um lote falharam, ele termina `falhou`, sem ser ativado, com a contagem em `erro` e o `resultado.json` só da coleta; a consulta de uma URL conclui com o aviso. Site fora do ar não é erro inesperado. A diferença para a memória: a tarefa durável só decide isso depois de passar pelos itens `verificar`, que para essas linhas não chamam a IA. Testes: `tests/tarefas_duraveis/test_issue_302_site_falho.py`.

- `feitos` é o número de itens `coletar` e `verificar` concluídos e `total` é o de itens `coletar` e `verificar`; o `preparar` não conta. Enquanto a execução não saiu da fila (`iniciada_em` vazio), `total` é 0, como na tarefa em memória.
- `etapa` mostra o texto de sempre enquanto o processo vive e o nome do estado nos outros casos (`Na fila`, `Pausada`, `Cancelada`, `Concluída`).
- `erro` é o texto da falha enquanto o processo que a viu está vivo: o tipo e a mensagem da exceção; a coleta que não começou e o lote sem nenhum site lido trazem só a frase para quem usa. Depois de um reinício só resta o código do banco em `motivo`, e `erro` o repete: o banco guarda só os códigos de `MOTIVOS_DE_FALHA` (`execucao-ciclo.md`), nunca texto livre (L-067).
- A listagem traz todas as execuções avulsas do Workspace, da mais nova para a mais antiga, sem teto, como a lista em memória. O adaptador lê em páginas de 500 pelo cursor (`criada_em`, id) e a resposta não muda (`tests/tarefas_duraveis/test_contrato_legado.py`, de 1 a 1001 tarefas).

## Rotas novas

| Rota | Efeito | Resposta |
| --- | --- | --- |
| `POST /api/tarefas/{id}/pausar` | pede a pausa (`pausando`; `pausada` quando o item em curso termina) | 200 e a tarefa, com o estado durável completo |
| `POST /api/tarefas/{id}/cancelar` | pede o cancelamento (`cancelando`; `cancelada` ao fim do item em curso). Numa tarefa `na_fila` cancela na hora | 200 e a tarefa |
| `POST /api/tarefas/{id}/retomar` | volta uma tarefa `pausada` à fila | 200 e a tarefa |

Recusas, no padrão da API (`{"detail": "<mensagem>"}`): **404** `Tarefa não encontrada` para um id que não existe neste Workspace (inclusive o de outro Workspace, L-068); **409** quando o estado não aceita o pedido (`Não é possível retomar a tarefa: ela está rodando.`) e quando a execução durável não está ligada (`Pausar, cancelar e retomar exigem a execução durável…`). Uma recusa não grava evento, não muda estado nem item (`tests/tarefas_duraveis/test_controle.py`).

Pausar e cancelar são cooperativos: o item em curso termina e o executor, antes de tomar o próximo, fecha o pedido (`Ciclo.fechar_pedido`). Depois do pedido nenhuma ação nova começa (critério c).

### Lote e histórico

- Pausar não muda o lote no histórico (`rodando`); uma tarefa `pausada` continua contando como lote em aberto e bloqueia outro envio. Retomar a segue.
- Cancelar põe o lote no histórico como `falhou`, com `Tarefa cancelada`, e libera um novo envio. O lote ativo não muda.
- Concluir ativa o lote e falhar o marca `falhou`, como antes. O histórico dos lotes não ganha campo nem perde linha.
- **Lote ativo.** O lote, o ponteiro do lote ativo e o estado da tarefa confirmam na mesma transação do banco (seção "Lotes no banco" abaixo). A conclusão da execução marca o lote `concluido` e o torna o ativo junto com a transição `concluida`; um lote que falha nunca fica como o ativo; uma execução que perde a corrida (um pedido de pausa ou de cancelamento de outro app, ou a conclusão de outra instância) não grava nada. A rota `POST /api/lotes/{id}/ativar` decide pelo banco: só aceita lote que o banco guarda como `concluido` (409 com `O lote … ainda não está concluído.` antes disso, 404 para lote desconhecido). Testes: `tests/tarefas_duraveis/test_lote_ativo.py`, `test_lotes_processos.py` (processos separados), `test_lotes_banco.py`, `test_legado_duravel.py` e `tests/persistencia_sqlite/test_lotes_sqlite.py`.
- O `resultado.json` do lote tem o mesmo conteúdo final. Enquanto a coleta corre, ele guarda só a linha coletada por último (cada coleta é gravada ao terminar, para sobreviver a um reinício); ao fim da coleta recebe todas as coletas, como o legado gravava de uma vez, e ao fim da última verificação recebe o resultado final. Nenhum desses estados intermediários é lido pelo lote ativo, porque o lote só é ativado ao concluir.

## Lotes no banco (#195, parte B da #148)

O histórico dos lotes e o lote ativo moram no SQLite (migração `0006_lotes.sql`, adaptador `raio_x.db.sqlite_lotes`, só por acréscimo): a tabela `lote` guarda os onze campos que o histórico sempre guardou e a `lote_ativo` guarda o ponteiro, uma linha por Workspace. Toda chave começa por `workspace_id`. A `lote_legado` da `0002` (cópia da migração do Beta) não muda.

- **Uma transação só.** `iniciar`, `concluir`, `falhar` e os pedidos de pausa e de cancelamento da tarefa, junto com o lote e o ponteiro, rodam dentro de `Ciclo.eventos.transacao()`. Não existe estado provisório: quem lê o banco (a rota de ativação, outro processo) vê a tarefa e o lote antes ou depois, nunca no meio. `Ciclo.concluir` perder a corrida desfaz tudo junto (a `TransicaoInvalida` desfaz também o lote e o ponteiro), e `criar_lote` cria a execução, os itens e liga o lote a ela (`tarefa_id`) na mesma transação.
- **O arquivo `lotes/historico.json` é derivado.** Seu formato e as rotas de lote não mudam (decisão do Rafael no #105, até o fim da M6). Depois de cada COMMIT que mexe em lote, e na subida, `HistoricoDuravel` o regrava a partir do banco, sob uma trava de arquivo entre processos (`lotes/historico.json.lock`, `flock`; `msvcrt.locking` no Windows) e lendo o banco **dentro** da trava: quem grava por último escreve o que o banco tinha na hora da leitura, e toda confirmação posterior regrava de novo. Por isso não existe mais a janela entre ler e gravar o arquivo, que a trava local ao processo deixava aberta entre dois processos. Limite declarado: o arquivo é regravado logo depois do COMMIT, não junto dele. Quem lê o `historico.json` direto do disco, em vez de pelas rotas, pode ver por alguns milissegundos o estado de antes de a tarefa ficar terminal; as rotas e o `HistoricoDuravel` leem o banco e não têm essa janela.
- **Mudança de comportamento declarada.** Com a execução durável, falhar ao gravar o arquivo derivado (`OSError`, disco cheio) **não falha mais a tarefa nem o lote**: o banco já confirmou, o erro vai ao log (`historico_json_nao_regravado`) e o arquivo é conservado na próxima gravação ou na subida. Antes (#192) a tarefa falhava com `OSError: <texto>`. Sem a execução durável (memória), nada muda: o JSON segue sendo a fonte e o erro de gravação segue falhando a tarefa.
- **Importação.** Na primeira vez que o banco é usado num Workspace, os lotes que só existiam no JSON entram campo a campo, com o ponteiro ativo, numa transação (a linha de `lote_ativo` marca "já importado"; uma segunda importação, de outro processo, não faz nada). Depois disso o arquivo nunca mais é lido como fonte: apagado, vazio ou corrompido, é regenerado do banco na subida ou na próxima gravação. Corrompido **antes** da importação, ele é recusado como sempre (`GET /api/lotes` responde 500 com `Histórico de lotes corrompido: …`) e não é alterado.
- **Lotes de antes da #195.** Um lote que ficou `rodando` por uma execução que já terminou (o processo caiu entre as duas gravações, na versão anterior) é alinhado na subida (`lotes_reconciliados`), agora também em transação. Lote sem execução no banco (de antes da execução durável) segue o que o histórico importado diz.
- **Casos herdados.** (1) Um lote concluído no histórico em JSON cuja execução ligada (`tarefa_id`) existe no banco e ainda não terminou (a janela da versão anterior entre gravar o histórico e confirmar a tarefa) **não é ativável**: `POST /api/lotes/{id}/ativar` responde 409 `O lote … ainda não está concluído.`, como respondia antes, com ou sem a subida (`Tarefas.na_subida`) ter rodado; a decisão é tomada no banco, na transação da ativação (lote sem execução no banco, de antes da execução durável, vale só pelo estado do lote). (2) O validador do histórico em JSON sempre aceitou `tarefa_id` vazio (`""`); a `0006` guarda esse caso na coluna `importado` (1 só nas linhas que a importação cria): só a linha importada pode ter `tarefa_id` vazio, e todo lote registrado depois (`importado = 0`) continua recusando `""`. A coluna não aparece nas consultas, na rota nem no arquivo derivado. (3) Histórico vazio e arquivo apagado: a subida regrava o `historico.json` mesmo sem lote (`{"ativo": null, "lotes": [], "versao_esquema": …}`); fora da subida, sem lote e sem arquivo, nada é criado.
- **Migração do Beta (#104).** `inventariar`, `dry_run` e `migrar` leem os lotes do **banco** quando o histórico já foi importado para o Workspace do Beta (leitura sem tocar na pasta, a mesma do `dry_run`, que não cria nem altera arquivo) e do `historico.json` antes disso. O arquivo derivado pode ficar atrás do banco depois de uma falha de regravação, e a migração não pode perder lote confirmado.
- **Caminho de volta (forward-only).** A `0006` não tem `down`, e **voltar só o código não funciona**: o banco registra a `0006`, e o código anterior (que só conhece até a `0005`) recusa a subida com `MigracaoDivergente` ("Migração aplicada 0006_lotes não existe mais, ou o banco é de uma versão mais nova do Sift"), como na [ADR 0008](../adr/0008-persistencia-e-isolamento.md). O ponto de recuperação é o **backup tirado antes de abrir o banco com este código**: `sift backup <saida> <arquivo.tar.gz>` antes de subir; para voltar, pare o servidor, `sift restaurar <arquivo.tar.gz> <saida> --substituir` (a pasta atual fica guardada ao lado, em `<saida>.anterior-…`) e suba o código anterior, que abre o banco restaurado. O que foi gravado depois do backup (lotes, tarefas e execuções criados com a `0006`) fica só na pasta guardada ao lado e não volta sozinho. Prova: `tests/execucao/test_lotes_migracao.py::test_o_caminho_de_volta_e_o_backup_e_o_codigo_anterior_abre_o_banco_restaurado`.
- **Provas.** `tests/tarefas_duraveis/test_lotes_processos.py` roda o dono da tarefa num processo `spawn` e outro processo age sobre o mesmo banco, com `multiprocessing.Event` como barreira, sem `sleep`: pausa e cancelamento antes da conclusão, ativação do lote provisório, erro ao regravar o arquivo, dupla conclusão e a gravação atrasada do arquivo (vermelha na `main` `fbd2690`). `tests/execucao/test_lotes_migracao.py` prova a `0006` (só `CREATE`, aplica sobre a `0005` sem alterar nada, falha desfeita, caminho de volta pelo backup). `tests/tarefas_duraveis/test_lotes_herdados.py` prova os casos herdados (ativação, `tarefa_id` vazio, arquivo apagado com histórico vazio) e `tests/tarefas_duraveis/test_lotes_inventario.py`, a migração do Beta lendo o banco.

## Executor e subida

Uma thread executa (`ThreadPoolExecutor(max_workers=1)`): uma tarefa pesada por vez e um navegador. Cada passada abre a sua conexão com o banco (a conexão do SQLite não passa de uma thread para outra) e `_Passada` percorre os itens um a um até a execução deixar de estar `rodando`.

**Subida.** O `lifespan` do app chama `Tarefas.na_subida()` uma vez: roda `Ciclo.recuperar_apos_reinicio` para o Workspace, importa o histórico em JSON na primeira vez e regrava o arquivo derivado a partir do banco, alinha os lotes às execuções que terminaram sem o lote ser alinhado (`lotes_reconciliados`) e põe no executor as tarefas `na_fila`, `rodando`, `pausando` e `cancelando`. Uma segunda chamada devolve o mesmo relatório e não faz nada. `pausada` e `cancelada` ficam como estão. Os itens `concluido` não voltam: um reinício no meio de um lote refaz no máximo o item que estava em curso (critério b, `tests/tarefas_duraveis/test_reinicio.py`).

**Exclusão entre executores (L-092).** Em toda tomada de item, o executor confere na mesma transação de escrita que reserva o item (`BEGIN IMMEDIATE`) que nenhum item da execução está `em_execucao` com lease vivo (os vencidos são soltos antes de contar): se há, devolve `None` e a passada espera um passo de 1 s. Com dois apps sobre o mesmo SQLite, um só executa um item por vez, também depois do intervalo entre dois itens (`test_dois_apps_na_mesma_execucao_nunca_tem_dois_itens_em_execucao`, sem avançar o relógio). **O fechamento do pedido segue a mesma regra:** o laço da passada só fecha uma pausa ou um cancelamento (`pausando`/`cancelando`) na mesma transação em que confere que nenhum item da execução tem lease vivo; havendo um, o pedido segue aberto e a passada espera um passo, até o dono terminar o item ou o lease vencer (`test_dois_apps_pedido_nao_fecha_no_laco_com_item_de_outro_app` e `test_pedido_nao_fecha_no_laco_com_lease_vivo_de_outro_dono`, com dois apps e com um app e um consumidor de fora). Na entrada da passada o executor também espera os leases vivos antes de fechar um pedido e antes de iniciar uma tarefa que voltou à fila, e assim a tarefa nunca fica `pausada` ou `cancelada` com um item `em_execucao`. Limite: se o dono do item sumiu, o lease vence (60 s) e o item volta à fila; a exclusão vale enquanto o dono renova o lease. Sem migração e sem mudança no contrato da fila: só a leitura `contar_work_items` da parte 4.

## Nenhum agendamento recorrente

Nada nesta parte agenda trabalho no tempo: a recuperação roda uma vez na subida e o executor só roda o que um pedido do usuário, ou essa recuperação, pôs na fila. A única thread extra é a do lease (`raio-x-lease`): existe só enquanto um item roda, renova o lease dele a cada 20 s (lease de 60 s) e termina com o item. Não há `Timer`, agendador, `cron` nem laço que olhe o banco de tempos em tempos (critério d: `tests/tarefas_duraveis/test_seguranca.py` lê o código e confere que a thread some).

## Ligação e Workspace

A `web` não importa `raio_x.db` (contrato de camadas). A `cli` monta `ExecucaoDuravel` em `ligar_execucao_web(saida)`: abre `ArmazenamentoSqlite` em `<saida>/banco` a cada uso, para o Workspace do Beta (o mesmo da migração dos JSON), e abre uma vez já ao subir, para que um banco ilegível ou de versão mais nova recuse o servidor (`Servidor recusado: …`, código 1) antes de aceitar tarefas. Toda leitura e todo pedido levam o `workspace_id`; uma tarefa de outro Workspace não aparece nem se controla.

## Operação

- O banco novo fica em `<saida>/banco`. A pasta entra no `sift backup` como o resto da saída; antes de subir esta versão em produção, faça o backup.
- A parte 4 não trouxe migração (a `0003` já existia); a `0006` (#195) acrescenta as tabelas de lotes (seção "Lotes no banco"). Caminho de volta: a `0003` e a `0006` são forward-only, e o código anterior **não abre** um banco que as registra (`MigracaoDivergente`); o retorno é restaurar o backup tirado antes (`sift backup` antes de subir, `sift restaurar … --substituir` para voltar) e subir o código anterior. Detalhes na seção "Lotes no banco".
- O monitor da web (`web/src/execucoes`, #207) chama `GET /api/tarefas`, `GET /api/tarefas/{id}` e as três rotas de controle por `fonteHttp.ts`: 404 vira `nao_encontrada`, 409 vira `transicao_invalida` com o `detail` do servidor, e rede ou 5xx viram `indisponivel`. Ele lê `estado_execucao`; um estado que não é dos 8, ou a ausência do campo (execução durável desligada), mostra um aviso neutro e nenhum botão. O polling do detalhe para em `cancelada`, `concluida` e `falhou`.
- **Eventos, itens, funil e duplicar no monitor (#251).** O detalhe segue `proximo` em `/eventos` até `null` e, a cada ciclo, pede só o que vem depois da última `sequencia`; a sequência fora de ordem ou com buraco, o `proximo` que não é o último da página e o evento malformado viram erro no bloco, que mantém o trecho válido. O bloco não separa eventos por fonte, porque a API não a informa. O funil mostra os cinco estados do campo `funil`; sem o campo, só `feitos` e `total`, e um `funil` fora do contrato avisa e mantém o último válido. Os itens são lidos em páginas de 50, com filtro por `estado` e "Carregar mais"; o polling relê a primeira página só enquanto ela é a única carregada. Duplicar faz um `POST /duplicar` por pedido, sem repetição automática, e oferece o link da execução nova. Com a execução durável desligada, os blocos de eventos e itens mostram o `detail` do 409.
- **O que o monitor ainda não tem fonte para mostrar** (a API de tarefas não expõe): os resultados parciais dos itens; meta, orçamento e registros lidos; o funil por fonte; e as execuções que não são avulsas (`GET /api/tarefas` só lista `tipo_origem` `avulsa`). Nenhum número é estimado.

## Eventos, itens e duplicar (#211)

Parte 3 da [#40](https://github.com/RafaelMKn/Sift/issues/40): expõe, só por acréscimo, o que a execução durável já grava. Sem migração, sem coluna nova e sem mudar a máquina de estados; as leituras novas do adaptador ficam no fim de `raio_x.db.sqlite_execucao` e as rotas, em `raio_x.web.tarefas_detalhe`. O que não existe no banco continua fora.

| Rota | Efeito | Resposta |
| --- | --- | --- |
| `GET /api/tarefas/{id}/eventos?depois=<sequencia>&limite=<n>` | os RunEvents da execução, em ordem de `sequencia` | 200, `{"eventos": [...], "proximo": <sequencia> ou null}` |
| `GET /api/tarefas/{id}/itens?estado=<estado>&limite=<n>&depois=<cursor>` | os WorkItems da execução, em ordem de criação | 200, `{"itens": [...], "proximo": <cursor> ou null}` |
| `GET /api/tarefas/{id}` | o campo opcional `funil` | 200, a tarefa de sempre mais `funil` |
| `POST /api/tarefas/{id}/duplicar` | cria outra tarefa com a mesma entrada | 201 e a tarefa nova |

**Paginação (eventos e itens).** `limite` vai de 1 a 500 (padrão 100) e `depois` é um inteiro de 0 em diante (padrão 0: desde o início); fora disso é **422**. `proximo` é o valor que se passa em `depois` para pedir a página seguinte e é `null` na última: a API lê um item a mais que o `limite` para saber se há outra página, então uma página que termina exatamente no fim não anuncia uma vazia. Para os eventos o cursor é a `sequencia` do último evento da página (1, 2, 3, sem buraco). Para os itens é um número que só serve para voltar em `depois`: o `rowid` do item, que não muda quando o item muda de estado e só cresce, então a ordem e o cursor ficam estáveis enquanto outros itens entram ou terminam. `depois` além do fim devolve a lista vazia.

**Eventos.** Cada evento traz `sequencia`, `evento`, `ts` e `carga`. A `carga` passa por uma **lista de permissão por tipo de evento**: só saem as chaves de [observabilidade.md](observabilidade.md#carga-que-a-api-de-tarefas-expõe), com valor escalar; um tipo de evento fora da tabela sai com a `carga` vazia. O `event_id` e o `tipo_execucao` não saem.

**Itens.** Cada item traz `acao`, `recurso`, `escopo`, `estado`, `tentativas`, `limite_tentativas`, `criado_em` e `atualizado_em`. Não saem `resultado_parcial`, `checkpoint`, dono nem lease (nem o `work_item_id`). A lista traz todos os itens da execução, o `preparar` incluído, que é o primeiro (`recurso` é o tipo, `lote` ou `consulta`, e `escopo` a referência dele); quem só quer o trabalho do usuário filtra por `acao`. `estado` aceita `pendente`, `em_execucao`, `concluido`, `falhou` e `cancelado`; outro valor, inclusive vazio ou em maiúsculas, é **422**. Os itens de outra execução, ou de outro Workspace com o mesmo id, nunca aparecem.

**Funil.** `funil` conta os itens `coletar` e `verificar` por estado do WorkItem, com os cinco estados sempre presentes (zero quando não há): `{"pendente", "em_execucao", "concluido", "falhou", "cancelado"}`. O `preparar` não conta, como em `feitos` e `total`: a soma do funil é igual a `total` e `concluido` é igual a `feitos`. Enquanto a execução não saiu da fila (`iniciada_em` vazio) o `total` é 0, e por isso o `funil` **não vem**: o campo é opcional, e é a ausência dele, não zeros, que diz que ainda não há contagem. Só `GET /api/tarefas/{id}` o traz: a listagem e as respostas de pausar, cancelar e retomar não mudam. Sem a execução durável não há itens, e o campo não existe.

**Duplicar.** Cria uma execução nova, `na_fila`, com id novo e a entrada guardada nos itens `coletar` da origem. Os itens são criados na mesma transação da execução, com o evento `execucao_criada` e o campo `duplicada_de` (o id da origem). A duplicação preserva a execução, os itens e os eventos da origem. O corpo da requisição é ignorado.

- **Lote.** Cria um lote novo no histórico com os mesmos metadados da planilha (`arquivo_original`, `total_urls`, `ignoradas` e `coluna_url`) e as mesmas URLs e linhas, com o mesmo `escopo`. Copia o `entrada.csv` byte a byte quando o arquivo existe. A tarefa nova nasce ligada ao novo lote. A transação de escrita do SQLite serializa, inclusive entre instâncias, a checagem de lote em aberto e o registro da cópia. Se houver lote em aberto, inclusive a própria origem, a requisição recebe **409** `Já existe um processamento da planilha em andamento` antes de criar pasta ou gravar lote, execução, item ou evento da cópia. Uma duplicação concorrente recebe 409 enquanto o lote criado pela outra estiver em aberto.
- **Consulta.** Repete a URL com um id de resultado novo (`consultas/<id>`), para que o resultado da origem não seja sobrescrito. A regra do lote não vale para ela, como num envio novo de consulta.
- **Falha antes do COMMIT.** O SQLite desfaz o registro do lote, da execução, dos itens, do evento e do vínculo. A duplicação remove a pasta nova e o CSV copiado se tiver chegado a criá-los. Se a remoção falhar, o erro é registrado no log. Depois do COMMIT, a pasta é preservada mesmo que uma ação posterior falhe.
- A resposta é a tarefa nova no formato de sempre (`estado` `na_fila`, mais os campos de execução), como a de `POST /api/tarefas/lote`.

**Recusas, no padrão da API (`{"detail": ...}`).**

| Caso | Resposta |
| --- | --- |
| id inexistente, de outro Workspace, ou de uma execução que não é tarefa da web | **404** `Tarefa não encontrada`, nas quatro rotas, sem gravar nada |
| execução durável desligada (`criar_app` sem `execucao`) | **409** `Eventos, itens e duplicar exigem a execução durável…` (id desconhecido segue 404) |
| `limite` fora de 1 a 500, `depois` negativo ou que não é inteiro, `estado` fora da lista | **422** |
| `duplicar` com outro lote em aberto | **409** `Já existe um processamento da planilha em andamento` |

**Contrato.** `docs/api/openapi.json` só ganha as três rotas e os parâmetros delas (`Compatibilidade OpenAPI`); as respostas seguem sem `response_model`, como as das outras rotas de tarefas. `tests/tarefas_duraveis/test_contrato_legado.py` e a Consulta não mudam.

**Fora desta parte:** `resultado_parcial`, meta, orçamento e registros lidos, as execuções que não são avulsas e o funil por fonte (o orçamento vem com a parte 3 da #39).

**Provas.** `tests/tarefas_duraveis/test_detalhe_eventos.py` (ordem, páginas, limites, lista de permissão e a tabela da documentação), `test_detalhe_itens.py` (campos, filtro, cursor estável e o adaptador), `test_detalhe_funil.py`, `test_detalhe_duplicar.py` e `test_detalhe_isolamento.py` (404 e 409 por rota).

## Verificação

```bash
uv run pytest -q tests/tarefas_duraveis tests/execucao tests/test_web.py tests/test_web_lotes.py tests/test_cli.py
bash verificar.d/py-importlinter.sh
uv run mypy
uv run python scripts/gerar-openapi.py --check
```
