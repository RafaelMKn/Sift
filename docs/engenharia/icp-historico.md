# Histórico comercial para o ICP

O pacote [`icp_historico`](../../src/raio_x/icp_historico/) lê o CSV de um
Workspace e compara critérios entre clientes ganhos e perdidos. A [#318](https://github.com/RafaelMKn/Sift/issues/318)
cobre as contas em memória, e a
[#443](https://github.com/RafaelMKn/Sift/issues/443), a
[proposta de critérios por IA](#proposta-de-critérios-por-ia-443), também em memória.
A [#542](https://github.com/RafaelMKn/Sift/issues/542) acrescenta os
[parâmetros](#parâmetros), o [teste de uma versão](#teste-de-uma-versão) e as
[contagens sem IA](#contagens-sem-ia).
A [#543](https://github.com/RafaelMKn/Sift/issues/543) grava o histórico, liga as linhas a
empresas e publica as [rotas](#histórico-guardado-e-rotas-543).
A investigação dos clientes, a aprovação e a validação do ranking são etapas distintas da
[ADR 0009, seção 4](../adr/0009-escopo-de-produto-do-beta.md#4-icp-proposto-pela-ia-a-partir-de-clientes-ganhos-e-perdidos).

## Leitura

`ler_csv_historico(workspace_id, conteudo)` recebe bytes em UTF-8 com ou sem
BOM ou, se a decodificação falhar, Latin-1. O limite é 5 MiB. O leitor detecta
vírgula, ponto e vírgula, tabulação ou barra vertical. Ignora caixa, acentos e
pontuação nos títulos e descarta as colunas desconhecidas.
Campos entre aspas podem conter separadores, aspas duplicadas e quebras de linha.
O limite vale para o arquivo inteiro, inclusive as colunas ignoradas.

### Como corrigir uma coluna duplicada

Antes de interpretar os resultados, o leitor verifica se algum cabeçalho
possível repete um campo reconhecido. Por exemplo, `Status` e `Resultado`
representam o mesmo campo. Se ao menos um registro tiver o número de colunas
desse cabeçalho, o leitor [recusa o arquivo inteiro](https://github.com/RafaelMKn/Sift/issues/318#issuecomment-8082073706)
com `coluna_duplicada` na linha 1. A recusa também vale quando todos os
cabeçalhos possíveis têm duplicação. Mantenha uma coluna por campo e exporte
novamente.

Se a repetição só aparecer no título de uma coluna extra e nenhum registro
tiver essa largura, o leitor continua com os cabeçalhos sem duplicação.
Separadores e quebras de linha dentro de campos entre aspas fazem parte do
valor. Uma observação como `"a,b,c,d"` é um campo. Sem as aspas, `a,b,c,d`
pode sustentar um cabeçalho de quatro colunas separado por vírgulas.

### Como corrigir um separador ambíguo

Quando há mais de um cabeçalho possível, o leitor compara os registros
e os descartes antes de resolver as identidades. Se duas leituras válidas
divergirem, o leitor [recusa o arquivo inteiro](https://github.com/RafaelMKn/Sift/issues/318#issuecomment-8081566883)
com `separador_ambiguo` na linha 1. A quantidade de linhas com a largura
esperada não decide qual separador usar. Se apenas uma leitura produzir
registros válidos, ela prevalece.

Para corrigir, remova as colunas desnecessárias ou exporte novamente com
um separador uniforme e aspas duplas ao redor de cada campo. Delimite tanto
o título quanto os valores das colunas extras. Por exemplo, neste CSV sintético,
as vírgulas ficam dentro da observação e o único resultado é um ganho.

```csv
Site;Resultado;"Cliente,Site,Status"
example.org;ganho;"texto,example.net,perdido"
```

### Colunas reconhecidas

| Campo | Exemplos de cabeçalho | Regra |
| --- | --- | --- |
| CNPJ | CNPJ, CNPJ completo, CNPJ da empresa, CNPJ Empresa | Valida os dígitos do número completo, com ou sem máscara. |
| Site | Site, Site da empresa, Website, URL, Domínio | Extrai o domínio registrável de um host ou URL HTTP(S). Descarta caminho e consulta. |
| Resultado | Resultado, Situação, Status, Desfecho | Aceita ganho, ganha, won, perdido, perdida ou lost, sem distinguir caixa. |
| Oferta | Oferta, oferta_id, Produto, Serviço | Opcional. Preserva caixa e remove espaços nas pontas. |
| Data | Data, Data de fechamento | Opcional. Aceita AAAA-MM-DD ou DD/MM/AAAA. |

Cada registro precisa de CNPJ ou site e de resultado. Todo campo de identidade
preenchido deve ser válido. Cada `Linha` da `Planilha` traz uma `referencia`
com Workspace, tipo e valor normalizado. Usa o CNPJ completo se informado,
independentemente da ordem das colunas, e
o domínio registrável nos demais casos. A leitura mantém todas as linhas
válidas até a resolução, inclusive as repetições.

## Resolução de identidade

Conforme a [decisão da #318](https://github.com/RafaelMKn/Sift/issues/318#issuecomment-8080491663),
`resolver_historico(planilha, vinculos)` recebe um mapa de cada `Referencia` para
uma tupla de possíveis [alvos](../../src/raio_x/empresas.py) do mesmo Workspace.
O chamador fornece os vínculos já apurados. O pacote não gera identificadores.
Referência ausente ou sem alvo recebe `alvo_nao_resolvido`. Mais de um
`Alvo` distinto recebe `alvo_ambiguo`. Esses descartes ficam fora da amostra.

Um site no campo ao lado do CNPJ não prova que outra linha com esse site seja
do mesmo cliente. Se o chamador vincular as duas referências ao mesmo alvo,
elas entram no mesmo grupo. Quando duas unidades compartilham o site, cada
CNPJ continua com seu próprio alvo e a linha que só tem o site fica de fora
se o vínculo for ambíguo.

O `Historico` agrupa por Workspace, `Alvo` (tipo e ID) e oferta.
Dentro de cada oferta, inclusive a ausência de oferta, repetições com o mesmo
resultado preservam a primeira linha e sua data. Se houver resultados opostos,
todas as linhas válidas do grupo recebem `conflito`. Uma linha já recusada
por outro motivo não altera o grupo.

`Historico.total` conta os registros depois do cabeçalho, inclusive linhas vazias.
É a soma dos registros aceitos e dos descartes. Uma quebra dentro de aspas
não começa outro registro. Cada descarte traz a primeira linha física (cabeçalho
na linha 1) e um código. Além dos motivos de resolução, há `largura_invalida`,
`sem_identidade`,
`identidade_invalida`, `resultado_invalido`, `data_invalida`, `repetido` e
`conflito`. Um arquivo vazio, sem registros, com erro de sintaxe do CSV ou sem
cabeçalho reconhecível gera `ErroHistorico`, sem resultado parcial. Os valores
comerciais ficam fora das mensagens e da representação de diagnóstico.
Os registros e apoiadores contêm referências restritas ao Workspace.
Não os envie a logs ou à exportação comercial.

## Contagem por oferta

`avaliar_criterios` recebe o histórico, um mapa de atributos por `registro.alvo`,
uma tupla de critérios, o `workspace_id` dos atributos e o inteiro positivo
`minimo_amostra`
da configuração. Use `oferta` para escolher o grupo. O padrão `None` seleciona
os registros sem oferta. O Workspace informado precisa coincidir com o do histórico.
Uma planilha sem resolução gera `historico_nao_resolvido`.

Para cada critério e resultado, `True` conta presença e inclui a referência em
`apoiadores`, `False` conta ausência e `None` ou chave ausente conta desconhecido.
O aviso da amostra é `insuficiente` abaixo do mínimo de registros aceitos.
No mínimo exato ele desaparece. O critério tem aviso próprio se os valores
conhecidos somarem menos que o mínimo ou se um dos grupos não tiver dado conhecido.

Com dados suficientes, a comparação usa a fração de presenças entre os valores
conhecidos de cada grupo. Por exemplo, em dados sintéticos, 1 de 2 ganhos e
2 de 4 perdidos dão a mesma proporção. Nesse caso e quando há aviso no critério,
`pode_ser_obrigatorio` e `pode_ser_impeditivo` são falsos. Frequência maior
nos ganhos habilita a primeira opção e maior nos perdidos habilita a segunda.
O cálculo não ativa nem grava um ICP.

Os [testes do histórico](../../tests/icp_historico/test_icp_historico.py) usam dados sintéticos.

## Parâmetros

`ler_parametros` lê [`parametros.json`](../../src/raio_x/icp_historico/parametros.json), que
segue no pacote instalado, ou outro arquivo no mesmo formato. As chaves são `versao`,
`hipotese`, `fonte` e `parametros`. Os valores atuais são hipótese sem medição (`hipotese`
verdadeiro, versão `h1`):

| Parâmetro | Valor | O que limita |
| --- | --- | --- |
| `minimo_amostra` | 10 | abaixo dele o aviso é `insuficiente` |
| `topo` | 20 | última posição do ranking contada em `no_topo` |
| `limite_de_tokens` | 75000 | soma das tentativas da proposta por IA |
| `tentativas` | 2 | chamadas à IA por proposta |
| `prazo_s` | 120 | segundos para a soma das tentativas |
| `maximo_de_linhas` | 2000 | linhas do histórico aceitas por quem chama |

O limite de tokens cobre duas tentativas com 40 candidatos do critério mais longo e dois papéis
permitidos, conferido por teste. É a reserva calculada antes da chamada, não um consumo medido.
Os valores são entregues a quem chama: nenhuma função deste documento os aplica sozinha. As
[rotas](#histórico-guardado-e-rotas-543) aplicam `maximo_de_linhas`, `minimo_amostra` e `topo`.

Arquivo ausente, JSON inválido, chave a mais, a menos ou repetida, tipo errado, texto em
branco e número menor que 1 levantam `ErroHistorico` com `configuracao_invalida`, sem o
conteúdo do arquivo.

## Teste de uma versão

`validar_versao(historico, observados, *, atendido, obrigatorios, impeditivos, workspace_id,
minimo_amostra, topo, posicoes=None, oferta=None)` testa os critérios de uma versão do cliente
ideal nos registros da oferta. Não grava, não consulta banco e não chama IA. Cada registro cai
em um grupo:

- `barrado`: algum obrigatório não é atendido ou algum impeditivo é atendido, mesmo que outro
  critério esteja sem dado;
- `sem_dado`: não foi barrado e falta dado em pelo menos um critério;
- `passa`: o resto.

O resultado traz, em `ganhos` e em `perdidos`, `total`, `passam`, `barrados`, `sem_dado`,
`com_posicao` e `no_topo`, e o `aviso` `insuficiente` quando a oferta tem menos registros que
`minimo_amostra`. `posicoes` liga o `Alvo` à posição no ranking, a partir de 1; `no_topo`
inclui a posição `topo`. Sem `posicoes`, `com_posicao` e `no_topo` são `None`, e não zero. Sem
nenhum critério, todos passam. Entrada fora do contrato levanta `ErroHistorico`.

## Contagens sem IA

`contar_candidatos(historico, observados, *, atendido, oferta, workspace_id, minimo_amostra)`,
em [`raio_x.proposta_icp_ia`](../../src/raio_x/proposta_icp_ia.py), devolve os candidatos com
as contagens (`contagens`) e `candidatos_omitidos`, sem provedor. `propor_icp` usa a mesma
função, então os números são iguais para a mesma entrada.

## Proposta de critérios por IA (#443)

`propor_icp`, em [`raio_x.proposta_icp_ia`](../../src/raio_x/proposta_icp_ia.py), recebe o
`Historico`, os valores observados por `Alvo` e campo, a oferta (`None` são as linhas sem
oferta), o `workspace_id` e o mínimo de amostra. A leitura do critério é injetada:
`atendido(criterio, valores)` devolve `True`, `False` ou `None`. Os testes usam
`criterios_icp.ler` e `criterios_icp.avaliar`. A função não grava nem ativa nada; o pedido pela
web está em [proposta pela web](#proposta-pela-web-544). No servidor a IA é só simulada; a rodada
com IA real é prova manual, e o custo não foi medido.

### Candidatos

A regra monta os candidatos só com valores observados nas empresas da oferta:

| Campo | Candidato | Valor aceito no texto |
| --- | --- | --- |
| `uf` | `um_de` | duas letras maiúsculas |
| `municipio_codigo` | `um_de` | 4 ou 7 dígitos |
| `cnae_principal` | `um_de` e `comeca_com` (2 primeiros dígitos) | 7 dígitos |
| `tipo_negocio` | `um_de` | `ecommerce`, `b2b_servicos`, `clinica`, `saas` ou `outro` |
| `telefone`, `email`, `perfil_social` | `presente` | o valor nunca é escrito |

Cada critério `um_de` leva um valor. Um valor fora do formato não vira candidato, mas segue
contando como valor observado: a empresa conta como ausência nos outros valores do campo.
Campo fora da tabela é ignorado. A contagem é a de `avaliar_criterios`, por registro do
histórico. Dentro de uma oferta a mesma empresa conta uma vez, mesmo em várias linhas do
arquivo, porque `resolver_historico` separa o excedente como `repetido` ou `conflito`
([resolução de identidade](#resolução-de-identidade)). Como `presente` sem
valor é desconhecido, e não ausência, a regra só permite o papel opcional nesses candidatos.

São no máximo 40 candidatos (`MAXIMO_DE_CANDIDATOS`). A ordem é: com amostra antes dos
insuficientes, depois os presentes em mais empresas e, no empate, o texto. Os que passam do
limite são contados em `candidatos_omitidos`.

### Consulta e conferência

A IA recebe, num bloco delimitado, o total de ganhos e perdidos e, por candidato com amostra,
o identificador, o critério, as contagens e os papéis que a regra permite. Não recebe `Alvo`,
Workspace, oferta, número de linha nem valor de contato ou perfil. O
[prompt](../../src/raio_x/prompts/proposta_icp.md) manda tratar o bloco como dado.

A resposta traz, por critério, `candidato`, `papel` (`obrigatorio`, `impeditivo` ou
`opcional`) e `justificativa`. Não há campo de contagem nem de empresa. A justificativa tem até
300 caracteres, passa pelo [filtro de texto da proposta de oportunidade](oportunidades.md#resultado)
e não pode ter caractere numérico. Número escrito por extenso passa. `tipo_negocio` nunca
tem `obrigatorio` entre os papéis permitidos, porque a estratégia não aceita.

Dois ou mais obrigatórios `um_de` do mesmo campo viram um só critério: os valores são unidos,
sem repetição e em ordem crescente, a contagem é refeita, o papel é conferido de novo e fica a
justificativa do primeiro da resposta. Se a união não puder ser obrigatória, ou se a repetição
usar outro operador, a resposta é recusada com `campo_repetido`. A união pode falhar quando uma
empresa tem mais de um valor observado num campo de um só valor: ela é desconhecida em cada
valor e conhecida na soma. Impeditivos do mesmo campo continuam separados: qualquer um barra.

Depois da união, o conjunto é conferido junto, com `validar_versao`: a empresa precisa atender
a todos os obrigatórios e a nenhum impeditivo. A resposta só vira proposta se pelo menos um
ganho da oferta passar. Ganho sem dado não conta como quem passa. Se nenhum passar, o código é
`nenhum_ganho_passa`. Resposta só com opcionais não barra ninguém e segue aceita.

Os limites de tokens, tentativas e prazo e o provedor aceito são os da
[proposta de oportunidade](oportunidades.md#limites).

### Resultado

`proposta` só existe com o código `proposta`. Ela traz a oferta, o tamanho dos grupos e, para
cada critério escolhido, o papel, a justificativa, as contagens e as empresas de origem
(`apoiadores`). Os critérios com pouca amostra entram no fim, com `insuficiente` e sem papel.
Os candidatos com amostra que a IA não escolheu ficam só em `contagens`.

| Código | Quando | Nova tentativa |
| --- | --- | --- |
| `proposta` | resposta aceita | não |
| `sem_candidato` | nenhum valor observado vira candidato; sem chamada e sem contagens | não |
| `amostra_insuficiente` | nenhum candidato tem amostra; sem chamada | não |
| `sem_proposta` | resposta válida e sem critério | não |
| `provedor_sem_teto` | provedor sem teto de saída; sem chamada | não |
| `limite_de_tokens` | o limite não cobre uma tentativa; sem chamada | não |
| `prazo_esgotado` | o prazo acabou | não |
| `falha_do_provedor` | exceção do provedor, inclusive recusa e saída fora do esquema | sim |
| `resposta_invalida` | o executor devolveu outro tipo ou uma instância que não passa no esquema | sim |
| `candidato_desconhecido` | identificador que não está na consulta | sim |
| `candidato_repetido` | o mesmo identificador duas vezes | sim |
| `campo_repetido` | obrigatórios do mesmo campo que não podem virar um | sim |
| `nenhum_ganho_passa` | nenhum ganho atende aos obrigatórios e impeditivos juntos | sim |
| `papel_nao_permitido` | obrigatório ou impeditivo que a regra não permite | sim |
| `justificativa_recusada` | texto em branco, com número ou recusado pelo filtro | sim |

Qualquer defeito recusa a resposta inteira. O log leva só o código e as tentativas. Entrada
fora do contrato levanta `ErroHistorico` (limite inválido, `ValueError`) antes de qualquer
chamada. O conjunto de avaliação está em
[`eval_set.json`](../../tests/proposta_icp_ia/eval_set.json), junto dos
[testes](../../tests/proposta_icp_ia/test_proposta_icp_ia.py).

## Histórico guardado e rotas (#543)

[`raio_x.execucao.historico_icp`](../../src/raio_x/execucao/historico_icp.py) guarda o
histórico importado, liga cada linha a uma empresa a cada leitura e testa uma versão salva do
cliente ideal. `raio-x web` o liga ao banco da `--saida` e, com `--catalogo`, ao Catálogo
público.

### O que fica guardado

Um histórico por Workspace, nas tabelas da migração `0021`
([banco transacional](persistencia-sqlite.md)). Da linha aceita: número, tipo e valor da
referência (CNPJ ou domínio), resultado, oferta e data. Da linha recusada: número e código. O
arquivo e as outras colunas não são guardados nem vão para o log. Nada gravado é alterado: a
troca e a remoção apagam o histórico e as propostas, com `secure_delete` e compactação do
arquivo em seguida; com o banco em uso, a compactação fica para depois, como diz o
[banco transacional](persistencia-sqlite.md). As versões salvas do cliente ideal continuam.

### Ligação com empresas

É refeita a cada leitura, numa foto só do banco, e nunca é gravada. O número de consultas não
depende do número de linhas. A importação não cria Lead, empresa, investigação nem item de fila.

| Referência | Liga a | Descarte |
| --- | --- | --- |
| CNPJ | a Unidade do Workspace; senão, a do Catálogo público, só em memória | em nenhum dos dois: `alvo_nao_resolvido` |
| Domínio | a Empresa do Workspace que tem o domínio: a única Unidade dela ou, sem Unidade, a Empresa | nenhuma Empresa, ou domínio de plataforma de terceiro: `alvo_nao_resolvido`; mais de uma Empresa ou Unidade: `alvo_ambiguo` |

No teste, vale o valor do Workspace, pela regra dos gates: observado, de fato e dentro do
prazo. Conflito fica sem dado. No que falta ou venceu, estado, município e atividade principal
vêm do Catálogo público; os outros campos ficam sem dado. O tipo de negócio é o da última
preparação concluída.

Quem precisa dessa ligação no serviço (a #544) abre `HistoricoDoIcp.foto()` e, dentro dela,
chama `ligado(arm, publicado, oferta, campos=...)`: recebe as linhas da oferta já ligadas, o
valor de cada campo por empresa e a versão do catálogo. As linhas recusadas pelo leitor não
têm oferta e ficam de fora. A regra de critério atendido é `atendido`, e o teste por versão
usa o mesmo caminho.

### Rotas

| Rota | Sucesso |
| --- | --- |
| `GET /api/icp/historico` | 200: `historico` (nulo sem nenhum), `parametros`, `catalogo_ligado`, `ia_configurada` |
| `POST /api/icp/historico?substitui=ID` | 201 com o corpo do `GET`; o CSV vai no corpo, com `Content-Type: text/csv` |
| `DELETE /api/icp/historico/{id}` | 204 |
| `GET /api/icp/historico/teste?versao=N&oferta=TEXTO` | 200; sem `oferta`, as linhas sem oferta |

Das rotas desta tabela, nenhuma resposta traz CNPJ, domínio ou outro valor de linha além da
oferta: só contagens e números de linha. As de [proposta](#proposta-pela-web-544) trazem a
`referencia` de cada empresa da amostra. Nenhuma exportação leva dado do histórico.

- **Leitura:** `total` é `aceitos` mais a soma dos `descartes`, que juntam os do arquivo e os
  da ligação. Cada descarte traz até 50 números de linha. `ofertas` lista toda oferta do
  arquivo, também a que não ligou nenhuma linha; `aviso` é `insuficiente` abaixo de
  `minimo_amostra`. `ia_configurada` é verdadeiro só com o Anthropic ativo e com chave, o
  único provedor com teto de tokens.
- **Envio:** se já há um histórico, `substitui` precisa ser o id dele, e a troca é uma
  transação só. Sem histórico, `substitui` é ignorado. O limite de `maximo_de_linhas` conta
  também as linhas recusadas.
- **Teste:** a conta é a de [`validar_versao`](#teste-de-uma-versão), sobre a versão do cliente
  ideal pedida (também rascunho). A posição vem do ranking vigente da oferta do Portfólio cujo
  id ou nome é igual ao texto do arquivo, e só quando ele usou essa versão. Sem posição,
  `ranking`, `com_posicao` e `no_topo` são nulos e `motivo_sem_ranking` é `sem_oferta`,
  `oferta_fora_do_portfolio` (nenhuma ou mais de uma), `sem_ranking` ou
  `ranking_de_outra_versao`. `versao_catalogo` diz qual publicação do Catálogo foi lida.

### Erros

O corpo é `{"detail": {"codigo", "mensagem", "linha"?}}` e não repete o valor recebido.
`linha` só aparece no 422 do arquivo.

| Status | Códigos |
| --- | --- |
| 404 | `historico_inexistente`, `versao_inexistente`, `oferta_inexistente` |
| 409 | `historico_ja_existe` |
| 413 | `csv_grande`: acima de 5 MiB, a leitura para no limite |
| 415 | `tipo_invalido`: recusado antes de ler o corpo |
| 422 | `csv_vazio`, `csv_invalido`, `sem_registros`, `cabecalho_invalido`, `coluna_duplicada`, `separador_ambiguo`, `historico_grande`, `pedido_invalido` |
| 500 | `historico_falhou` |
| 503 | `historico_indisponivel` (sem banco), `banco_ocupado`, `fonte_indisponivel` (Catálogo configurado que não abre) |

## Proposta pela web (#544)

[`raio_x.execucao.proposta_icp`](../../src/raio_x/execucao/proposta_icp.py) junta o histórico
guardado, a [proposta por IA](#proposta-de-critérios-por-ia-443) e a gravação. A IA é a mesma da
análise: Anthropic ativa e com chave.

| Rota | Sucesso |
| --- | --- |
| `GET /api/icp/historico/proposta?oferta=TEXTO` | 200, sem chamada à IA; sem `oferta`, as linhas sem oferta |
| `POST /api/icp/historico/proposta` com `{"oferta": null, "limite_de_tokens": 75000}` | 200 com o corpo do `GET` e `tentativa` (`codigo`, `tentativas`, `tokens_reservados`) |

- **Contagens:** `ganhos`, `perdidos`, `contagens` e `candidatos_omitidos` são os de
  [`contar_candidatos`](#contagens-sem-ia). Sem candidato, `contagens` vem vazia.
- **Empresas:** uma entrada por empresa da amostra, com `linha`, `resultado`, `referencia` e
  `company_id`. O `company_id` é o da Empresa na base, também quando a linha liga a uma Unidade
  dela; é nulo quando a linha só existe no Catálogo público.
- **Última proposta:** `ultima` é a mais nova da oferta no histórico atual, ou nulo. Só
  `criterio`, `papel` e `justificativa` ficam gravados. Contagens, `linhas`, `aviso` e `teste`
  são refeitos a cada leitura, com a base do momento. `linhas` cita as empresas que atendem ao
  critério. No fim vêm os candidatos com pouca amostra, com `papel` e `justificativa` nulos.
- **Teste:** `teste` aplica os obrigatórios e os impeditivos juntos, com `validar_versao`, sem
  posição de ranking. Os números são os do teste de uma versão salva com os mesmos critérios.
- **Pedido:** uma proposta por vez, sem fila. A trava vale para um servidor em execução, e não há
  intervalo mínimo: cada pedido confirmado é uma consulta nova, com até
  [`tentativas`](#parâmetros) chamadas à IA. Nenhuma conexão nem transação fica aberta durante a
  chamada. Só o código `proposta` grava, antes da resposta; nos outros, a última proposta fica.
  Se o histórico for trocado ou removido durante a chamada, nada é gravado e a resposta é
  `historico_mudou`. Se a leitura logo depois de gravar falhar, a resposta é erro, mas a proposta
  fica guardada: abrir a página de novo mostra a última da oferta, sem pedir outra.
- **Prazo:** o [`prazo_s`](#parâmetros) vale para a soma das tentativas e vai ao provedor como
  tempo limite de cada operação de rede. Uma resposta que chega aos poucos pode passar dele e,
  quando chega tarde, é descartada como `prazo_esgotado`.
- **ICP:** nenhuma das duas rotas cria, altera ou ativa uma versão do cliente ideal.

| Status | Códigos |
| --- | --- |
| 404 | `historico_inexistente`, `oferta_inexistente` |
| 409 | `proposta_em_andamento`, `historico_mudou` |
| 422 | `limite_invalido` (abaixo de 1 ou acima de `limite_de_tokens`; sem chamada), `pedido_invalido` |
| 500 | `historico_falhou` |
| 503 | `ia_indisponivel`, `historico_indisponivel`, `banco_ocupado`, `fonte_indisponivel` |
