# Investigação da prospecção: captura das páginas e contratos (#350)

Parte A da [#325](https://github.com/RafaelMKn/Sift/issues/325). Esta parte entrega as peças da investigação de um candidato: o leitor que guarda as páginas, o objetivo, os limites sugeridos e a porta que a `web` vai usar. O serviço que cumpre a porta, o executor, as rotas e a tela são das partes seguintes. Nenhuma migração, rota ou tela entra aqui.

| Módulo em `raio_x.execucao` | O que tem |
| --- | --- |
| `investigacao_modelo` | Tipos, erros e a porta `PortaInvestigacao`. É o único módulo da investigação que a `web` pode importar; não importa `discovery`, `site`, `db` nem `catalogo` |
| `captura` | `LeitorComCaptura` (adaptador, estimador e medidor), `conteudo_para_snapshot` e `limites_do_transporte` |
| `investigacao_objetivo` | `OBJETIVO` e o extrator `CnpjConfirmadoNoSite` |
| `investigacao_limites` | Leitura e validação de `limites_investigacao.json` e o orçamento sugerido |

## Captura

`LeitorComCaptura` ocupa o lugar de `ConectorSite` no [grafo de pistas](pistas.md). Ele usa o mesmo manifesto e o mesmo `ler_site` do [conector de site](site.md), e devolve o mesmo `Result`, com as mesmas arestas ou, se o site não respondeu, a mesma [`falha`](site.md#falha-da-fonte-275). A diferença é que cada página lida fica guardada:

- **O que é gravado.** Uma SourceOccurrence e um Snapshot para cada página 2xx, de tipo HTML, que a extração conseguiu ler. A inicial vem primeiro e as outras seguem a ordem da leitura. Resposta 404, página negada pelo robots.txt, conteúdo que não é HTML e corpo vazio não gravam nada.
- **Recurso.** É o domínio da ação, mesmo quando a página redireciona para `www`. A URL final fica em `referencia_de_origem`.
- **Conteúdo.** `conteudo_para_snapshot` decodifica o HTML como a extração o decodificou (charset do cabeçalho; UTF-8 se ele falta, é desconhecido ou não é de texto) e o regrava em UTF-8. Quem lê o Snapshot o lê como UTF-8, então o trecho citado por uma aresta aparece nele também quando a página veio em ISO-8859-1. É a única função que produz esse conteúdo.
- **Data.** `capturado_em` é o instante em que a leitura do site começou.
- **Transação.** Cada página é uma transação: a ocorrência e o Snapshot entram juntos ou nenhum entra. Se a gravação de uma página falha, as anteriores ficam e o erro sobe.
- **Repetição.** Ler de novo na mesma execução não duplica. Se a página mudou, a mesma ocorrência ganha um segundo Snapshot.

O leitor recebe uma função que abre o transporte e a chama uma vez por leitura: cada site tem os próprios limites de páginas e de bytes. Quem monta essa função passa o mesmo `EstadoPorDominio` a todos os transportes, para o ritmo e os domínios encerrados valerem entre leituras.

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
| Tokens por candidato, com provedor que tem teto de saída | 200.000 |
| Tokens por candidato, sem esse provedor | 0 |

`sugestao(candidatos, ia_com_teto_de_saida=...)` multiplica os valores pelo número de candidatos e conta um site por candidato. É só a sugestão: quem confirma o orçamento é a pessoa. `OrcamentoDaInvestigacao` recusa zero ação ou zero byte, porque os limites não mudam depois de confirmados.

## Porta e erros

`PortaInvestigacao` tem `iniciar`, `informar_sites`, `listar`, `ler`, `pausar`, `cancelar`, `retomar`, `proxima` e `executar`. O Workspace é o do serviço; nenhuma operação o recebe.

| `codigo` | Quando |
| --- | --- |
| `prospeccao_nao_selecionada` | A prospecção ainda não tem candidatos escolhidos |
| `orcamento_ja_confirmado` | Os limites pedidos são outros que os já confirmados |
| `orcamento_invalido` | Um limite falta, não é inteiro ou está fora da faixa |
| `site_invalido` | Falta a empresa, há domínio inválido ou não são de 1 a 3 domínios |
| `candidato_nao_selecionado` | O site é de uma empresa que não foi escolhida |
| `investigacao_ja_iniciada` | O site foi informado depois de a execução sair de `na_fila` |
| `investigacao_indisponivel` | A instalação não tem a investigação ligada |

Cada parada tem um código do orquestrador e uma natureza, que a tela usa para explicar o fim:

| Natureza | Códigos |
| --- | --- |
| `fim_normal` | `meta_atingida`, `sem_pistas` |
| `limite` | `orcamento`, `limite_de_passos` |
| `precisa_de_acao` | `fonte_indisponivel`, `nome_nao_resolvido`, `reserva_expirada`, `lease_expirado` |
| `pedido` | `pausada`, `cancelada` |
| `erro` | `erro` |
| `desconhecida` | Qualquer outro |

## Privacidade

Nenhum evento, log, erro ou `repr` destes módulos traz domínio, URL, CNPJ ou nome. A falha da leitura vira `ResultadoInvalido` com mensagem fixa, sem a exceção original, e o log `leitura_do_site_falhou` leva só o tipo dela. As mensagens dos erros da investigação são da classe e não aceitam valor. O domínio e a URL ficam no banco do Workspace, na ocorrência; o conteúdo, no Snapshot.

## Limitações

- O charset declarado só em `<meta charset>` não é usado: vale o do cabeçalho ou UTF-8, a mesma regra do conector de site. O trecho e o Snapshot continuam coerentes entre si.
- Uma falha ao gravar conta no orquestrador como falha da fonte e entra na contagem do disjuntor dela.
- A guarda de 90 dias do conteúdo é da [#353](https://github.com/RafaelMKn/Sift/issues/353) e precisa existir antes de ler site real.

## Testes

Ficam em `tests/investigacao/`, com dados sintéticos, SQLite temporário e um `httpx.MockTransport`; nada abre rede nem chama IA. `test_captura_paginas.py` compara o resultado com o de `ConectorSite` em cada situação de site, e `test_investigacao_fluxo.py` roda o leitor no orquestrador durável.
