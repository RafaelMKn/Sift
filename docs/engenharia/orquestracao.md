# Orquestração: orçamento, lacunas, prioridade, parada, planejador semântico e execução durável (#196, #203, #215, #257)

Parte 1 da [#39](https://github.com/RafaelMKn/Sift/issues/39). O pacote `raio_x.orquestracao` é o orquestrador determinístico das investigações: decide a ordem em que as Actions aprovadas pelo roteador de [pistas](pistas.md) rodam e quando a investigação para. Roda em memória, sem IA, sem banco e sem rede; a parte 3a (#215) põe o mesmo laço sobre a fila durável, o grafo persistido e um orçamento compartilhado entre processos, que entram por injeção (seção "Execução durável"). Este documento descreve o que o código faz hoje; o que fica para as outras partes está em "Fora desta parte".

Camada: Domínio, numa linha própria acima de `observacoes : pistas : discovery` ([arquitetura de camadas](arquitetura-camadas.md)). O pacote importa `raio_x.erros` e `raio_x.pistas`; `pistas` traz `empresas` por baixo. O contrato `orquestracao-isolada` do [`.importlinter`](../../.importlinter) proíbe o pacote de depender de `provedores_ia`, `guardrails_*`, `db`, `coleta`, `catalogo`, `execucao`, `web`, `site`, `discovery` e `observacoes`, direta ou indiretamente. Um teste (`tests/orquestracao/test_orquestracao_fronteiras.py`) confere os imports, a ausência de módulos de rede, de relógio e de sorteio, e faz o contrato falhar de propósito num pacote descartável.

O orquestrador usa os passos do roteador: `iniciar`, `receber`, `instantaneo` e, com o disjuntor (#216), [`substituir`](pistas.md#troca-de-adaptador-216).

## Módulos

| Módulo | O que traz |
| --- | --- |
| `orcamento` | `Dimensoes`, `BudgetLedger`, `Reserva`, `Violacao`; e, para o modo compartilhado (#215), a porta `ArmazenamentoOrcamento` (Protocol) e `Compartilhamento` |
| `lacunas` | `Objetivo`, `Capacidades`, `Lacuna`, `GapAnalyzer`, `ClasseDeCampo` |
| `prioridade` | `Heuristica`, `Pesos`, `PontosPorClasse`, `Pontuacao`, `PriorityScheduler` |
| `parada` | `MotivoDeParada`, `Situacao`, `StopEvaluator` |
| `gates` | `AvaliadorDeGates` (Protocol) e `VeredictoDeGate` |
| `orquestrador` | `Orquestrador`, `Retrato`, `Passo`, e os Protocols `Estimador`, `Medidor` e `ExtratorDeCampos` com os padrões `UmaAcaoPorPasso` e `CamposPorTipoDeNo` |
| `planejamento` | Gancho do planejador semântico (#203): o Protocol `PlanejadorSemantico`, `Candidata`, `Proposta`, `Planejamento`, `OrigemDaEscolha` e `MotivoDoFallback` |
| `duravel` | Execução durável (#215): `OrquestradorDuravel`, `CodigoDeParada`, `CalibracaoDuravel`, `EVENTO_DE_PARADA` e as portas (Protocols) `FilaDuravel`, `ItemDaFila`, `GrafoPersistido`, `RegistroDeEventos`, `CicloDaExecucao` e `LeitorDeExecucao` |
| `posse` | A porta `ArmazenamentoPosse` (#257): um orquestrador por execução |
| `calibracao` | `Calibracao`: leitura validada de `calibracao.json` |
| `erros` | `ConfiguracaoInvalida`, `OrquestracaoInvalida`, `ReservaInvalida`, `OrcamentoExcedido`, `AdmissaoFechada`, `AguardandoVez`, `PartidaRecusada`, `ExecucaoComOrquestrador`, `PosseDoOrquestradorPerdida`, `RetomadaDivergente` |

Tudo é reexportado por `raio_x.orquestracao`, menos `validar` e `RegistroDePistas`, que ficam em `raio_x.orquestracao.planejamento`.

## BudgetLedger

Quatro dimensões, em `Dimensoes(acoes, ms, bytes, tokens)`: inteiros maiores ou iguais a 0. O tempo em `ms` e o volume em `bytes` chegam medidos por quem chama; o pacote não lê relógio.

| Operação | Efeito |
| --- | --- |
| `BudgetLedger(limites)` | Um limite por dimensão. Limite 0 recusa qualquer uso da dimensão. |
| `reservar(estimativa)` | Devolve uma `Reserva`. Falha fechado: `OrcamentoExcedido` (com as dimensões que não cabem em `dimensoes`) se confirmado + reservado + estimativa passaria de algum limite; `AdmissaoFechada` se já houve violação. Nada fica reservado numa recusa. |
| `confirmar(reserva, gasto)` | Troca a reserva pelo gasto real. |
| `liberar(reserva)` | Devolve a reserva, sem gasto. |
| `cabe(estimativa)` | Diz se `reservar` aceitaria agora; não reserva. |
| `confirmado`, `reservado`, `violacoes`, `fechado`, `limites` | Leitura do estado. |

- Toda operação roda sob uma trava (`threading.Lock`). A soma do confirmado com o reservado nunca passa do limite quando várias threads reservam ao mesmo tempo: o teste usa 8 threads com o escalonador forçado a alternar o tempo todo e confere que passam exatamente as reservas que cabem.
- Uma `Reserva` vale uma vez. Confirmar ou liberar de novo, ou usar uma reserva de outro livro, levanta `ReservaInvalida` e não muda nada.
- **Gasto acima do reservado.** `confirmar` registra uma `Violacao(dimensao, reservado, gasto)` por dimensão excedida e fecha a admissão: o gasto real entra como foi (por isso o confirmado pode passar do limite nesse caso) e nenhuma reserva nova é aceita depois.

## GapAnalyzer

`Objetivo(gates, comerciais, opcionais)` traz os campos exigidos em três classes, cada uma um conjunto de nomes (`[a-z][a-z0-9_]*`). Um campo não pode estar em duas classes, e o objetivo precisa de ao menos um gate ou uma lacuna comercial.

| Classe | `ClasseDeCampo` | Papel |
| --- | --- | --- |
| `gates` | `GATE_IMPEDITIVO` | Gates impeditivos baratos. Só valem quando o `AvaliadorDeGates` os aprova; um reprovado encerra a investigação. |
| `comerciais` | `COMERCIAL` | Lacunas comerciais. Com os gates, definem a meta. |
| `opcionais` | `OPCIONAL` | Entram na prioridade, mas não seguram a parada. |

`GapAnalyzer(capacidades).analisar(objetivo, conhecidos)` devolve as `Lacuna(campo, classe, capacidades)` que ainda faltam, na ordem das classes (gates, comerciais, opcionais) e, dentro de cada uma, por nome. `capacidades` lista as ações que podem preencher o campo, segundo o mapa de capacidade `Capacidades` (`capacidade → campos`), que vem da calibração. Uma lacuna sem nenhuma capacidade conhecida continua na lista.

## PriorityScheduler

Cada Action aprovada e ainda não executada recebe uma `Pontuacao`: a soma ponderada de quatro componentes, cada um entre 0 e 1.

| Componente | Cálculo |
| --- | --- |
| `custo` | `1 − min(custo do manifesto / limites.custo_de_referencia, 1)`: barato pontua mais. |
| `novidade` | `1 / (1 + Actions já executadas do mesmo adaptador)`. |
| `utilidade` | Pontos das lacunas abertas que a capacidade da Action pode preencher, divididos pelos pontos de todas as lacunas abertas (0 se não há pontos). Cada lacuna vale `pontos_por_classe` da sua classe. |
| `qualidade` | `qualidade.por_adaptador` do adaptador, ou `qualidade.padrao`. |

`total = peso.custo·custo + peso.novidade·novidade + peso.utilidade·utilidade + peso.qualidade·qualidade`, arredondado a 9 casas. `ordenar` devolve da maior pontuação para a menor; o desempate é a `Action.chave` crescente. A mesma entrada dá a mesma ordem, em qualquer ordem de chegada das Actions. O teto de 1 000 000 em cada peso e em cada ponto mantém toda pontuação finita; sem ele, valores perto do máximo do `float` estourariam a soma e o NaN quebraria o desempate. Toda `Pontuacao` leva a `versao` da heurística.

## StopEvaluator

Os motivos são os de `MotivoDeParada`. `StopEvaluator.avaliar(situacao)` os testa nesta ordem e devolve o primeiro que vale (ou `None`, para seguir):

| # | Motivo | Quando |
| --- | --- | --- |
| 1 | `cancelada` | O sinal de cancelamento injetado devolve verdadeiro. |
| 2 | `gate_impeditivo` | Algum gate do objetivo foi reprovado. É a única reprovação. |
| 3 | `meta_atingida` | Todos os gates foram aprovados e todas as lacunas comerciais estão preenchidas. |
| 4 | `orcamento_esgotado` | A admissão está fechada por violação, ou nenhuma Action pendente cabe no orçamento. |
| 5 | `limite_de_passos` | O orquestrador executou `limite_de_passos` Actions. |
| 6 | `pistas_esgotadas` | Não há Action pendente e o roteador não cortou nenhuma por limite. |

Sem Action pendente e com o roteador incompleto (`Roteamento.completo` falso, por `limite_de_acoes` ou por limite de adaptador), o motivo é `limite_de_passos`, não `pistas_esgotadas`.

- **Meta atingida interrompe a admissão.** A Action que preenche a meta termina e é absorvida pelo roteador; as que ainda estavam na fila não são admitidas e aparecem em `Retrato.nao_executadas`. A meta vem antes do orçamento e do limite: quem a atinge no último passo permitido termina com `meta_atingida`.
- **`pistas_esgotadas` não é reprovação.** O `Retrato` marca `parou_sem_achar` nesse caso e `reprovado` só em `gate_impeditivo`.

## Gates do M4

```python
class AvaliadorDeGates(Protocol):
    def avaliar(self, gate: str, conhecidos: Collection[str]) -> VeredictoDeGate: ...
```

`VeredictoDeGate` é `aprovado`, `reprovado` ou `desconhecido`. O orquestrador chama o avaliador no início e depois de cada Action, para cada gate ainda não decidido, com os campos conhecidos (sem os próprios gates que ainda não foram aprovados). `aprovado` conta o gate como campo conhecido e não é reavaliado; `reprovado` encerra com `gate_impeditivo`; `desconhecido` mantém a lacuna e é reavaliado no passo seguinte. Um veredito fora do enum levanta `OrquestracaoInvalida`, e a checagem é pelo tipo: um texto igual a um membro (`"aprovado"`, `"reprovado"`, `"desconhecido"`) também é recusado, sem executar nada. Um campo de gate presente no grafo não basta: o gate só conta quando o avaliador o aprova. O objetivo com gates exige um `avaliador_de_gates`. A implementação real fica no M4; os testes usam um falso.

## Orquestrador

```python
orquestrador = Orquestrador(
    alvo="alvo_exemplo",
    adaptadores=[...],               # os mesmos adaptadores do roteador
    avaliador_de_politica=politica,  # AvaliadorPolitica (Policy Gate)
    limite_de_acoes=50,              # limite de Actions do roteador
    objetivo=objetivo,
    heuristica=calibracao.heuristica,
    capacidades=calibracao.capacidades,
    orcamento=BudgetLedger(limites),
    limite_de_passos=50,             # limite de Actions executadas pelo orquestrador
    avaliador_de_gates=gates,        # obrigatório se o objetivo tem gates
    cancelada=sinal,                 # Callable[[], bool], opcional
    estimador=..., medidor=..., extrator=...,   # opcionais
    conhecidos_iniciais=(),
    planejador=None,                 # PlanejadorSemantico, opcional (#203)
)
retrato = orquestrador.executar([semente, ...])
```

O orquestrador monta o `Roteador` com os mesmos adaptadores e a mesma política. `executar` roda uma vez:

1. `iniciar(sementes)` devolve as primeiras Actions aprovadas.
2. A cada volta, reavalia os gates, calcula a situação e chama o `StopEvaluator`.
3. Se pode admitir, pontua as pendentes e percorre a ordem: a primeira cuja estimativa o orçamento aceita (`reservar`) é a escolhida. Uma Action que não cabe fica pendente, e uma mais barata ainda pode passar; se nenhuma cabe, a parada é `orcamento_esgotado`.
4. Executa pelo adaptador do manifesto. Se o adaptador ou o medidor levantam erro, a reserva é liberada e o erro sobe.
5. `Medidor.medir` dá o gasto real, `confirmar` fecha a reserva e `receber(resultado)` devolve as novas Actions, que entram na fila.

Uma Action roda por vez, e a que está rodando termina e é absorvida antes de a parada ser reavaliada. Um `Result` que o roteador recusa levanta `ResultadoInvalido`, como no roteador sozinho.

- `Estimador` e `Medidor` padrão (`UmaAcaoPorPasso`): cada Action custa uma ação; `ms`, `bytes` e `tokens` ficam em 0. Quem mede tempo ou volume injeta o seu `Medidor`.
- `ExtratorDeCampos` padrão (`CamposPorTipoDeNo`): cada tipo de nó presente no grafo é um campo conhecido, com o mesmo nome (por exemplo `cnpj`). `conhecidos_iniciais` acrescenta campos já sabidos.

### Retrato

`Retrato` é imutável e traz tudo em ordem determinística: `motivo`, `reprovado`, `parou_sem_achar`, `gates_reprovados`, `passos` (cada `Passo` com a Action, a `Pontuacao`, o gasto e a `falha` da fonte, se ela não respondeu; `acoes_executadas` as lista em ordem), `nao_executadas` (por `Action.chave`), `gasto` por dimensão, `limites`, `violacoes`, `descartes` do roteador, `lacunas` restantes, `campos_conhecidos`, `versao_da_heuristica`, o `roteamento` completo e `planejamento`, o registro das consultas ao planejador semântico (vazio sem planejador; ver a seção seguinte).

## Planejador semântico (#203)

Parte 2 da [#39](https://github.com/RafaelMKn/Sift/issues/39), pela [ADR 0009](../adr/0009-escopo-de-produto-do-beta.md), seção 1: a IA só propõe ações de uma lista enumerada, citando a pista, os campos e as evidências; a política valida cada proposta; e sempre há um caminho determinístico sem IA.

### Gancho em `raio_x.orquestracao`

```python
class PlanejadorSemantico(Protocol):
    def propor(
        self,
        candidatas: tuple[Candidata, ...],
        lacunas: tuple[Lacuna, ...],
        conhecidos: frozenset[str],
    ) -> Proposta | None: ...
```

- **Candidatas.** A cada passo, as Actions pendentes, na ordem da parte 1 (já pontuadas). Cada `Candidata` traz a `Pontuacao` (e por ela a Action e a `chave`), a `pista` que a originou (a `Clue` que a política aprovou primeiro para aquela chave) e as `evidencias`: os ids das evidências das arestas do grafo que chegam ao recurso da Action, em ordem. A pista de uma semente não tem aresta nem evidência.
- **Proposta.** `Proposta(chave, pista, campos, evidencias)`: a `chave` de uma candidata, a pista de origem, os campos que ela preencheria e os ids das evidências citadas. `None` quer dizer nenhuma proposta.
- **Pista de origem.** Com planejador, o orquestrador envolve a política num `RegistroDePistas`, que repassa cada decisão sem mudar nada e guarda a primeira pista aprovada de cada chave. O roteador emite a Action logo depois dessa aprovação, então essa pista é a origem. O código de `raio_x.pistas` não muda.

O orquestrador valida a proposta e falha fechado, nesta ordem. A primeira recusa vale, e a escolha cai na ordem determinística da parte 1:

| # | Recusa | `MotivoDoFallback` |
| --- | --- | --- |
| 1 | O planejador devolveu `None`. | `sem_proposta` |
| 2 | Não é uma `Proposta`; a pista não é uma `Clue`; `campos` ou `evidencias` não são uma coleção de textos (`str` exato, sem subclasse, sem texto solto nem bytes); `campos` vazio; ou a comparação levanta erro. | `proposta_invalida` |
| 3 | A `chave` não é a de nenhuma candidata. | `chave_fora_da_lista` |
| 4 | A pista não é a origem da candidata. | `pista_nao_e_a_origem` |
| 5 | Algum campo não está entre as lacunas abertas. | `campos_fora_das_lacunas` |
| 6 | Alguma evidência não está entre as da candidata. | `evidencia_fora_da_pista` |
| 7 | A estimativa da Action não cabe no orçamento (`reservar` recusa; nada fica reservado). | `acima_do_orcamento` |
| — | O planejador levantou `TimeoutError`. | `tempo_esgotado` |
| — | O planejador levantou outra exceção. | `erro_do_planejador` |
| — | O sinal de cancelamento ficou verdadeiro durante a consulta (conferido logo depois dela, antes do passo 7). | `cancelada_na_consulta` |

- **Cancelamento durante a consulta.** A consulta acontece depois da decisão de parada do passo, então o orquestrador confere o sinal de novo quando ela volta, antes de reservar ou iniciar qualquer Action, tanto com proposta válida quanto no fallback. Cancelado nesse ponto, nada é reservado nem executado, a Action continua em `Retrato.nao_executadas`, o passo que não aconteceu fica registrado com `cancelada_na_consulta` e o motivo de parada é `cancelada`.
- **O que roda é sempre da lista.** Com a proposta válida, o orquestrador executa a Action da própria candidata, nunca um valor vindo da proposta. Com a recusa, nada fora da lista roda: a escolha segue a ordem da parte 1, inclusive a regra de pular a Action que não cabe.
- **Retrato.** Cada consulta vira um `Planejamento(passo, origem, motivo, proposta)` em `Retrato.planejamento`. `passo` é o índice, em `Retrato.passos`, do passo que a consulta decidiu; quando nenhuma Action coube, ele é igual a `len(Retrato.passos)`. `origem` é `planejador` ou `fallback`. Na recusa, só o código fixo de `MotivoDoFallback` fica registrado: nem a proposta recusada, nem a mensagem da exceção, nem texto do planejador. Na escolha aceita, `proposta` é montada com a chave e a pista da candidata e com os campos e as evidências já conferidos.
- **Sem planejador**, a política vai direto ao roteador e o laço é o da parte 1: o `Retrato` é o mesmo, com `planejamento` vazio. Com um planejador que nunca propõe, que levanta erro ou que esgota o tempo, o `Retrato` sem o campo `planejamento` é igual ao do fallback; os testes de `tests/orquestracao/test_orquestracao_planejador.py` comparam os dois.
- **Tempo.** O pacote não lê relógio. O tempo limite é aplicado por quem implementa o planejador; o orquestrador só trata o `TimeoutError` que receber.
- **Fronteira.** `raio_x.orquestracao.planejamento` importa só `raio_x.pistas` e o próprio pacote. O contrato `orquestracao-isolada` do `.importlinter` não muda: `orquestracao` continua sem importar `provedores_ia`.

### `raio_x.planejador_ia`

Implementação com IA do `PlanejadorSemantico`, na camada de `verificacao_evidencia` ([arquitetura de camadas](arquitetura-camadas.md)). Usa a interface que já existe em `raio_x.provedores_ia`, `executar_estruturado`, com saída estruturada e validada; `provedores_ia.py` não muda.

```python
planejador = PlanejadorIA(
    provedor="anthropic",    # um de provedores_ia.PROVEDORES
    modelo=None,             # None: o modelo padrão do provedor (o da etapa de verificação)
    host="127.0.0.1",
    timeout=60.0,            # segundos, por chamada ao provedor
    trechos={},              # id da evidência -> texto literal da página, opcional
)
orquestrador = Orquestrador(..., planejador=planejador)
```

- **Lista enumerada com ids curtos.** A consulta numera as candidatas (`c1`, `c2`...), as pistas distintas (`p1`...) e as evidências distintas (`e1`...). O esquema da resposta é montado a cada consulta, com enums fechados nesses ids e nas lacunas abertas, e recusa campo extra: `{"proposta": null}` ou `{"proposta": {"candidata", "pista", "campos", "evidencias"}}`. Nenhum texto da IA volta para a proposta: os ids são traduzidos de volta para a chave, a pista e as evidências da lista.
- **Fora do esquema.** `executar_estruturado` faz uma nova tentativa (`TENTATIVAS = 2`); se falhar de novo, ou se o provedor falhar (erro, tempo, sem chave), não há proposta e o orquestrador registra `sem_proposta`. Uma resposta que passa no esquema ainda é validada pelo orquestrador: por exemplo, a pista de outra candidata cai em `pista_nao_e_a_origem`.
- **Prompt** em [`src/raio_x/prompts/planejador_semantico.md`](../../src/raio_x/prompts/planejador_semantico.md), já coberto por `prompts/*.md` no `package-data`. A mensagem do usuário é um único bloco JSON entre `<dados_da_investigacao>` e `</dados_da_investigacao>`: lacunas, campos conhecidos, candidatas, pistas e evidências. Recursos, ids de evidência e trechos de página entram ali como dado, nunca como instrução; uma tag de abertura ou de fechamento dentro dos dados vira `[TAG REMOVIDA]`.
- **Limites da consulta.** Só as `MAXIMO_DE_CANDIDATAS` (20) primeiras candidatas da ordem padrão entram; cada trecho é cortado em `MAXIMO_DO_TRECHO` (2 000) caracteres. Sem candidatas ou sem lacunas, o provedor não é chamado.
- **Custo por chamada:** não medido. A chamada passa por `medir_chamada_ia`, como as outras chamadas de IA.
- **Testes:** `tests/planejador_ia/` usa `executar_estruturado` real com um SDK falso que devolve respostas roteirizadas, sem chave e sem rede (o `pytest-socket` bloqueia sockets). A rodada com IA real fica para a prova manual.

## Execução durável (#215)

Parte 3a da [#39](https://github.com/RafaelMKn/Sift/issues/39). `OrquestradorDuravel` roda o laço da seção "Orquestrador" sobre uma InvestigationRun persistida: a [fila durável](execucao.md#fila-durável-146) (`raio_x.execucao.fila.Fila`), o grafo persistido (`ServicoGrafo`), os RunEvents (`Eventos`), o ciclo de vida (`Ciclo`) e um `BudgetLedger` compartilhado. O pacote continua sem importar `raio_x.execucao` nem `raio_x.db` (contrato `orquestracao-isolada`): cada peça entra por injeção e é aceita por tipagem estrutural, pelos Protocols de `raio_x.orquestracao.duravel`. Nada em `raio_x.execucao`, `raio_x.web`, `provedores_ia` ou `guardrails_*` mudou.

```python
orcamento = BudgetLedger(
    limites,
    armazenamento=OrcamentoSqlite(arm, workspace_id=ws, orcamento_id="orcamento-do-lote"),
    dono=run_id,                                   # a própria execução
    compartilhamento=calibracao.duravel.compartilhamento,
)
orquestrador = OrquestradorDuravel(
    workspace_id=ws, investigation_run_id=run_id,
    consumidor="processo-1",                       # único por processo, como na fila
    fila=fila, grafo=servico_grafo, eventos=eventos, ciclo=ciclo,
    execucoes=arm.execucao,                        # obter_execucao
    calibracao=calibracao.duravel,
    posse=PosseSqlite(arm, workspace_id=ws),       # a mesma conexão da execução
    esperar=esperar_a_vez,                         # Callable[[], None]: a pausa entre dois pedidos da vez
    orcamento=orcamento,
    ...,                                           # os mesmos parâmetros do Orquestrador, menos `cancelada`
)
retrato = orquestrador.executar([semente])
```

Todas as peças ficam sobre o mesmo armazenamento (a mesma conexão), para que as transações delas se juntem. A posse garante um orquestrador por execução (seção "Um orquestrador por execução").

### O passo

1. **Partida.** A execução precisa estar `na_fila` (o orquestrador a inicia), `rodando`, `pausando` ou `cancelando`. Em outro estado (`concluida`, `falhou`, `cancelada`, `pausada`), `executar` levanta `PartidaRecusada` (`codigo` `partida_recusada`, subtipo de `OrquestracaoInvalida`) e nada é gravado. A investigação de um alvo trata essa recusa como a de posse: se outro processo concluiu, falhou, pausou ou cancelou a execução depois da leitura do estado, volta sem erro. Depois vêm a posse e, se a execução já tem itens, a retomada.
2. **Cancelamento.** O sinal `cancelada` da parte 1 é "a execução não está `rodando`", lido do banco. Pedir cancelamento ou pausa pelo `Ciclo` faz o laço parar antes de admitir a próxima Action.
3. **Reserva.** Como na parte 1, mas no orçamento compartilhado. `AguardandoVez` (o rodízio deu a vez a outra execução) faz o laço chamar `esperar` e pedir de novo; o cancelamento é conferido a cada volta.
4. **Item.** Numa transação só, o orquestrador confere a posse e que a execução ainda está `rodando`, grava pelo `ServicoGrafo` o retrato do roteador com só a Action escolhida (que vira um WorkItem pendente), toma o lease dele pela fila (`duracao_do_lease_s`) e vincula a reserva a esse lease. Se a execução não está `rodando`, a reserva é liberada e a Action volta às pendentes. Outro processo não grava no meio desse passo: a trava de escrita é uma só. Queda do processo ou erro inesperado no meio desfaz o passo inteiro. Se o vínculo é recusado, vale a seção "Vínculo recusado".
5. **Ação.** Grava o checkpoint (`{"passo": n}`), roda o adaptador fora de qualquer transação, mede e renova o lease.
6. **Conclusão, numa transação.** Confirma o gasto, grava o grafo com o resultado (se a execução ainda aceita conteúdo novo), conclui o item (o resultado gravado é só `{"arestas", "gasto"}`, mais o código em `falha` quando a fonte não respondeu), registra o RunEvent do término e conta a resposta ou a falha no disjuntor. Ou tudo confirma, ou nada.
7. **Falha.** Salvo o vencimento descrito abaixo, erro no adaptador, no medidor ou na gravação devolve o item à fila (`falhar`), libera a reserva e para a execução com o código `erro`; o erro sobe. Um item que não está pendente na hora de ser tomado (já trabalhado) também para com `erro`, sem rodar nada.

### Vínculo recusado (#309)

Se o processo para entre a reserva e o vínculo por mais que o prazo dela, o vínculo é recusado. O orquestrador confere a causa dentro da mesma transação:

- **Prazo vencido** (o lease do item ou a reserva): o passo inteiro é desfeito (nada de WorkItem, lease ou vínculo novo; o item que já estava gravado continua `pendente`, com as mesmas tentativas), a Action volta às pendentes e o laço a admite de novo, com reserva nova. Antes de tentar, a posse é renovada: se outro orquestrador assumiu, este levanta `PosseDoOrquestradorPerdida` sem mudar o estado da execução.
- **Limite.** Depois de `TENTATIVAS_DO_VINCULO` (3) recusas seguidas por prazo, a execução para `pausada` com o código `reserva_expirada` e pode ser retomada. Um vínculo aceito zera a contagem.
- **Outro motivo:** o item é devolvido à fila, o erro sobe e a execução para com `erro`.

**Depois do vínculo (#358).** Se o computador suspende e o lease vence, a fila recusa o checkpoint ou a renovação logo depois da ação. O vencimento também pode impedir a confirmação da reserva ou a conclusão do item. O orquestrador confere a posse e a tentativa sob a trava da fila. Se continua com a posse e o item perdeu o lease, a execução pausa com `lease_expirado`. O passo interrompido não deixa gasto nem resultado confirmado. Na retomada, a fila entrega primeiro o item pendente, respeitando o limite de tentativas. A leitura pode se repetir. Itens concluídos mantêm seus resultados e cobranças.

Se outro orquestrador já assumiu, ele recupera o item e pode concluir a execução. O anterior recebe `PosseDoOrquestradorPerdida` e não registra a pausa. Um pedido de pausa ou cancelamento tem precedência sobre o código de vencimento.

### Parada

A última transição da execução e o RunEvent `orquestracao_parada` são gravados na mesma transação: se um falha, o outro não fica. A carga do evento é `{"codigo", "estado_final", "passos"}`, com o código fixo de `CodigoDeParada`, nunca texto livre.

| Situação | `codigo` | Estado final |
| --- | --- | --- |
| Meta atingida | `meta_atingida` | `concluida` |
| Sem Action pendente (`pistas_esgotadas` da parte 1) | `sem_pistas` | `concluida`: não é falha |
| Nenhuma Action cabe no orçamento, ou admissão fechada | `orcamento` | `concluida` |
| `limite_de_passos` | `limite_de_passos` | `concluida` |
| Gate impeditivo reprovado | `gate_impeditivo` | `concluida` |
| Cancelamento pedido | `cancelada` | `cancelada` |
| Pausa pedida | `pausada` | `pausada` |
| Erro no laço | `erro` | `falhou`, com o motivo `erro_interno` (ou o fechamento do pedido, se havia um) |
| Execução retomada em que, sem Action que possa rodar, resta pista adiada por fonte aberta | `fonte_indisponivel` | `pausada` |
| Na retomada, uma falha de nome impede o avanço (seção "Retomada") | `nome_nao_resolvido` | `pausada` (ou o fechamento do pedido, se havia um) |
| Lease vencido após o vínculo, sem sucessor nem pedido em curso | `lease_expirado` | `pausada` |
| `TENTATIVAS_DO_VINCULO` recusas seguidas do vínculo por prazo vencido (seção "Vínculo recusado") | `reserva_expirada` | `pausada` (ou o fechamento do pedido, se havia um) |

Nenhum estado final é gravado enquanto a execução tem item sob lease válido. A única exceção é o item que este orquestrador acabou de largar e cujo lease ainda é do próprio consumidor; se o lease venceu e outro consumidor tomou o item, ele volta a impedir. Com um item assim (de outro consumidor da fila), a parada levanta `OrquestracaoInvalida` e a execução continua como estava; na parada por erro, sobe o erro original.

Ao parar, a execução sai do rodízio do orçamento (`BudgetLedger.encerrar`), a menos que a posse já seja de outro orquestrador.

### Um orquestrador por execução (#257)

`executar` toma a posse da execução antes de gravar qualquer outra coisa. Numa transação só, ele confere o estado, assume a posse, devolve à fila os itens de lease vencido e recusa se ainda há item em execução. A recusa é `ExecucaoComOrquestrador` (`codigo` `execucao_com_orquestrador`) e desfaz a transação: nada fica gravado.

- **Prazo.** A posse vale `execucao_duravel.validade_da_posse_s` e é renovada em cada gravação do laço e em cada volta da espera no rodízio. A renovação fica com o maior entre o prazo gravado e o novo, como a fila faz com o lease: um relógio que volta não encurta o prazo. Ao sair de `executar`, por parada ou erro, ela é solta. Se o processo morre, outro assume depois do prazo dela **e** do lease do item em curso.
- **Por que 420 s.** O lease e a posse não são renovados enquanto o adaptador roda, e uma ação de site pode levar até `tempo_por_execucao_s` (300 s por padrão, em `raio_x.site.transporte.Limites`). Com os dois iguais ao teto, uma ação lenta perderia o lease antes de terminar. Os 120 s acima do teto são folga, sem medição, para a última requisição em voo, a medição e a gravação. Quem aumentar o teto da ação precisa aumentar os dois; um teste falha se um deles for menor ou igual ao teto padrão.
- **Limite do prazo.** Um dono que morre com o relógio adiantado deixa um prazo no futuro: os outros só assumem quando o relógio deles passar desse instante, ou seja, depois do prazo mais o adiantamento.
- **Quem perdeu o prazo.** Cada posse nova soma 1 à geração. O orquestrador antigo não renova mais: ele levanta `PosseDoOrquestradorPerdida` (`codigo` `posse_perdida`) antes de gravar o resultado, o grafo ou a parada.
- **Persistência.** `raio_x.db.sqlite_posse.PosseSqlite`, tabela `posse_orquestrador` da migração [`0010_posse_do_orquestrador.sql`](../../src/raio_x/db/migrations/sqlite/transacional/0010_posse_do_orquestrador.sql). A chave e a existência da linha são imutáveis; a geração e o prazo mudam.
- **Mesma conexão.** Na construção, o `OrquestradorDuravel` recusa uma posse ou um disjuntor de outro Workspace ou em outra conexão, inclusive quando essa outra conexão já está numa transação própria. A conferência deixa um `SAVEPOINT` na conexão da peça dentro de uma transação dos eventos que é desfeita: ele só some se as duas são a mesma conexão.

### Retomada (#257)

Vale para a execução pausada e retomada pelo `Ciclo` e para a interrompida pela queda do processo, com as mesmas sementes.

1. O roteador recomeça das sementes e, para cada item já gravado, na ordem de criação, recebe as arestas que o grafo persistido guardou para o adaptador e o recurso da Action. Nenhum adaptador é chamado.
2. **Item concluído** não roda nem é cobrado de novo. Ele conta em `passos`, em `limite_de_passos` e no `Retrato`, com o gasto e a `falha` gravados no item.
3. **Item pendente** (inclusive o de lease vencido, que volta à fila) roda antes de qualquer outra Action, porque a fila entrega o pendente mais antigo. Se ele não pode rodar (fonte aberta ou sem orçamento), nada passa à frente dele.
4. **Item sem tentativas** (`falhou`) não roda de novo e aparece em `nao_executadas`.
5. **Adaptador.** A Action já gravada mantém o adaptador do grafo, mesmo que a fonte dele esteja aberta: ela é adiada, não trocada.
6. Se o grafo não se reconstrói (a política passou a negar uma Action gravada, o adaptador gravado sumiu ou um item concluído não tem o gasto ou tem um código de falha desconhecido), salvo o caso do nome abaixo, a execução para com `erro` (`RetomadaDivergente`), sem rodar nada.

**Nome que deixou de resolver (#288, #309).** A retomada avalia de novo a política, e ela consulta o DNS. Com itens já gravados, se o roteador nega por `dns_nao_resolveu` o recurso de uma Action gravada, ou um recurso que o grafo não registrou como negado por esse motivo, a execução para `pausada` com o código `nome_nao_resolvido`, sem rodar nem gravar item, e pode ser retomada. Um nome que já não resolvia quando foi descartado continua descartado enquanto não resolve; se voltar a resolver, a Action dele roda. O orquestrador não distingue falha passageira de domínio que deixou de existir: nesse caso cada retomada volta a `pausada`, até alguém cancelar.

- **Sem item gravado**, não há histórico para distinguir um nome que nunca resolveu de uma falha nova. Depois de uma pausa (evento `execucao_retomada`) ou queda, a investigação segue com as Actions aprovadas das outras sementes. Se nenhuma Action foi aprovada e houve falha de nome, a retomada pausa com `nome_nao_resolvido`. Na primeira rodada, o nome que não resolve é descartado e a execução segue.
- **A negativa vence a falha de nome.** Antes de pausar, a política é consultada para cada Action gravada cujo adaptador ainda está na lista, inclusive as que a reconstrução não alcançou. Se ela nega todas as pistas de uma delas (inclusive semente e `links_to`) por motivos diferentes da falha de nome, é `RetomadaDivergente` e a execução termina `falhou`. A recusa de um recurso que ainda não virou item é descartada, com ou sem falha de nome.
- Fora da falha de nome, se uma Action gravada deixa de ser emitida, é `RetomadaDivergente` e a execução termina `falhou`.

**Recuperação após reinício.** `Ciclo(..., posse_de=lambda ws: PosseSqlite(arm, workspace_id=ws))` faz `recuperar_apos_reinicio` manter a execução cuja posse ainda está no prazo, mesmo sem item em execução. Vencida a posse, a recuperação assume uma geração nova, para o dono antigo não gravar mais, e a solta na mesma transação; o próximo orquestrador conta a execução como retomada. A posse tem de usar a mesma conexão dos RunEvents. Sem `posse_de`, só o lease do item conta: é o caso da web hoje, que não usa o orquestrador. Quem o ligar à web passa `posse_de` no `Ciclo` da subida.

### Orçamento compartilhado

Com um `ArmazenamentoOrcamento` injetado, o `BudgetLedger` é a visão de um `dono` (a InvestigationRun) sobre um orçamento persistido; sem ele, nada muda em relação à seção "BudgetLedger". O adaptador SQLite é `raio_x.db.sqlite_orcamento.OrcamentoSqlite`, com a migração [`0008_orcamento_compartilhado.sql`](../../src/raio_x/db/migrations/sqlite/transacional/0008_orcamento_compartilhado.sql).

- **Reserva atômica entre processos.** Cada operação roda numa transação `BEGIN IMMEDIATE`: o relógio é lido já sob a trava, as reservas que deixaram de valer são apagadas e a decisão e a gravação acontecem juntas. Um gatilho no banco recusa ainda qualquer reserva que passe do limite. O teste usa duas conexões em threads e dois processos de verdade, 25 rodadas cada, e confere que o confirmado nunca passa do limite em nenhuma dimensão.
- **Validade da reserva.** Sem vínculo, a reserva vale até `validade_da_reserva_s`. `vincular(reserva, work_item_id, dono_do_lease, tentativa)` a liga ao lease de um WorkItem da própria execução; daí em diante ela vale enquanto o lease vale (item `em_execucao`, mesmo dono do lease, mesma tentativa, prazo no futuro). Lease vencido ou item falhado liberam a reserva sozinhos, e ela não pode mais ser confirmada (`ReservaInvalida`). Um item já cobrado não é vinculado de novo: o reprocesso cobra uma vez só.
- **Rodízio (justiça).** A espera de uma execução é o número de admissões, de qualquer dono, desde a última admissão dela (ou desde que ela começou a pedir). Quem pede recebe `AguardandoVez`, sem reservar nada, se outra execução com demanda viva espera há `max_passos_sem_admissao` (N) admissões ou mais e há mais tempo que ela. O limite vale para até N+1 execuções pedindo ao mesmo tempo: com orçamento suficiente, nenhuma delas fica mais de N admissões sem a sua. Com mais que N+1 não há como servir todas dentro de N, porque cada admissão atende uma só. A demanda vale por `validade_da_vez_s` sem ser renovada (um processo que morreu deixa de segurar a vez). O rodízio conta a partir do primeiro pedido registrado: a trava do SQLite não tem fila, então um processo que ainda espera a trava ainda não está no rodízio.
- **Violação.** Gasto acima do reservado fecha a admissão do orçamento inteiro, para todos os donos.
- **O que o banco recusa, mesmo por SQL direto** (gatilhos das migrações 0008 e [`0011_gatilhos_do_orcamento.sql`](../../src/raio_x/db/migrations/sqlite/transacional/0011_gatilhos_do_orcamento.sql)): mudar os limites de um orçamento aberto, apagá-lo ou trocar o `rowid` dele; diminuir o confirmado; mudar o dono, a estimativa ou a data de criação de uma reserva; ligar uma reserva a um item de outra execução, no `INSERT` e no `UPDATE`; mudar ou apagar um gasto ou uma violação; e `INSERT OR REPLACE` sobre orçamento, reserva, gasto ou violação.
- **O que ele não confere:** que o confirmado é a soma dos gastos (um `UPDATE` que o aumente é aceito, como um `INSERT` de gasto novo), o contador `admissoes`, o prazo `expira_em` e o vínculo da reserva ao lease (`work_item_id`, `dono_do_lease` e `tentativa`, salvo o item ser da execução dona), a tabela `orcamento_vez` e o `DELETE` de uma reserva, que é a liberação. Quem pode alterar o esquema pode remover os gatilhos.
- **Recusas do adaptador.** Abrir de novo com outros limites é `ConflitoDeIdentidade`. Limite, estimativa ou gasto que não seja um inteiro de 0 a 2^63-1 é `ExecucaoInvalida`, sem gravar.

## Disjuntor por fonte e failover (#216)

Parte 3b da [#39](https://github.com/RafaelMKn/Sift/issues/39). `Disjuntor` entra por injeção no `Orquestrador` e no `OrquestradorDuravel` (parâmetro `disjuntor`); sem ele, o laço não muda.

```python
disjuntor = Disjuntor(
    DisjuntorSqlite(arm, workspace_id=ws),         # a mesma conexão da execução
    calibracao.disjuntor,
)
orquestrador = OrquestradorDuravel(..., disjuntor=disjuntor)
```

Na construção, o `OrquestradorDuravel` recusa (`OrquestracaoInvalida`) um disjuntor de outro Workspace ou que grave em outra conexão que a dos RunEvents: em outra conexão sobre o mesmo arquivo a escrita daria `BancoOcupado` e o disjuntor nunca abriria; sobre outro arquivo, ele abriria sem o evento.

O estado é por Workspace e **fonte**, a chave da seção seguinte.

### Chave do disjuntor (#275)

`chave_da_fonte(manifesto, recurso)` é o único lugar que monta a chave. Admitir, contar, trocar de fonte e adiar a usam.

| `Manifesto.servidor_por_recurso` | Chave | Aberta, bloqueia |
| --- | --- | --- |
| `false` (padrão): consultas ao mesmo serviço | `Manifesto.politica` | todos os adaptadores que têm essa chave |
| `true`: cada recurso é um servidor (o conector de site) | `politica`, dois-pontos e os 32 primeiros caracteres do SHA-256 de `Node.dominio` | só aquele domínio, em todos os adaptadores com a mesma política que também declaram o campo |

As duas chaves não se misturam: a da política aberta não bloqueia um adaptador que conta por domínio, nem o contrário.

**Limite aceito.** Se a rede do computador cair, cada site falha por si: nenhum disjuntor é comum a todos. A execução segue de site em site até acabarem as pistas ou o orçamento, ou, na retomada, até a pausa por nome não resolvido (seção "Retomada").

### Estados

| Estado | O que passa | Como sai |
| --- | --- | --- |
| `fechado` | tudo; conta as falhas seguidas | `limiar_de_falhas` falhas seguidas abrem; um sucesso zera a contagem |
| `aberto` | nada | no instante exato do fim de `janela_de_espera_s` fica meio-aberto |
| `meio_aberto` | uma tentativa por vez (a sonda), também entre processos | sucesso fecha; falha reabre por outra janela |

- **Falhas entre execuções:** uma execução tenta cada Action uma vez, então as `limiar_de_falhas` falhas seguidas se acumulam entre execuções e processos.
- **Sonda sem resposta:** sem orçamento, ou com a execução saindo de `rodando`, a sonda é devolvida. Se o processo morre, ela vence em `validade_da_sonda_s`. Quem espera a vez no rodízio do orçamento segura a sonda só durante cada pedido de reserva; outra execução que olhe a fonte nesse instante adia a pista e pode concluir sem que ninguém tenha sondado.
- **Resultado atrasado:** cada abertura, fechamento e sonda muda a geração do registro; o fim de uma tentativa admitida antes não mexe no estado.

### O que conta como falha (#275)

| O que aconteceu | Disjuntor | Orçamento | Item e execução |
| --- | --- | --- | --- |
| `Result` com [`falha`](pistas.md#falha-da-fonte-275): a fonte não respondeu | conta uma falha | o gasto medido é cobrado uma vez | o item é concluído com o código, o grafo não recebe aresta e a execução segue para a próxima Action |
| `Result` sem `falha`, com ou sem aresta | zera a contagem; na sonda, fecha | o gasto medido é cobrado uma vez | o item é concluído e a execução segue |
| Exceção do adaptador ou `Result` que o roteador recusa (`ResultadoInvalido`), com lease válido na execução durável | conta uma falha | a reserva é liberada na execução durável | o item volta à fila e a execução para com `erro` |
| Lease vencido após o vínculo, sem sucessor nem pedido em curso, mesmo se a ação lançar uma exceção como `TimeoutError` | não conta como falha da fonte | sem cobrança | a execução pausa com `lease_expirado` |
| Outras falhas do medidor ou da gravação com lease válido | não conta: a sonda é devolvida | a reserva é liberada | o item volta à fila e a execução para com `erro` |

- **Uma Action concluída não é repetida na execução**, nem na retomada. O site volta a ser tentado em outra execução.
- **Para quem lê o `Retrato`:** `Passo.falha` separa "site fora do ar" de "nada encontrado". Uma execução em que nenhum site respondeu ainda termina `pistas_esgotadas` (`sem_pistas`), com o código em cada passo.
- **Um sucesso zera só a chave dele.** Página sem pista num site não apaga as falhas de outro, e um site que nunca falhou não ganha linha na tabela.

### Troca e adiamento

Antes de reservar, cada Action pendente de fonte bloqueada (aberta, ou com a sonda de outro em andamento) passa por [`Roteador.substituir`](pistas.md#troca-de-adaptador-216). O bloqueio é conferido para o recurso da Action: com um site bloqueado, a troca vale só para ele. Só entram fontes com adaptador no roteador e aprovadas pela política; robots continua sendo conferido pelo conector. Há uma reserva só, já da Action nova. A Action que já virou WorkItem não troca, nem depois de retomada.

Sem substituto, a pista é **adiada**: sai das pendentes, entra em `Retrato.adiadas` (motivo `fonte_indisponivel`) e em `nao_executadas`. Não reprova, não falha a execução e não é reconsiderada na mesma chamada de `executar`; se nada mais resta, a parada é `pistas_esgotadas`. Na execução durável, o resultado depende de a execução ser nova ou retomada:

- **Primeira chamada:** `concluida`, com o código `sem_pistas`. Para quem lê: a investigação terminou, e a pista adiada ficou sem ser consultada (aparece em `adiadas` e `nao_executadas`); ela não será tentada de novo nesta execução.
- **Execução retomada:** `pausada`, com o código `fonte_indisponivel`. Para quem lê: ainda há o que consultar, mas a fonte está fora; retome depois. Ninguém pediu essa pausa: quem a pede e a fecha é o próprio orquestrador. Depois da janela, a retomada manda a sonda à fonte; antes dela, a pista continua adiada e a execução volta a `pausada`.

### RunEvents

Na execução durável. A carga traz só códigos, nomes do manifesto e hash, sem recurso, URL ou texto livre. A chave por domínio e o resumo dela não aparecem em evento nenhum.

| Evento | Carga |
| --- | --- |
| `disjuntor_aberto` | `codigo` (`limiar_de_falhas` ou `sonda_falhou`), `adaptador` |
| `disjuntor_fechado` | `codigo` (`sonda_bem_sucedida`), `adaptador` |
| `disjuntor_fonte_trocada` | `codigo` (`fonte_indisponivel`), `de`, `para` |
| `disjuntor_pista_adiada` | `codigo` (`fonte_indisponivel`), `adaptador`, `acao`, `escopo`, `recurso_tipo`, `recurso_sha256` (o SHA-256 de `tipo:valor`, nunca o recurso) |

### Persistência

`raio_x.db.sqlite_disjuntor.DisjuntorSqlite`, tabela `disjuntor_fonte` da migração [`0009_disjuntor_por_fonte.sql`](../../src/raio_x/db/migrations/sqlite/transacional/0009_disjuntor_por_fonte.sql). Cada alteração roda em `BEGIN IMMEDIATE`, com o relógio lido sob a trava, e junta-se à transação dos RunEvents. **Imutáveis:** a chave (`workspace_id`, `fonte`) e a existência da linha (gatilhos contra `UPDATE` da chave, `DELETE` e `INSERT OR REPLACE`). Falhas, geração e prazos mudam. A coluna `fonte` guarda a chave do disjuntor: para sites, há uma linha por domínio que já falhou, com o resumo no lugar do endereço. O resumo é um SHA-256 sem segredo: não mostra o domínio, mas quem já tem uma lista de domínios pode conferir se um deles está ali.

## Calibração

Os números ficam em [`calibracao.json`](../../src/raio_x/orquestracao/calibracao.json), não no código. `Calibracao.ler()` lê o arquivo versionado (ou outro caminho); `Calibracao.carregar(dados)` e `Heuristica.carregar(dados)` aceitam o dicionário já lido de JSON.

| Campo | Significado |
| --- | --- |
| `heuristica.versao` | Versão da heurística (`[a-z0-9._-]`, até 32 caracteres). Vai em todo retrato. |
| `heuristica.pesos` | `custo`, `novidade`, `utilidade`, `qualidade`: números de 0 a 1 000 000, com ao menos um maior que 0. |
| `heuristica.limites.custo_de_referencia` | Inteiro maior ou igual a 1: o custo de manifesto que zera o componente de custo. |
| `heuristica.pontos_por_classe` | `gate_impeditivo`, `comercial`, `opcional`: quanto vale preencher uma lacuna de cada classe, de 0 a 1 000 000. |
| `heuristica.qualidade` | `padrao` (0 a 1) e `por_adaptador` (nome do adaptador, de 0 a 1). |
| `capacidades` | `capacidade → lista de campos` que ela pode preencher. |
| `execucao_duravel.duracao_do_lease_s` | Lease de cada Action na fila, em segundos (maior que 0 e até 3 600, o teto da fila). |
| `execucao_duravel.validade_da_posse_s` | Prazo da posse do orquestrador sem renovação, em segundos (maior que 0 e até 3 600). |
| `execucao_duravel.compartilhamento.max_passos_sem_admissao` | O N do rodízio: inteiro maior ou igual a 1. |
| `execucao_duravel.compartilhamento.validade_da_vez_s` | Quanto vale a demanda de uma execução no rodízio sem ser renovada (maior que 0 e até 3 600). |
| `execucao_duravel.compartilhamento.validade_da_reserva_s` | Quanto vale uma reserva ainda sem vínculo com um lease (maior que 0 e até 3 600). |
| `disjuntor.limiar_de_falhas` | Falhas seguidas que abrem o disjuntor: inteiro maior ou igual a 1. |
| `disjuntor.janela_de_espera_s` | Quanto a fonte fica aberta (maior que 0 e até 3 600). |
| `disjuntor.validade_da_sonda_s` | Quanto vale uma sonda sem resposta (maior que 0 e até 3 600). |

Configuração inválida levanta `ConfiguracaoInvalida` com o nome do campo (`pesos.custo`) e sem repetir o valor recebido: campo ausente (inclusive `versao`), campo desconhecido, peso negativo, peso ou ponto acima de 1 000 000, não numérico, não finito ou booleano, faixa errada, JSON inválido e chave repetida. O nome de um campo desconhecido só aparece quando tem o formato seguro `[a-z][a-z0-9_]*`.

**Como calibrar.** Troque os números em `calibracao.json` e a `heuristica.versao` no mesmo PR; o retrato passa a citar a versão nova. Os valores iniciais (`h1`) são um ponto de partida arbitrário, sem medição: não saem de dados reais. O mesmo vale para `execucao_duravel` (lease e posse de 420 s, N = 4, validades de 60 s) e para `disjuntor` (3 falhas, janela e sonda de 300 s). A calibração com dados medidos fica para quando houver execuções reais (parte 3).

## Verificação

```bash
uv run pytest tests/orquestracao tests/planejador_ia tests/pistas/test_pistas_substituir.py
uv run pytest tests/persistencia_sqlite tests/execucao/test_grafo_migracao.py   # as migrações 0008 a 0011
bash verificar.d/py-importlinter.sh
python scripts/checar-mypy-estritos.py
```

Os testes rodam com o `pytest-socket` bloqueando sockets (`--disable-socket` no `pyproject.toml`) e só usam domínios reservados (`example.com`), CNPJ sintético e adaptadores falsos. O pacote está em `qualidade/mypy-estritos.txt`, módulo a módulo. O `calibracao.json` entra no pacote instalado por `orquestracao/*.json` no `package-data` do `pyproject.toml`, e `tests/orquestracao/test_orquestracao_empacotamento.py` confere isso.

## Fora desta parte

- **Parte 2 (#39):** feita na #203 (seção "Planejador semântico"). A rodada com IA real e a medição de custo por chamada ficam para a prova manual.
- **Parte 3a (#39):** feita na #215 (seção "Execução durável"): reserva atômica entre processos, justiça entre execuções, cancelamento durável e o `RunEvent` da parada.
- **Parte 3b (#39):** o disjuntor por fonte e o failover de fonte foram feitos na #216 (seção "Disjuntor por fonte e failover").
- **Parte 3c (#39):** a retomada e o orquestrador único foram feitos na #257.
- **Falha da fonte (#275):** a chave por domínio e o site fora do ar como falha foram feitos na #275 (seção "Disjuntor por fonte e failover").
- **Ponto de entrada:** ligar o orquestrador a uma rota, CLI ou tarefa.
- **M4:** a implementação real dos gates impeditivos baratos (`AvaliadorDeGates`).
- **Concorrência de Actions:** o laço executa uma Action por vez; só o `BudgetLedger` é seguro para uso concorrente.
