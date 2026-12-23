# Qualificação pelos oito gates

O pacote [`raio_x.qualificacao`](../../src/raio_x/qualificacao/) (#306, parte 1 da #46) decide se um alvo está pronto para uma oferta. São regras puras: sem IA, banco, rede nem relógio. Gravação, ligação ao pipeline e tela ficam para as próximas partes da #46. As entidades são as da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md); os códigos abaixo são os do contrato compartilhado da M4 (#63).

## ICP e política

| Objeto | Chave | Conteúdo |
| --- | --- | --- |
| `Icp` | `(workspace_id, icp_id, versao)` | Critérios `obrigatorios` (ao menos um), `impeditivos` e `opcionais`, identificados por texto, sem repetição entre as listas. |
| `QualificationPolicy` | `(workspace_id, policy_id, versao)` | `limiar_de_fit`: 1, 3, 7 ou 10. |

Os dois são imutáveis: mudar é criar outra versão. `versao` é um inteiro a partir de 1. O limiar não tem valor padrão no código; o valor inicial de produto é 7, e quem cria a política o informa. O limiar 0 é recusado porque liberaria o Fit proibido.

## Entrada

`EntradaDaQualificacao` leva o `workspace_id`, o alvo (`raio_x.empresas.Alvo`), o `oferta_id` e um dado por gate, no campo com o código do gate. Todo dado leva o `oferta_id` a que se refere; dado de outra oferta recusa a entrada inteira.

| Gate (nesta ordem) | Tipo do dado | O que passa |
| --- | --- | --- |
| `identidade` | `Dado` | Identidade confirmada. |
| `cadastro_ativo` | `Dado` | Cadastro ativo. |
| `icp` | `DadoDeIcp` | Todo obrigatório atendido e todo impeditivo avaliado como não atendido. |
| `fit` | `DadoDeFit` | Nota igual ou acima do limiar da política. |
| `oportunidade` | `Dado` | Oportunidade fundamentada. |
| `contato` | `Dado` | Contato elegível. |
| `abordagem` | `Dado` | Abordagem da mesma oferta. |
| `bloqueios` | `Dado` | Conferência feita, sem bloqueio. Bloqueio ativo entra com `bloqueado=True`. |

O sustento vem em `Referencia(tipo, id, marca)`: um Claim ou uma Evidence e a marca da versão dele, escolhida por quem chama. A revisão humana entra como o dado de um gate.

## Resultado de cada gate

Cada `GateResult` tem `gate`, `resultado` (`passou`, `falhou`, `desconhecido` ou `bloqueado`), um `codigo` e as referências. A primeira linha que valer decide:

| Situação | Resultado | Código |
| --- | --- | --- |
| Sem dado | `desconhecido` | `sem_dado` |
| `bloqueado=True` | `bloqueado` | `bloqueado` |
| `atendido=None` | `desconhecido` | `sem_dado` |
| `atendido=False` | `falhou` | `nao_atendido` |
| Fit nulo | `desconhecido` | `fit_nulo` |
| Fit abaixo do limiar | `falhou` | `fit_abaixo_do_limiar` |
| Impeditivo atendido | `falhou` | `criterio_impeditivo` |
| Obrigatório não atendido | `falhou` | `criterio_nao_atendido` |
| Obrigatório ou impeditivo sem avaliação | `desconhecido` | `criterio_sem_avaliacao` |
| Passaria, sem referência | `desconhecido` | `sem_referencia` |
| Nenhuma das anteriores | `passou` | `atendido` |

Duas exceções à exigência de referência: o gate `bloqueios`, porque não achar bloqueio não tem Claim para citar, e o impeditivo avaliado como não atendido. Critério opcional não muda o resultado, e as referências dele não entram no gate.

## Estado

`Qualification.estado` é calculado, na ordem: algum gate `bloqueado`, `blocked`; senão, algum `falhou`, `ineligible`; senão, algum `desconhecido`, `pending`; os oito `passou`, `actionable`. `qualificar` não recebe estado, e a `Qualification` não tem esse campo. `lacunas` lista os gates `desconhecido`, na ordem da tabela de gates.

## `stale`

`conferir_validade` recebe a qualificação, o ICP, a política e as referências atuais e o instante. Ela fica `stale` quando:

| Motivo | Quando |
| --- | --- |
| `icp_mudou` | O ICP atual é diferente do usado (versão, id ou conteúdo). |
| `politica_mudou` | A política atual é diferente da usada. |
| `referencia_mudou` | Uma referência usada sumiu ou mudou de marca. Referência nova, que a qualificação não cita, não conta. |
| `vencida` | O instante passou de `valida_ate`. No instante exato ela ainda vale. |

A cópia `stale` mantém os resultados dos gates. Conferir de novo com os valores antigos não tira os motivos; para voltar a ter um estado, chame `qualificar` outra vez.

## Recusas

`QualificacaoRecusada` (um `ErroSift`) leva um código fixo, e a mensagem não repete o valor recebido: `entrada_invalida`, `data_invalida` (sem fuso, validade ou conferência anterior à criação), `fit_invalido`, `icp_invalido`, `politica_invalida`, `criterio_fora_do_icp`, `criterio_divergente`, `referencia_divergente`, `workspace_divergente` e `oferta_divergente`.

## O que fica para as próximas partes

- O `gate_result_id` e a unicidade `(workspace_id, alvo, oferta_id, policy_id, versao)` da ADR 0010 são da persistência.
- Quem chama monta os dados dos gates a partir das fontes (oportunidade, contato, bloqueios) e escolhe as marcas das referências. O pacote não confere se uma referência existe.
