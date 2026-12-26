# Observabilidade base (EF.16)

Logs JSON e métricas por rodada, só com a biblioteca padrão (sem OpenTelemetry, Prometheus ou agente externo). O código está em `src/raio_x/observabilidade.py`: o `.importlinter` é exaustivo e este núcleo compartilhado já é a camada que `coleta`, `provedores_ia`, `pipeline` e `web` podem importar.

## Logs

- Logger raiz do produto: `sift` (filhos: `sift.rodada`, `sift.web`, `sift.tarefas`, `sift.execucao`). `configurar_logging()` instala um handler JSON em stderr e é chamado por `raio-x` (CLI) e por `python -m raio_x.coleta` (`coleta.main`). Sem configuração o logger fica mudo.
- Uma linha JSON por registro: `ts` (UTC, `Z`), `nivel`, `logger`, `evento`, `request_id`, `lote_id`, `rodada_id` e os campos extras do evento. Exceções vão em `excecao.tipo` e `excecao.traceback`.
- Nível: `SIFT_LOG_NIVEL` (`DEBUG`, `INFO`, `WARNING`, `ERROR`; padrão `INFO`; valor inválido cai em `INFO`). A exceção é `catalogo_metrica`, que sai em todos esses níveis (veja "Métrica da CLI do catálogo").
- Identificadores via `contextvars`: `contexto_log(request_id=..., lote_id=..., rodada_id=...)`. O middleware da API define `request_id` (aproveita `X-Request-ID` se for `[A-Za-z0-9._-]{1,64}`, senão gera um) e o devolve no cabeçalho da resposta. `Tarefas` copia o contexto para a thread do executor, então os logs de uma tarefa carregam o `request_id` da requisição que a criou e o `lote_id`.
- Eventos: `requisicao`, `rodada_inicio`, `etapa_fim`, `chamada_ia`, `rodada_fim`, `tarefa_falhou`, `historico_do_lote_nao_gravado`, `tabela_de_precos_ilegivel`, `metricas_nao_gravadas`, `catalogo_metrica`.
- Eventos de falha da coleta, sem a mensagem nem o traceback da exceção: `erro_inesperado_no_site` (um site; leva `item` e `tipo_erro`), `erro_na_verificacao_da_linha` (tarefa durável; leva `item` e `tipo_erro`) e `cliente_http_nao_abriu` (a coleta não começou; leva `tipo_erro`). Na tarefa durável, a coleta registra `erro_inesperado_no_site` a cada tentativa que levanta erro e, no item que gasta as tentativas, de novo, com `tipo_erro` `TentativasEsgotadas`, quando a linha é montada.

## Redação de segredos

`FiltroRedacao` + `FormatadorJSON.format` redigem para `[REDIGIDO]`, na mensagem, nos argumentos, nos campos extras, na exceção formatada e no stack:

- o valor de qualquer variável de ambiente terminada em `_API_KEY`, `_TOKEN`, `_SECRET` ou `_PASSWORD` (e `DATABASE_URL`) com 4 ou mais caracteres (valores de 1 a 3 não são redigidos para não descaracterizar texto comum), lido no momento da emissão (cobre `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` e as futuras);
- por formato, mesmo sem variável de ambiente: `Bearer <token>`, `sk-...` e `x-api-key`/`api_key` `: valor`.

Limite conhecido: segredo que não está no ambiente nem tem um dos formatos acima passa. Não registre corpo de requisição ou resposta de provedor em log. `tests/engenharia/test_ef_16_logs_sem_vazamento.py` reprova `traceback.print_exc/print_exception/print_stack`, `logging.basicConfig` e `logging.getLogger` fora do namespace `sift` em `src/raio_x` (esses caminhos escapariam da redação); sem linha de base, o código atual está limpo.

## Métricas da rodada

`rodada_medida(pasta, rodada_id)` envolve a coleta (`coletar_csv`, tarefas da web) e a verificação/análise (`verificar_pasta`, `analisar_pasta`). Ao sair, grava `metricas_rodada.json` na pasta da saída (atômico, `versao_esquema: 1`); a verificação posterior da mesma rodada continua do arquivo existente. O `rodada_id` é o de `resultado.json` (ADR 0003); saída legada sem `rodada_id` não grava métricas.

