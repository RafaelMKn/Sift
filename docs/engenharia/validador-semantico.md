# Validador semântico com IA (#218)

`raio_x.validador_ia.ValidadorIA` implementa o Protocol `ValidadorSemantico` de `raio_x.evidencias.relevancia` (contrato em [evidências](evidencias.md#validadorsemantico)). Ele segue o padrão do planejador semântico da orquestração ([orquestração](orquestracao.md#planejador-semântico-203)): usa `executar_estruturado`, de `raio_x.provedores_ia`, com saída estruturada e validada, prompt fixo em arquivo e dados delimitados.

## Onde entra

O `ServicoEvidencias` recebe o validador por injeção (`validador=ValidadorIA(...)`). A regra determinística decide primeiro, e o validador só é consultado quando ela fica `inconclusivo` e a Evidence tem trecho guardado. Por isso:

- o que a regra determinística **nega** (FieldObservation do mesmo campo e alvo com outro valor, método `campo`) continua negado: o validador nem é chamado;
- o que a regra **sustenta** não é revisto pelo validador;
- uma Evidence de fonte restrita não tem trecho e não chega ao validador.

`evidencias` não importa `provedores_ia` nem `validador_ia`. O módulo novo fica numa camada própria, logo acima de `evidencias`, porque precisa do tipo `Veredito` dela; os contratos estão no [`.importlinter`](../../.importlinter) e na [arquitetura de camadas](arquitetura-camadas.md).

## Relevância por presença do valor (#222)

Depois da comparação pelo método `campo`, se ela não decidiu, a regra procura o valor normalizado inteiro (mínimo de três caracteres). A função `valor_no_trecho` verifica a presença literal. Para decidir se essa presença sustenta o Claim, a regra também verifica a frase de cada ocorrência.

A constante `MARCADORES_NEGACAO` reúne `não`, `nunca`, `sem`, `nenhum`, `deixou de` e `exceto`. A busca dos marcadores considera palavras inteiras, ignora caixa e acentos e reduz espaços consecutivos a um. A regra não interpreta a gramática. Mesmo quando o marcador pode se referir a outro assunto na mesma frase, a decisão fica em aberto.

Fora do valor, exclamação e interrogação separam frases. Antes de aspas finais, a regra avalia o contexto da citação para os três sinais de pontuação (`.`, `!`, `?`), inclusive em sequências como `?!`. Para o ponto, também verifica se ele pode indicar uma abreviação.

- Em `A loja informou: “Não fazemos entregas.” Atendimento 24h por telefone.`, o ponto encerra a fala e a segunda frase sustenta `24h`. Sem o ponto, as aspas sozinhas não separam as frases.
- O ponto de uma abreviação entre aspas pode pertencer à mesma oração. Tanto `Não existe retorno de “10 min.” no atendimento 24h.` quanto `O atendimento 24h com prazo anunciado como “10 min.” não está disponível.` dão `inconclusivo`. Aspas retas têm o mesmo efeito.
- Uma fala completa pode terminar em abreviação. Em `A loja informou — “Não há retorno em 10 min.” Atendimento 24h.` e `A loja informou: “Não há retorno em 10 min.” “Atendimento 24h permanece disponível.”`, a segunda frase sustenta `24h` sem consulta ao validador. Retirar o ponto de `min.` deixa a decisão `inconclusivo` nos dois exemplos.
- Em `A loja não confirmou: “O horário das entregas mudou.” Atendimento 24h por telefone.`, a fala termina em uma palavra sem abreviação. O ponto separa a afirmativa da negação anterior. O mesmo vale na ordem inversa em `No atendimento 24h, a loja informou: “Respondemos pelo telefone.” Não fazemos entregas.`. Com aspas retas ou curvas, os dois trechos sustentam `24h`. Sem o ponto antes das aspas finais, ficam inconclusivos.
- Uma descrição citada pode fazer parte do sujeito. Em `O plantão 24h anunciado como “retorno imediato.” NUNCA EXISTIU.`, o ponto da descrição mantém o valor ligado ao predicado. O mesmo vale para `DEIXOU DE FUNCIONAR`, inclusive em minúsculas. Nos dois casos a decisão fica `inconclusivo`.
- A regra procura aspas correspondentes e examina a introdução desde o último fim de frase confirmado. A fala pode abrir a frase ou vir após dois-pontos ou traço (categoria Unicode `Pd`). Quando há introdução e ela já contém um marcador ou o valor, ou quando ela precede uma citação afirmativa, a regra exige uma forma de `_VERBOS_DE_FALA` imediatamente antes do sinal, como `informou` em `A loja informou: “O plantão funciona 24h.” Não fazemos entregas.`. Sem introdução, uma citação afirmativa pode terminar antes de outra fala entre aspas ou quando a exclamação separa duas orações independentes.
- Em `“Atendemos 24h!” Não fazemos entregas.`, a segunda frase nega entregas. O trecho sustenta `24h` sem consultar o validador, inclusive com aspas retas e na ordem inversa. Sem o sinal, a decisão fica em aberto. Em `“Atendemos 24h!” NÃO É VERDADE.`, a negação se refere à citação e a decisão também fica em aberto.
- A exclamação permite separar as falas mesmo em minúsculas quando há indícios de oração nos dois lados. A regra procura uma palavra inicial com terminação de primeira pessoa do plural (`-amos`, `-emos`, `-imos`, `-omos`), `eu`, `nós` ou artigo seguido de uma palavra e negação. Pode haver `não`, `nao` ou `nunca` antes desses indícios. Uma pergunta com `?` ou `?!` na citação não recebe essa exceção. As terminações podem coincidir com outras palavras e a regra pode deixar de reconhecer outras formas verbais.
- Em `“Atendemos 24h!” há dois meses deixou de ser verdade.`, o predicado negado continua ligado à citação. O mesmo vale para `há dois meses não descreve mais o serviço` e `há anos que não vale`. A regra deixa a decisão inconclusiva.
- Em `“Atendemos 24h!” Há duas lojas que não fazem entregas.`, a negação se refere às lojas. A segunda oração também pode começar com `Não há entregas`. Os dois trechos sustentam `24h` sem consultar o validador.
- Para usar `há` como indício de oração independente após exclamação, a regra procura uma negação imediatamente antes dele e um complemento que não comece com termo de duração, ou um grupo de palavras como `duas lojas` seguido de `que` ou `sem` e mais texto. Nesse grupo, exige uma palavra final alfabética e rejeita pontuação, misturas de dígitos e letras, negação e termos de `_INDICIOS_DE_DURACAO`. A busca por `há` e pelos termos de duração ignora caixa e acentos. A lista é finita. Uma duração desconhecida pode parecer uma entidade, e uma construção existencial sem essas pistas pode ficar inconclusiva.
- Em `“Atendemos 24h!” Há duas lojas que, aos domingos, não fazem entregas.`, as vírgulas delimitam um inciso. Com ou sem elas, o horário mantém o apoio. Depois de `que` ou `sem`, a regra aceita espaço, vírgula, meia-risca, travessão ou sinal de abertura como parêntese ou colchete (categoria Unicode `Ps`). Não exige espaço ao redor desses sinais nem confere o fechamento do inciso. Letras, dígitos, sublinhado ou hífen colados ao marcador não dão essa pista.
- O grupo anterior ao marcador continua sujeito à verificação de duração. Em `“Atendemos 24h!” há anos que, aos domingos, não vale.`, a decisão permanece inconclusiva. A regra também reconhece unidades de tempo separadas do número, como em `há 2 h` e `há 30 min`.
- Em `O plantão 24h que a loja anunciou — “retorno imediato.” NUNCA EXISTIU.`, a oração `que a loja anunciou` qualifica o plantão. O ponto mantém o valor ligado ao predicado negado. A regra procura palavras inteiras de `_INDICIOS_DE_SUBORDINACAO` em toda a introdução, como `que`, `cujo`, `onde` e `qual`. Quando encontra uma delas, mantém a citação na mesma frase, inclusive após dois-pontos. Em `No plantão 24h, a loja anunciou — “O prazo mudou.” NUNCA EXISTIU entrega.`, o verbo introduz uma fala independente e o trecho sustenta `24h`. A regra lexical pode unir frases se a introdução contiver uma oração relativa já encerrada ou se uma palavra da lista tiver outro sentido.
- Para um ponto que também abrevia uma palavra, a fala precisa conter o valor ou um marcador e a introdução não pode conter nenhum dos dois. Em `O catálogo NÃO inclui — “retorno em 10 min.” PARA o atendimento 24h.` e `O atendimento 24h com o prazo anunciado — “retorno em 10 min.” NÃO está disponível.`, o resultado é `inconclusivo`.
- Nos demais casos, depois das aspas finais, a próxima frase precisa começar com maiúscula ou dígito, inclusive dentro de novas aspas. Conectivos de `_CONECTIVOS`, como `PARA`, sugerem continuação mesmo em maiúsculas. As pistas são lexicais. Uma fala com introdução desconhecida ou uma citação afirmativa isolada seguida de texto sem aspas pode permanecer ligada à frase vizinha por cautela.
- A regra preserva pontos internos, iniciais, abreviações compostas como `p.ex.` e as formas de `_ABREVIACOES`, como `aprox.` e `Dra.`. Após uma quantidade, trata as formas de `_UNIDADES` como abreviações, com ou sem espaço entre número e unidade. Em `Não oferecemos retorno em 10 min. nem plantão 24h.`, o ponto de `min.` não encerra a frase. O resultado é `inconclusivo`.
- Por cautela, também preserva uma forma de até três letras separada do número por espaço quando o ponto precede aspas de fechamento ou a próxima palavra sugere continuação, como em `20 pol. nem`. A heurística pode unir frases numa fronteira ambígua ou cortar uma abreviação desconhecida.
- Em `Não há 1.200 vagas nem atendimento 24h.` e `Não atendemos, p.ex., 24h.`, os pontos internos não separam a negação do valor. A decisão é `inconclusivo`. Em `Não houve 1.200 inscrições. Atendimento 24h.`, o ponto depois de `inscrições` separa as frases e o trecho sustenta `24h`.
- Para o valor `24h`, tanto `Não atendemos 24h` quanto `Plantão 24h, exceto aos domingos` dão `inconclusivo`. Basta uma ocorrência com marcador, mesmo que haja outra afirmativa. O validador injetado decide. Sem ele e sem outro apoio, o Claim fica `desconhecido`.
- Em `Atendemos 24h. Não entregamos.`, a negação está em outra frase. A decisão é `sustenta`, sem consultar o validador.

## Consulta

- **Prompt:** `src/raio_x/prompts/validador_semantico.md`, carregado como mensagem de sistema.
- **Mensagem do usuário:** um único bloco JSON entre `<trecho_da_evidencia>` e `</trecho_da_evidencia>`, só com `campo`, `valor` e `trecho`. O alvo não vai à IA. Dentro do JSON, os sinais de menor e maior (inclusive as variantes de largura total e pequenas) saem como escape `\uXXXX`. Um fechamento falso do delimitador dentro do trecho não fecha o bloco, e o trecho volta inteiro ao decodificar o JSON.
- **Esquema da resposta:** `RespostaDoValidador`, com um único campo `veredito` (`sustenta`, `nao_sustenta` ou `inconclusivo`), `extra="forbid"` e validação estrita. Não há texto livre.
- **Tetos:** os mesmos do `ServicoEvidencias` (trecho de 4000, valor de 2000 e campo de 200 caracteres). Entrada acima do teto não é cortada, porque um corte pode tirar uma negação: o validador responde `inconclusivo` sem consultar a IA.

## Falha fechada

O validador nunca levanta exceção para o serviço e sempre devolve um membro de `Veredito`. Sem decisão, devolve `inconclusivo`, que é o resultado da regra determinística quando ela o consulta.

| Situação | Resultado | Código no log |
| --- | --- | --- |
| Alvo que não é `Alvo`, ou campo, valor ou trecho vazio ou de outro tipo | `inconclusivo`, sem consulta | `entrada_invalida` |
| Campo, valor ou trecho acima do teto | `inconclusivo`, sem consulta | `fora_do_limite` |
| Resposta fora do esquema nas duas tentativas, tempo esgotado, provedor sem chave ou qualquer exceção do executor | `inconclusivo` | `falha_do_provedor` |
| Executor que devolve outro tipo que não `RespostaDoValidador`, ou um veredito que não é o texto exato do esquema | `inconclusivo` | `resposta_invalida` |
| A IA responde `sustenta`, mas o valor não tem lastro no trecho | `inconclusivo` | `sem_lastro_no_trecho` |

Resposta fora do esquema tem uma nova tentativa (`TENTATIVAS = 2`, feita por `executar_estruturado`). Uma exceção do SDK não tem nova tentativa. O log `validador_semantico_sem_decisao`, no logger `sift.validador_ia`, leva só o código fixo: nem o trecho, nem o valor, nem a mensagem da falha.

## Lastro do valor no trecho

`sustenta` só vale quando `valor_tem_lastro(valor, trecho)`: as palavras do valor (letras e dígitos, sem acento e sem caixa, depois de NFKD) aparecem no trecho em sequência e inteiras. Assim, `(11) 5555-0101` tem lastro em `11 5555 0101`, e `RJ` tem lastro em `no RJ`, mas não em `BRJ-9`. Sinônimo e abreviação (`24 horas` e `24h`) não têm lastro. Uma injeção obedecida pela IA não sustenta um valor que o trecho não mostra.

`nao_sustenta` e `inconclusivo` não precisam de lastro. Um `nao_sustenta` do validador fica registrado no EvidenceRef e não entra na conta do conflito (ver [estados](evidencias.md#estados)).

## Limites conhecidos

- **Injeção que escreve o próprio valor.** Se um trecho injetado traz o valor do Claim sem marcador de negação na mesma frase, a presença do texto pode sustentar o Claim antes do validador. O lastro do validador é a mesma regra de presença, um pouco mais tolerante com pontuação.
- **IA real.** Só há IA simulada nos testes. O comportamento do esquema e do prompt com um provedor real, e o custo por chamada, ficam para a prova manual.

## Como verificar

```bash
uv run pytest -q tests/validador_ia tests/evidencias
uv run lint-imports
uv run mypy --config-file mypy.ini src/raio_x/validador_ia.py
```

Os testes usam `executar_estruturado` real com um SDK falso, sem chave e sem rede. A bateria de prompt injection (`tests/validador_ia/test_validador_ia_injecao.py`) usa uma IA simulada que obedece às instruções do trecho e confere que a decisão não muda.
