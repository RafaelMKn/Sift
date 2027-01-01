# 0013 · Até 10 Critérios por oferta e Fit calculado por soma

Status: Proposta

Data: 01/01/2027.

A fonte deste registro é o contrato da [issue #583](https://github.com/RafaelMKn/Sift/issues/583), escrito por um agente de IA do time. O texto da issue não é do mantenedor. Este registro complementa o item 1 da Decisão da [ADR 0005](0005-portfolio-configuravel-e-design-atelie.md) e o limiar de Fit nas Pendências da [ADR 0009](0009-escopo-de-produto-do-beta.md), sem reescrever nenhuma das duas.

## Contexto

Hoje cada oferta do Portfólio tem dois textos fixos, `criterio_3` e `criterio_7`, que dizem o que o site precisa mostrar para a nota 3 e para a nota 7. A escala do Fit é 0, 1, 3, 7, 10 ou nula, e o cálculo usa a página inicial do site, como descreve a [análise](../engenharia/analise.md). A coleta do site já lê até 5 páginas, mas só a inicial vai para a evidência da análise ([leitura do site](../engenharia/site.md)).

A issue registra um pedido recebido em 01/01/2027: aceitar até 10 critérios por produto, todos contados na nota.

A issue separa o que está decidido do que falta confirmar:

| Situação | Pontos |
| --- | --- |
| Registrado como decidido | Soma com peso igual; até 5 páginas do site; critério sem resposta não soma e aparece ao lado da nota; a mudança entra antes do lançamento do Beta. |
| Falta confirmar | A nota mínima inicial 5 e a leitura geral das seções 1 a 8 do contrato, ou seja, o detalhamento desses pontos. |

Opções rejeitadas, conforme a issue, que não registra o motivo de cada uma:

| Opção rejeitada | O que a separa da proposta |
| --- | --- |
| Um critério para cada nota | Na proposta, a nota é a parcela dos critérios atendidos, e o critério não tem nota própria. |
| Manter as notas 3 e 7 com vários itens | Na proposta, os dois níveis deixam de existir e todos os itens entram numa só soma. |
| Critério com peso dobrado ou obrigatório | Na proposta, todos têm o mesmo peso e nenhum é obrigatório. |
| Tirar do total o critério sem resposta | Na proposta, o total conta todos os critérios da oferta. |
| Ler só a página inicial | Na proposta, o Fit lê até 5 páginas do mesmo site. |

## Decisão

Esta seção é uma **proposta**. As seções abaixo detalham os pontos registrados como decididos, e esse detalhamento ainda depende da confirmação. Nada aqui está implementado na data deste registro: cada parte do contrato tem a sua issue.

### 1. Como a nota sai

Cada oferta tem de 1 a 10 Critérios da oferta. Cada critério termina numa destas situações:

| Situação | Quando | Soma |
| --- | --- | --- |
| `atende` | um trecho literal do site comprova o critério | 1 |
| `nao_atende` | um trecho literal do site mostra o contrário | 0 |
| `sem_informacao` | as páginas lidas não respondem ou se contradizem | 0 |

A nota é `10 × atendidos ÷ total`, em número inteiro, com meio ponto para cima: `(20 * atendidos + total) // (2 * total)`. O total conta todos os critérios da oferta. A conta é do código, nunca da IA.

| Atende | Não atende | Sem informação | Estado | Nota |
| --- | --- | --- | --- | --- |
| 6 | 4 | 0 | `pontuado` | 6 |
| 4 | 0 | 4 | `pontuado` | 5 |
| 4 | 0 | 6 | `pontuado` | 4 |
| 0 | 3 | 7 | `pontuado` | 0 |
| 0 | 0 | 10 | `sem_dados` | nula |

- Com todos os critérios em `sem_informacao`, não há nota. A regra "valor desconhecido não vira zero" da ADR 0009 continua valendo.
- `proibido` continua com nota 0 e rótulo próprio, e `revisao` continua sem nota. Nos dois, a lista de resultados por critério fica vazia.
- Nota 0 deixa de significar só `proibido`: quem lê o resultado decide pelo `estado`.
- Toda nota continua exigindo Evidência literal.
- Com 1 critério, a nota possível é 0 ou 10. Com 2, é 0, 5 ou 10.

### 2. Páginas lidas

O Fit lê até 5 páginas do mesmo site, nesta ordem: inicial, sobre, serviços, contato e agendamento. A inicial entra sempre inteira. As outras entram inteiras, na ordem, enquanto a soma, contando a inicial, couber no teto de texto. A que não cabe é pulada e a próxima é tentada. Cada trecho guarda o endereço da página em que foi achado.

O teto fica em configuração. O valor de partida, 60.000 bytes, é uma hipótese a medir.

A função de análise recebe a chave opcional `paginas`, uma lista com a fonte e o texto de cada página. Sem ela, usa a fonte e o texto únicos, como hoje.

### 3. Banco, tela da empresa e nota mínima

- Uma tabela nova, `oportunidade_fit_criterio`, guarda uma linha por critério: posição de 1 a 10, texto, situação e evidência. A evidência é obrigatória em `atende` e `nao_atende` e nula em `sem_informacao`.
- A tela da empresa recebe `fit_criterios`, uma lista com posição, critério, situação e evidência. Ela vem vazia nas análises antigas.
- A nota mínima aceita de 1 a 10. O valor inicial vai para a configuração e passa de 7 para 5. **O valor 5 ainda falta confirmar.** Ele vale só para quem ainda não tem política; a política existente não muda.
- A proposta de abordagem passa a seguir a nota mínima em uso, no lugar de 7 ou 10 fixos.

Quanto à ADR 0009, este registro trata apenas do valor inicial do limiar e da escala que ele aceita. A calibração prevista nas Pendências continua em aberto, e os outros valores de lá não mudam.

## Consequências

Benefícios:

- A oferta passa a ter até 10 critérios, e todos contam na nota.
- A conta é do código, então a nota pode ser refeita a partir das situações gravadas.

Custos aceitos pela proposta:

- Mais consumo de IA por análise. O aumento não foi medido.
- Nota menor para o site que informa pouco, porque o critério sem informação fica no total.
- Notas antigas a recalcular. Uma nota calculada antes continua abrindo, com o aviso de que usa os critérios antigos, e só muda com uma nova análise.

Como verificar: os casos da tabela da nota viram testes na implementação, junto com o caso de 1 critério e o de todos os critérios sem informação.

Quando revisitar:

- Quando a confirmação for registrada na issue #583: este registro passa a Aceita, com os ajustes que a confirmação trouxer.
- Quando o teto de texto e o consumo de IA forem medidos.
- Na calibração do limiar de Fit prevista na ADR 0009.