| Campo | Origem |
| --- | --- |
| `etapas.<nome>.duracao_s` / `execucoes` | `etapa()` / `@etapa_medida`: `guardrails_url`, `coleta`, `verificacao`, `analise` |
| `ia.chamadas`, `tokens_entrada`, `tokens_saida` | uso devolvido pela API (Anthropic `usage.input_tokens/output_tokens`; OpenAI/OpenRouter `usage.prompt_tokens/completion_tokens`; Claude CLI `usage.input_tokens/output_tokens` do envelope, se vier); `ia.por_modelo` repete por `provedor/modelo`. Tokens de cache de prompt não entram na soma |
| `ia.custo_estimado_usd` | tokens × tabela de preços configurável (abaixo) |
| `ia.chamadas_sem_uso`, `chamadas_sem_preco`, `chamadas_com_erro` | contadores de lacuna |
| `coleta.paginas`, `coleta.bytes` | cada resposta do buscador (inclui tentativas de recuperação de 404); bytes = markdown em UTF-8 |
| `rss_pico_kb` | `resource.getrusage(RUSAGE_SELF).ru_maxrss` do processo (pico desde o início do processo); `null` no Windows |

Regra de ausência: o que a API não informou é `null`, nunca estimado. Sem `usage` na resposta, tokens e custo ficam `null` (a chamada continua contada em `chamadas_sem_uso`). Soma com lacuna: `tokens_*` somam só as chamadas que informaram.

Cobertura do uso de tokens: Anthropic com SDK falso, OpenAI e OpenRouter com respostas HTTP simuladas. A leitura de `usage.input_tokens` e `usage.output_tokens` no Claude CLI é uma suposição do adaptador, ainda não observada nessa CLI; quando não há `usage`, tokens e custo ficam `null`.

### Preços

Não há preço embutido. `SIFT_PRECOS_IA_ARQUIVO` aponta para um JSON `{"<provedor>/<modelo>": {"entrada_por_mtok_usd": N, "saida_por_mtok_usd": N}}` (USD por milhão de tokens), por exemplo `"anthropic/claude-haiku-5-5"`. Modelo fora da tabela, arquivo ausente ou ilegível: `custo_estimado_usd = null`. O custo é uma estimativa com o preço que você configurou, não fatura.

## Métrica da CLI do catálogo

`raio-x catalogo ...` ([catálogo](catalogo.md)) não grava `metricas_rodada.json`: a pasta do catálogo guarda versões imutáveis e o ponteiro `ATUAL`, e a escrita nela é de `publicar`, `reverter` e `podar`. Cada execução emite uma linha de log `catalogo_metrica` (logger `sift.catalogo`, stderr), também quando é recusada. O logger `sift.catalogo` tem nível próprio (`INFO`), então `SIFT_LOG_NIVEL=WARNING` ou `ERROR` não a filtra; os demais eventos, como `etapa_fim`, seguem o nível geral. Cada etapa sai ainda como `etapa_fim` (`catalogo_leitura_rfb`, `catalogo_leitura_osm`, `catalogo_publicacao`, `catalogo_reversao`, `catalogo_leitura`, `catalogo_consulta`).

| Campo | Conteúdo |
| --- | --- |
| `comando` | `importar`, `reverter`, `situacao`, `consultar`, ou `catalogo` quando o uso da linha de comando foi recusado antes de saber o subcomando |
| `resultado` | `ok`, `recusada` (recusa no padrão da CLI) ou `falhou` (exceção não prevista, que continua com traceback) |
| `recusa` | código estável da recusa (`lote_recusado`, `extrato_invalido`, `sem_versao_atual`, `uso_invalido`...) ou o nome da exceção em `falhou`; `null` em `ok` |
| `etapas_s` | segundos por etapa (`leitura_rfb`, `leitura_osm`, `publicacao`, `reversao`, `leitura`, `consulta`); só as etapas que começaram |
| `linhas.rfb`, `linhas.osm` | `importar`: `lidas` e `aceitas` (linhas), `problemas` (contagem completa dos problemas da fonte), `recusadas` (linhas com ao menos um problema), `recusadas_por_motivo` (código → problemas; a soma é `problemas`) e `diagnosticos_na_amostra` (quantos problemas a amostra de diagnósticos do erro guarda) |
| `linhas.rfb.devolvidas`, `linhas.catalogo.lidas` | `consultar`: itens da página; `situacao`: soma das linhas das tabelas do manifesto |

