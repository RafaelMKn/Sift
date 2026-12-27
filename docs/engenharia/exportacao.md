# Exportação

O pacote [`raio_x.exportar`](../../src/raio_x/exportar/) tem dois caminhos: o CSV da fila, que já existia, e a entrega de uma lista (#331, parte 1 da #49). A exportação é onde o dado sai do Sift, então tudo é conferido de novo no instante do pedido. Não há IA nem rede. A rota e a tela da entrega são da #332.

## CSV da fila

`filtrar_lojas`, `gerar_csv`, `linha_csv`, `sanitizar` e as constantes mantêm os nomes. Sem bloqueio, o arquivo sai byte a byte como antes, com três diferenças:

- Contato bloqueado sai vazio. A resposta de `GET /api/fila/exportar.csv` conta quantos saíram no cabeçalho `X-Sift-Contatos-Bloqueados`. Contato que não dá para conferir também sai vazio quando há bloqueio ativo.
- A recusa de filtro, porte ou lote tem mensagem fixa e não repete o valor recebido.
- A proteção contra fórmula conta o primeiro sinal depois de espaços e quebras de linha.

Com bloqueio ativo, célula de texto da linha (inclusive `url_bruta`, `url_final` e `motivo_status`) que escreve um telefone ou e-mail bloqueado também sai vazia e entra na contagem.

O bloqueio de Company ou de unidade vale pela empresa, pelos domínios dela e, em provedor compartilhado, pela página dela. Os domínios vêm dos recursos ligados à empresa (inclusive o dado migrado) e do site lido pela fila de investigação, que se liga à empresa pelas afirmações (Claims) gravadas, até a página de origem; fonte de catálogo não vira domínio da empresa. O CSV da fila não exige o gate `contato`.

Na lista, na prévia e na entrega, o bloqueio pega a empresa e a unidade pelo identificador. No CSV da fila, que só conhece domínios e endereços, vale assim:

- **Domínio próprio:** o domínio inteiro.
- **Provedor compartilhado** (rede social, marketplace, agregador de links e construtor de site): o domínio não identifica a empresa. Vale a página gravada dela. No dado migrado é a fonte do lead; no site lido, a página de origem. Só conta o formato conhecido do provedor, que prova o cliente: com subdomínio por cliente, o rótulo logo antes do domínio do provedor; com caminho por cliente, o nome num trecho único (no Google Maps, o nome do lugar). `www.`, `m.`, maiúsculas, barra final, parâmetros e âncora não criam outra página. O resto é dúvida: outro formato, rota do próprio provedor, código curto, nome do Maps com endereço junto e número no lugar do nome (só o `wa.me` identifica por número, com o código do país), porque nome e número da mesma página não se ligam.
- **Limite aceito:** a página que trocou de nome, sem ligação no dado gravado, conta como outra página.
- **Site lido sem página identificada:** quando a página lida pela fila não identifica um cliente (raiz do provedor, `profile.php?id=`, provedor sem formato de página conhecido), saem sem contatos as linhas daquele provedor que também não têm página identificada; basta um dos dois endereços da linha estar assim. Linha com os dois identificados e de outra página continua. Duas empresas sem página identificada no mesmo provedor se bloqueiam. Fonte de catálogo não entra nesta regra.
- **Dúvida:** o provedor inteiro, quando a empresa não tem página gravada, ou quando uma página que não veio do site lido (dado migrado ou outro recurso ligado à empresa) não identifica um cliente ou é de provedor sem formato de página conhecido. Com uma página bloqueada no provedor, a linha dele sem página legível também sai sem contatos, assim como o e-mail no domínio do provedor que não seja do subdomínio de outro cliente.
- **Bloqueio explícito de um domínio:** o domínio inteiro, mesmo o de um provedor.

No site lido pela fila, página de rede social, marketplace ou agregador não vira domínio da empresa; vale a página reconhecida ou, sem ela, a regra do site lido sem página identificada. Construtor de site fora da lista conta como domínio próprio. Os provedores estão em `guardrails_url.py`, `coleta.py` e `site/extracao.py`; os formatos de página, em `exportar/fila.py`.

## Entrega de uma lista

`Exportacoes` recebe o armazenamento (`ArmazenamentoSqlite.exportacoes`), o leitor de empresas, o `ServicoEvidencias`, a política de frescor, a regra de fonte restrita, a qualificação e a análise vigentes, os bloqueios e, quando houver, as posições do ranking.

| Uso | O que faz |
| --- | --- |
| `previa(workspace_id, unidades)` | Diz o que sai, o que fica fora e o motivo. Não grava. |
| `gerar(workspace_id, unidades, finalidade=, autor=)` | Confere tudo outra vez, grava o registro e devolve o arquivo. |
| `repetir(workspace_id, export_id, autor=)` | Gera de novo a mesma seleção, com as regras de agora. |
| `obter(workspace_id, export_id)` | Lê o registro, sem valores e sem arquivo. |

`Unidade` é o alvo (Company ou Establishment) e a oferta. A seleção vai de 1 a 2000 unidades, sem repetição. Gerar avalia e grava numa só transação: falha no meio não deixa registro nem arquivo.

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

Em texto livre, na dúvida a célula sai vazia: oito dígitos ou mais em sequência contam como contato, salvo CNPJ formatado, CEP escrito depois de `CEP`, data, preço em `R$`, o CNPJ do próprio Lead e o telefone liberado escrito com DDD.

As colunas de texto livre (`nome`, `segmento`, `hipotese`, `pergunta`, `evidencia` e `fonte`) passam por `parece_endereco`, a mesma função do [dossiê](base-de-empresas.md) (#459), com ou sem a regra da página: a célula que parece trazer endereço sai vazia, com `dado_vedado_no_texto` (ou `contato_no_texto`, conferido antes). A comparação usa o endereço da Company e de cada Unidade dela: o gravado no cadastro, o lido em fonte liberada e o de cada afirmação, com as correções. Endereço de outra Company ou de outro Workspace não entra. Um nome de empresa com logradouro, como "Lanches da Praça Central", também sai vazio. Limite aceito: passa o endereço escrito sem tipo de logradouro, sem CEP e diferente dos guardados. Uma leitura de fonte restrita sem afirmação não entra na comparação; os caminhos de gravação de hoje não produzem esse caso.

`fit` sai mesmo quando o que a análise cita é restrito ou venceu: é uma nota, sem texto da fonte.

### Arquivo

CSV com BOM, `;` e CRLF. Colunas, na ordem: `alvo_tipo`, `alvo_id`, `oferta_id`, `nome`, `cnpj`, `segmento`, `telefones`, `emails`, `fit`, `posicao`, `versao_do_ranking`, `hipotese`, `pergunta`, `data`, `evidencia` e `fonte`. Toda célula passa pela proteção contra fórmula.

A porta das posições é `colocacoes_do_ranking(HistoricoDeRankings(...))`, que lê o [ranking](ranking.md) vigente da oferta. A posição e a versão dos pesos só saem quando o item do ranking é da mesma qualificação vigente. Caso contrário, as duas colunas saem vazias e o campo `posicao` é registrado com o motivo:

- `ranking_de_outra_qualificacao`: o item do ranking foi calculado sobre outra qualificação;
- `sem_posicao`: não há ranking, o alvo não está nele ou ficou sem posição por falta de componente.

### Registro

A migração `0016` cria `export_run` (finalidade, direitos, versão das colunas, contagens, autor e instante), `export_member` (um por Lead pedido, com o motivo de quem ficou fora) e `export_member_campo` (código do campo, `claim_id`, versão, Evidence, política de fonte e motivo). Nenhuma coluna guarda valor exportado. Nada se apaga nem muda.

Não há `down`: o caminho de volta é o backup tirado antes da migração (`sift backup`). Restaurá-lo perde o que foi gravado depois.

O direito `contato_institucional` é a resposta da [P4](../coleta/politicas-fontes.md#perguntas-a-confirmar): exportar só dados de contato institucional.
