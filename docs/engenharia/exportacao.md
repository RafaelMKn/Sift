# Exportação

O pacote [`raio_x.exportar`](../../src/raio_x/exportar/) tem dois caminhos: o CSV da fila, que já existia, e a entrega de uma lista (#331, parte 1 da #49). A exportação é onde o dado sai do Sift, então tudo é conferido de novo no instante do pedido. Não há IA nem rede. As [rotas](#rotas) da entrega são da #504, e a tela, da #332.

## CSV da fila

`filtrar_lojas`, `gerar_csv`, `linha_csv`, `sanitizar` e as constantes mantêm os nomes. O arquivo tem as mesmas colunas, na mesma ordem, e **não leva contato**. Contato sai só pela entrega de lista, abaixo, que confere empresa, origem, validade, fonte e bloqueio.

- `telefones`, `whatsapps` e `emails` saem sempre vazias.
- Célula de texto que escreve um telefone ou e-mail, ou que pode ser um, também sai vazia, em qualquer coluna (inclusive `id`, `dominio`, `url_bruta`, `url_final`, `motivo_status`, `pendencias` e `top_fit`). Vale a regra de [`exportar/texto.py`](../../src/raio_x/exportar/texto.py), sem contato permitido e sem CNPJ liberado, porque a linha da fila não tem CNPJ. As exceções são as do texto livre, em [Campo fora de um Lead exportado](#campo-fora-de-um-lead-exportado), menos o telefone liberado e o CNPJ do Lead, que aqui não há. Na dúvida, oculta: saem vazios também um endereço, um intervalo de anos (`2024-2026`) ou um código da planilha com oito dígitos ou mais em sequência, inclusive na coluna `id`.
- O CSV não consulta bloqueios e não abre o banco.
- A recusa de filtro, porte ou lote tem mensagem fixa e não repete o valor recebido.
- A proteção contra fórmula conta o primeiro sinal depois de espaços e quebras de linha, no valor como está e no texto normalizado (`legivel`, da mesma regra de contato).

O bloqueio de Company ou de unidade vale pelos domínios dela na entrega de lista: os dos recursos ligados à empresa e o do site lido pela fila de investigação. O site lido se liga à empresa pelas afirmações (Claims) gravadas, até a página de origem; rede social, marketplace, agregador de links e fonte de catálogo não viram domínio da empresa.

## Entrega de uma lista

`Exportacoes` recebe o armazenamento (`ArmazenamentoSqlite.exportacoes`), o leitor de empresas, o `ServicoEvidencias`, a política de frescor, a regra de fonte restrita, a qualificação e a análise vigentes, os bloqueios e, quando houver, as posições do ranking.

| Uso | O que faz |
| --- | --- |
| `previa(workspace_id, unidades)` | Diz o que sai, o que fica fora e o motivo. Não grava. |
| `gerar(workspace_id, unidades, finalidade=, autor=)` | Confere tudo outra vez, grava o registro e devolve o arquivo. |
| `gerar_da_lista(workspace_id, list_id, unidades, finalidade=, autor=)` | Como `gerar`, sem quem ia sair e foi retirado da lista antes da gravação. Devolve também os escopos de cada um, ou nada se não sobrar ninguém. |
| `repetir(workspace_id, export_id, autor=)` | Gera de novo a mesma seleção, com as regras de agora. |
| `obter(workspace_id, export_id)` | Lê o registro, sem valores e sem arquivo. |
| `resumo(workspace_id, export_id)` | Lê só a finalidade, as contagens, o autor e o instante. |
| `historico(workspace_id, limite=, depois_de=)` | Pagina as exportações, da mais nova para a mais antiga. |

`Unidade` é o alvo (Company ou Establishment) e a oferta. A seleção vai de 1 a 500 unidades, sem repetição; acima disso a recusa diz o número. A tela pede a lista inteira: uma lista com mais de 500 Leads precisa ser dividida para exportar.

### Conferência e gravação

A prévia, a geração e a repetição conferem os Leads com a leitura em lote da #471 (#509): o número de consultas da conferência da qualificação não cresce com a seleção.

Gerar e repetir conferem tudo numa leitura, sem tomar a escrita do banco: outra gravação não espera a conferência terminar. A escrita só abre para gravar. Dentro dela, antes de gravar:

1. Relê os bloqueios ativos e os contatos e domínios de quem vai sair. Se algo mudou desde a conferência, ela é refeita: assim, contato ou Lead bloqueado no intervalo não sai. São até três tentativas; se a terceira ainda achar mudança, a recusa é `banco_ocupado` e nada é gravado.
2. Em `gerar_da_lista`, relê quem está na lista: quem sairia e foi retirado não vai para o arquivo, para o registro nem para a marcação.

O arquivo é o que a conferência viu, e `criado_em` é o instante dela. Outra mudança feita nesse intervalo (uma análise nova, um segmento corrigido) vale na próxima exportação. Falha no meio não deixa registro nem arquivo.

### Recusas

`ExportacaoRecusada` tem só o código: `entrada_invalida`, `unidade_repetida`, `limite_excedido`, `alvo_desconhecido` e `exportacao_desconhecida`. Alvo de outro Workspace e alvo inexistente dão a mesma recusa.

### Lead fora da entrega

| Motivo | Quando | Detalhe |
| --- | --- | --- |
| `bloqueado` | Um bloqueio ativo pega o alvo, a Company, o domínio ou um contato, ou a qualificação está bloqueada. | Tipo do bloqueio ou gate. |
| `nao_conferido` | Não foi possível conferir o bloqueio. | |
| `sem_qualificacao` | Não há qualificação vigente. | |
| `qualificacao_desatualizada` | A qualificação venceu ou está `stale`. | Motivo do `stale` ou `vencida`. |
| `nao_acionavel` | O estado não é `actionable`. | Primeiro gate que não passou. |

### Campo fora de um Lead exportado

| Motivo | Quando |
| --- | --- |
| `sem_origem_confirmada` | O contato não está no gate `contato`. |
| `fonte_restrita` | A fonte do Claim é restrita, já teve Evidence restrita ou é desconhecida. |
| `desatualizado` | O Claim venceu ou deixou de ser observado. |
| `contato_no_texto` | O texto traz um contato que não foi liberado, ou algo que pode ser um. |
| `dado_vedado_no_texto` | O texto repete um endereço, uma descrição ou um perfil social do alvo, ou parece trazer um endereço. |

Hipótese, pergunta e trecho saem juntos, e só se tudo o que a análise cita ainda vale e é de fonte liberada. O trecho sai com a máscara de CPF. Histórico de ganhos e perdidos não entra.

`evidencia` e `fonte` só saem de Claim de um campo permitido: `cnpj`, `situacao_cadastral`, `cnae_principal`, `uf`, `municipio_codigo`, `municipio_nome`, `canal_de_atendimento`, `meio_de_pagamento` e `planos_publicados`. Campo novo fica fora. Endereço, descrição e perfil social lidos do site não entram em coluna nenhuma (#293). `razao_social` e `nome_empresarial` também não saem em `evidencia` nem em `fonte`: em empresa individual trazem o nome da pessoa. `fonte` é o endereço da página e o horário da coleta: o filtro de contato confere só o endereço, e o horário, gravado pelo Sift, entra depois.

Em texto livre, na dúvida a célula sai vazia: oito dígitos ou mais em sequência contam como contato, salvo CNPJ, CEP, data e preço na forma abaixo, o CNPJ do próprio Lead e o telefone liberado escrito com DDD.

**Contato em texto livre (#463):** a entrega e o CSV da fila usam estas regras, e o contato bloqueado é procurado com a mesma leitura na ficha, no dossiê e nas [rotas de lojas](listas.md#contato-bloqueado-nas-rotas-de-lojas-530).

- **Número que pode ser telefone:** data, CEP, CNPJ e preço só contam como tal na forma válida: CNPJ formatado com dígitos verificadores certos; CEP depois de `CEP`, com hífen; data `dd/mm/aaaa` ou `aaaa-mm-dd`, com dia de 01 a 31, mês de 01 a 12 e ano de 1900 a 2099; preço em `R$`. CEP, data e preço deixam de contar quando, por separador de telefone (no preço, também espaço e parêntese), encostam num grupo de dígitos que pode completar um telefone; a data, também quando vem depois de um DDD. Intervalo de anos e código com oito dígitos ou mais em sequência continuam ocultos.
- **Leitura:** o texto é lido como está e também decodificado (codificação de URL e entidade de HTML, em duas voltas). Basta uma das leituras achar o contato, então decodificar nunca deixa algo mais visível. Também contam o e-mail com domínio acentuado, a arroba e o ponto por extenso e os dígitos em teclas de emoji.
- **Texto ilegível:** o que não se consegue decodificar conta como contato. A célula sai vazia, sem erro, e o que está gravado não muda.
- **Tempo da procura do contato bloqueado (#530):** a regra confere um texto de 300 mil caracteres em até 2 s de CPU, com qualquer conteúdo, e o conteúdo coletado de uma loja segue o mesmo teto. Para isso, texto com mais de 5.000 arrobas conta como contato oculto e, havendo bloqueio de e-mail ou de domínio, o candidato a e-mail com mais de 320 caracteres também. Texto grande demais para conferir, com leitura acima de 330 mil caracteres, também conta como contato oculto.
- **Limites aceitos:** passam o contato sem forma de e-mail nem de telefone (perfil ou link de rede social, número por extenso), o número partido por sinais que não separam telefone e o número separado de um CEP, data ou preço por mais de um sinal, ou de um CEP ou data por um espaço. Excesso aceito: "at ... dot com", em inglês, conta como e-mail.

As colunas de texto livre (`nome`, `segmento`, `hipotese`, `pergunta`, `evidencia` e `fonte`) passam por `parece_endereco`, a mesma função do [dossiê](base-de-empresas.md) (#459), com ou sem a regra da página: a célula que parece trazer endereço sai vazia, com `dado_vedado_no_texto` (ou `contato_no_texto`, conferido antes). A comparação usa o endereço da Company e de cada Unidade dela: o gravado no cadastro, o lido em fonte liberada e o de cada afirmação, com as correções. Endereço de outra Company ou de outro Workspace não entra. Um nome de empresa com logradouro, como "Lanches da Praça Central", também sai vazio. A única diferença entre as colunas está no `nome` (#495): nele, um "R" sozinho, sem ponto, só conta como rua quando há número até oito palavras depois ou logo antes (#463), para não esconder o nome da empresa. As escritas reconhecidas e os limites estão em [base de empresas](base-de-empresas.md), e o que a #463 acrescenta, logo abaixo. Limite aceito: passa o endereço escrito sem tipo de logradouro, sem CEP e diferente dos guardados. Uma leitura de fonte restrita sem afirmação não entra na comparação; os caminhos de gravação de hoje não produzem esse caso.

**Endereço em texto livre (#463, #518):** além do que a [base de empresas](base-de-empresas.md) lista, parecem endereço:

- **CEP:** depois de `CEP`, também com os dígitos separados por ponto ou espaço.
- **Sem número:** também `sn`, `S-N` e `s nº`.
- **Tipos com número:** `jd`, `cond` e `bl`; `ed.` com nome e número; `bl` também com letra maiúscula.
- **Unidade:** `apto`, `apartamento` ou `sala` seguidos do número, também com "nº"; e "Q 5 L 3" sem ponto.
- **Rodovia:** `BR` também com "n." ou "km"; a estadual também com barra, ou colada ao número, salvo quando forma um destes nomes de produto: `MS365`, `RS232`, `RS422`, `RS485` e `PE100`.
- **No `nome`:** depois do "R" sem ponto, contam também o ordinal ("45º") e o número de sete dígitos ou mais.
- **Texto ilegível:** o que não se consegue decodificar conta como endereço e sai oculto, sem erro.
- **Limites aceitos:** passam os tipos e as unidades fora das duas listas, o número por extenso e o número depois do fim da frase ou a mais de oito palavras do tipo. Excesso aceito: "sala" seguida de número é ocultada mesmo quando não é endereço.

`fit` sai mesmo quando o que a análise cita é restrito ou venceu: é uma nota, sem texto da fonte.

### Arquivo

CSV com BOM, `;` e CRLF. Colunas, na ordem: `alvo_tipo`, `alvo_id`, `oferta_id`, `nome`, `cnpj`, `segmento`, `telefones`, `emails`, `fit`, `posicao`, `versao_do_ranking`, `hipotese`, `pergunta`, `data`, `evidencia`, `fonte` e [`atribuicao`](#atribuição-das-fontes). Toda célula passa pela proteção contra fórmula.

A porta das posições é `colocacoes_do_ranking(HistoricoDeRankings(...))`, que lê o [ranking](ranking.md) vigente da oferta. A posição e a versão dos pesos só saem quando o item do ranking é da mesma qualificação vigente. Caso contrário, as duas colunas saem vazias e o campo `posicao` é registrado com o motivo:

- `ranking_de_outra_qualificacao`: o item do ranking foi calculado sobre outra qualificação;
- `sem_posicao`: não há ranking, o alvo não está nele ou ficou sem posição por falta de componente.

### Atribuição das fontes

A Receita Federal e o OpenStreetMap exigem crédito junto do dado (#520). `atribuicao`, a última coluna, credita em cada linha a fonte que deu alguma coluna com valor e diz quais, entre parênteses, na ordem do arquivo. Os textos são os das duas fontes no catálogo. Com as duas, a Receita vem primeiro, separada da outra por ` | `.

| Coluna | Quem é creditado |
| --- | --- |
| `nome` | A origem de cada apelido gravado com esse nome na Company ou em uma unidade dela, sem olhar acento, caixa ou espaços: as duas fontes, se as duas gravaram. Sem apelido igual, a Receita, se a Company ou a unidade tem CNPJ. |
| `cnpj` | A Receita. |
| `segmento`, `telefones` e `emails` | A política de origem dos trechos que sustentam os Claims de onde o valor saiu. |
| `evidencia` e `fonte` | A política de origem do trecho que saiu. |

As outras colunas não entram. Coluna que saiu vazia não é citada, linha sem dado das duas fontes fica com a célula vazia, e fonte desconhecida não é creditada nem dá erro.

O `segmento` corrigido por uma pessoa continua com a atribuição da fonte do trecho original: a correção troca o valor, não a origem do trecho que sustenta o Claim.

Exemplo sintético, com o nome gravado pelo OpenStreetMap, o CNPJ da Receita e os contatos lidos do site:

```text
Fonte: Receita Federal do Brasil, dados abertos do CNPJ (cnpj) | Dados do OpenStreetMap e seus contribuidores, licença ODbL (nome)
```

O mesmo texto sai na prévia, no arquivo e ao repetir a exportação, e entra na `assinatura` da prévia. Nada novo é gravado: o registro guarda a versão das colunas, que é 2 desde esta coluna; a exportação antiga continua legível, com a 1.

### Registro

A migração `0016` cria `export_run` (finalidade, direitos, versão das colunas, contagens, autor e instante), `export_member` (um por Lead pedido, com o motivo de quem ficou fora) e `export_member_campo` (código do campo, `claim_id`, versão, Evidence, política de fonte e motivo). Nenhuma coluna guarda valor exportado. Nada se apaga nem muda.

Não há `down`: o caminho de volta é o backup tirado antes da migração (`sift backup`). Restaurá-lo perde o que foi gravado depois.

O direito `contato_institucional` é a resposta da [P4](../coleta/politicas-fontes.md#perguntas-a-confirmar): exportar só dados de contato institucional.

## Rotas

O Workspace e o autor (`sift-web`) são do servidor. O Lead é `{alvo_tipo, alvo_id, oferta_id}`, com a oferta da lista pedida. O `escopo` de `/api/listas` não entra: a empresa com dois escopos na lista é uma linha só. Corpo com campo a mais é recusado e toda resposta leva `Cache-Control: no-store`. Os tipos estão em [openapi.json](../api/openapi.json).

| Rota | O que faz |
| --- | --- |
| `POST /api/exportacoes/previa` | `{list_id, leads}`; `leads: null` são todos os presentes. Não grava. Cada item incluído traz as `celulas` do arquivo e a `assinatura`, o SHA-256 delas. |
| `POST /api/exportacoes` | `{list_id, finalidade, confirmado: true, leads, marcar_entregue}`, com a `assinatura` de cada Lead. |
| `POST /api/exportacoes/{export_id}/repetir` | Sem corpo. Confere de novo a mesma seleção. Não marca entrega. |
| `GET /api/exportacoes?limite=&cursor=` | `{itens, proxima}`, da mais nova para a mais antiga. |
| `GET /api/exportacoes/{export_id}` | O resumo e os Leads, sem valor exportado. |

- O nome da empresa nas listas, na prévia e no detalhe segue a regra de contato bloqueado da ficha (#463): quando traz um, sai "Texto oculto: contém contato bloqueado.", e a busca por nome da lista de acionáveis não o acha pelo conteúdo. Sem bloqueio, sai.
- Só saem Leads do pedido. Quem deixou de passar vem em `diferenca.sairam`; quem passou com outro conteúdo sai com o valor de agora e vem em `diferenca.mudaram`. A coluna `data` entra na assinatura, então uma prévia de um dia e uma geração no outro contam como mudança.
- Quem ia sair e foi retirado da lista entre a conferência e a gravação não sai nem é marcado. Quem já ficava fora continua no registro, com o motivo. Se não sobrar ninguém, a resposta é `vinculo_ausente` e nada é gravado.
- `arquivo` é nulo quando ninguém passou. A tentativa fica registrada.
- `marcar_entregue` marca quem saiu no arquivo, em todos os escopos em que está presente na lista. A marcação vem depois do registro: se falhar, a exportação vale e `entrega.falha` traz o código.
- Em `repetir`, `diferenca.sairam` compara com o que saiu na original e `mudaram` vem vazia, porque o registro não guarda valores.

Erros saem como `{"detail": {"codigo", "mensagem"}}`, sem repetir o pedido:

| Código | HTTP |
| --- | --- |
| `pedido_invalido`, `cursor_invalido`, `oferta_divergente`, `unidade_repetida`, `limite_excedido` | 422 |
| `lead_inexistente`, `exportacao_desconhecida`, `lista_inexistente`, `vinculo_ausente` | 404 |
| `exportacoes_falharam` | 500 |
| `exportacoes_indisponiveis`, `banco_ocupado` | 503 |
