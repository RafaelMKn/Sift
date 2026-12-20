# Orquestração: orçamento, lacunas, prioridade e parada (#196)

Parte 1 da [#39](https://github.com/RafaelMKn/Sift/issues/39). O pacote `raio_x.orquestracao` é o orquestrador determinístico das investigações: decide a ordem em que as Actions aprovadas pelo roteador de [pistas](pistas.md) rodam e quando a investigação para. Roda em memória, sem IA, sem banco e sem rede. Este documento descreve o que o código faz hoje; o que fica para as outras partes está em "Fora desta parte".

Camada: Domínio, numa linha própria acima de `observacoes : pistas : discovery` ([arquitetura de camadas](arquitetura-camadas.md)). O pacote importa `raio_x.erros` e `raio_x.pistas`; `pistas` traz `empresas` por baixo. O contrato `orquestracao-isolada` do [`.importlinter`](../../.importlinter) proíbe o pacote de depender de `provedores_ia`, `guardrails_*`, `db`, `coleta`, `catalogo`, `execucao`, `web`, `site`, `discovery` e `observacoes`, direta ou indiretamente. Um teste (`tests/orquestracao/test_orquestracao_fronteiras.py`) confere os imports, a ausência de módulos de rede, de relógio e de sorteio, e faz o contrato falhar de propósito num pacote descartável.

O código de `raio_x.pistas` não muda. O orquestrador usa os passos do roteador que já existem: `iniciar`, `receber` e `instantaneo`.

## Módulos

| Módulo | O que traz |
| --- | --- |
| `orcamento` | `Dimensoes`, `BudgetLedger`, `Reserva`, `Violacao` |
| `lacunas` | `Objetivo`, `Capacidades`, `Lacuna`, `GapAnalyzer`, `ClasseDeCampo` |
| `prioridade` | `Heuristica`, `Pesos`, `PontosPorClasse`, `Pontuacao`, `PriorityScheduler` |
| `parada` | `MotivoDeParada`, `Situacao`, `StopEvaluator` |
| `gates` | `AvaliadorDeGates` (Protocol) e `VeredictoDeGate` |
| `orquestrador` | `Orquestrador`, `Retrato`, `Passo`, e os Protocols `Estimador`, `Medidor` e `ExtratorDeCampos` com os padrões `UmaAcaoPorPasso` e `CamposPorTipoDeNo` |
| `calibracao` | `Calibracao`: leitura validada de `calibracao.json` |
| `erros` | `ConfiguracaoInvalida`, `OrquestracaoInvalida`, `ReservaInvalida`, `OrcamentoExcedido`, `AdmissaoFechada` |

Tudo é reexportado por `raio_x.orquestracao`.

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

`Retrato` é imutável e traz tudo em ordem determinística: `motivo`, `reprovado`, `parou_sem_achar`, `gates_reprovados`, `passos` (cada `Passo` com a Action, a `Pontuacao` e o gasto; `acoes_executadas` as lista em ordem), `nao_executadas` (por `Action.chave`), `gasto` por dimensão, `limites`, `violacoes`, `descartes` do roteador, `lacunas` restantes, `campos_conhecidos`, `versao_da_heuristica` e o `roteamento` completo.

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

Configuração inválida levanta `ConfiguracaoInvalida` com o nome do campo (`pesos.custo`) e sem repetir o valor recebido: campo ausente (inclusive `versao`), campo desconhecido, peso negativo, peso ou ponto acima de 1 000 000, não numérico, não finito ou booleano, faixa errada, JSON inválido e chave repetida. O nome de um campo desconhecido só aparece quando tem o formato seguro `[a-z][a-z0-9_]*`.

**Como calibrar.** Troque os números em `calibracao.json` e a `heuristica.versao` no mesmo PR; o retrato passa a citar a versão nova. Os valores iniciais (`h1`) são um ponto de partida arbitrário, sem medição: não saem de dados reais. A calibração com dados medidos fica para quando houver execuções reais (parte 3).

## Verificação

```bash
uv run pytest tests/orquestracao
bash verificar.d/py-importlinter.sh
python scripts/checar-mypy-estritos.py
```

Os testes rodam com o `pytest-socket` bloqueando sockets (`--disable-socket` no `pyproject.toml`) e só usam domínios reservados (`example.com`), CNPJ sintético e adaptadores falsos. O pacote está em `mypy.ini` e em `qualidade/mypy-estritos.txt`, módulo a módulo. O `calibracao.json` entra no pacote instalado por `orquestracao/*.json` no `package-data` do `pyproject.toml`, e `tests/orquestracao/test_orquestracao_empacotamento.py` confere isso.

## Fora desta parte

- **Parte 2 (#39):** SemanticPlanner com IA simulada, que só escolhe numa lista enumerada de Actions, com fallback determinístico. Depende desta parte.
- **Parte 3 (#39), com a fila durável (#152) e o grafo persistido (#148):** reserva de orçamento atômica entre processos, justiça entre execuções, circuit breaker por fonte, failover para outra fonte elegível, cancelamento durável e o motivo de parada gravado como `RunEvent`. Aqui o orçamento, o cancelamento e o grafo vivem na memória de um processo.
- **M4:** a implementação real dos gates impeditivos baratos (`AvaliadorDeGates`).
- **Concorrência de Actions:** o laço executa uma Action por vez; só o `BudgetLedger` é seguro para uso concorrente.
