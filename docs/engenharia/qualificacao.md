# Qualificação pelos oito gates

O pacote [`raio_x.qualificacao`](../../src/raio_x/qualificacao/) (#306 e #319, partes 1 e 2 da #46) decide se um alvo está pronto para uma oferta e guarda o histórico. As regras são puras: sem IA, banco, rede nem relógio. A gravação fica em `servico.py`, atrás de uma porta ([seção abaixo](#gravação-e-leitura-319)). Ligação ao pipeline e tela ficam para as próximas partes da #46. As entidades são as da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md); os códigos abaixo são os do contrato compartilhado da M4 (#63).

## ICP e política

| Objeto | Chave | Conteúdo |
| --- | --- | --- |
| `Icp` | `(workspace_id, icp_id, versao)` | Critérios `obrigatorios` (ao menos um), `impeditivos` e `opcionais`, identificados por texto, sem repetição entre as listas. |
| `QualificationPolicy` | `(workspace_id, policy_id, versao)` | `limiar_de_fit`: inteiro de 1 a 10. |

Os dois são imutáveis: mudar é criar outra versão. `versao` é um inteiro a partir de 1. O limiar não tem valor padrão no código; o da primeira política de um Workspace vem de `nota_minima_inicial`, em [`qualificacao.json`](../../src/raio_x/execucao/qualificacao.json), e quem cria outra versão o informa. O limiar 0 é recusado: liberaria o Fit proibido e o Fit sem nenhum critério atendido. Quem diz se o Fit é proibido é o estado, nunca a nota 0.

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

`GateResult` confere o par: cada código só combina com o resultado da tabela, e os códigos de Fit e de critério só valem nos gates `fit` e `icp`. `passou` sem referência é recusado, menos em `bloqueios`.

## Estado

`Qualification.estado` é calculado, na ordem: algum gate `bloqueado`, `blocked`; senão, algum `falhou`, `ineligible`; senão, algum `desconhecido`, `pending`; os oito `passou`, `actionable`. `qualificar` não recebe estado, e a `Qualification` não tem esse campo. `lacunas` lista os gates `desconhecido`, na ordem da tabela de gates.

Criar uma `Qualification`, por `qualificar`, por `dataclasses.replace` ou à mão, confere o Workspace do ICP e da política, o alvo, os oito gates na ordem, a mesma referência com duas marcas e as datas. As datas são convertidas para UTC, e é em UTC que são comparadas.

## `stale`

`conferir_validade` recebe a qualificação, o ICP, a política e as referências atuais e o instante. Ela fica `stale` quando:

| Motivo | Quando |
| --- | --- |
| `icp_mudou` | O ICP atual é diferente do usado (versão, id ou conteúdo). |
| `politica_mudou` | A política atual é diferente da usada. |
| `referencia_mudou` | Uma referência usada sumiu ou mudou de marca. Referência nova, que a qualificação não cita, não conta. |
| `vencida` | O instante passou de `valida_ate`. No instante exato ela ainda vale. |

A cópia é uma `StaleQualification`, com os resultados dos gates e ao menos um motivo. Conferir de novo com os valores antigos não tira os motivos, e `replace` também não: ele recusa a lista vazia. Para voltar a ter um estado, chame `qualificar` outra vez.

## Gravação e leitura (#319)

`HistoricoDeQualificacoes` grava pela porta `ArmazenamentoQualificacoes`. O adaptador é `raio_x.db.sqlite_qualificacao` (`ArmazenamentoSqlite.qualificacoes`), com a migração `0013`. O adaptador só conhece linhas; o domínio não importa `db`.

| Parte | O que guarda |
| --- | --- |
| ICP e política | conteúdo de cada versão e data da gravação |
| Ativação | versão, autor e data, em ordem |
| Qualificação | alvo, oferta, versões do ICP e da política, `chave_da_entrada`, estado, criação e validade |
| GateResult | gate, resultado e código; id e marca de cada Claim ou Evidence citado |
| Vigência | a ordem em que as qualificações passaram a valer |
| Vínculo | cada InvestigationRun que chegou à qualificação |

- **Versão não muda.** `gravar_icp` e `gravar_politica` devolvem `False` se a versão já existe igual, e a versão com outro conteúdo é `RegistroImutavel`. Gravar não põe em uso.
- **Ativação à parte.** `ativar_icp` e `ativar_politica` acrescentam quem ativou e quando. A ativa é a última ativada no Workspace. Ativar a que já é a ativa não acrescenta nada; voltar a uma antiga acrescenta.
- **A gravação avalia.** `qualificar` recebe a entrada, e não um resultado pronto. O ICP e a política precisam ser os ativos, `valida_ate` é obrigatório e a marca de cada referência precisa ser um SHA-256. O serviço não lê o relógio do sistema: `agora` vem de quem o cria.
- **Uma linha por entrada.** `chave_da_entrada` é o SHA-256 do alvo, da oferta, das versões do ICP e da política, dos dados dos gates e da validade. Ordem e repetição não contam. O prazo entra em UTC e vem das evidências, não do relógio: calculado na hora, criaria uma linha a cada repetição. A mesma entrada devolve a linha que existe, com `criada` falso; evidência nova ou renovada dá outra linha, e a anterior continua legível. A chave da ADR 0010, `(workspace_id, alvo, oferta_id, policy_id, versao)`, vale para a vigente.
- **Vigente.** É a última do alvo para a oferta, pela ordem de gravação, não pela data. Se uma entrada antiga volta a valer, a linha dela volta a ser a vigente, sem duplicar.
- **`stale` na leitura.** `vigente` e `vigentes_da_prospeccao` chamam `conferir_validade` com o ICP e a política ativos, as referências atuais e o relógio. As referências vêm de `referencias_atuais`, a função que quem monta a entrada injeta no serviço. `obter` e `historico` devolvem o que foi gravado, sem dizer se ainda vale. Com o relógio atrasado, a leitura usa a data de criação.
- **Contagem para a meta.** `contar_acionaveis` olha a vigente de cada alvo e oferta que a ProspectingRun qualificou, mesmo que a vigente tenha vindo de outra. `unidades_acionaveis`, a da meta, conta alvos distintos com ao menos uma oferta acionável; `leads_acionaveis`, pares de alvo e oferta. A gravada como `actionable` que venceu ou ficou `stale` não entra em nenhuma das duas. Duas execuções da mesma prospecção contam a unidade uma vez; duas prospecções com a mesma entrada usam a mesma linha, e cada uma a conta.
- **Só de acréscimo.** O banco recusa alterar, apagar, substituir e acrescentar partes a uma qualificação fechada, também por SQL direto. A linha da qualificação entra por último, e um gatilho confere que o estado é o que os oito gates dão, que `passou` cita alguma referência (menos em `bloqueios`) e que cada Claim é do mesmo alvo.
- **Nenhum valor é copiado.** O gate guarda código, ids e marcas. O contato fica no Claim.
- **Leitura conferida.** `conteudo_sha256` cobre a qualificação, os gates, as referências e o conteúdo do ICP e da política. Linha que não confere é recusada. A impressão acusa corrupção e edição manual; quem a recalcula e respeita as regras não é detectado.

**Limites.** A oferta não tem chave estrangeira, porque o Portfólio fica em arquivo e não preenche a tabela `oferta`. O banco não confere o alvo de uma Evidence, que não tem alvo próprio. A marca de um contato é um hash sem segredo: quem lê o banco e testa números a refaz, mas quem lê o banco já lê o Claim. A conta não olha a lista de bloqueios de novo; ela usa o gate gravado.

## Recusas

`QualificacaoRecusada` (um `ErroSift`) leva um código fixo, e a mensagem não repete o valor recebido: `entrada_invalida`, `data_invalida` (sem fuso, fora do calendário em UTC, validade ausente na gravação, validade ou conferência anterior à criação), `fit_invalido`, `icp_invalido`, `politica_invalida`, `criterio_fora_do_icp`, `criterio_divergente`, `referencia_divergente`, `workspace_divergente` e `oferta_divergente`.

Só na gravação e na leitura do banco: `marca_invalida` (não é SHA-256), `versao_inativa` (ICP ou política que não é o ativo) e `linha_adulterada`. Alvo, Claim, Evidence, execução, prospecção ou versão que não existe no Workspace é `ReferenciaInexistente`, e nada é gravado.

## O que fica para as próximas partes

- Quem chama monta os dados dos gates a partir das fontes (oportunidade, contato, bloqueios), calcula a validade e escolhe as marcas das referências.
- Ligação ao pipeline, ranking e tela.
