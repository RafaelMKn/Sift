# Investigação da prospecção

A seleção da prévia cria uma execução por candidato. A confirmação de orçamento e sites permite usar essas mesmas execuções. A captura é da [#350](https://github.com/RafaelMKn/Sift/issues/350), a ligação ao servidor é da [#383](https://github.com/RafaelMKn/Sift/issues/383) e a tela é da [#357](https://github.com/RafaelMKn/Sift/issues/357).

**A leitura de sites vem desligada** ([#447](https://github.com/RafaelMKn/Sift/issues/447)). `raio-x web` monta a investigação para consultar e confirmar; sem transporte, as execuções ficam na fila e nenhuma conexão é aberta. `--ler-sites` ou `SIFT_LER_SITES=1` entrega a `cli.ligar_investigacao` um `TransporteReal` e liga o consumidor. Outro valor da variável recusa a subida. A [instalação](../instalacao.md#ligar-a-leitura-de-sites) diz como ligar e desligar.

| Transporte | O que faz |
| --- | --- |
| `TransporteReal` | Rede pública por `abrir_transporte`: política de fontes, só endereço público, robots.txt, ritmo e limites. O `Transporte` cria o próprio cliente. O estado por domínio (ritmo, robots.txt, domínios encerrados) vale entre leituras e é renovado a cada 24 horas |
| `TransporteDeTeste` | Respostas HTTP em memória e DNS simulado |

A ligação aceita só esses dois tipos, sem subclasse. Não há opção HTTP para ligar a leitura nem para trocar o transporte. A retenção de 90 dias roda antes do consumidor; se falhar, o servidor não sobe. Com a leitura ligada, a subida informa só a quantidade de investigações confirmadas na fila (`na_fila` ou `rodando`; as pausadas ficam de fora).

| Módulo em `raio_x.execucao` | O que tem |
| --- | --- |
| `investigacao_modelo` | Tipos, erros e a porta `PortaInvestigacao`. É o único módulo da investigação que a `web` pode importar; não importa `discovery`, `site`, `db` nem `catalogo` |
| `captura` | `LeitorComCaptura` (adaptador, estimador e medidor), `conteudo_para_snapshot` e `limites_do_transporte` |
| `investigacao_objetivo` | `OBJETIVO` e o extrator `CnpjConfirmadoNoSite` |
| `investigacao_limites` | Leitura e validação de `limites_investigacao.json` e o orçamento sugerido |
| `investigacao` | `ServicoInvestigacao`, confirmação, monitor e execução durável |

## Da prévia ao monitor

As rotas usam o Workspace da CLI. O [OpenAPI](../api/openapi.json) descreve os corpos.

1. `GET /api/prospeccoes/{id}/investigacao` lê a quantidade de selecionados, a sugestão, `ia_com_limite` e `confirmado` (nulo até a primeira confirmação). Entre as chamadas implementadas, a Anthropic envia teto de saída. Nos outros provedores a sugestão de tokens é zero. Nenhum provedor é chamado nesta etapa.
2. `POST /api/prospeccoes/{id}/investigacao` recebe `confirmacao_orcamento` com inteiros `acoes`, `bytes` e `tokens`, até a sugestão vigente, e `sites`, uma lista que pode ficar vazia. Cada entrada traz `identidade` da prévia e `dominios`, de um a três. Domínio sugerido pelo catálogo só entra após confirmação. O servidor normaliza e deduplica por empresa. O teto de três vale também ao somar pedidos.
3. A primeira confirmação retorna 201 e `criada` verdadeiro. Com os mesmos limites retorna 200 e `criada` falso, inclusive se gravou novos sites. `sites_gravados` conta domínios novos. Repetição do mesmo site é aceita depois de começar. Site novo exige execução na fila que ainda não começou. Uma recusa desfaz o pedido inteiro, inclusive a abertura do orçamento e os eventos.
4. `GET /api/prospeccoes/{id}/investigacoes?limite=100` devolve `itens`, `total` e `proximo`. Passe o cursor em `depois` até receber nulo. A página aceita de 1 a 1.000 itens, na ordem da prévia. O detalhe em `GET /api/tarefas/{id}` traz os mesmos campos, inclusive datas, `estado_execucao` e `investigacao.candidato.identidade`. A lista geral de tarefas mantém as avulsas.
5. Falta de confirmação ou de domínio aparece como `aguardando` igual a `confirmacao` ou `site`. Com a meta de Leads alcançada, as que restam ficam na fila com `investigacao.meta_atingida` verdadeiro (falso nos demais casos); `aguardando` continua com `site`, se faltar domínio, ou nulo. O orçamento é nulo antes da confirmação e a meta é nula antes da execução. O saldo de cada dimensão desconta gasto e reservas vigentes, com `gasto_desta` separado por execução.
   O campo `investigacao.qualificacao` traz o que o [serviço de qualificação](gates-da-qualificacao.md#serviço-de-qualificação) lê do alvo, e a lista traz `resumo_da_meta`.
6. Os pedidos `pausar`, `retomar` e `cancelar` em `POST /api/tarefas/{id}/{pedido}` devolvem 200 se o estado já foi alcançado, sem repetir a transição. A execução concluída não reabre. Transição incompatível ou duplicação devolve 409.

A investigação consulta a configuração de IA ao calcular a sugestão e ao validar a primeira confirmação. Depois de confirmado o orçamento, o envio de novos sites usa os limites gravados. Uma configuração de IA inválida não impede consultar ou controlar tarefas. Se uma consulta avulsa falhar por esse motivo, o detalhe continua a responder com HTTP 200 e estado `falhou`.

A confirmação grava orçamento, sementes e o evento `investigacao_iniciada` em uma transação. O orçamento `prospeccao:<id>` é único. Cada execução é dona das suas reservas. O consumidor tem uma thread própria e procura trabalho na subida, após pedidos e a cada 30 segundos. A posse e o lease do item protegem o trabalho de outro processo. Depois do vencimento, uma página que já teve Snapshot pode ser lida de novo. O mesmo conteúdo não duplica e o gasto é confirmado com o término do item.

Cada site tem seu disjuntor. Se todos os sites estiverem em pausa, a execução espera na fila. Basta um livre para começar. A única ação ligada é a leitura do domínio informado, com até um salto para CNPJ. Não há consulta de CNPJ nem busca web. Encontrar o CNPJ é meta de leitura e não confirma identidade, contato ou qualificação. Um rodapé pode citar quem desenvolveu o site. A análise posterior cabe a outra execução.

Se a parada gravada for `sem_pistas`, uma falha de item concluído aparece no monitor como `site_nao_respondeu`. Sem essa falha, um adiamento aparece como `fonte_indisponivel`. O evento permanece como foi gravado. Falta de pista não reprova a empresa.

## Atualizar um candidato

Conforme a [decisão da #407](https://github.com/RafaelMKn/Sift/issues/407#issuecomment-8084623380), `POST /api/prospeccoes/{prospecting_run_id}/atualizacao` recebe dois campos. Exemplo sintético com o teto de um candidato sem tokens de IA:

```json
{
  "investigation_run_id": "original-1",
  "confirmacao_orcamento": {"acoes": 8, "bytes": 10485760, "tokens": 0}
}
```

A execução original deve pertencer ao candidato selecionado na mesma prospecção e no Workspace do servidor. Ela precisa estar `concluida`, `cancelada` ou em `falhou`. A atualização copia de um a três domínios iniciais normalizados do grafo original, excluindo destinos de arestas. O corpo não aceita sites, transporte ou Workspace. Uma atualização anterior não serve de origem.

A resposta traz `prospecting_run_id`, o **novo** `investigation_run_id`, `orcamento` e `criada`. A criação devolve 201 e `true`. Enquanto o pedido não terminar, mesmo em pausa, a repetição com os mesmos limites devolve 200, o mesmo id e `false`. Limites diferentes geram 409. Após o término, use o id original para pedir outra leitura. O detalhe e os controles em `/api/tarefas/{id}` usam o novo id. A prévia, a lista paginada e o orçamento da prospecção continuam vinculados à investigação inicial.

### Vínculo e recuperação

O serviço serializa a escolha de `n` com `BEGIN IMMEDIATE`. Desde 1, consulta por chave os pedidos da origem até o primeiro ativo ou número livre. O id do pedido e da execução é `atu-` seguido do SHA-256 hexadecimal de `[workspace_id, investigation_run_id original, n]` em JSON compacto, com `ensure_ascii=True`, separadores vírgula e dois-pontos, sem espaços e codificado em UTF-8. A transação valida o teto de um candidato e grava o orçamento `atualizacao:<id do pedido>`, a execução de origem `prospeccao`, o evento inicial e as sementes. Uma falha desfaz o conjunto.

O evento imutável `execucao_criada` de sequência 1 contém o complemento privado `atualizacao` com dois inteiros, `posicao` a partir de zero e `n` a partir de um. O filtro de eventos públicos omite esse complemento. A posição no grupo `candidato`, a prospecção e o Workspace identificam a seleção imutável. Na retomada, na análise, no detalhe e nos controles, o serviço confere a seleção, o estado da origem, o id recalculado, as sementes e o orçamento próprio. Se o vínculo falhar, o consumidor pula esse pedido e segue para o próximo. A execução nova é dona das reservas. Ela mantém o mesmo id após queda, com as mesmas regras de posse, tentativa e confirmação do gasto por item.

A leitura ocorre fora da transação de criação. Após autorização do roteador, o modo `atualizar` ignora a captura guardada. No sucesso, uma nova ocorrência guarda a leitura e preserva a anterior. Se o site não responde, o evento registra a falha e os valores, datas e evidências anteriores permanecem. A validação simulada de política é contada à parte das chamadas do transporte.

### Análise depois da atualização

A atualização `concluida` que leu o site gera análise e qualificação sozinha, pelo mesmo caminho da [análise normal](analise.md) e com a conferência de vínculo acima ([decisão da #321](https://github.com/RafaelMKn/Sift/issues/321#issuecomment-8117889405)). Vínculo inválido: a fila pula a execução e segue para a próxima. A atualização que falhou, foi cancelada, está pausada ou não leu o site não gera análise, mesmo quando a página chegou a ser lida antes da interrupção: dados, datas e qualificação ficam como estavam.

É uma nova leitura do mesmo Lead: lista, contagem de acionáveis, ranking e lista criada da prospecção continuam com um Lead por unidade e oferta. O que sumiu do site passa a `desatualizado` e o que continua ganha data nova.

A análise da atualização gasta o orçamento `atualizacao:<id do pedido>`; o da prospecção não muda. Sem tokens de IA suficientes, o que é por regra (contato, razão social e gates) é atualizado mesmo assim, mas os critérios que dependem de IA ficam desconhecidos e o Lead pode sair dos acionáveis. Ele volta com uma [reanálise](analise.md#reanálise-quando-o-portfólio-muda) com saldo, que aproveita a leitura da atualização, ou com uma nova atualização com tokens. O cálculo do Fit depende do Snapshot e das evidências da [leitura](analise.md#evidência-e-orçamento), então o da leitura anterior não é reaproveitado.

Para desativar novos pedidos, retire a rota e a criação de atualizações. Preserve a resolução do vínculo e os controles para concluir com segurança os pedidos já gravados.

## Captura

`LeitorComCaptura` ocupa o lugar de `ConectorSite` no [grafo de pistas](pistas.md). Quando precisa ir à rede, usa o mesmo manifesto e o mesmo `ler_site` do [conector de site](site.md), e devolve o mesmo `Result`, com as mesmas arestas ou, se o site não respondeu, a mesma [`falha`](site.md#falha-da-fonte-275). A diferença é que cada página lida fica guardada:

- **O que é gravado.** Uma SourceOccurrence e um Snapshot para cada página 2xx, de tipo HTML, que a extração conseguiu ler. A inicial vem primeiro e as outras seguem a ordem da leitura. Resposta 404, página negada pelo robots.txt, conteúdo que não é HTML e corpo vazio não gravam nada.
- **Recurso.** É o domínio da ação, mesmo quando a página redireciona para `www`. A URL final fica em `referencia_de_origem`.
- **Conteúdo.** `conteudo_para_snapshot` decodifica o HTML como a extração o decodificou (charset do cabeçalho; UTF-8 se ele falta, é desconhecido ou não é de texto) e o regrava em UTF-8. Quem lê o Snapshot o lê como UTF-8, então o trecho citado por uma aresta aparece nele também quando a página veio em ISO-8859-1. É a única função que produz esse conteúdo.
- **Data.** `capturado_em` é o instante em que a leitura do site começou.
- **Transação.** Cada página é uma transação: a ocorrência e o Snapshot entram juntos ou nenhum entra. Se a gravação de uma página falha, as anteriores ficam e o erro sobe.
- **Repetição.** Ler de novo na mesma execução não duplica. Se a página mudou, a mesma ocorrência ganha um segundo Snapshot.

O leitor recebe uma função que abre o transporte e a chama uma vez por leitura nova: cada site tem os próprios limites de páginas e de bytes. Quem monta essa função passa o mesmo `EstadoPorDominio` a todos os transportes, para o ritmo e os domínios encerrados valerem entre leituras.

## Reuso de uma leitura de site

Na [#395](https://github.com/RafaelMKn/Sift/issues/395), `ServicoInvestigacao._orquestrador` injeta `LeiturasSqlite` e `Eventos` no leitor. O roteador avalia a ação pelo [Policy Gate](pistas.md) antes de entregá-la ao leitor. Essa validação chama o resolvedor do transporte uma vez, inclusive no reuso: o DNS simulado no de teste; no real, o DNS do sistema, com o prazo de uma página. Depois de validar a ação, `LeitorComCaptura.executar` chama `site.reuso.obter` antes de abrir o transporte. Quando a leitura ainda vale, o transporte não faz DNS nem pedidos de robots.txt ou HTTP; no transporte real, resta a consulta de DNS do Policy Gate.

1. A porta `LeiturasGuardadas.ultima` recebe Workspace, domínio pedido, fonte e política. A consulta exige o item `ler_site` concluído para aquele recurso, sem falha registrada, e exclui execuções em cancelamento ou canceladas. A URL final serve para interpretar a página, mesmo se o endereço pedido mudou por redirecionamento.
2. A consulta escolhe a captura mais recente e desempata pela ordem de gravação. Só entram as páginas da tentativa que concluiu o item, na ordem do checkpoint. Uma falha de página secundária permite aproveitar as demais páginas legíveis dessa tentativa.
3. A página mais antiga inicia a contagem. Vale o menor prazo da [política de frescor](frescor.md) para a fonte `site` e os campos de `claims_site.CAMPOS_PROPOSTOS`, inclusive no instante do vencimento. Se qualquer captura estiver no futuro, o leitor vai à rede.
4. `ServicoObservacoes.ler_conteudo` lê o conteúdo de cada Snapshot. O leitor exige UTF-8 válido e recompõe a `LeituraDoSite` com `pagina_do_site`. Conteúdo ausente, adulterado ou ilegível em uma página impede aproveitar todo o conjunto. O leitor volta ao fluxo normal, preservando o histórico e as datas originais.

O reuso reconstrói as arestas, custa uma ação e zero bytes e não cria Ocorrência de fonte, Snapshot, Observação de campo ou Evidência. A reserva prévia continua sendo o teto de bytes. O modo interno `atualizar` ignora a leitura guardada. A [atualização explícita](#atualizar-um-candidato) seleciona esse modo. A reanálise é outra operação.

A carga de `leitura_do_site` traz somente `codigo` (`nova`, `reaproveitada`, `falhou` ou `contato_apagado`), `motivo` da leitura nova (`sem_leitura`, `vencida`, `pedido_de_atualizacao`, `ilegivel` ou `relogio_anterior`, nulo no reuso), `paginas_lidas`, `paginas_com_falha` e `capturado_em` (UTC da captura mais antiga reaproveitada, início da nova leitura ou nulo se nenhuma página foi capturada). A carga omite domínio, URL e identificadores de contexto. `contato_apagado` sai quando a leitura chega a um alvo com exclusão de contato em vigor, inclusive na dúvida de uma página que não pôde ser conferida dentro do limite de tempo: o que essa leitura guardou é descartado, salvo o que já servia a outro alvo sem exclusão, a execução é cancelada, `motivo` e `capturado_em` vêm nulos, e `paginas_lidas` e `paginas_com_falha`, 0.

A ligação com o alvo considera o que o cadastro do candidato traz (CNPJ, identidade e site), além do que a leitura encontra: o site e o CNPJ do alvo. O CNPJ conta em qualquer parte do texto da página que seria guardada (texto, atributo, comentário, dado estruturado ou script), na leitura nova e na reaproveitada. Conta quando os 14 dígitos aparecem em ordem, sem letra de A a Z nem outro dígito de 0 a 9 entre eles. Quaisquer outros caracteres podem separar os dígitos, em qualquer quantidade. O texto é lido, no mínimo, de dois jeitos: como está, inclusive o que fica entre `<` e `>`, e com cada marca de HTML, do `<` ao `>` seguinte, trocada por um separador. O número precisa aparecer inteiro num deles, sem misturar os dois. Com outro dígito colado antes ou depois dos 14, não conta. Vale como está escrito e depois de desfazer as codificações de HTML, de endereço e de JSON e JavaScript, inclusive uma dentro da outra, até 5 camadas. O sinal que, colado ao dígito seguinte, forma um código de uma dessas codificações é lido como o código. O código escrito só em parte, em que alguns dos seus caracteres passaram por outra codificação, pode não ser lido; ali a proteção é o bloqueio do contato. O que não é texto da página (imagem, outra codificação, conteúdo montado por script ou arquivo de fora) fica fora desta regra: a proteção é o bloqueio do contato. Empresas com CNPJs diferentes e empresas liberadas continuam aceitas. A conferência de cada página tem limite de memória e de tempo. A página que não puder ser conferida dentro do limite de tempo conta como dúvida, e a leitura é recusada.

O descarte que ficou pela metade é retomado quando a investigação volta, no começo de `proxima` e de `executar`, sem repetir o comando: sai o conteúdo ainda guardado das páginas ligadas a uma exclusão em vigor, salvo o que também sustenta um alvo sem exclusão. Com a leitura de sites desligada, ela roda uma vez a cada subida do servidor, sem ler site nem executar investigação. A retomada não muda o estado das execuções. Uma falha nela fica no log `descarte_por_exclusao_pendente`, só com o tipo do erro, não segura a fila e é tentada de novo na volta seguinte. A investigação que parou antes de a ligação com o alvo ser conferida passa pela conferência quando volta a ler. Com a leitura desligada, ela espera na fila, e as páginas que já guardou seguem o prazo de retenção.

### Páginas da tentativa concluída

Na [decisão sobre a retomada](https://github.com/RafaelMKn/Sift/issues/395#issuecomment-8082838232), a fila privada da investigação conserva `passo` no checkpoint e acrescenta `leitura_site` com `tentativa` e `snapshot_ids` ao concluir uma nova captura. Os IDs vêm de `registrar_snapshot`, inclusive se o conteúdo já existia. A fila grava o checkpoint e conclui o item devolvido pela gravação, sob a mesma posse e na transação que confirma o gasto, o grafo e o evento de término. Uma falha ou perda de posse desfaz essa confirmação. O histórico das páginas já capturadas permanece intacto.

A consulta valida o vínculo da captura escolhida antes de abrir os conteúdos. Cada ID deve apontar para um Snapshot do mesmo Workspace, execução, recurso pedido, fonte e política. Um vínculo ausente, legado, de outra tentativa ou com uma referência inválida ou repetida exige nova leitura protegida. O leitor preserva as datas originais e não cria um novo vínculo ao reaproveitar páginas.

Por exemplo, uma tentativa interrompida guardou a inicial e o contato. Se a retomada obteve apenas a inicial, o próximo reuso devolve uma página e a meta continua pendente. Se obteve ambas, o contato pode satisfazer a meta. Isso vale mesmo que a inicial mantenha o mesmo ID e as duas capturas tenham a mesma data.

Quando dois links redirecionam para a mesma URL e o mesmo conteúdo, o armazenamento devolve o mesmo ID. O leitor [mantém a primeira posição de cada ID no vínculo](https://github.com/RafaelMKn/Sift/issues/395#issuecomment-8083232413). O gasto e o evento da captura original incluem todas as respostas. Com a inicial e dois links, são três páginas lidas. O reuso considera duas páginas se os IDs dos dois links coincidirem e três se os destinos forem distintos, mesmo com corpos iguais. Duas versões diferentes da mesma URL final impedem o reuso do conjunto. A validação também recusa uma duplicação injetada no vínculo já gravado.

### Medição da consulta

Na raiz, `.venv/bin/python tests/investigacao/medir_leituras.py` cria metadados sintéticos em SQLite temporário, confere a ordem dos cinco Snapshots em cada busca e imprime o plano e os tempos. A medição cobre a consulta de metadados. A descompressão e a extração ocorrem depois.

Em 26/12/2026 foram 50 mil ocorrências de um Workspace, com cem domínios e cem execuções por domínio. Cada rodada consultou os mesmos vinte domínios e acertou 20 de 20. A primeira medição guardou apenas a mediana (44,09 ms) e o máximo (54,88 ms). Para comparar os planos, repetimos a consulta original com registro de cada tempo. A versão otimizada filtra o domínio no índice existente que cobre Workspace e recurso, antes de acessar a tabela por `rowid`. Não foi criado índice.

**Consulta original repetida**

```text
MATERIALIZE paginas
SEARCH o USING INDEX sqlite_autoindex_source_occurrence_2 (workspace_id=? AND fonte=?)
CORRELATED SCALAR SUBQUERY 2
SEARCH r USING INDEX sqlite_autoindex_investigation_run_1 (workspace_id=? AND investigation_run_id=?)
SEARCH i USING INDEX sqlite_autoindex_work_item_2 (workspace_id=? AND investigation_run_id=? AND acao=? AND recurso=?)
SEARCH s USING INTEGER PRIMARY KEY (rowid=?)
CORRELATED SCALAR SUBQUERY 1
SEARCH u USING COVERING INDEX sqlite_autoindex_snapshot_2 (workspace_id=? AND occurrence_id=?)
USE TEMP B-TREE FOR ORDER BY
SCAN paginas
SCALAR SUBQUERY 4
SCAN paginas
USE TEMP B-TREE FOR ORDER BY
USE TEMP B-TREE FOR ORDER BY
20/20, cinco páginas na ordem esperada. Tempos (ms):
43.203 40.103 41.213 41.464 43.598 41.832 42.151 42.144 44.808 46.728 38.454 43.120 40.102 50.499 46.408 56.681 49.707 47.535 41.788 42.266
50000 ocorrências, 20 consultas: mediana 42.69 ms, máximo 56.68 ms
```

**Consulta otimizada antes do vínculo por tentativa**

```text
MATERIALIZE paginas
MATERIALIZE alvo
SEARCH source_occurrence USING COVERING INDEX sqlite_autoindex_source_occurrence_3 (workspace_id=?)
SCAN alvo
SEARCH o USING INTEGER PRIMARY KEY (rowid=?)
CORRELATED SCALAR SUBQUERY 3
SEARCH r USING INDEX sqlite_autoindex_investigation_run_1 (workspace_id=? AND investigation_run_id=?)
SEARCH i USING INDEX sqlite_autoindex_work_item_2 (workspace_id=? AND investigation_run_id=? AND acao=? AND recurso=?)
SEARCH s USING INTEGER PRIMARY KEY (rowid=?)
CORRELATED SCALAR SUBQUERY 2
SEARCH u USING COVERING INDEX sqlite_autoindex_snapshot_2 (workspace_id=? AND occurrence_id=?)
USE TEMP B-TREE FOR ORDER BY
SCAN paginas
SCALAR SUBQUERY 5
SCAN paginas
USE TEMP B-TREE FOR ORDER BY
USE TEMP B-TREE FOR ORDER BY
20/20, cinco páginas na ordem esperada. Tempos (ms):
10.758 10.095 11.145 10.153 9.742 9.746 9.338 9.432 9.323 8.607 9.836 11.027 10.756 9.878 10.017 12.051 12.215 12.062 11.949 11.964
50000 ocorrências, 20 consultas: mediana 10.12 ms, máximo 12.21 ms
```

**Consulta com o vínculo da tentativa concluída**

Na mesma massa sintética, cada item recebeu um checkpoint com passo, tentativa e cinco IDs válidos em ordem. A mediana foi 9,41 ms e o máximo foi 11,65 ms. O plano usa os índices existentes.

```text
MATERIALIZE ultima
MATERIALIZE alvo
SEARCH source_occurrence USING COVERING INDEX sqlite_autoindex_source_occurrence_3 (workspace_id=?)
SCAN alvo
SEARCH o USING INTEGER PRIMARY KEY (rowid=?)
SEARCH s USING INDEX sqlite_autoindex_snapshot_2 (workspace_id=? AND occurrence_id=?)
SEARCH i USING INDEX sqlite_autoindex_work_item_2 (workspace_id=? AND investigation_run_id=? AND acao=? AND recurso=? AND escopo=?)
SEARCH r USING INDEX sqlite_autoindex_investigation_run_1 (workspace_id=? AND investigation_run_id=?)
USE TEMP B-TREE FOR ORDER BY
SCAN u
SCAN j VIRTUAL TABLE INDEX 3:
SEARCH s USING INDEX sqlite_autoindex_snapshot_1 (workspace_id=? AND snapshot_id=?) LEFT-JOIN
SEARCH o USING INDEX sqlite_autoindex_source_occurrence_3 (workspace_id=? AND occurrence_id=? AND recurso_tipo=? AND recurso_valor=?) LEFT-JOIN
USE TEMP B-TREE FOR ORDER BY
20/20, cinco páginas na ordem esperada. Tempos (ms):
9.604 9.139 9.293 10.573 10.926 11.212 11.649 9.317 10.056 10.515 8.674 9.481 9.851 8.654 8.416 8.279 8.306 7.899 9.341 10.563
50000 ocorrências, 20 consultas: mediana 9.41 ms, máximo 11.65 ms
```

**Repetições e variação de tempo**

Antes do vínculo por tentativa, a [primeira revisão](https://github.com/RafaelMKn/Sift/pull/404#issuecomment-8082328466) mediu 9,30 ms de mediana e 13,39 ms de máximo. Com o vínculo, a [segunda revisão](https://github.com/RafaelMKn/Sift/pull/404#issuecomment-8083216029) acertou as 20 consultas, mas oito ultrapassaram 50 ms. A mediana foi 25,15 ms e o máximo foi 129,00 ms. Essas rodadas não mediram CPU por consulta. Os dois ensaios do vínculo com máximos de 11,65 e 129,00 ms começaram com a mesma carga de um minuto (0,76) e sem espera na fila. Esses dados não explicam a diferença.

Após normalizar os IDs, a consulta, a massa e o plano acima permaneceram iguais. A rodada de 26/12/2026 às 03:15 UTC usou SQLite temporário e prioridade baixa, sem espera. A consulta mais lenta levou 21,103 ms e consumiu 20,606 ms de CPU. O tempo de CPU do processo inclui a instrumentação em torno do intervalo medido. O limite vale para o tempo decorrido de cada consulta. O ensaio agora registra a rodada inteira e termina com saída 1 se qualquer consulta ultrapassar 50 ms.

```text
Python 3.12.3, SQLite 3.45.1, CPUs: 2
Carga antes das consultas (1, 5, 15 min): 1.26 0.94 0.78
50000 ocorrências, 20/20 consultas com cinco páginas na ordem esperada
Decorrido (ms): 13.577 10.074 12.042 12.300 11.944 18.810 21.103 12.517 10.983 10.426 11.325 15.461 11.651 11.339 12.512 12.969 12.134 12.199 10.453 10.344
Mediana 12.088 ms, máximo 21.103 ms
CPU do processo (ms): 13.513 9.989 11.408 12.100 11.833 18.558 20.606 12.407 10.866 10.008 11.238 14.223 11.569 11.266 12.350 12.965 12.144 12.208 10.461 10.353
Mediana 11.966 ms, máximo 20.606 ms
0/20 acima de 50 ms de tempo decorrido
```

## Medição

Uma leitura custa 1 ação e os bytes que o transporte leu nela, com o robots.txt e as respostas de erro. A reserva é o teto de bytes do site. O tempo não é cobrado: a dimensão `ms` fica em zero e o monitor a mostra como `null`.

O transporte confere o teto depois de receber cada pedaço do corpo, então pode ler um pedaço a mais. Esse excesso não é cobrado: gasto acima da reserva viraria violação e fecharia o orçamento da prospecção inteira ([orquestração](orquestracao.md)).

## Objetivo

A investigação procura um campo, o `cnpj`, e não tem gates: os [oito gates](qualificacao.md) são decididos depois, sobre o que foi gravado. `CnpjConfirmadoNoSite` dá o campo por conhecido assim:

| Candidato | Atinge a meta | Não atinge |
| --- | --- | --- |
| Com CNPJ | Um domínio informado declara esse CNPJ | O site declara outro CNPJ ou nenhum |
| Sem CNPJ | Os domínios informados, juntos, declaram exatamente um CNPJ válido | Declaram nenhum ou mais de um |

Um CNPJ diferente não reprova o candidato; a execução termina com a meta não atingida. O que outro domínio declara não conta. CNPJ do candidato com dígito verificador errado é recusado na montagem, em vez de tratado como ausente.

## Limites sugeridos

[`limites_investigacao.json`](../../src/raio_x/execucao/limites_investigacao.json) traz os números como hipótese, sem medição ([ADR 0009](../adr/0009-escopo-de-produto-do-beta.md)). O arquivo tem `versao`, e a leitura recusa campo ausente, desconhecido, repetido ou fora da faixa.

| Limite | Valor |
| --- | --- |
| Ações por candidato | 8 |
| Páginas por site | 5 |
| Bytes por site | 10 MiB |
| Tokens por candidato, com provedor que tem teto de saída | 400.000 |
| Tokens por candidato, sem esse provedor | 0 |

`sugestao(candidatos, ia_com_teto_de_saida=...)` multiplica os valores pelo número de candidatos e conta um site por candidato. A pessoa pode reduzir a sugestão. O arquivo aceita até cinco páginas por site e até o limite padrão de 50 MiB do transporte. As quantidades por empresa devem caber no inteiro do banco mesmo com 10.000 selecionados. `OrcamentoDaInvestigacao` recusa zero ação ou zero byte, porque os limites não mudam depois de confirmados.

## Porta e erros

As recusas de prospecção usam `detail.codigo` e `detail.mensagem`. Prospecção ausente ou de outro Workspace devolve 404, conflito de seleção, limites ou início devolve 409, entrada inválida devolve 422 e ligação ausente devolve 503.

`PortaInvestigacao` tem `consultar`, `iniciar`, `atualizar`, `informar_sites`, `listar`, `ler`, `pausar`, `cancelar`, `retomar`, `proxima`, `executar` e `a_ler` (quantas confirmadas há para ler). `consultar` devolve também `leitura_ativa`, que diz à tela se confirmar inicia a leitura. O Workspace é o do serviço; nenhuma operação o recebe.

| `codigo` | Quando |
| --- | --- |
| `prospeccao_nao_selecionada` | A prospecção ainda não tem candidatos escolhidos |
| `orcamento_ja_confirmado` | Os limites pedidos são outros que os já confirmados |
| `orcamento_invalido` | Um limite falta, não é inteiro ou está fora da faixa |
| `site_invalido` | Falta a empresa, há domínio inválido ou não são de 1 a 3 domínios |
| `candidato_nao_selecionado` | O site é de uma empresa que não foi escolhida |
| `investigacao_ja_iniciada` | O site foi informado depois de a execução sair de `na_fila` |
| `investigacao_inexistente` | 404 para origem ausente ou inacessível na seleção |
| `conflito_atualizacao` | 409 para origem em curso, sem sementes válidas, vínculo inconsistente ou divergência de limites durante uma atualização |
| `corpo_invalido` | 422 para formato inválido do pedido de atualização, inclusive campo extra |
| `investigacao_indisponivel` | A instalação não tem a investigação ligada |
| `contato_apagado` | 422 em `iniciar`, `informar_sites` e `atualizar`: a empresa tem exclusão de contato em vigor. Nada do pedido é gravado; `sift desfazer-exclusao` libera |

Cada parada tem um código do orquestrador e uma natureza, que a tela usa para explicar o fim:

| Natureza | Códigos |
| --- | --- |
| `fim_normal` | `meta_atingida`, `sem_pistas` |
| `limite` | `orcamento`, `limite_de_passos` |
| `precisa_de_acao` | `site_nao_respondeu`, `fonte_indisponivel`, `nome_nao_resolvido`, `reserva_expirada`, `lease_expirado` |
| `pedido` | `pausada`, `cancelada` |
| `erro` | `erro` |
| `desconhecida` | Qualquer outro |

## Privacidade

Nenhum evento, log, erro ou `repr` destes módulos traz domínio, URL, CNPJ ou nome. A falha da leitura vira `ResultadoInvalido` com mensagem fixa, sem a exceção original, e o log `leitura_do_site_falhou` leva só o tipo dela. As mensagens dos erros da investigação são da classe e não aceitam valor. O domínio e a URL ficam no banco do Workspace, na ocorrência; o conteúdo, no Snapshot.

## Limitações

- O charset declarado só em `<meta charset>` não é usado: vale o do cabeçalho ou UTF-8, a mesma regra do conector de site. O trecho e o Snapshot continuam coerentes entre si.
- Uma falha ao gravar conta no orquestrador como falha da fonte e entra na contagem do disjuntor dela.
- A primeira leitura de um site real é prova manual ([#57](https://github.com/RafaelMKn/Sift/issues/57)): nenhum teste abre rede externa.

## Tempo da leitura (#471)

A meta, a listagem de investigações e a lista de acionáveis leem em lote e não seguram quem grava. O número de consultas ao banco da operação não cresce com o número de alvos. Quando a página não traz todos, a listagem lê um segundo lote, o da meta: são mais consultas, mas sempre o mesmo número. A listagem também lê em lote o grafo das investigações da página, até 100 mil nós e 100 mil ligações; acima disso, o grafo é lido investigação por investigação, com mais consultas, e a que sozinha passar desse teto é recusada ([limite do grafo](grafo-de-pistas.md#uso)). Dentro de uma leitura, a situação de cada alvo, cada Claim e o ranking de cada oferta são conferidos uma vez só. Há uma exceção de custo fora desse banco: quando o site não mostra o CNPJ, a listagem abre a página salva de cada um para oferecer a confirmação.

Tempos medidos em 27/12/2026 numa máquina de 2 núcleos, sobre a `main` em `18721a5`, com carga média entre 1,3 e 3,0 e todos os sites sintéticos lidos. Com CNPJ no site, todos os alvos são acionáveis; sem CNPJ, nenhum é. A medição confere esse número em cada leitura. Comando (troque 100 por 1000; `SIFT_MEDIR_SEM_CNPJ=1` mede sites sem CNPJ):

```bash
SIFT_MEDIR_ALVOS=100 uv run pytest -n0 -s tests/investigacao/test_issue_471_medicao.py
```

Em segundos. CPU é o menor tempo de processador de três chamadas seguidas; ao lado vai o relógio das três. O teto é de tempo de CPU, porque o relógio sobe quando outro processo disputa a máquina.

| Leitura | Tamanho | Acionáveis na resposta | CPU | Relógio das três | Sem CNPJ (0 acionáveis): CPU (relógio) |
| --- | --- | --- | --- | --- | --- |
| Meta | 100 alvos | 100 | 0,65 | 0,92 / 0,73 / 0,65 | 0,44 (0,62 / 0,45 / 0,44) |
| Meta | 1000 alvos | 1000 | 10,26 | 12,43 / 12,94 / 11,04 | 6,40 (7,21 / 6,41 / 6,45) |
| Listagem, página de 50 (a da tela) | 100 alvos | 50 | 0,72 | 0,87 / 0,72 / 0,89 | 0,48 (0,49 / 0,66 / 0,48) |
| Listagem, página de 50 (a da tela) | 1000 alvos | 50 | 9,53 | 10,50 / 10,03 / 9,70 | 6,47 (6,51 / 6,91 / 6,61) |
| Listagem, página de 1000 | 100 alvos | 100 | 0,77 | 0,77 / 0,91 / 0,77 | 0,54 (0,55 / 0,73 / 0,54) |
| Listagem, página de 1000 | 1000 alvos | 1000 | 10,49 | 10,78 / 12,87 / 12,27 | 7,67 (7,70 / 11,69 / 8,97) |
| Lista de acionáveis | 100 Leads | 100 | 0,98 | 1,41 / 1,70 / 0,98 | 0,40 (0,42 / 0,42 / 0,42) |
| Lista de acionáveis | 500 Leads | 500 | 3,91 | 5,14 / 5,00 / 4,67 | 2,19 (2,50 / 2,20 / 2,45) |
| Dossiê de uma empresa | 100 alvos | — | 0,07 | 0,08 / 0,07 / 0,08 | 0,07 (0,09 / 0,08 / 0,08) |
| Dossiê de uma empresa | 1000 alvos | — | 0,34 | 0,38 / 0,61 / 0,37 | 0,34 (0,37 / 0,37 / 0,35) |

- O teto de 2 segundos vale para 100 alvos. Com os 100 acionáveis, a meta ficou em 0,65 s de CPU e a listagem em até 0,77 s.
- Com 1000 alvos a meta e a listagem passam de 2 segundos, e a lista de acionáveis também, com 500 Leads (o máximo por pedido). Levar 1000 alvos a 2 segundos é a [#500](https://github.com/RafaelMKn/Sift/issues/500), depois do Beta.
- O dossiê ainda lê as observações de endereço do Workspace a cada pedido. As medidas com 1000 alvos foram feitas com 3000 observações.

## Testes

Ficam em `tests/investigacao/`, com dados sintéticos, SQLite temporário e um `httpx.MockTransport`; nada abre rede nem chama IA. `test_captura_paginas.py` compara o resultado com o de `ConectorSite` em cada situação de site, e `test_investigacao_fluxo.py` roda o leitor no orquestrador durável.

`test_ler_sites.py` cobre a chave que liga a leitura e, pela ligação de `cli`, as proteções do transporte real contra um servidor local: só o socket e o DNS são trocados, e uma conexão externa reprova o teste.

Os testes de serviço e da API estão em `test_investigacao_servico.py` e `test_investigacao_web.py`. Eles cobrem a disputa entre processos, a queda após captura e o contrato HTTP da tela.
