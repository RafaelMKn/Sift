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

- `feitos` é o número de itens `coletar` e `verificar` concluídos e `total` é o de itens `coletar` e `verificar`; o `preparar` não conta. Enquanto a execução não saiu da fila (`iniciada_em` vazio), `total` é 0, como na tarefa em memória.
- `etapa` mostra o texto de sempre enquanto o processo vive e o nome do estado nos outros casos (`Na fila`, `Pausada`, `Cancelada`, `Concluída`).
- `erro` é o texto da exceção enquanto o processo que a viu está vivo (igual ao de antes). Depois de um reinício só resta o código do banco em `motivo`, e `erro` o repete: o banco guarda só os códigos de `MOTIVOS_DE_FALHA` (`execucao-ciclo.md`), nunca texto livre (L-067).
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
- **Lote ativo e ordem da gravação (L-088).** O histórico em JSON é a única fonte do ponteiro do lote ativo, e o banco é a do estado da tarefa: não há transação entre os dois (a atomicidade completa é a #195, lotes no SQLite). Até lá, a ordem da conclusão mantém o legado e nunca deixa um lote falho ativo, sob a trava das leituras e dos pedidos da instância: (1) o histórico guarda o lote `concluido` e o ativo numa escrita só; se ela falhar (`OSError`, por exemplo, também a do ponteiro), a tarefa falha com `OSError: <texto>` e o lote vai a `falhou` com o mesmo texto, **como no legado**, e o ponteiro não anda; (2) a transição durável `concluida` decide: se um pedido de pausa ou de cancelamento de outro app chegou antes, ou se a escrita falha, o lote volta a `rodando` e o ponteiro ao lote de antes (`desfazer_conclusao`, que só mexe no ponteiro se ele ainda aponta para este lote), e a tarefa segue o pedido ou falha, mas só quando a execução NÃO ficou `concluida`: se duas instâncias terminam a mesma execução (adoção na subida depois do último item) e a que perde a transição lê `concluida` no banco, outra instância venceu a mesma conclusão e nada é desfeito (o lote segue `concluido`, e o ponteiro fica onde está, inclusive sobre uma ativação manual feita no meio da corrida; só um lote que alguém devolveu a `rodando` é concluído de novo). A mesma regra vale na escrita: `HistoricoLotes.concluir` é idempotente, então a instância que chega depois da conclusão de outra não muda o lote nem toma o ponteiro de volta, e o ativo de antes que ela guarda para desfazer vem da mesma escrita (`ativo_encontrado`), não de uma leitura anterior; (3) um lote que falha nunca fica como o ativo (`HistoricoLotes.falhar` solta o ponteiro que apontava para ele). A rota `POST /api/lotes/{id}/ativar` não confia no histórico: só aceita lote cuja execução está `concluida` no banco, lida pela `tarefa_id` (409 com `O lote … ainda não está concluído.` antes disso); lote sem execução no banco, de antes da execução durável, segue o histórico. O mesmo vale para a gravação de `rodando` ao iniciar. Ao falhar ou cancelar, a falha de gravar o histórico só é registrada no log (o estado da tarefa já vale e a subida seguinte alinha o lote). Limite, declarado: entre a escrita do histórico e a transição há uma janela de milissegundos em que `GET /api/lotes` já mostra o lote como ativo; se o processo cair nela, o ponteiro fica no lote até a tarefa ser retomada (volta a concluir) ou falhar (solta o ponteiro). A decisão de `concluir` sai do arquivo lido do disco na hora da escrita (o lote já consta `concluido` no JSON?), não de memória: vale também quando a ativação manual, a outra conclusão ou a primeira escrita vêm de outro processo. Outro limite, também da #195: a trava do histórico é local ao processo, então entre processos fica só a janela curta entre ler e gravar o JSON, sem trava. Testes: `tests/tarefas_duraveis/test_lote_ativo.py`, `test_legado_duravel.py` e `tests/test_lotes.py`.
- O `resultado.json` do lote tem o mesmo conteúdo final. Enquanto a coleta corre, ele guarda só a linha coletada por último (cada coleta é gravada ao terminar, para sobreviver a um reinício); ao fim da coleta recebe todas as coletas, como o legado gravava de uma vez, e ao fim da última verificação recebe o resultado final. Nenhum desses estados intermediários é lido pelo lote ativo, porque o lote só é ativado ao concluir.

## Executor e subida

Uma thread executa (`ThreadPoolExecutor(max_workers=1)`): uma tarefa pesada por vez e um navegador. Cada passada abre a sua conexão com o banco (a conexão do SQLite não passa de uma thread para outra) e `_Passada` percorre os itens um a um até a execução deixar de estar `rodando`.

**Subida.** O `lifespan` do app chama `Tarefas.na_subida()` uma vez: roda `Ciclo.recuperar_apos_reinicio` para o Workspace, alinha o histórico de lotes às execuções que terminaram sem o processo gravar (`lotes_reconciliados`) e põe no executor as tarefas `na_fila`, `rodando`, `pausando` e `cancelando`. Uma segunda chamada devolve o mesmo relatório e não faz nada. `pausada` e `cancelada` ficam como estão. Os itens `concluido` não voltam: um reinício no meio de um lote refaz no máximo o item que estava em curso (critério b, `tests/tarefas_duraveis/test_reinicio.py`).

**Exclusão entre executores (L-092).** Em toda tomada de item, o executor confere na mesma transação de escrita que reserva o item (`BEGIN IMMEDIATE`) que nenhum item da execução está `em_execucao` com lease vivo (os vencidos são soltos antes de contar): se há, devolve `None` e a passada espera um passo de 1 s. Com dois apps sobre o mesmo SQLite, um só executa um item por vez, também depois do intervalo entre dois itens (`test_dois_apps_na_mesma_execucao_nunca_tem_dois_itens_em_execucao`, sem avançar o relógio). **O fechamento do pedido segue a mesma regra:** o laço da passada só fecha uma pausa ou um cancelamento (`pausando`/`cancelando`) na mesma transação em que confere que nenhum item da execução tem lease vivo; havendo um, o pedido segue aberto e a passada espera um passo, até o dono terminar o item ou o lease vencer (`test_dois_apps_pedido_nao_fecha_no_laco_com_item_de_outro_app` e `test_pedido_nao_fecha_no_laco_com_lease_vivo_de_outro_dono`, com dois apps e com um app e um consumidor de fora). Na entrada da passada o executor também espera os leases vivos antes de fechar um pedido e antes de iniciar uma tarefa que voltou à fila, e assim a tarefa nunca fica `pausada` ou `cancelada` com um item `em_execucao`. Limite: se o dono do item sumiu, o lease vence (60 s) e o item volta à fila; a exclusão vale enquanto o dono renova o lease. Sem migração e sem mudança no contrato da fila: só a leitura `contar_work_items` da parte 4.

## Nenhum agendamento recorrente

Nada nesta parte agenda trabalho no tempo: a recuperação roda uma vez na subida e o executor só roda o que um pedido do usuário, ou essa recuperação, pôs na fila. A única thread extra é a do lease (`raio-x-lease`): existe só enquanto um item roda, renova o lease dele a cada 20 s (lease de 60 s) e termina com o item. Não há `Timer`, agendador, `cron` nem laço que olhe o banco de tempos em tempos (critério d: `tests/tarefas_duraveis/test_seguranca.py` lê o código e confere que a thread some).

## Ligação e Workspace

A `web` não importa `raio_x.db` (contrato de camadas). A `cli` monta `ExecucaoDuravel` em `ligar_execucao_web(saida)`: abre `ArmazenamentoSqlite` em `<saida>/banco` a cada uso, para o Workspace do Beta (o mesmo da migração dos JSON), e abre uma vez já ao subir, para que um banco ilegível ou de versão mais nova recuse o servidor (`Servidor recusado: …`, código 1) antes de aceitar tarefas. Toda leitura e todo pedido levam o `workspace_id`; uma tarefa de outro Workspace não aparece nem se controla.

## Operação

- O banco novo fica em `<saida>/banco`. A pasta entra no `sift backup` como o resto da saída; antes de subir esta versão em produção, faça o backup.
- Não há migração nova (a `0003` já existia). Caminho de volta: a versão anterior do código ignora o banco e volta às tarefas em memória; as execuções já gravadas ficam no banco, sem uso. Voltar não corrompe nada.
- O monitor da web (`web/src/execucoes`, #207) chama `GET /api/tarefas`, `GET /api/tarefas/{id}` e as três rotas de controle por `fonteHttp.ts`: 404 vira `nao_encontrada`, 409 vira `transicao_invalida` com o `detail` do servidor, e rede ou 5xx viram `indisponivel`. Ele lê `estado_execucao`; um estado que não é dos 8, ou a ausência do campo (execução durável desligada), mostra um aviso neutro e nenhum botão. O polling do detalhe para em `cancelada`, `concluida` e `falhou`.
- **O que o monitor ainda não tem fonte para mostrar** (a API de tarefas não expõe): eventos da execução (`RunEvent`, com a fonte de cada evento); os itens de trabalho (`WorkItem`), e com eles o funil detalhado (encontrados, únicos, investigados, em execução, pendentes, falharam, cancelados) e os resultados parciais; meta, orçamento e registros lidos; a ação de duplicar a pesquisa; e as execuções que não são avulsas (`GET /api/tarefas` só lista `tipo_origem` `avulsa`). Esses blocos dizem "Ainda não disponível" e mostram só `feitos` e `total`; nenhum número é estimado.

## Verificação

```bash
uv run pytest -q tests/tarefas_duraveis tests/execucao tests/test_web.py tests/test_web_lotes.py tests/test_cli.py
bash verificar.d/py-importlinter.sh
uv run mypy
uv run python scripts/gerar-openapi.py --check
```
