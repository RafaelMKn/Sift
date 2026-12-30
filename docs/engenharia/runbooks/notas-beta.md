# Sift v0.1.0 (Beta): notas da versão

O Sift avalia empresas pelos sites delas e mostra quais vale a pena abordar, com o trecho que sustenta cada ponto. Cada empresa avaliada é um **Lead**. Este é um Beta: roda na sua máquina.

## O que dá para fazer

- **Analisar um site ou uma lista deles.** Em **Consulta**, informe um endereço. Em **Fila**, informe um endereço ou envie uma planilha CSV com a coluna `URL`, acompanhe o lote e baixe o resultado. O Raio-X avalia cada empresa em Comercial, Customer Success, Suporte e Risco, com o trecho do site que sustenta cada ponto.
- **Procurar empresas.** Em **Prospectar**, monte o plano, confira a prévia, escolha as empresas, confirme os sites e o limite e acompanhe a investigação.
- **Conhecer cada empresa.** Em **Empresas**, cada dado tem fonte e data, e a parte **Gates** mostra os critérios para abordar, cada um com o motivo.
- **Montar listas e exportar.** Em **Listas**, veja os Leads prontos para abordagem de cada oferta, leia o briefing (o resumo da oportunidade), registre a entrega, bloqueie um contato e exporte em CSV, conferindo a prévia antes.
- **Cuidar das suas ofertas.** Em **Fit com portfólio**, cadastre o que você vende e veja o encaixe entre ofertas e Leads, com o sinal que sustenta cada nota.
- **Definir o cliente ideal.** Em **Estratégia**, diga quem é o cliente ideal, a partir de que nota uma empresa passa e o que pesa na ordem da fila, vendo a prévia antes de ativar. Com o seu histórico de vendas (CSV com ganhos e perdidos), o Sift mostra as contagens e testa o cliente ideal nele. Se você pedir e confirmar, a IA propõe um.

## Antes de usar com empresas reais

- **Pedido para apagar um telefone ou e-mail:** há um comando, rodado no terminal com a aplicação parada. Primeiro ele mostra o que vai mudar e só apaga quando você confirma. Ele apaga todos os telefones e e-mails da empresa ou unidade escolhida, inclusive os de atendimento, e o mesmo contato das outras que o tenham; todas ficam fora das prontas para abordagem e da exportação enquanto a exclusão valer. Nesse tempo, uma leitura de site que o Sift liga a uma delas, pelo cadastro, pelo site ou pelo CNPJ, é recusada, e as páginas que ela guardou são descartadas, salvo as que já serviam a outra sem exclusão. Se esse descarte for interrompido, o Sift o retoma sozinho; com a leitura de sites desligada, uma página pode ficar guardada até a leitura ser ligada de novo. **O que é apagado não volta**, e **os backups antigos ainda têm o contato**. Antes de apagar, bloqueie o contato, porque uma empresa lida depois pode trazê-lo de novo, e siga [Apagar um contato](operacao-beta.md#apagar-um-contato).
- Siga a [checklist de leitura real, piloto e dado real](checklist-release-beta.md#leitura-real-piloto-e-dado-real).
- A investigação só lê sites depois que você [liga a leitura](operacao-beta.md#ligar-e-desligar-a-leitura-de-sites). A **Consulta** e a **Fila** leem o site na hora, mesmo com ela desligada: informe só sites que você pode ler.
- Leia o arquivo exportado antes de usar ou compartilhar.

## O que o Beta não faz e limites conhecidos

- Não tem login: não abra o Sift à rede ([detalhes](operacao-beta.md#antes-de-começar)).
- Sem chave de IA, a coleta funciona, mas o Raio-X fica pendente, nenhum Lead fica pronto para abordagem e as **Listas** não têm o que exportar ([configurar a IA](../../instalacao.md#configurar-a-ia)).
- A hipótese de oportunidade e a proposta de cliente ideal pelo histórico só funcionam com a Anthropic ([detalhes](../../instalacao.md#configurar-a-ia)).
- A procura de empresas precisa de um [catálogo](../../instalacao.md#catálogo-de-empresas), que não vem com o Sift.
- Comece com até 100 empresas por prospecção ([medição](../investigacao.md#tempo-da-leitura-471)).
- Cada arquivo exportado leva até 500 Leads; uma lista maior precisa ser dividida ([medição](https://github.com/RafaelMKn/Sift/issues/509#issuecomment-8136338238)).
- Depois de mudar uma oferta, espere a reavaliação terminar antes de mudar de novo ([limite conhecido](operacao-beta.md#durante-o-piloto)).
- Ainda não foram medidos quanto leva coletar sites de verdade, quanto custa a IA e que máquina é necessária ([pendências](operacao-beta.md#pendências-do-beta)).

## Fontes e créditos

- **O Beta não lê os termos de uso dos sites. Respeitá-los é responsabilidade do operador**, ou seja, de quem usa o Sift.
- **A coleta do Beta é só HTTP, sem navegador:** o que só aparece com JavaScript fica de fora ([política de fontes](operacao-beta.md#política-de-fontes-em-resumo)).
- "Fonte: Receita Federal do Brasil, dados abertos do CNPJ".
- "Dados do OpenStreetMap e seus contribuidores, licença ODbL: <https://opendatacommons.org/licenses/odbl/1-0/>".
- No arquivo exportado, o crédito sai na coluna [`atribuicao`](../exportacao.md#atribuição-das-fontes).

## Instalar, atualizar e voltar

- [Instalar](../../instalacao.md), [atualizar](operacao-beta.md#atualizar) e [voltar de versão](operacao-beta.md#voltar-de-versão).
- A instalação foi ensaiada em Linux e em máquinas de teste com Mac (chip Apple) e Windows Server, não no computador de uso.
- Usou o comando da zona de abertura com `--cnpj` numa versão antiga? Pode haver no disco um arquivo com razão social e CPF, que o Sift não apaga: veja [arquivos antigos com razão social e CPF](operacao-beta.md#arquivos-antigos-com-razão-social-e-cpf).
