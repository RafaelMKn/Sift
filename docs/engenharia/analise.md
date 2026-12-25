# Da investigação à oportunidade

A parte B da [#326](https://github.com/RafaelMKn/Sift/issues/326) recebe uma investigação concluída. O módulo [analise_modelo](../../src/raio_x/execucao/analise_modelo.py) define a leitura pública. [Passos](../../src/raio_x/execucao/analise_passos.py) reúne as seis operações da [#374](https://github.com/RafaelMKn/Sift/issues/374). O serviço que agenda os itens, a gravação durável e a ligação com a API ficam para a parte C.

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

Antes de gravar uma página, o passo confere a investigação, a origem e o conteúdo, e percorre todas as páginas do mesmo recurso de domínio. A [matriz de identidade](evidencias.md) usa o CNPJ completo. Endereço não resolve a unidade. Sem CNPJ no site, a página pode sustentar Claims, mas não confirma a identidade. Com várias unidades, o passo separa o CNPJ do alvo e os campos institucionais. Para atribuir um contato, o contexto bruto em memória precisa ter menos de 160 caracteres e citar apenas a unidade. A Evidence do contato guarda o recorte conferido por `claims_site`. A observação continua sem alvo.

Uma leitura incompleta em qualquer página retém os contatos do site, inclusive com aparente confirmação. Uma coleção com item inválido falha antes de gravar. Em divergência, a página não gera Claims. Com CNPJ do alvo, `outro_cnpj` significa “O site mostra outro CNPJ.” Sem CNPJ do alvo, `cnpj_sem_vinculo` significa “O site mostra um CNPJ que não foi possível ligar a esta empresa.”

## Evidência e orçamento

O Fit usa a página inicial após a verificação de conteúdo. Página de erro não gera consulta. A máscara de CPF e a remoção de contatos e documentos numéricos também se aplicam ao texto livre. Telefone, e-mail, perfil e CNPJ ficam fora da entrada da oportunidade. A proposta recebe apenas os sinais citáveis, com referências locais. A atividade principal e o município podem ser sinais.

Em lotes com mais de uma oferta, o nome enviado começa pela posição no pedido. O serviço associa a resposta pelo nome normalizado e devolve os resultados na ordem das ofertas. A posição mantém separados nomes que ficam iguais depois da máscara.

A [política de frescor](frescor.md) rege os Claims por campo e fonte. Para o Fit, a análise aplica a regra de `evidencia_de_fit` da fonte `site` à captura da página inicial. No limite a página ainda vale. Depois dele, a análise devolve nota nula sem referências, mesmo com sinais recentes em outra página. A releitura e a montagem conferem a data de coleta da evidência sem alterar o cálculo histórico.

O cálculo distingue oferta, Claims e evidências, Snapshot inicial, tipo de negócio, provedor, modelo e prompt. A nota depende de trecho verificado no texto enviado e no Snapshot. `RegistroDoFit` acompanha a montagem com `chave_do_fit`, `codigo` e `evidence_ids` para a parte C. Sem trecho válido a nota fica nula e a lista de referências fica vazia.

A porta `Tokens` reserva antes da consulta. Para o Fit, cada uma das duas tentativas prevê os bytes do pedido com o esquema, margem de 1.000 e teto de 16.000. Para a proposição vale `reserva_por_tentativa`, com até duas tentativas em 120 segundos. Confirma-se o máximo das tentativas feitas e libera-se a reserva se nenhuma começou. A ligação do orçamento da prospecção, a cobrança por interrupção e o controle de concorrência são da parte C.

Só há consulta de proposição com Fit pontuado em 7 ou 10 e sinal válido. Sem saldo, sem configuração ou sem teto de saída, a montagem conserva o código e não consulta o provedor. Em `texto_recusado`, a hipótese e a pergunta ficam vazias.

## Prova local

`uv run pytest -q --disable-socket tests/execucao/test_analise_modelo.py tests/execucao/test_analise_passos.py` usa armazenamento em memória, páginas sintéticas e IA simulada.
