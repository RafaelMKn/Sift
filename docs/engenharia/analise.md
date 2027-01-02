# Da investigação à oportunidade

A parte B da [#326](https://github.com/RafaelMKn/Sift/issues/326) recebe uma investigação concluída. O módulo [analise_modelo](../../src/raio_x/execucao/analise_modelo.py) define a leitura pública. [Passos](../../src/raio_x/execucao/analise_passos.py) reúne as seis operações da [#374](https://github.com/RafaelMKn/Sift/issues/374). A [#414](https://github.com/RafaelMKn/Sift/issues/414) (parte C1) acrescenta o [serviço durável](../../src/raio_x/execucao/analise.py), que agenda os itens, grava e liga a leitura à API.

## Execução durável

O executor das investigações conduz também as análises: sem investigação na fila, `proxima()` devolve a análise aberta mais antiga ou a investigação de prospecção `concluida` que ainda não tem análise, inclusive a [atualização de um candidato](investigacao.md#análise-depois-da-atualização). A análise é uma execução própria da mesma prospecção. Cada passo é um WorkItem, com duas tentativas, lease e posse; o próximo item nasce na transação que conclui o anterior. Repetir não grava de novo. Como o consumidor é o mesmo das investigações, a análise só anda quando há transporte ligado.

Sem tabela nem migração novas: os itens, o checkpoint e o orçamento da prospecção guardam tudo. Falha em `preparar_analise` ou `montar_oportunidade` encerra a análise em `falhou`; os passos já concluídos ficam. Com alvo ambíguo, a análise conclui depois de preparar, sem oportunidade. Sem catálogo utilizável, o passo do cadastro falha e a análise segue sem cadastro. Página indisponível aparece no passo com o código do conteúdo; em `conteudo_vencido`, a análise termina em `falhou` sem nova tentativa, e a releitura do site fica fora deste fluxo.

A leitura sai no campo `analise` do bloco da investigação (`GET /api/tarefas/{id}` e a lista de investigações), nulo enquanto não houver análise. O formato está no [OpenAPI](../api/openapi.json) e só traz estados e códigos fixos.

**Tokens.** Antes de chamar a IA, a reserva é gravada e o valor fica no checkpoint do item, confirmado fora da chamada. Depois de uma queda ou falha, o valor em voo é cobrado antes da nova tentativa; se a falha encerra a análise, como o conteúdo que vence depois da resposta, a cobrança sai antes do encerramento e o código da falha fica. Sem saldo, a IA não é chamada. A análise não entra no rodízio entre execuções. Só o provedor Anthropic é usado, porque só ele tem teto de tokens aqui.

**Páginas reaproveitadas.** Quando a investigação [reaproveitou uma leitura](investigacao.md), ela não vincula Snapshots. A análise os busca pela mesma consulta do reuso e só aceita o conjunto da data que o evento `leitura_do_site` gravou. `Origem.reaproveitados` lista esses IDs, que passam a conferência de origem.

## Reanálise quando o Portfólio muda

`POST /api/prospeccoes/{prospecting_run_id}/reanalise` recebe `{"confirmacao_orcamento": {"tokens": N}}`. Entram as oportunidades vigentes, dos alvos já analisados nesta prospecção, cuja oferta ativa mudou ou cuja análise parou por `sem_orcamento_de_tokens` ou `falha_do_provedor`. Claim que venceu ou mudou, oferta nova, oferta arquivada e pendência por falta de evidência não contam.

- Cada alvo ganha uma execução própria, só com as ofertas mudadas. A execução não relê fonte: usa as páginas e os Claims da última análise encerrada do alvo que chegou à cobertura, sem rede. A que falhou antes de registrar os Claims não serve de origem.
- A lista de ofertas é congelada no primeiro passo, que segue para cobertura, Fit e oportunidade.
- Os tokens saem do orçamento `reanalise:<id do pedido>`, com o limite confirmado no corpo, dividido entre as execuções do pedido. O orçamento da prospecção não muda.
- A resposta traz `criada` e `execucoes` (`investigation_run_id`, `estado`, `ofertas`): 201 quando o pedido criou alguma, 200 quando não. Repetir devolve as que ainda estão abertas; a lista vazia indica que não há nada a refazer. Pedidos simultâneos são serializados pela transação de escrita.
- Evidência vencida ou de fonte restrita não sustenta o Fit: a oportunidade é regravada sem ele, sem consultar a IA.
- Sem saldo, a oportunidade é gravada com a oferta nova e `sem_orcamento_de_tokens`, como na primeira análise; um novo pedido a refaz, com o saldo dele. O mesmo vale para `falha_do_provedor`. O que já concluiu (o Fit gravado e as outras ofertas) não é pedido nem cobrado de novo, e depois do sucesso o pedido repetido não a lista.
- Prospecção inexistente ou de outro Workspace responde o mesmo 404.

A análise e a reanálise não são tarefas: `/api/tarefas/{id}`, `/itens` e `/eventos` respondem 404 para o id `ana-`. Como no restante da fila, as execuções só andam com o transporte ligado.

## Retomada

`id_da_analise` usa o prefixo `ana-` e o SHA-256 da lista JSON com o literal `analise`, o Workspace e a investigação. Cada operação recebe as dependências no construtor de `Passos`. A porta `Armazenamento` entrega o candidato aprovado, os IDs de todos os Snapshots da investigação com a página inicial primeiro, as ofertas ativas e o tipo de negócio, quando conhecido.

Um item concluído tem uma chave por Workspace, análise, passo e escopo. Repeti-lo devolve o resultado anterior. A transação da porta inclui as gravações dos serviços e a conclusão do item. Uma exceção desfaz o lote e devolve `falhou` com o nome do passo seguido de `_falhou`. A falha não ocupa a chave de conclusão. O executor pode repetir o item e, esgotadas as tentativas, segue a coluna final.

| Passo | Escopo e resultado | Após falha |
| --- | --- | --- |
| `preparar_analise` | Investigação. Congela os IDs e as ofertas e resolve o [alvo](alvo-e-cadastro.md). Com alvo ambíguo, a sequência termina sem oportunidade. | Encerra com falha |
| `registrar_cadastro` | SHA-256 do CNPJ da unidade. Sem CNPJ, pula o cadastro. | Cadastro desconhecido |
| `registrar_claims` | Um Snapshot. Registra os Claims permitidos para o alvo. | Segue sem a página |
| `avaliar_cobertura` | Versão da [rubrica](rubricas.md). Sem tipo de negócio, fica sem avaliação. | Segue sem resumo |
| `avaliar_fit` | Hash da lista ordenada de IDs das ofertas. Reutiliza cálculos pela chave do Fit. | Segue com nota nula |
| `montar_oportunidade` | Uma oferta. Reúne proposta, [oportunidade e briefing](oportunidades.md). | Encerra com falha |

`Item.conteudo` é interno. A leitura `Analise.como_dict()` expõe o ID da análise em `investigation_run_id`, estado, situações do alvo e do site, passos e ofertas. Mantenha os valores do site, nomes e identificadores fiscais fora dos diagnósticos.

## Atribuição por site

Antes de gravar uma página, o passo confere a investigação, a origem e o conteúdo, e percorre todas as páginas do mesmo recurso de domínio. A [matriz de identidade](evidencias.md) usa o CNPJ completo. Endereço não resolve a unidade. Sem CNPJ no site, a página pode sustentar Claims, mas não confirma a identidade. Com várias unidades, o passo separa o CNPJ do alvo e os campos institucionais. Para atribuir um contato, o contexto bruto em memória precisa ter menos de 160 caracteres e citar apenas a unidade. Por isso, num site com várias unidades, quase todo contato fica sem alvo e o gate de contato continua desconhecido. A Evidence do contato guarda o recorte conferido por `claims_site`. A observação continua sem alvo.

Uma leitura incompleta em qualquer página retém os contatos do site, inclusive com aparente confirmação. Uma coleção com item inválido falha antes de gravar. Em divergência, a página não gera Claims. Com CNPJ do alvo, `outro_cnpj` significa “O site mostra outro CNPJ.” Sem CNPJ do alvo, `cnpj_sem_vinculo` significa “O site mostra um CNPJ que não foi possível ligar a esta empresa.”

## Evidência e orçamento

O Fit usa a página inicial, depois da verificação de conteúdo, e até quatro outras páginas do mesmo site ([#587](https://github.com/RafaelMKn/Sift/issues/587)). Página de erro na inicial não gera consulta. Cada página extra chega cortada em 30.000 bytes e entra, na ordem da coleta, só se couber no teto de texto, antes e depois da limpeza. A extra que falha na leitura, é de fonte restrita, venceu ou é página de erro fica de fora, sem derrubar a análise. O teto de texto (60.000 bytes), o de critérios somados (120) e o de ofertas ativas (30) estão em [`limites_analise.json`](../../src/raio_x/limites_analise.json). Acima dos dois últimos, não há consulta nem reserva, e cada oferta sai sem nota com `criterios_demais`.

A IA responde critério por critério; a nota é calculada pelo código. Um critério só conta com trecho literal, inteiro em uma única página e que a limpeza não altera. A máscara de CPF e a remoção de contatos e documentos numéricos também se aplicam ao texto livre. Os Claims de telefone, e-mail, perfil e CNPJ entram na entrada completa da oportunidade: o gravador recusa texto da IA que copie um desses valores. Pela regra de [oportunidades](oportunidades.md), o fato observado é sinal e aparece nos fatos do briefing montado; as tabelas da oportunidade guardam a referência ao Claim, não o valor; o valor do contato continua na observação, no Claim e na Evidence. A chave do Fit e a proposta não recebem esses Claims: a IA vê apenas os demais sinais citáveis, com referências locais. Só com contatos, nenhuma proposta é pedida. A atividade principal e o município podem ser sinais.

Em lotes com mais de uma oferta, o nome enviado começa pela posição no pedido. O serviço associa a resposta pelo nome normalizado e devolve os resultados na ordem das ofertas. A posição mantém separados nomes que ficam iguais depois da máscara.

A [política de frescor](frescor.md) rege os Claims por campo e fonte. Para o Fit, a análise aplica a regra de `evidencia_de_fit` da fonte `site` à captura de cada página usada. No limite a página ainda vale. Depois dele, a inicial vencida devolve nota nula sem referências, e a extra vencida não entra. A releitura e a montagem conferem a data de coleta de cada evidência citada sem alterar o cálculo histórico.

O cálculo distingue oferta e critérios, Claims e evidências, as páginas candidatas na ordem, os limites de texto, tipo de negócio, provedor, modelo e prompt. A nota depende de trecho verificado no texto enviado e no Snapshot da página dele, e cada evidência aponta o endereço dessa página. `RegistroDoFit` acompanha a montagem com `chave_do_fit`, `codigo` e `evidence_ids`, que o serviço durável grava. Sem trecho válido a nota fica nula e a lista de referências fica vazia. O Fit salvo no formato antigo, de uma análise retomada no meio, é refeito.

A porta `Tokens` reserva antes da consulta. Há uma consulta de Fit por empresa, com todas as ofertas. Cada uma das duas tentativas prevê os bytes do pedido com o esquema, margem de 1.000 e teto de 16.000. Para a proposição vale `reserva_por_tentativa`, com até duas tentativas em 120 segundos. Confirma-se o máximo das tentativas feitas e libera-se a reserva se nenhuma começou. A sugestão de tokens por empresa está em [limites sugeridos](investigacao.md#limites-sugeridos).

Só há consulta de proposição com Fit pontuado a partir da nota mínima em uso na qualificação e com sinal válido. Sem saldo, sem configuração ou sem teto de saída, a montagem conserva o código e não consulta o provedor. Em `texto_recusado`, a hipótese e a pergunta ficam vazias.

## Prova local

`uv run pytest -q --disable-socket tests/execucao/test_analise_modelo.py tests/execucao/test_analise_passos.py` usa armazenamento em memória, páginas sintéticas e IA simulada. `tests/investigacao/test_analise_*.py` roda a execução durável sobre SQLite, com site e IA simulados.
