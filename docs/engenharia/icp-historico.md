# Histórico comercial para o ICP

O pacote [`icp_historico`](../../src/raio_x/icp_historico/) lê o CSV de um
Workspace e compara critérios entre clientes ganhos e perdidos. A [#318](https://github.com/RafaelMKn/Sift/issues/318)
cobre as contas em memória. A investigação dos clientes, a proposta por IA,
a aprovação e a validação do ranking são etapas distintas da
[ADR 0009, seção 4](../adr/0009-escopo-de-produto-do-beta.md#4-icp-proposto-pela-ia-a-partir-de-clientes-ganhos-e-perdidos).

## Leitura

`ler_csv_historico(workspace_id, conteudo)` recebe bytes em UTF-8 com ou sem
BOM ou, se a decodificação falhar, Latin-1. O limite é 5 MiB. O leitor detecta
vírgula, ponto e vírgula, tabulação ou barra vertical pelo cabeçalho. Ignora
caixa, acentos e pontuação nos títulos e descarta as colunas desconhecidas.
Duas colunas para o mesmo campo tornam o cabeçalho ambíguo.

| Campo | Exemplos de cabeçalho | Regra |
| --- | --- | --- |
| CNPJ | CNPJ, CNPJ completo | Valida os dígitos do número completo, com ou sem máscara. |
| Site | Site, Website, URL, Domínio | Extrai o domínio registrável de um host ou URL HTTP(S). Descarta caminho e consulta. |
| Resultado | Resultado, Situação, Status, Desfecho | Aceita ganho, ganha, won, perdido, perdida ou lost, sem distinguir caixa. |
| Oferta | Oferta, oferta_id, Produto, Serviço | Opcional. Preserva caixa e remove espaços nas pontas. |
| Data | Data, Data de fechamento | Opcional. Aceita AAAA-MM-DD ou DD/MM/AAAA. |

Cada registro precisa de CNPJ ou site e de resultado. Todo campo de identidade
preenchido deve ser válido. A chave na planilha é o CNPJ completo quando
informado, ou o domínio quando falta o CNPJ. Uma linha identificada por site
não comprova o vínculo com um CNPJ. Empresas que informam CNPJs distintos
continuam separadas mesmo que compartilhem o site. Essa referência local inclui
o Workspace e não cria um cadastro de [Empresa](../../CONTEXT.md).

Dentro de cada oferta, inclusive a ausência de oferta, repetições com o mesmo
resultado preservam a primeira linha e sua data. Se houver resultados opostos,
todas as linhas válidas do grupo recebem `conflito`. Uma linha já recusada
por outro motivo não altera o grupo.

`Historico.total` conta os registros depois do cabeçalho, inclusive linhas vazias.
É a soma dos registros aceitos e dos descartes. Uma quebra dentro de aspas
não começa outro registro. Cada descarte traz a primeira linha física (cabeçalho
na linha 1) e um código entre `largura_invalida`, `sem_identidade`,
`identidade_invalida`, `resultado_invalido`, `data_invalida`, `repetido` e
`conflito`. Um arquivo vazio, sem registros, com erro de sintaxe do CSV ou sem
cabeçalho reconhecível gera `ErroHistorico`, sem resultado parcial. Os valores
comerciais ficam fora das mensagens e da representação de diagnóstico.
Os registros e apoiadores contêm referências restritas ao Workspace.
Não os envie a logs ou à exportação comercial.

## Contagem por oferta

`avaliar_criterios` recebe o histórico, um mapa de atributos por `registro.empresa`,
uma tupla de identificadores de critério e o inteiro positivo `minimo_amostra`
da configuração. Use `oferta` para escolher o grupo. O padrão `None` seleciona
os registros sem oferta. Atributos de outro Workspace geram recusa.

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
