# Listas, entrega e bloqueio de contato

O pacote [`raio_x.listas`](../../src/raio_x/listas/) (#317, parte 1 da #48) guarda as regras das listas de Leads, do histórico, da entrega e do bloqueio de contato. São regras puras: sem IA, banco nem rede, e o instante entra como argumento. Gravação é a #320; rotas e tela ficam para depois. Segue a [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md) e o contrato compartilhado da M4 (#63).

## Bloqueio de contato

`Bloqueio` tem chave `(workspace_id, bloqueio_id)`, um `tipo`, o `valor`, um motivo e a data. `desfazer_bloqueio` grava `desfeito_em`; o registro continua. Motivos: `pedido_do_contato`, `reclamacao`, `exigencia_legal`, `contato_errado` e `decisao_do_operador`.

`tipos_bloqueados` recebe os bloqueios, o alvo, a Company dele e os contatos, e responde os tipos que pegam, sem o valor. Resposta vazia quer dizer que nenhum bloqueio ativo pegou o que foi informado.

| Tipo | O que o `valor` guarda | Pega |
| --- | --- | --- |
| `company` | O id da Company. | A Company e as unidades dela. |
| `establishment` | O id da unidade. | Aquela unidade. |
| `dominio` | O domínio registrável (`www.example.com` vira `example.com`). | O domínio, os subdomínios e os e-mails nele. |
| `telefone` | Os dígitos, com o `+` se veio. | O mesmo número, com ou sem máscara. |
| `email` | O endereço em minúsculas, com o domínio em ASCII. | O mesmo endereço. |

Regras que erram para o lado de bloquear:

- Para uma unidade, `company_id` é obrigatório.
- Contato que não dá para normalizar recusa a conferência inteira; não vale como livre.
- Bloqueio de outro Workspace na lista recusa a conferência; não é ignorado.
- Telefone sem `+`, com 10 ou 11 dígitos, é comparado como brasileiro (`+55`) e também como número já com o código do país, porque a extração do site entrega os dois jeitos sem o `+`. O zero de tronco e a máscara são descartados; `0800` é comparado sem código de país.
- Um bloqueio de telefone sem `+` exige pelo menos 10 dígitos (com DDD).

Como o domínio é o registrável ([ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md)), bloquear `loja.example.com` bloqueia `example.com` inteiro. A normalização de domínio é a de `raio_x.empresas`; as de telefone e e-mail são deste pacote.

O `valor` e os contatos ficam fora do `repr`, e as recusas têm mensagem fixa. O atributo `valor` continua legível no objeto: quem grava ou exibe não pode levá-lo a log, evento, erro ou exportação.

## Listas e histórico

| Objeto | Chave |
| --- | --- |
| `LeadList` | `(workspace_id, list_id)`; uma oferta por lista. |
| `ListMembership` | `(workspace_id, membership_id)`, única por lista, alvo, oferta e escopo. |
| `DeliveryHistory` | `(workspace_id, alvo, oferta_id, escopo)`. |

`Chave(alvo, oferta_id, escopo)` junta a empresa ou unidade, a oferta e o escopo. A lista de pesquisa aceita qualquer alvo. `incluir` e `remover` devolvem uma cópia de `ListaComHistorico` com um `EventoDaLista` a mais, com motivo e data; repetir devolve o mesmo objeto, sem evento. `remover` marca a saída e não apaga o vínculo; uma nova inclusão reaproveita o `membership_id`. A data não pode ser anterior à do último evento da chave.

Motivos de entrada: `selecao`, `resultado_congelado` e `inclusao_manual`. Motivos de saída: `retirada_manual` e `correcao`.

`registrar_entrega` guarda a primeira entrega de cada chave; repetir não acrescenta.

## Projeção acionável

`projetar_acionaveis` é calculada na leitura e não grava. Sai quem está na lista, veio com a situação `actionable` para o mesmo alvo e oferta e não tem bloqueio ativo. `ja_entregue` separa o Lead já entregue do que é só conhecido.

A situação da qualificação chega em `SituacaoDoLead`, com os códigos do contrato (`actionable`, `pending`, `ineligible`, `blocked`, `stale`); o pacote não importa a qualificação. Quem chama informa a situação vigente e os contatos atuais do alvo: contato não informado não é conferido.

## Recusas

`ListaRecusada` (um `ErroSift`) leva um código fixo: `entrada_invalida`, `data_invalida`, `telefone_invalido`, `email_invalido`, `dominio_invalido`, `workspace_divergente`, `oferta_divergente`, `id_repetido`, `vinculo_ausente` e `situacao_divergente`.
