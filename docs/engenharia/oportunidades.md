# Oportunidade e briefing (#292, #315)

Partes 1 e 3 da #44, em [`raio_x.oportunidades`](../../src/raio_x/oportunidades/__init__.py). As regras são domínio puro: sem IA, banco, rede, relógio, rota ou tela, com datas e identificadores por parâmetro. A gravação fica em `servico.py`, atrás de uma porta ([seção abaixo](#gravação-e-leitura-315)). Os termos estão no [glossário](../../CONTEXT.md). Não há função de envio de mensagem.

## Entrada

`EntradaDaAnalise` reúne um `workspace_id`, um alvo, uma `OfertaAnalisada`, o `FitDaOferta` e as `SituacaoDoClaim` do alvo ([evidências](evidencias.md)). Quem chama escolhe os Claims pertinentes à oferta.

O `FitDaOferta` traz o estado, a nota e o resultado de cada critério da oferta (`ResultadoDoCriterio`: texto de até 2000 caracteres, situação `atende`, `nao_atende` ou `sem_informacao` e, nas duas primeiras, uma evidência do próprio Fit; `sem_informacao` não aponta nenhuma):

| Estado do Fit | Nota | Critérios |
| --- | --- | --- |
| `pontuado` | inteiro de 0 a 10 | de 1 a 10, e a nota é a de `nota_do_fit`; ou nenhum, e só as notas 1, 3, 7 e 10, como nas análises anteriores aos critérios e nas que a IA faz hoje |
| `proibido` | 0 | nenhum |
| `sem_dados` | nula | nenhum, ou todos `sem_informacao` |
| `revisao` | nula | nenhum |

[`raio_x.nota_do_fit`](../../src/raio_x/nota_do_fit.py) calcula `10 × atendidos ÷ total`, em número inteiro, com meio ponto para cima. O critério `sem_informacao` não soma, mas conta no total; se todos estão sem informação, não há nota. A nota 0 não quer dizer proibido: quem diz é o estado.

Registro de outro Workspace, alvo ou oferta recusa a entrada inteira. A recusa é `OportunidadeRecusada`, com um `CodigoDeRecusa` e uma mensagem fixa que não repete o valor recebido.

## Sinal e lacuna

Só o Claim de natureza `fato` e estado `observado` é sinal. Os demais estados e naturezas viram lacuna, com o motivo e sem o valor. Um Claim `observado` também vira lacuna quando outro Claim do mesmo campo está `conflitante`.

Lacuna não afirma ausência: um Claim `desconhecido` não vira fato nem "não tem". A ausência só é fato quando há um Claim observado cujo valor a afirma.

## Estado da oportunidade

`Proposicao` traz a hipótese, a pergunta, as condições e as contraindicações. Vazia, é o caso sem IA.

| Estado | Quando | Motivos |
| --- | --- | --- |
| `contraindicada` | contraindicação sustentada ou Fit `proibido`; vence as outras | `contraindicacao_sustentada`, `fit_proibido` |
| `pendente` | falta Fit, sinal, hipótese ou pergunta | `fit_nulo`, `sem_sinal`, `sem_hipotese`, `sem_pergunta` |
| `fundamentada` | o resto | `completa` |

`motivos` lista todos os que valem, na ordem da tabela. A contraindicação é sustentada quando ao menos um Claim citado por ela é sinal; esse Claim passa a contar contra a oferta, não a favor. Sem Claim que sustente, a proposta não entra na oportunidade, e os Claims citados aparecem nas lacunas. A descrição de uma contraindicação e as condições são texto da proposta, não fatos.

## Briefing

`montar_briefing` recebe uma oportunidade e exatamente as situações dos Claims que ela cita. Claim a mais, a menos ou alterado (campo, valor vigente, evidências, estado ou natureza) é recusado.

- **Fatos:** o texto é derivado do campo e do valor vigente do Claim; `contraindica` marca os que pesam contra a oferta.
- **Hipóteses:** saem com o prefixo `Hipótese:`.
- **Perguntas:** a pergunta de validação.

## Edição e histórico

`editar_briefing` acrescenta uma versão ao `HistoricoDoBriefing` com autor, motivo, data e o texto da pessoa. As versões anteriores, os fatos, as hipóteses, as perguntas e as citações não mudam. A data não pode ser anterior à da última versão.