- RFB: `lidas` são os estabelecimentos lidos do arquivo e `aceitas` os que ficaram no recorte; a diferença são os descartados pelo recorte, não recusados. A recusa do lote usa a contagem completa que `LoteRecusado` guarda por tabela (`contagem`), separada por fonte: cada fonte tem os próprios `problemas`, `recusadas` e `recusadas_por_motivo`, sem repetir o total do lote. A amostra de diagnósticos do erro guarda no máximo 50 problemas no lote todo, então `diagnosticos_na_amostra` pode ser menor que `problemas` (até zero, quando a amostra já encheu com a outra fonte). Um problema sem linha (arquivo ausente ou ilegível, colunas inesperadas) conta em `problemas` e não em `recusadas`. O OSM só é lido depois da RFB, então um lote da RFB recusado na leitura não traz `linhas.osm`.
- OSM: o leitor devolve só os objetos aceitos, então `lidas` é `null` (regra de ausência: nunca estimado). Extrato recusado é um problema só, sem linha: `problemas` 1, `recusadas` 0 e `recusadas_por_motivo` com o motivo do `ExtratoInvalido`.
- O stdout do comando não leva a métrica: a resposta de `consultar` não pode mudar com o tempo.

## Exposição

`GET /api/status` ganha o campo opcional `metricas_rodada` (conteúdo de `metricas_rodada.json` da saída ou do lote ativo). Sem rodada medida o campo é omitido, então o contrato legado (`tests/test_web_config_ia.py`) e o snapshot `docs/api/openapi.json` (rota com `response_model=None`) não mudam. O mesmo arquivo é o "registro da rodada" em disco, ao lado de `resultado.json`.

## Alinhamento com `RunEvent` e métricas de benchmark

