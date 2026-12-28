# Listas, entrega e bloqueio de contato

O pacote [`raio_x.listas`](../../src/raio_x/listas/) (#317, parte 1 da #48) guarda as regras das listas de Leads, do histórico, da entrega e do bloqueio de contato. São regras puras: sem IA, banco nem rede, e o instante entra como argumento. A [gravação e a leitura](#gravação-e-leitura-320) vêm da #320 e as [rotas](#rotas-451) da #451; as [telas](#telas-462), da #462. Segue a [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md) e o contrato compartilhado da M4 (#63).

## Bloqueio de contato

`Bloqueio` tem chave `(workspace_id, bloqueio_id)`, um `tipo`, o `valor`, um motivo e a data. `desfazer_bloqueio` grava `desfeito_em`; o registro continua. Motivos: `pedido_do_contato`, `reclamacao`, `exigencia_legal`, `contato_errado` e `decisao_do_operador`.

`tipos_bloqueados` recebe os bloqueios, o alvo, a Company dele e os contatos, e responde os tipos que pegam, sem o valor. Resposta vazia quer dizer que nenhum bloqueio ativo pegou o que foi informado.

| Tipo | O que o `valor` guarda | Pega |
| --- | --- | --- |
| `company` | O id da Company. | A Company e as unidades dela. |
| `establishment` | O id da unidade. | Aquela unidade. |
| `dominio` | O domínio registrável (`www.example.com` vira `example.com`). | O domínio, os subdomínios e os e-mails nele. |
| `telefone` | `+55` com DDD e número, `0800` e o resto, ou `+` com o número internacional. | O mesmo número, escrito em qualquer forma aceita. |
| `email` | O endereço em minúsculas, com o domínio em ASCII. O domínio pode ser só um sufixo público. | O mesmo endereço. |

Regras que erram para o lado de bloquear:

- Para uma unidade, `company_id` é obrigatório.
- Contato que não dá para normalizar recusa a conferência inteira; não vale como livre.
- Bloqueio de outro Workspace na lista recusa a conferência; não é ignorado.
- Telefone e e-mail passam pela mesma normalização no bloqueio e no contato. O que não fecha é recusado nos dois lados, porque um bloqueio aceito que não pega o contato é pior do que uma recusa.
- Telefone fecha de três jeitos: brasileiro com DDD, depois de tirar a máscara, o país (`+55`, `0055` ou `55`), o zero e a operadora; `0800`, com ou sem o zero e o país; ou internacional com `+`. Número sem DDD, estrangeiro sem `+` e dígito a mais são recusados.
- Celular brasileiro de oito dígitos ganha o nono, porque links de WhatsApp ainda o omitem.
- E-mail com caractere de controle ou de formato antes do `@` é recusado. No domínio, a conversão para ASCII retira os invisíveis ou recusa o endereço.

Como o domínio é o registrável ([ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md)), bloquear `loja.example.com` bloqueia `example.com` inteiro. A normalização de domínio é a de `raio_x.empresas`; as de telefone e e-mail são deste pacote.

O `valor` e os contatos ficam fora do `repr`, e as recusas têm mensagem fixa. O atributo `valor` continua legível no objeto: quem grava ou exibe não pode levá-lo a log, evento, erro ou exportação.

## Listas e histórico

| Objeto | Chave |
| --- | --- |
| `LeadList` | `(workspace_id, list_id)`; uma oferta por lista. |
| `ListMembership` | `(workspace_id, membership_id)`, única por lista, alvo, oferta e escopo. |
| `DeliveryHistory` | `(workspace_id, alvo, oferta_id, escopo)`. |

`Chave(alvo, oferta_id, escopo)` junta a empresa ou unidade, a oferta e o escopo. A lista de pesquisa aceita qualquer alvo. `incluir` e `remover` devolvem uma cópia de `ListaComHistorico` com um `EventoDaLista` a mais, com motivo e data; repetir devolve o mesmo objeto, sem evento. `remover` marca a saída e não apaga o vínculo; uma nova inclusão reaproveita o `membership_id`. A data não pode ser anterior à do último evento da chave.

`ListaComHistorico` confere as próprias peças, também quando é remontada fora de `incluir` e `remover`: vínculo ou evento de outro Workspace, de outra lista ou de outra oferta recusa o agregado inteiro.

Motivos de entrada: `selecao`, `resultado_congelado` e `inclusao_manual`. Motivos de saída: `retirada_manual` e `correcao`.

`registrar_entrega` guarda a primeira entrega de cada chave; repetir não acrescenta. Entrega nova para Lead bloqueado é recusada e nada é gravado.

## Projeção acionável

`projetar_acionaveis` é calculada na leitura e não grava. Sai quem está na lista, veio com a situação `actionable` para o mesmo alvo e oferta e não tem bloqueio ativo. `ja_entregue` separa o Lead já entregue do que é só conhecido.

A situação da qualificação chega em `SituacaoDoLead`, com os códigos do contrato (`actionable`, `pending`, `ineligible`, `blocked`, `stale`); o pacote não importa a qualificação. Quem chama informa a situação vigente e os contatos atuais do alvo: contato não informado não é conferido.

## Gravação e leitura (#320)

`raio_x.listas.servico.ListasGravadas` grava e relê o que está acima pela porta `raio_x.listas.armazenamento`. O adaptador é `raio_x.db.sqlite_listas` (`ArmazenamentoSqlite.listas`) e a migração é a `0014`. Quem chama entrega duas funções:

- `vigente(workspace_id, alvo, oferta_id)`: a qualificação que vale agora, ou nulo. `HistoricoDeQualificacoes.vigente` serve.
- `contatos(workspace_id, alvo)`, opcional: a Company do alvo (obrigatória para uma unidade) e os contatos atuais. Sem ela, a leitura vem do banco: os telefones e e-mails das afirmações do alvo e os domínios da empresa, os mesmos da entrega, inclusive o do site lido pela fila.

| Método | O que faz |
| --- | --- |
| `gravar_lista(LeadList)` | Grava a lista. Repetir igual responde `False`; outro conteúdo no mesmo id é `RegistroImutavel`. |
| `obter(ws, list_id)` | A lista com vínculos e histórico, ou nulo. |
| `incluir`, `remover` | Aplicam as regras de `lista` e acrescentam o evento. Repetir não grava. |
| `registrar_entrega(ws, chave)` | Fica a primeira entrega de cada chave. Recusa Lead bloqueado. |
| `bloquear(ws, tipo, valor, motivo, autor=...)` | Guarda o valor normalizado. Se o contato já está bloqueado, devolve o bloqueio ativo, sem mudar o motivo nem o autor. |
| `desfazer(ws, bloqueio_id, autor=...)` | Grava quem desfez e quando. Desfazer de novo mantém o primeiro. |
| `historico_de_bloqueios(ws)` | Todos os bloqueios, com quem bloqueou e quem desfez. |
| `projetar(ws, list_id, limite=500, depois_de=None)` | Uma página da projeção acionável. |
| `projetar_ordenada(ws, list_id)` | A projeção da lista inteira, na ordem do ranking (#481). |
| `criar_de_prospeccao(ws, list_id, oferta_id, nome, prospecting_run_id)` | A lista com os Leads de uma prospecção concluída, toda ou nada (#481). |
| `criar_lista(ws, list_id, oferta_id, nome)` | Cria com o instante de agora; repetir o mesmo id, oferta e nome não cria outra. |
| `cabecalho(ws, list_id)`, `bloqueio(ws, bloqueio_id)` | Uma lista ou um bloqueio, sem o resto. |
| `listas`, `pesquisa`, `historico_da_lista`, `pagina_de_bloqueios` | Uma página de cada leitura que cresce. A seguinte continua pela chave do último item. |
| `incluir_varios`, `remover_varios`, `registrar_entregas` | Vários Leads numa transação: grava todos ou nenhum. A entrega exige que o Lead esteja ou já tenha estado na lista. |

O que o banco garante, também por SQL direto:

- Só o bloqueio guarda o valor de um contato. Lista, entrada, saída e entrega guardam referências e códigos. O nome da lista, o escopo e o autor são texto digitado: não escreva contato neles.
- Há um bloqueio ativo por `(workspace_id, tipo, valor)`. Depois de desfeito, um novo é aceito.
- Nada é apagado nem alterado, fora preencher quem desfez um bloqueio ativo e quando.
- Alvo de outro Workspace ou inexistente é recusado em vínculo, entrega e bloqueio por Company ou unidade.
- Bloqueio por domínio, telefone ou e-mail vale por si: não precisa que alguém tenha o contato hoje.

A normalização e o limite de 200 caracteres para nome, escopo e autor são conferidos pelo serviço; o SQL direto não normaliza contato.

`projetar` lê a lista, os bloqueios ativos e a qualificação vigente na mesma transação de leitura, então um bloqueio ou uma mudança de gate vale na leitura seguinte, sem reprocessar. Os bloqueios são montados uma vez por leitura. A página examina até `limite` Leads presentes (de 1 a 2.000), em ordem de alvo e escopo, e `proxima` é o `depois_de` da página seguinte; uma página pode vir com menos acionáveis que o limite. Quem passaria, mas tem contato que não dá para normalizar, sai dos `acionaveis` e aparece em `nao_conferidos`, sem o valor. Quem já está bloqueado pelo id só sai.

**Caminho de volta:** a `0014` só acrescenta tabelas e não tem `down`; volte restaurando o backup tirado antes (`sift backup`), o que perde o que foi gravado depois. Restaurar qualquer backup SQLite avisa no erro padrão que os bloqueios criados ou desfeitos depois dele precisam ser refeitos.

## Rotas (#451)

As rotas ficam em `raio_x.web.listas` e a `cli` as liga com `ligar_listas`. O Workspace é o do servidor, e quem bloqueia ou desfaz é sempre `sift-web`: corpo com `autor`, ou outro campo a mais, é recusado. Os tipos de entrada e saída estão em [`openapi.json`](../api/openapi.json).

| Rota | O que faz |
| --- | --- |
| `GET`, `POST /api/listas` | Lista as listas; cria uma. Com `list_id` no pedido, repetir não cria outra. |
| `POST /api/listas/de-prospeccao` | Cria a lista com os Leads de uma [prospecção concluída](#lista-de-uma-prospecção-481). |
| `GET /api/listas/{list_id}` | Uma lista. |
| `GET /api/listas/{list_id}/pesquisa` | Lista de pesquisa: todos os Leads presentes, com `ja_entregue` e `bloqueado`. |
| `GET /api/listas/{list_id}/acionaveis` | Só os acionáveis, [na ordem do ranking](#acionáveis-na-ordem-do-ranking-481), com `posicao`, `total`, `ja_entregue` e `nao_conferidos`. |
| `GET /api/listas/{list_id}/historico` | Entradas e saídas, com o motivo. |
| `POST /api/listas/{list_id}/leads`, `/retiradas`, `/entregas` | Inclui, retira ou registra a entrega de 1 a 500 Leads: todos ou nenhum. |
| `GET`, `POST /api/bloqueios` | Histórico de bloqueios; cria um. |
| `POST /api/bloqueios/{bloqueio_id}/desfazer` | Desfaz um bloqueio. |

- **Páginas.** `limite` vai de 1 a 500 (100 se omitido). `proxima` volta no parâmetro `depois`; só vale na mesma leitura. Item que entra antes do ponto já lido não aparece nas páginas seguintes, e nenhum se repete. `/acionaveis` é a exceção: se o conjunto ou a ordem mudou, o cursor é recusado.
- **Contato.** Telefone bloqueado sai como `***` e os dois últimos dígitos; e-mail, como `***@dominio`. Bloqueio por domínio, empresa ou unidade sai inteiro.
- **Lead bloqueado.** `bloqueado` segue a regra da lista acionável: bloqueio ativo por empresa, unidade, telefone, e-mail ou domínio, ou contato que não dá para conferir. `motivo_do_bloqueio` separa os dois casos (`bloqueio_ativo` ou `contato_nao_conferido`; nulo quando não há bloqueio). `/entregas` recusa o pedido inteiro com `409 lead_bloqueado` se ele traz entrega nova de Lead bloqueado; `detail.leads` diz quais (`alvo_tipo`, `alvo_id`, `escopo`, `motivo_do_bloqueio`), sem contato nem valor do bloqueio, e nada é gravado. A conferência e a gravação ficam na mesma transação. Entrega já registrada continua no histórico, e repetir o pedido a devolve; desfazer o bloqueio libera entregas novas. Para conferir, a lista lê do banco do Workspace o telefone e o e-mail do Lead (valor original e corrigido, de qualquer estado ou fonte) e os domínios da empresa dona, como a exportação.
- **Bloquear e desfazer** leem a empresa na mesma transação da mudança: se a leitura falhar, nada muda.
- **De quem é o Lead.** Cada Lead de `/pesquisa`, `/acionaveis` (nas duas listas) e `/historico` traz `empresa`: `company_id`, `nome`, `municipio` e `uf`, com os tipos e as regras de `/api/empresas`, inclusive a [fonte restrita](base-de-empresas.md). Numa unidade, `company_id` e `nome` são da empresa dona, e `municipio` e `uf`, da unidade. Os bloqueios de empresa ou unidade trazem o mesmo; os de domínio, telefone e e-mail trazem `empresa: null`. A leitura é uma por página.
- **Qualificação.** A `cli` liga a qualificação vigente, com a mesma regra de bloqueio da lista de pesquisa, e a ordem do ranking. Numa composição sem qualificação, `/acionaveis` e `/de-prospeccao` respondem `503 qualificacao_indisponivel`, e não uma lista vazia.
- **Erros.** `{"detail": {"codigo", "mensagem"}}`, sem repetir valores do pedido. O que é de outro Workspace responde como inexistente. Caractere nulo em `nome`, `oferta_id` ou `escopo` é `422 pedido_invalido`.
- **Log.** A causa de um `500 listas_falharam` vai para o log do servidor só com os tipos das exceções e o lugar no código, sem a mensagem delas.

## Contato bloqueado nas rotas de lojas (#530)

`GET /api/fila`, `GET /api/lojas/{id}`, `GET /api/lojas/{id}/markdown` e `GET /api/fit` aplicam os bloqueios ativos do Workspace a cada pedido, com Lote ou consulta avulsa: desfazer o bloqueio devolve o dado no pedido seguinte, e bloqueio de outro Workspace não esconde nada. O CSV da fila e `GET /api/tarefas` não mudam.

- **Fila:** `contatos` vem sempre nulo.
- **Loja:** telefone, WhatsApp e e-mail bloqueados não saem; os livres continuam. O bloqueio vale pelo próprio valor, pelo domínio do site e pela empresa ou unidade ligada a ele, com a mesma [ligação entre site e empresa da entrega](exportacao.md#csv-da-fila). Com o domínio, a empresa ou uma unidade dela bloqueada, nenhum contato da loja sai. Contato que não dá para ler não conta como livre.
- **Texto livre** (trecho, alerta, pendência, motivo, justificativa e endereço postal), na fila, na loja e na matriz: o que traz contato bloqueado sai como "Texto oculto: contém contato bloqueado.". Na loja bloqueada, qualquer telefone ou e-mail no texto conta.
- **Endereço do site:** continua visível, porque identifica o registro. Endereço que traz contato bloqueado não sai: o campo vem vazio ou com o texto de substituição. Citar o próprio domínio não conta como contato.
- **Conteúdo coletado:** com contato bloqueado na página (na loja bloqueada, qualquer telefone ou e-mail), o texto de substituição sai no lugar da página inteira.
- **Falha:** sem conseguir ler os bloqueios, o pedido é recusado (`500 leitura_falhou` ou `503 banco_ocupado`) e nenhum contato sai.
- **Sem base de empresas ligada:** não há bloqueio a aplicar, e a fila continua sem contatos.
- **Custo:** os bloqueios e a ligação entre site e empresa são lidos uma vez por pedido, com qualquer número de lojas.

Tempos medidos em 28/12/2026 numa máquina de 2 núcleos, com carga média entre 1,8 e 2,3, com 100 bloqueios ativos e lojas sintéticas já verificadas, cada uma com 4 dimensões, 8 trechos e 4 notas de fit. CPU é o menor tempo de processador de três pedidos seguidos.

| Lojas | Empresas com site lido | Leitura dos bloqueios (CPU) | `GET /api/fila` (CPU) |
| --- | --- | --- | --- |
| 100 | 100 | 0,01 s | 0,83 s |
| 100 | 5.000 | 0,13 s | 0,80 s |
| 500 | 100 | 0,01 s | 4,04 s |

O teto de 2 s de CPU vale com 100 lojas. **Limite conhecido:** com 500 lojas, a fila leva cerca de 4 s de CPU. Comando (troque o número de lojas e de empresas):

```bash
SIFT_MEDIR_LOJAS=100 SIFT_MEDIR_EMPRESAS=5000 uv run pytest -n0 -s tests/exportacao/test_issue_530_medicao.py
```

## Acionáveis na ordem do ranking (#481)

- **Quem entra.** Só o Lead presente na lista cuja qualificação vigente é `actionable` (os oito gates `passou`, não vencida) e sem bloqueio ativo. Ela é conferida a cada leitura: mudar o ICP ou uma evidência tira o Lead até ele ser requalificado; mudar ou remover uma oferta o tira até uma análise nova dele (a [reanálise](analise.md#reanálise-quando-o-portfólio-muda) ou uma atualização com tokens) ou até a oferta voltar a ser a analisada.
- **Ordem.** A posição do Lead no ranking vigente da oferta, devolvida em `posicao`. Uma posição calculada sobre outra qualificação do alvo não vale: o Lead vai para o fim, com `posicao` nula. Entre os sem posição vale a ordem de alvo e escopo.
- **Filtros.** `uf` (duas letras), `ja_entregue` (`true` ou `false`) e `q` (palavras do nome da empresa, sem acento nem caixa). Valem juntos.
- **Total e páginas.** `total` conta os acionáveis da lista inteira com os mesmos filtros; `nao_conferidos` não entra na conta e é paginado depois deles.
- **Cursor.** Guarda uma impressão (hash) dos filtros e do conjunto ordenado, sem texto em claro. Se a lista, o ranking, um bloqueio ou o filtro mudou, a resposta é `409 cursor_desatualizado`: recomece da primeira página.
- **Custo.** Cada pedido examina a lista inteira, com bloqueios, contatos, ranking e qualificação lidos [em lote](gates-da-qualificacao.md): nem o `limite` nem o número de Leads muda o número de consultas. A leitura não segura quem grava e não mistura dois estados na mesma página.

## Lista de uma prospecção (#481)

`POST /api/listas/de-prospeccao` recebe `list_id`, `nome`, `oferta_id` e `prospecting_run_id`, todos obrigatórios, e grava os Leads no escopo `padrao`, com o motivo `resultado_congelado`.

- **Concluída** quer dizer: seleção feita e nenhuma investigação, análise ou requalificação por fazer, contando a nova tentativa que ainda vem. Antes disso, `409 prospeccao_nao_concluida`.
- **Quem entra.** Todo alvo da prospecção com qualificação gravada para a oferta, em qualquer situação; `/acionaveis` filtra na leitura. `sem_qualificacao` diz quantos ficaram fora por não ter uma. Se nenhum tem, `409 prospeccao_sem_leads`, e não se cria lista vazia.
- **Tudo ou nada.** O limite de Leads por pedido das outras rotas não corta esta criação.
- **Repetir** o mesmo pedido devolve a mesma lista, com `criada: false`, sem gravar: um Lead retirado não volta. Com o mesmo `list_id` e outra oferta, outro nome ou outros Leads, `409 lista_ja_existe`. "Outros Leads" quer dizer que algum Lead do pedido não entrou na lista por uma prospecção. Se todos os Leads de outra prospecção já entraram assim, ela devolve a lista existente, com `criada: false`.
- `404 prospeccao_inexistente` para prospecção que não existe neste Workspace.

## Recusas

`ListaRecusada` (um `ErroSift`) leva um código fixo: `entrada_invalida`, `data_invalida`, `telefone_invalido`, `email_invalido`, `dominio_invalido`, `workspace_divergente`, `lista_divergente`, `oferta_divergente`, `id_repetido`, `vinculo_ausente`, `situacao_divergente` e `lead_bloqueado`.

## Telas (#462)

O código fica em [`web/src/listas/`](../../web/src/listas/). Todo Lead é gravado com o escopo `padrao`.

| Onde | O que dá para fazer |
| --- | --- |
| `/listas` | Criar lista (nome e oferta ativa do Portfólio), abrir uma lista, bloquear domínio, telefone ou e-mail, ver os bloqueios e desfazer. |
| Empresas | Selecionar empresas e incluí-las em uma lista. |
| Página da empresa | Incluir a empresa ou unidades em uma lista e bloquear empresa ou unidade. |
| `/listas/:id` | Ver a lista de pesquisa, os Leads acionáveis e o histórico; nos Leads acionáveis, filtrar, ler o briefing, registrar entrega, retirar com motivo e bloquear. |
| `/prospectar/:id/investigacao` | Criar uma lista com os Leads da prospecção concluída, escolhendo o nome e a oferta. |

Na lista de pesquisa, um Lead bloqueado mostra "Bloqueado" e o motivo no lugar de "Registrar entrega"; se o servidor recusar a entrega, a tela diz quais Leads estão bloqueados. Quando registrar entrega, retirar, bloquear ou desfazer responde erro, a tela relê o que mostra, porque o pedido pode ter sido gravado. Se a resposta de "Criar lista" se perde, o envio seguinte usa o mesmo `list_id`: com outro nome ou oferta, a tela mostra a lista que já existe em vez de criar uma segunda.

Sem qualificação ligada, "Leads acionáveis" explica que não dá para responder, em vez de mostrar uma lista vazia. Contatos sem conferência aparecem separados. Telefone e e-mail aparecem mascarados, como a API os devolve.

Os filtros (nome da empresa, UF e entrega) vão ao servidor, e a tela mostra o total e a ordem que ele devolve. Trocar o filtro volta à primeira página. Se o servidor responder `cursor_desatualizado`, "Tentar de novo" também recomeça da primeira página, inclusive na lista de pesquisa.

"Ver briefing" abre um painel de leitura com o briefing do Lead para a oferta da lista, lido de `GET /api/empresas/{company_id}/dossie` ao abrir. O painel casa a oferta e a unidade do Lead (empresa sem unidade só casa com análise sem unidade) e mostra a última análise na ordem do servidor. Falha de leitura tem aviso e nova tentativa, diferentes de "ainda não tem briefing".

Ao criar a lista pela prospecção, a tela diz quantos Leads entraram e quantos ficaram de fora por não ter qualificação para a oferta. Repetir o envio usa o mesmo `list_id`.