## Reanálise sem coleta

`chave_de_entrada` é o SHA-256 da oferta, do Fit, dos Claims (valor original e vigente, natureza, estado e evidências) e de `VERSAO_REGRAS`. A ordem dos Claims e das evidências não conta. `oportunidade_vencida` compara a chave guardada com a da entrada atual. A `SituacaoDoClaim` não traz o número da revisão, então a versão do Claim entra pelo valor vigente. A proposição não entra na chave, porque é resultado da análise.

## Hipótese e pergunta por IA (#314)

[`raio_x.proposicao_ia`](../../src/raio_x/proposicao_ia.py) fica fora do domínio `oportunidades` e devolve a `Proposicao` que `montar_oportunidade` recebe. O provedor é injetado (`executar`, com a assinatura de `executar_estruturado`). Nos testes a IA é simulada; a rodada com IA real é prova manual, e o custo não foi medido.

### Consulta

- Vão ao contexto a oferta (nome, categoria, descrição e critérios) e os Claims que são sinal, com ids curtos (`c1`, `c2`). Workspace, alvo, ids reais, evidências e Fit não vão.
- Os dados entram num bloco delimitado, com os sinais de menor e maior escapados. O [prompt](../../src/raio_x/prompts/proposicao_oportunidade.md) manda tratá-los como dado.
- O esquema é fixo (`RespostaDaProposicao`): hipótese e pergunta (ou nulas), até 5 condições e até 3 contraindicações, cada uma com texto de até 600 caracteres e ao menos um id citado.

A `Proposicao` não guarda as citações de hipótese, pergunta e condições; o resultado traz os Claims citados em `claim_ids`.

### Limites

Quem chama informa `limite_de_tokens`, `tentativas` e `prazo` (segundos). O limite e o prazo valem para a soma das tentativas. Antes de cada uma, o adaptador reserva um token por byte do prompt, da mensagem e do esquema da resposta, mais 1000 de folga e 16000 de saída, que é o `max_tokens` que `provedores_ia` envia à Anthropic. O esquema que o provedor recebe é um pouco maior que o contado; a folga cobre a diferença. O consumo real não foi medido. Sem saldo para a reserva, não há chamada.

