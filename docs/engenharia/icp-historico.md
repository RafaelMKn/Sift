# Histórico comercial para o ICP

O pacote [`icp_historico`](../../src/raio_x/icp_historico/) lê o CSV de um
Workspace e compara critérios entre clientes ganhos e perdidos. A [#318](https://github.com/RafaelMKn/Sift/issues/318)
cobre as contas em memória. A investigação dos clientes, a proposta por IA,
a aprovação e a validação do ranking são etapas distintas da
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
