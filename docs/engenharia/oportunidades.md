# Oportunidade e briefing (#292)

Parte 1 da #44. Domínio puro em [`raio_x.oportunidades`](../../src/raio_x/oportunidades/__init__.py): sem IA, banco, rede, relógio, rota ou tela. Datas e identificadores entram por parâmetro. Os termos estão no [glossário](../../CONTEXT.md). Não há função de envio de mensagem.

## Entrada

`EntradaDaAnalise` reúne um `workspace_id`, um alvo, uma `OfertaAnalisada`, o `FitDaOferta` e as `SituacaoDoClaim` do alvo ([evidências](evidencias.md)). Quem chama escolhe os Claims pertinentes à oferta. O Fit usa a escala e os estados de `raio_x.analise.Fit`:

| Estado do Fit | Nota |
| --- | --- |
| `pontuado` | 1, 3, 7 ou 10 |
| `proibido` | 0 |
| `revisao`, `sem_dados` | nula |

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

## Próximas partes da #44

- Gravação com histórico.
- Ligação ao pipeline e reanálise quando o Portfólio muda.