Só a API da Anthropic recebe teto de saída. Com outro provedor não há chamada, e o código é `provedor_sem_teto` ([decisão na #314](https://github.com/RafaelMKn/Sift/issues/314#issuecomment-7995872032)). O teto para os outros provedores está na [#349](https://github.com/RafaelMKn/Sift/issues/349).

O prazo vai como `timeout` do provedor. Resposta que chega depois do prazo é descartada; o adaptador não interrompe uma chamada em andamento.

### Resultado

Entrada fora do contrato levanta `OportunidadeRecusada`, sem chamada; aqui `claims` precisa ser tupla. Fora do código `proposta`, a `Proposicao` sai vazia, e a oportunidade não fica `fundamentada`.

| Código | Quando | Nova tentativa |
| --- | --- | --- |
| `proposta` | resposta aceita | não |
| `sem_sinal` | nenhum Claim é sinal; sem chamada | não |
| `sem_proposta` | resposta válida e vazia | não |
| `provedor_sem_teto` | provedor sem teto de saída; sem chamada | não |
| `limite_de_tokens` | o limite não cobre uma tentativa; sem chamada | não |
| `prazo_esgotado` | o prazo acabou | não |
| `falha_do_provedor` | exceção do provedor, inclusive recusa e saída fora do esquema | sim |
| `resposta_invalida` | o executor devolveu outro tipo ou uma instância que não passa no esquema | sim |
| `citacao_fora_da_entrada` | citou id que não está na consulta; recusa a proposta inteira | sim |
| `texto_recusado` | texto em branco ou recusado pelo filtro abaixo | sim |

O filtro vale para todo texto da resposta. Ele recusa:

- caractere de controle, de formato (inclui direção de texto e largura zero) ou de uso privado, e quebra de linha;
- marca HTML, referência de caractere reconhecida por `html.unescape` (inclusive sem terminador) e sequências com formato de entidade terminada em ponto e vírgula;
- link do Markdown direto ou por referência, definição de referência e barra dupla;
- esquema de URI seguido de dois-pontos e conteúdo sem espaço (mesmo sem barras), `www.` e nome seguido de ponto e de um sufixo da lista pública de domínios, inclusive em e-mail ou com `_` ou hífen em volta;
- promessa de resultado.

A checagem usa também a forma normalizada (NFKC) e conserva o texto original na aprovação. O filtro pode recusar até um rótulo colado ao valor, como `canal:loja`. A data curta `data:10/12` passa quando termina a frase ou vem antes de espaço, inclusive com ponto, exclamação ou interrogação. Cada nova tentativa depois de uma recusa exige outra reserva inteira.

Acento, aspas, travessão, valor em reais e emoji simples passam. Emoji composto com caractere de largura zero e marca ou abreviação igual a um domínio (`ASP.NET`, `M.Sc.`) são recusados. Telefone, endereço IP sem esquema e fórmula de planilha escritos como texto passam. O filtro não substitui o escape na tela e na exportação.

A recusa de promessa é uma lista curta (formas de "garantir", "com certeza" e "100%") e não cobre toda forma de prometer. O sistema exige citação, mas não confere se o Claim citado sustenta o sentido da frase: isso depende do prompt e da revisão da pessoa.

## Gravação e leitura (#315)

`ServicoOportunidades` grava pela porta `ArmazenamentoOportunidades`. O adaptador é `raio_x.db.sqlite_oportunidades` (`ArmazenamentoSqlite.oportunidades`), com as migrações `0012` e `0022`. O adaptador só conhece linhas; o domínio não importa `db`.

`registrar_analise` recebe a entrada, e não uma oportunidade pronta: monta pelas regras e grava tudo numa transação.

| Parte | O que guarda |
| --- | --- |
| Análise | alvo, oferta, `oferta_sha256`, `chave_de_entrada`, `chave_da_ia`, estado, motivos, versão das regras |
| Fit | estado, nota, `chave_do_fit`, código do resultado, ids das evidências e cada critério (posição, texto, situação e evidência) |
| Proposição | código do resultado, hipótese, pergunta, condições, contraindicações sustentadas, ids dos Claims citados |
| Claim | id, papel (`sinal`, `contraindicacao` ou `lacuna`), marca ou motivo da lacuna, ids das evidências |
| Edição do briefing | versão, autor, motivo, texto da pessoa, data |

- **Uma linha por entrada e IA.** A chave é Workspace, alvo, oferta, `chave_de_entrada` e `chave_da_ia` (`sem_ia` ou um SHA-256). Repetir a mesma análise devolve a gravada, com `criada` falso. Sem IA e depois com IA são duas linhas.
- **A chave da IA é só de quem recebeu resposta.** Os códigos `proposta` e `sem_proposta` usam o SHA-256. Todos os outros (falha, prazo, resposta recusada, IA não configurada) usam `sem_ia`, com a proposição vazia. A gravação é uma só, depois da chamada. O código em `sem_ia` é o primeiro motivo, não o atual.
- **`sem_ia` não passa à frente da IA.** Se a entrada já tem análise com IA, nada novo é gravado, e a última com IA dessa entrada fica vigente.
- **Origem do Fit.** Tanto `registrar_analise` quanto `buscar_resposta(entrada, chave_da_ia, fit=registro)` exigem o mesmo tipo de registro, `RegistroDoFit`. A chave da entrada inclui estado, nota, chave do cálculo, código do Fit, o conjunto de `evidence_ids` e, quando há, os critérios. Reordenar ou repetir ids conserva a análise. Um cálculo diferente gera outra análise mesmo com nota igual.
- **Resposta que já existe.** A busca devolve uma `AnaliseGravada` da mesma entrada e IA ou `None`. Para pôr a resposta de volta em vigor, informe a mesma origem do Fit, a mesma chave da IA e a `proposicao` lida. A busca não muda a vigência.
- **Comparação fora do serviço.** Para usar `oportunidade_vencida` com uma análise gravada, inclua o registro do cálculo atual em `EntradaDaAnalise.registro_do_fit`. Sem esse campo, as regras puras continuam usando só estado e nota para o Fit. Se a entrada já traz o registro e ele diverge de `fit`, o serviço recusa com `fit_invalido`.
- **Vigente.** É a última gravada para o alvo e a oferta, pela ordem de gravação, não pela data. Se uma entrada antiga volta a valer (o Fit vai de 7 a 3 e volta a 7), a análise dela volta a ser a vigente, sem duplicar. Repetir uma análise da entrada que já está em vigor não troca a vigente, salvo se a vigente for a sem IA e a repetida tiver IA.
- **Só de acréscimo.** O banco recusa alterar, apagar, substituir e acrescentar partes a uma análise fechada, também por SQL direto. Uma falha não deixa análise pela metade, nem dentro de uma transação maior. A versão 1 do briefing é montada da análise e não é gravada; a primeira edição é a 2.
- **Nota do Fit exige evidência.** Quem grava informa os `evidence_ids` que sustentam a nota, inclusive a nota 0 (`proibido`). Fit sem nota pode vir sem evidência. É a mesma regra da trava 4 de `raio_x.analise`.
- **Claims conferidos.** Cada Claim da entrada é relido do banco com o mesmo `prazo` de frescor. Se o valor, o estado ou as evidências não forem os gravados, a análise é recusada.
- **Valores dos Claims.** Os fatos usam o id e a marca (SHA-256 do campo e do valor). Antes de gravar, o serviço compara hipótese, pergunta, condições e descrições de contraindicações com o valor original e todas as correções de cada Claim da entrada, mesmo sem citação. A comparação uniformiza caixa, acentos, espaços e pontuação. Para uma palavra isolada, exige limites de palavra. Também confere os oito últimos dígitos de sequências numéricas longas e a grafia do e-mail sem distinguir maiúsculas. Essa comparação não identifica paráfrases.
- **Proposta recusada.** A cópia faz a gravação inteira falhar com `contato_no_texto`. Quem chama registra a recusa com a proposição vazia, código `texto_recusado` e chave `sem_ia`. Uma resposta válida pode vir depois.
- **Edição humana.** O texto da pessoa é guardado como veio. Antes de aceitar texto real no dossiê, a integração precisa demonstrar a eliminação por registro e impedir que a restauração de um backup reintroduza o conteúdo.
- **Claim corrigido depois.** A leitura procura no histórico do Claim o valor que tem aquela marca. O fato sai com o valor da época e `corrigido_depois`, e o texto dele diz isso. Marca fora do histórico é recusada.
- **Leitura conferida.** `conteudo_sha256` cobre a análise inteira, e o estado e os motivos são refeitos pelas regras da mesma versão. Linha que não confere é recusada. A impressão acusa corrupção e edição manual; quem recalcula a impressão e respeita as regras não é detectado.

`ofertas_mudadas` compara `oferta_sha256` das análises vigentes com as ofertas recebidas. Claim vencido ou corrigido não conta. Oferta que não veio na lista não é comparada.

Recusas próprias da gravação (`GravacaoRecusada`), sempre com mensagem fixa, sem o valor:

| `CodigoDaGravacao` | Quando |
| --- | --- |
| `codigo_invalido` | código do resultado fora da forma: minúsculas, números e sublinhado, até 60 caracteres |
| `chave_invalida` | chave do Fit ou da IA que não é SHA-256 |
| `claim_difere_do_gravado` | Claim recebido diferente do banco |
| `citacao_fora_da_entrada` | proposição cita Claim que não está na entrada |
| `fit_sem_evidencia` | Fit com nota e nenhum `evidence_id` |
| `contato_no_texto` | proposição repete um valor do histórico de um Claim da entrada |
| `proposta_sem_ia` | proposição com texto ou citação gravada com a chave `sem_ia` |
| `codigo_difere_da_chave` | chave da IA com código de falha, ou `sem_ia` com `proposta` ou `sem_proposta` |
| `marca_fora_do_historico` | marca gravada que não está no histórico do Claim |
| `linha_adulterada` | análise ou edição que não confere |

O banco confere só a forma do código. Um código novo não pede migração.

**Limites.** A ordem de vigência não entra na impressão: quem tira os gatilhos e mexe no arquivo pode trocar qual análise é a vigente, mas não o conteúdo dela. A oferta não tem chave estrangeira, porque o Portfólio fica em arquivo e não preenche a tabela `oferta`; o serviço confere a forma e o Workspace. Contraindicação sem Claim que a sustente não é gravada, e os Claims dela aparecem como lacuna ou citados. Alvo, Claim e Evidence de outro Workspace são recusados por chave estrangeira e por gatilho.

## Próximas partes da #44

- Ligação ao pipeline e reanálise quando o Portfólio muda.