- `RunEvent` persistido (#147, [ciclo da execução](execucao-ciclo.md)): cada transição de uma InvestigationRun e cada término de WorkItem grava uma linha em `run_event` e emite a mesma linha no logger `sift.execucao`, só depois do COMMIT real da transação que grava (a do `Eventos` ou a do chamador, via `ao_confirmar` do adaptador). Uma transição desfeita, por rollback ou por um bloco aninhado que falhou, não deixa linha de log.
  - Campos persistidos: `event_id`, `tipo_execucao` (`investigation_run`), `execucao_id`, `sequencia` (1, 2, 3 por execução, sem buraco), `ts` (UTC, ISO 8601, milissegundos, do relógio injetado), `evento` e `carga`.
  - Eventos: `execucao_criada`, `execucao_iniciada`, `execucao_pausa_pedida`, `execucao_pausada`, `execucao_cancelamento_pedido`, `execucao_cancelada`, `execucao_retomada`, `execucao_concluida`, `execucao_falhou`, `item_concluido`, `item_falhou` e `item_cancelado`.
  - `carga` de transição: `estado_anterior`, `estado_novo`, `origem` (`pedido`, `executor` ou `recuperacao`) e `motivo` quando houver (sempre um código de `MOTIVOS_DE_FALHA`, nunca texto livre); a de criação leva `estado_novo` e, na duplicação, `duplicada_de`; a de item leva `work_item_id`, `acao`, `estado` e `tentativas`, sem `recurso`, `checkpoint` nem `resultado_parcial`. Nunca leva segredo nem conteúdo coletado.
  - Correlação: `request_id` e `rodada_id` do contexto de log (`contexto_log`) entram na `carga` quando existem, e a linha de log os traz pelos campos de sempre, com os valores do contexto em que o evento foi registrado (o contexto é capturado no registro e restaurado ao emitir depois do COMMIT). Sem contexto, a `carga` não os leva (nada é inventado).
  - Linha de log: `evento` é o nome do evento; os campos extras são `workspace_id`, `tipo_execucao`, `execucao_id`, `event_id`, `sequencia`, `ts_evento` (o `ts` gravado no banco) e `carga`. O `ts` da linha é o do formatador, como nas outras linhas, e pode diferir de `ts_evento` pelo tempo entre gravar e logar. A redação de segredos vale como em qualquer linha; o banco não guarda texto livre do chamador, porque o `motivo` é gravado como código (`motivo_seguro`, em [ciclo, eventos e recuperação](execucao-ciclo.md)).
  - Eventos de `prospecting_run` (#154): `prospeccao_criada` e `prospeccao_selecionada`, com a `carga` só de contadores, estado e hash do plano ([prospecção](prospeccao.md#eventos)). O que não existe ainda: o RunEvent órfão ao apagar uma execução, que pede migração.
  - Eventos do grafo de pistas (#152): `pista_aceita`, `pista_descartada`, `pista_negada` e `grafo_atualizado`, da `investigation_run`, com a `carga` só de ids, nomes de ação e adaptador, códigos fechados, contadores e o SHA-256 do recurso, nunca o recurso nem conteúdo de página ([grafo de pistas](grafo-de-pistas.md#runevent)).
- Os marcos de benchmark pedem CPU-segundos, pico de memória (cgroup), p50/p95, tráfego, tokens, cache hit e custo/lead. O EF.16 cobre duração, pico de RSS, bytes de página, tokens e custo estimado por rodada e por modelo. Não cobre CPU-segundos, p50/p95, cache hit nem memória por cgroup: lacunas para esses marcos.

## Carga que a API de tarefas expõe

`GET /api/tarefas/{id}/eventos` ([execução das tarefas](execucao-tarefas.md#eventos-itens-e-duplicar-211)) devolve os `RunEvent` da execução em ordem de `sequencia`, com `sequencia`, `evento`, `ts` e `carga`. O banco já guarda só o que o contrato permite; a API aplica uma segunda trava, uma **lista de permissão por tipo de evento**: da `carga` só saem as chaves da tabela, e só com valor escalar (texto, número, booleano ou nulo). Chave fora da lista não sai, e um tipo de evento que não está na tabela sai com a `carga` vazia (`{}`). `request_id` e `rodada_id` são a correlação de cima e só existem quando o evento nasceu num contexto de log.

| Evento | Chaves da `carga` |
| --- | --- |
| `execucao_criada` | `estado_novo`, `duplicada_de`, `request_id`, `rodada_id` |
| `execucao_iniciada` | `estado_anterior`, `estado_novo`, `origem`, `motivo`, `request_id`, `rodada_id` |
| `execucao_pausa_pedida` | `estado_anterior`, `estado_novo`, `origem`, `motivo`, `request_id`, `rodada_id` |
| `execucao_pausada` | `estado_anterior`, `estado_novo`, `origem`, `motivo`, `request_id`, `rodada_id` |
| `execucao_cancelamento_pedido` | `estado_anterior`, `estado_novo`, `origem`, `motivo`, `request_id`, `rodada_id` |
| `execucao_cancelada` | `estado_anterior`, `estado_novo`, `origem`, `motivo`, `request_id`, `rodada_id` |
| `execucao_retomada` | `estado_anterior`, `estado_novo`, `origem`, `motivo`, `request_id`, `rodada_id` |
| `execucao_concluida` | `estado_anterior`, `estado_novo`, `origem`, `motivo`, `request_id`, `rodada_id` |
| `execucao_falhou` | `estado_anterior`, `estado_novo`, `origem`, `motivo`, `request_id`, `rodada_id` |
| `item_concluido` | `work_item_id`, `acao`, `estado`, `tentativas`, `request_id`, `rodada_id` |
| `item_falhou` | `work_item_id`, `acao`, `estado`, `tentativas`, `request_id`, `rodada_id` |
| `item_cancelado` | `work_item_id`, `acao`, `estado`, `tentativas`, `request_id`, `rodada_id` |
| `orquestracao_parada` | `codigo`, `estado_final`, `passos`, `request_id`, `rodada_id` |
| `leitura_do_site` | `paginas`, `bytes`, `request_id`, `rodada_id` |
| `disjuntor_aberto` | `codigo`, `adaptador`, `request_id`, `rodada_id` |
| `disjuntor_fechado` | `codigo`, `adaptador`, `request_id`, `rodada_id` |
| `disjuntor_fonte_trocada` | `codigo`, `de`, `para`, `request_id`, `rodada_id` |
| `disjuntor_pista_adiada` | `codigo`, `adaptador`, `acao`, `escopo`, `recurso_tipo`, `request_id`, `rodada_id` |

- A tabela é `CARGA_PERMITIDA` em `src/raio_x/web/tarefas_detalhe.py`, e `tests/tarefas_duraveis/test_detalhe_eventos.py` confere as duas e que nenhuma chave que o ciclo grava para esses eventos é descartada. Evento novo, ou chave nova num evento existente, só aparece na API depois de entrar nas duas.
- Ficam de fora, por não serem eventos de uma tarefa da web: os eventos do grafo de pistas (`pista_*`, `grafo_atualizado`) e os de `prospecting_run`. Quando uma tarefa os ganhar, saem com a `carga` vazia até a tabela os listar.
- `recurso`, `checkpoint`, `resultado_parcial`, dono e lease do item nunca saem pela API de eventos.

## Como testar

- `tests/test_observabilidade.py`: formato, contexto, nível e redação.
- `tests/test_pipeline_observabilidade.py`: rodada sobre fixture com Anthropic falsa, métricas, preço nulo e `/api/status`.
- `tests/engenharia/test_ef_16_logs_sem_vazamento.py`: check de AST com canário.
- `tests/test_catalogo_cli.py`: a métrica `catalogo_metrica` de cada comando do catálogo, ok e recusada.
- `tests/execucao/test_eventos.py` e `tests/execucao/test_ciclo_atomicidade.py`: o RunEvent do ciclo, a sequência, a correlação, a linha de log do logger `sift.execucao` (só depois do commit real), a atomicidade com erro tratado e o motivo gravado como código.
