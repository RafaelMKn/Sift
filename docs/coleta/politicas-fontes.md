# Manifesto de política por fonte e inventário de direitos de uso

Versão 2, termos lidos em **2026-12-11**.

Este manifesto diz, para cada fonte candidata do laboratório de scrapers e benchmark, o que os termos de uso e as licenças permitem antes de qualquer coleta ou benchmark. É pesquisa documental: nenhuma coleta, scraping, conta, chave de API ou contrato foi usado para produzi-lo. Cada afirmação cita a fonte primária lida, com a data de acesso. A versão 2 registra as decisões do responsável pelo produto e o resultado da pesquisa de canais oficiais (busca web, Instagram, Reclame Aqui e BrasilAPI).

Matriz go/no-go das fontes condicionais, com evidência: [Fontes condicionais](fontes-condicionais.md).

O [registro de um agente na #54](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-7978342640) condicionou a entrada do CNES no Beta à leitura do dicionário e à confirmação da licença, só para pessoa jurídica. Na [verificação documental de 2026-12-23](fontes-de-nicho-e-reputacao.md#cnes-cadastro-nacional-de-estabelecimentos-de-saúde), o time considerou as condições atendidas mesmo sem a versão da licença. A [decisão posterior do Tech Lead, agente de IA](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-7989500127) confirmou que a falta da versão não impede o conector e exigiu crédito sempre visível, CNPJ próprio válido e teste sintético antes de qualquer carga real.

Diretórios de nicho e avaliações (estudo): [Fontes de nicho e reputação](fontes-de-nicho-e-reputacao.md).

## Regras de leitura

- **Status** usa só quatro valores:
  - `permitido`: a licença ou o termo autoriza o uso pretendido, com as condições anotadas.
  - `só com API/contrato`: o termo proíbe a coleta direta, mas há canal oficial (API, licença ou contrato) que precisa ser contratado e aprovado antes.
  - `proibido`: o termo proíbe a coleta automatizada e não foi lido canal oficial que cubra o uso do Sift.
  - `não testável`: não há permissão clara. Fica fora do benchmark até haver decisão.
- `a confirmar` marca o ponto ambíguo ou não lido. Termo ambíguo **não** vale como permissão. Cada `a confirmar` traz entre parênteses o número da pergunta (P1 a P15) na seção "Perguntas a confirmar", e cada pergunta aponta de volta para onde aparece.
- `não documentado` quer dizer que a página lida não fala do assunto. Não é permissão.
- robots.txt não é autorização de acesso: a RFC 9309 diz que essas regras "não são uma forma de autorização de acesso" ([RFC 9309, seção 2](https://www.rfc-editor.org/rfc/rfc9309.html), acesso em 2026-12-11). Respeitar o robots.txt é condição mínima, não suficiente.
- Dados pessoais seguem a LGPD. O tratamento de dado de acesso público "deve considerar a finalidade, a boa-fé e o interesse público que justificaram sua disponibilização" (art. 7º, §3º), e a dispensa de consentimento para dados "tornados manifestamente públicos pelo titular" mantém os direitos do titular e os princípios da lei (art. 7º, §4º) ([Lei 13.709/2018](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm), acesso em 2026-12-11).
- Status e decisões não são parecer jurídico.
- Mudar a política de uma fonte já coletada para restrita, qualquer que seja a fonte, exige antes a [#456](https://github.com/RafaelMKn/Sift/issues/456).

## Decisões registradas

Registradas em 11/12/2026. O manifesto segue estas decisões; quando a decisão deixa um ponto em aberto, ele continua `a confirmar`. "Decisão N" (1 a 10) é a tabela de decisões abaixo; "etapa 2" é o quadro de decisões da etapa 2; Instagram e Reclame Aqui estão no quadro seguinte. Fora das decisões posteriores da #54 citadas acima e da [atribuição do OpenStreetMap](#atribuição-do-openstreetmap-p2), tudo o que não está nessas tabelas é **proposta** ou recomendação do time e não vale como decisão.

Dez decisões sobre as dez perguntas da versão 1:

| # | Tema | Decisão |
|---|---|---|
| 1 | Sites das empresas | Só páginas públicas sem login, quando o robots.txt permite e o termo do site não proíbe, sem contornar captcha ou bloqueio. Limite de 1 requisição por segundo por domínio, ou o `Crawl-delay`, se for maior. |
| 2 | RFB/CNPJ, sócios pessoa física | Podem ser tratados e exportados, com base na LGPD (art. 7º, §3º). |
| 3 | RFB/CNPJ, licença | Usar o texto de atribuição do dados.gov.br e confirmar a versão da licença CC com a fonte. |
| 4 | OpenStreetMap | Exportar os campos do OSM sob a ODbL (mesma licença na base entregue, com atribuição). |
| 5 | Busca web | Pesquisar 1 ou 2 provedores de busca por API (termos e preço) e comparar. Nada é contratado. |
| 6 | Google Maps | Não contratar. Fora do Beta. |
| 7 | Instagram e Reclame Aqui | Avaliar os canais oficiais (ler termos, sem contratar). Raspagem segue proibida. |
| 8 | CNPJ.biz | Substituir pela BrasilAPI (CNPJ), depois de ler termos e limites. |
| 9 | Crawl4AI | Não usar. A extração de sites fica com HTTPX + lxml/Extruct. |
| 10 | BrasilAPI no `geocodificar` | Incluir como fonte depois de ler termos e limites. |

Decisões da etapa 2 das fontes (tratam dos itens 5, 7, 8 e 10 da tabela acima):

| Tema | Decisão |
|---|---|
| Busca web | Brave **só de forma transitória**, para descobrir URLs. Os resultados da busca não são armazenados nem exportados; o que fica é o conteúdo coletado da própria fonte, com a regra de coleta de sites (1 req/s ou `Crawl-delay`). |
| Instagram e Reclame Aqui | **Avaliar mais.** Antes de decidir, nova rodada de pesquisa sobre canais oficiais, termos e custo. **Até lá, os dois ficam fora do benchmark.** A rodada foi feita e a decisão está no quadro seguinte. |
| BrasilAPI (CNPJ) | Só para **consulta avulsa**. O volume vem do **dump da RFB**. |
| BrasilAPI (`geocodificar`) | **Desligado.** Usa-se o **centroide do município**. |

Decisões sobre Instagram e Reclame Aqui (vêm da rodada extra pedida na etapa 2 e substituem o item 7 para essas duas fontes):

| Fonte | Decisão |
|---|---|
| Instagram | **Beta:** o Sift não consulta o Instagram. Guarda só o link ou @ que o site da empresa publica, como dado do site. **Depois do Beta:** o time inicia a verificação de empresa e o App Review na Meta. Antes de qualquer integração, a Meta precisa confirmar por escrito que a qualificação de leads B2B para o cliente é finalidade permitida. |
| Reclame Aqui | **Fora do Beta, sem contato com o RA por enquanto.** O canal oficial (RA Data Hub) fica registrado para reavaliação futura. |

### Respostas sobre as fontes condicionais

Respostas do mantenedor a perguntas da seção [Perguntas a confirmar](#perguntas-a-confirmar), **registradas por agente** (Tech Lead, IA) na [#53](https://github.com/RafaelMKn/Sift/issues/53): o texto não é do mantenedor. Nenhuma resposta muda o status de uma fonte.

| P | Resposta registrada | Data e fonte |
|---|---|---|
| P7 | BrasilAPI CNPJ: 1 requisição por segundo, sempre uma consulta por ação do usuário e sem lote. Sem cache. | Respondida em 22/12/2026 ([registro](https://github.com/RafaelMKn/Sift/issues/53#issuecomment-7970133180)). |
| P8 | BrasilAPI CNPJ: só consulta avulsa. A resposta não é guardada nem exportada; sem cache. | Decisão de 21/12/2026, registrada em 22/12/2026 ([registro](https://github.com/RafaelMKn/Sift/issues/53#issuecomment-7968920104)), e confirmada em 22/12/2026 ([registro](https://github.com/RafaelMKn/Sift/issues/53#issuecomment-7970133180)). |
| P12 | Google Maps: fora do Beta. | Decisão de 21/12/2026, registrada em 22/12/2026 ([registro](https://github.com/RafaelMKn/Sift/issues/53#issuecomment-7968920104)). |
| P13 | Instagram: só o link que o site da empresa publica. A resposta não informa o limite numérico de Business Discovery. | Decisão de 21/12/2026, registrada em 22/12/2026 ([registro](https://github.com/RafaelMKn/Sift/issues/53#issuecomment-7968920104)). |
| P14 | Instagram: só o link que o site da empresa publica. A resposta não traz confirmação da Meta. | Decisão de 21/12/2026, registrada em 22/12/2026 ([registro](https://github.com/RafaelMKn/Sift/issues/53#issuecomment-7968920104)). |

### Atribuição do OpenStreetMap (P2)

Decisão do Tech Lead, agente de IA, por delegação do Rafael em 22/12/2026, registrada na [#531](https://github.com/RafaelMKn/Sift/issues/531). O texto não é do mantenedor.

- **Texto único:** `Dados do OpenStreetMap e seus contribuidores, licença ODbL: https://opendatacommons.org/licenses/odbl/1-0/`. Ele vai no manifesto e no `LICENCAS.md` de cada versão do [catálogo](../engenharia/catalogo.md) e na coluna `atribuicao` da [exportação](../engenharia/exportacao.md).
- **Separação das fontes:** a coluna `atribuicao` basta. A exportação não leva um arquivo de licenças à parte.
- **Limite:** o guia de base coletiva não trata da coluna que mistura OpenStreetMap e outra fonte, como `nome`. Uma lista entregue a terceiros pode ter de sair inteira sob a ODbL. A decisão 4 já aceita a ODbL nos campos do OpenStreetMap.

Textos oficiais, lidos em 27/12/2026. O uso interno fica fora dessa exigência. Isto é leitura de agente, não parecer jurídico.

- [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), item 4.2.b: a base entregue leva uma cópia da licença, ou o endereço dela.
- [Guia de atribuição da OSMF](https://osmfoundation.org/wiki/Licence/Attribution_Guidelines), seção "Databases": crédito ao OpenStreetMap e o texto da ODbL ou um link, num lugar em que a pessoa procuraria.
- [Guia de base coletiva da OSMF](https://osmfoundation.org/wiki/Licence/Community_Guidelines/Collective_Database_Guideline_Guideline): trata de quando as outras fontes ficam fora da ODbL.

## Resumo

| Fonte | Status | No Beta | Coleta automatizada | Exportação ao cliente | Fonte primária |
|---|---|---|---|---|---|
| Dados abertos RFB/CNPJ | `permitido` | Sim | Download dos arquivos abertos | Sim, com atribuição, inclusive sócios pessoa física (decisão 2) | [dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/cadastro-nacional-da-pessoa-juridica---cnpj) |
| OpenStreetMap (Geofabrik + Pyosmium) | `permitido` | Sim | Download de extratos | Sim, sob a ODbL com atribuição (decisão 4) | [OSM Copyright](https://www.openstreetmap.org/copyright), [Geofabrik](https://www.geofabrik.de/data/download.html) |
| CNES (estabelecimentos) | `permitido` só com CNPJ próprio válido e atribuição | Leitor sintético desligado | Sem coleta nem descoberta | Sem exportação | [Conjunto do CNES](https://dados.gov.br/dados/conjuntos-dados/cnes-cadastro-nacional-de-estabelecimentos-de-saude) |
| Sites das empresas | `permitido` só dentro da regra aprovada (decisão 1) | Sim | HTTPX + lxml/Extruct; 1 req/s por domínio ou `Crawl-delay` | Exportar só dados de contato institucional ([P4](#perguntas-a-confirmar)) | [RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html), [LGPD](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm) |
| Busca web: Brave Search API | `só com API/contrato` | Só transitório (etapa 2) | Só pela API, para descobrir URLs | Não: resultado não pode ser guardado nem exportado | [Termos Brave](https://api-dashboard.search.brave.com/documentation/resources/terms-of-service) |
| Busca web: Exa | `só com API/contrato` | Não (a etapa 2 escolheu o Brave) | Só pela API | `a confirmar` (P11; termos silenciosos) | [Termos Exa](https://exa.ai/assets/Exa_Labs_Terms_of_Service.pdf) |
| Busca web: Google, Bing | `não testável` | Não | Scraping do buscador proibido; API do Google fechada a novos clientes; API do Bing encerrada | Não se aplica | [Termos Google](https://policies.google.com/terms?hl=en), [Custom Search](https://developers.google.com/custom-search/v1/overview), [Bing](https://learn.microsoft.com/en-us/lifecycle/announcements/bing-search-api-retirement) |
| Agregadores de links (Linktree) | `proibido` | Não | Proibida | Não | [Termos Linktree](https://linktr.ee/s/terms) |
| Google Maps | `só com API/contrato` | Não (decisão 6) | Scraping proibido | Proibido copiar e guardar nomes, endereços e avaliações | [Maps Platform Terms](https://cloud.google.com/maps-platform/terms) |
| Instagram | `proibido` (coleta direta) | Não consulta; só link ou @ publicado no site da empresa (decisão) | Proibida sem permissão escrita da Meta | Proibida a transferência a terceiros | [Termos Instagram](https://help.instagram.com/581066165581870), [Meta ADC Terms](https://www.facebook.com/legal/automated_data_collection_terms) |
| LinkedIn | `proibido` | Não | Proibida | Proibida | [Contrato do Usuário](https://www.linkedin.com/legal/user-agreement) |
| Reclame Aqui | `proibido` (raspagem) | Não, sem contato (decisão) | Proibida | Proibida sem autorização escrita | [Termos de Uso](https://www.reclameaqui.com.br/termos-de-uso/) |
| BrasilAPI: CNPJ | `permitido` só para consulta avulsa | Sim, só avulsa (etapa 2) | Consulta por CNPJ; varredura e lote proibidos pelo serviço | Não: a resposta não é guardada nem exportada ([P8](#respostas-sobre-as-fontes-condicionais)) | [BrasilAPI](https://brasilapi.com.br/), [Minha Receita](https://minhareceita.org/) |
| BrasilAPI: CEP e geocodificação | Desligada (etapa 2) | Não; usa o centroide do município (etapa 2) | Não se aplica | Não se aplica | [BrasilAPI](https://brasilapi.com.br/) |
| CNPJ.biz | Descartada | Não | Não se aplica | Não se aplica | [robots.txt](https://cnpj.biz/robots.txt) |

## Fontes sem adaptador

### CNES (estabelecimentos)

O [leitor local](fontes-de-nicho-e-reputacao.md#leitor-sintético-desligado) só processa CSV sintético. Cada registro exige CNPJ próprio válido e inclui "Fonte: CNES, Ministério da Saúde", o link do conjunto e a data do arquivo. O CNES fica fora da descoberta e das políticas aceitas pelos adaptadores de pistas. Registrar a fonte aqui não habilita coleta, exportação ou carga real.

## Fontes

### Dados abertos RFB/CNPJ

| Campo | Valor |
|---|---|
| Base legal/termos | Conjunto "Cadastro Nacional da Pessoa Jurídica - CNPJ", publicado pela RFB no Portal de Dados Abertos. A página indica "Aberto", atualização mensal, última extração em 16/11/2026. |
| Licença | "Creative Commons Attribution", sem versão indicada na página do conjunto. Decisão 3: usar o texto de atribuição do dados.gov.br e confirmar a versão com a fonte. Versão e texto exato: `a confirmar` (P1). |
| Coleta automatizada | Download dos arquivos ZIP publicados. Não há consulta a páginas de terceiros. Para volume, é a fonte do Sift (também o caminho da BrasilAPI de CNPJ, que fica só para consulta avulsa; etapa 2). |
| Limites | Limite de taxa e robots.txt do servidor de arquivos: `não documentado` na página lida. |
| Retenção | A licença não fixa prazo. Versão em uso e anterior pela [poda do catálogo](../engenharia/catalogo.md#reverter-e-podar) (P3). |
| Dados pessoais | O conjunto traz duas notas técnicas sobre confidencialidade (RFB/Cocad nº 47/2024 e nº 86/2024). O quadro de sócios pode incluir pessoas físicas: tratamento sujeito à LGPD, art. 7º, §3º. |
| Exportação ao cliente | Sim, com atribuição à RFB, incluindo sócios pessoa física (decisão 2). |
| Status | `permitido` (download do conjunto aberto, com atribuição). |
| Fonte primária | [Portal de Dados Abertos: CNPJ](https://dados.gov.br/dados/conjuntos-dados/cadastro-nacional-da-pessoa-juridica---cnpj), acesso em 2026-12-11 (licença, periodicidade, notas técnicas listadas em "Recursos"). |

Biblioteca candidata: dockdb-cnpj (ver "Bibliotecas candidatas"). O comando opcional `geocodificar` fica desligado (etapa 2; ver "BrasilAPI: CEP e geocodificação").

Recorte do catálogo do Beta por atividade: [Tipo de negócio e CNAE](cnae-tipos-de-negocio.md).

### OpenStreetMap (Geofabrik + Pyosmium)

| Campo | Valor |
|---|---|
| Base legal/termos | Dados OSM licenciados pela OSMF sob a ODbL. É livre copiar, distribuir e adaptar com crédito a "OpenStreetMap e seus contribuidores". Resultado alterado ou derivado só pode ser distribuído sob a mesma licença. |
| Licença | Open Database License 1.0 (dados); a Geofabrik repete: "Derived databases have to retain the same license". |
| Coleta automatizada | Download de extratos `.osm.pbf` do servidor gratuito da Geofabrik (Brasil: arquivo de cerca de 2,0 GB, atualização diária). Processamento local com Pyosmium. |
| Campos do ponto | O [catálogo](../engenharia/catalogo.md#importador-do-osm-parte-3) usa o limite administrativo de nível 8 do extrato para localizar o município e obtém código e nome no recorte da Receita da mesma UF. De `website` e `contact:website` conserva o domínio registrável como sugestão atribuída ao OpenStreetMap. Descarta as etiquetas de telefone e e-mail e a URL completa antes de gravar os extratos reduzidos. Não acessa o site durante a carga ou a descoberta. A pessoa precisa confirmar ou trocar a sugestão antes da leitura. |
| Limites | Limite de taxa do servidor Geofabrik: `não documentado` nas páginas lidas. Os extratos públicos não trazem nome de usuário, ID de usuário nem changeset (dados pessoais dos contribuidores). API, tiles e Nominatim da OSMF têm políticas próprias e não são fonte deste manifesto. |
| Retenção | Sem limite na licença. Versão em uso e anterior pela [poda do catálogo](../engenharia/catalogo.md#reverter-e-podar) (P3). |
| Exportação ao cliente | Decisão 4: exportar os campos do OSM sob a ODbL, com a mesma licença na base entregue e atribuição. O texto da atribuição, a separação das fontes na entrega e o limite da coluna que mistura fontes estão na [P2](#atribuição-do-openstreetmap-p2). |
| Status | `permitido` (download, uso interno e exportação sob a ODbL com atribuição). |
| Fonte primária | [OSM Copyright and License](https://www.openstreetmap.org/copyright), [Geofabrik: Downloads](https://www.geofabrik.de/data/download.html), [Geofabrik: Brasil](https://download.geofabrik.de/south-america/brazil.html), acesso em 2026-12-11. |

### Sites das empresas (HTTPX + lxml, Extruct)

| Campo | Valor |
|---|---|
| Base legal/termos | Não há termo único: cada site tem os próprios termos e o próprio robots.txt. A RFC 9309 define o robots.txt, mas diz que ele não autoriza acesso. Dados pessoais nas páginas (nome, e-mail, telefone de pessoas) seguem a LGPD. |
| Licença | Conteúdo de cada site: do titular. Nenhuma licença geral de reuso. |
| Coleta automatizada | Regra aprovada (decisão 1): só páginas públicas sem login, com caminho permitido no robots.txt do site, sem termo do site que proíba coleta automatizada, sem quebra de captcha ou de bloqueio. Extração com HTTPX + lxml/Extruct (decisão 9: sem Crawl4AI). Site que não cumpre a regra fica fora da coleta. |
| Limites | 1 requisição por segundo por domínio, ou o `Crawl-delay` do robots.txt do site, se for maior (decisão 1). |
| Retenção | Página por 90 dias desde a coleta mais recente do conteúdo no Workspace. Permanecem trecho literal, URL, data, hash, Snapshot e Claim (P3). |
| Endereço, descrição e razão social lidos do site | CPF em razão social e descrição é mascarado antes de virar afirmação. Endereço e descrição ficam só no banco local e não entram na exportação do Beta (#331): o endereço de profissional autônomo pode ser o de casa. O Snapshot guarda a página como veio. Razão social restrita ou com CPF também oculta o endereço das unidades ([base de empresas](../engenharia/base-de-empresas.md#estado-de-cada-valor)). |
| Exportação ao cliente | Exportar só dados de contato institucional ([P4](#perguntas-a-confirmar)). Link ou @ de redes sociais que o site publica: pode ser guardado como dado do site (ver Instagram). |
| Status | `permitido` somente dentro da regra aprovada (decisão 1), verificada por site no momento da coleta. |
| Fonte primária | [RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html), [LGPD](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm), acesso em 2026-12-11. |

### Busca web

Contexto: o Google fechou a Custom Search JSON API a novos clientes (clientes atuais têm até 1º/01/2027 para migrar) e a Bing Search API foi encerrada em 11/08/2025. Scraping da página de resultados dos dois é proibido: os termos do Google proíbem "usar meios automatizados para acessar conteúdo de qualquer um de nossos serviços em violação das instruções legíveis por máquina", e os robots.txt do Google e do Bing têm `Disallow: /search` para `*`. Fontes: [Termos de Serviço do Google](https://policies.google.com/terms?hl=en), [robots.txt do Google](https://www.google.com/robots.txt), [robots.txt do Bing](https://www.bing.com/robots.txt), [Custom Search JSON API](https://developers.google.com/custom-search/v1/overview), [aposentadoria das Bing Search APIs](https://learn.microsoft.com/en-us/lifecycle/announcements/bing-search-api-retirement), acesso em 2026-12-11.

Comparação dos dois provedores por API lidos (acesso em 2026-12-11; nenhum contratado):

| Critério | Brave Search API | Exa |
|---|---|---|
| Termos | [Terms of Service](https://api-dashboard.search.brave.com/documentation/resources/terms-of-service), "Last updated: 1 Sep, 2026" | [Terms of Service (PDF)](https://exa.ai/assets/Exa_Labs_Terms_of_Service.pdf), sem data de versão no documento |
| Guardar os resultados | Proibido: "store, cache, or create a database of Search Results, in whole or in part, other than transient storage required for operation". Encerrado o contrato, não reter. | Não tratado nos termos lidos: `a confirmar` (P11; silêncio não é permissão) |
| Exportar ao cliente | Proibido (proíbe redistribuir, revender, sublicenciar e criar obras derivadas dos resultados) | `a confirmar` (P11); proíbe revender os serviços e usar o Output para produto concorrente |
| Uso em IA | Proibido usar os resultados para criar, avaliar, treinar, ajustar ou fazer benchmark de modelos de IA | Não tratado nos termos lidos: `a confirmar` (P11) |
| Dados do Sift no provedor | `a confirmar` (P6; plano Enterprise e ZDR sob contato) | O cliente dá à Exa licença perpétua, irrevogável e sublicenciável sobre consultas e Output; zero data retention só no plano Growth |
| Preço ([Brave](https://api-dashboard.search.brave.com/documentation/pricing), [Exa](https://exa.ai/pricing)) | US$ 5,00 por 1.000 requisições, prepago, com US$ 5 de crédito grátis por mês. A [página comercial](https://brave.com/search/api/) fala em "até US$ 20" grátis por mês: divergência, `a confirmar` (P6). | Starter grátis (US$ 10 de crédito por mês); Developer a partir de US$ 4 por 1.000 requisições; Growth US$ 1 mil por mês (anual) |
| Limite de taxa | 50 req/s (Search) | 10 QPS (Starter), 25 QPS (Developer), 50 QPS (Growth) |
| Status | `só com API/contrato`. Decisão da etapa 2: só uso transitório, para descobrir URLs. | `só com API/contrato`. Não escolhida (a etapa 2 escolheu o Brave). |

Tavily (lido, fora da comparação): [termos](https://www.tavily.com/terms) sem regra sobre guardar o Output, `a confirmar` (P11), e com retenção de entradas e saídas de IA para treinar modelos (cláusula 6.5); [preço](https://www.tavily.com/pricing) grátis até 1.000 créditos por mês, depois US$ 0,008 por crédito.

Decisão (etapa 2): usar o Brave **só de forma transitória**, para descobrir URLs. Os resultados não são armazenados nem exportados; o que o Sift guarda é o conteúdo coletado da própria fonte, pela regra de coleta de sites. Consequências a respeitar:

- Os resultados do Brave não entram em fixture nem em eval set do benchmark (proibição de uso em IA e benchmark).
- [P5 respondida](https://github.com/RafaelMKn/Sift/issues/52#issuecomment-7859113949). A busca só indica candidatos em memória. O Sift descarta a URL da busca e só registra a URL que o próprio site elegível confirma como pertencente à empresa, com origem no site, mesmo quando as URLs coincidem. Sem confirmação, o domínio fica desconhecido. A decisão de produto não concede permissão contratual.
- Nenhuma conta ou chave foi criada. Se e quando contratar a conta: `a confirmar` (P6); as decisões registradas não tratam disso.

### Agregadores de links

Lido: Linktree, o mais citado. Outros agregadores (Beacons, bio.link etc.) não foram lidos e ficam `não testável`.

| Campo | Valor |
|---|---|
| Base legal/termos | Termos do Linktree: ninguém, "como usuário, visitante de perfil ou em qualquer outra capacidade", pode usar "scripts, bots, ferramentas de scraping ou outros meios automatizados" para acessar, baixar, extrair, agregar ou coletar conteúdo dos perfis ou da plataforma. |
| Licença | Nenhuma licença de reuso. |
| Coleta automatizada | Proibida. O robots.txt também declara sinais de conteúdo (`search`, `ai-input`, `ai-train`) como reserva de direitos. |
| Limites | Não se aplica. |
| Retenção | Não se aplica. |
| Exportação ao cliente | Não. |
| Status | `proibido` (Linktree). Demais agregadores: `não testável`. |
| Fonte primária | [Termos do Linktree](https://linktr.ee/s/terms), [robots.txt do Linktree](https://linktr.ee/robots.txt), acesso em 2026-12-11. |

### Google Maps

| Campo | Valor |
|---|---|
| Base legal/termos | Google Maps Platform Terms of Service, seção 3.2.3: "No Scraping" (não exportar, extrair ou fazer scraping do conteúdo do Google Maps para uso fora dos serviços, incluindo "copiar e salvar nomes de empresas, endereços ou avaliações de usuários"), "No Caching" (só o permitido nos termos específicos) e "No Creating Content From Google Maps Content". |
| Licença | Uso pelo contrato da Maps Platform (cobrança por chamada). |
| Coleta automatizada | Scraping do site ou do app: proibido. Uso pelas APIs oficiais com contrato: possível, dentro dos termos. |
| Limites | Cotas e preços do contrato: `a confirmar` (P12; não lidos). |
| Retenção | Termos específicos: `place_id` pode ser guardado (seção 3, Google ID Caching). Latitude e longitude de várias APIs (por exemplo, Geocoding) podem ficar no cache por até 30 dias corridos. Regras de cache do Places API para nome, endereço e telefone: `a confirmar` (P12). |
| Exportação ao cliente | Proibido copiar e salvar nomes, endereços e avaliações para uso fora dos serviços (3.2.3(a)(iii)). Entregar esses campos ao cliente: não. |
| Status | `só com API/contrato` (e sem exportação dos campos citados). Decisão 6: não contratar; fora do Beta. |
| Fonte primária | [Google Maps Platform Terms of Service](https://cloud.google.com/maps-platform/terms), [Maps Service Specific Terms](https://cloud.google.com/maps-platform/terms/maps-service-terms), acesso em 2026-12-11. |

### Instagram

| Campo | Valor |
|---|---|
| Decisão | Decisão. **Beta:** o Sift não consulta o Instagram. Guarda só o link ou @ que o site da empresa publica, como dado do site. **Depois do Beta:** o time inicia a verificação de empresa e o App Review na Meta. |
| Base legal/termos | Termos de Uso do Instagram: proibido "acessar ou coletar informações de forma automatizada sem nossa permissão expressa", logado ou não. Os Automated Data Collection Terms da Meta exigem "permissão expressa por escrito" obtida por processo formal, e proíbem transferir, vender ou licenciar o dado coletado a terceiros. |
| Licença | Nenhuma licença de reuso. |
| Coleta automatizada | Proibida sem permissão escrita da Meta. O robots.txt do Instagram repete o aviso. |
| Canal oficial | [Business Discovery](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-facebook-login/business-discovery) (Instagram API with Facebook Login): lê metadados e métricas de **outras** contas profissionais (business ou creator). Usa o token e o ID de uma conta profissional do usuário do app e o `username` do alvo; contas com restrição de idade não retornam. Instagram API with Instagram Login: [App Review](https://developers.facebook.com/documentation/instagram-platform/app-review) não lista Business Discovery. Não servem ao uso comercial: [Instagram Public Content Access](https://developers.facebook.com/documentation/instagram-platform/overview) (só hashtag), [Meta Content Library](https://developers.facebook.com/docs/content-library-and-api/get-access) (só pesquisa acadêmica ou sem fins lucrativos), Basic Display API (descontinuada, [changelog](https://developers.facebook.com/documentation/instagram-platform/changelog.md)) e oEmbed (devolve só HTML de embed). |
| Limites | Business Discovery usa o Platform Rate Limit, não o limite por caso de uso. Token de aplicativo: "200 × número de usuários do app por hora". Token de usuário: conta na cota do usuário, cujo valor a Meta diz não divulgar. Número oficial para Business Discovery: `a confirmar` (P13) ([rate limiting](https://developers.facebook.com/docs/graph-api/overview/rate-limiting/)). |
| Retenção | [Platform Terms](https://developers.facebook.com/terms/) (atualizados em 2026-02-03), 3.d: apagar quando o dado deixar de ser necessário para finalidade legítima prevista nos termos, quando o usuário ou o Cliente pedir, ou quando a Meta pedir. Tech Provider: apagar também quando o Cliente deixar de ter conta. "Platform Data" inclui dado anonimizado, agregado ou derivado. |
| Exportação ao cliente | 3.a.iv proíbe vender ou licenciar Platform Data. 5.b (Tech Provider): usar os dados só em nome e por instrução do Cliente, manter os dados de cada Cliente separados e compartilhar só com o próprio Cliente. Reuso entre clientes não cabe. Se entregar a lista de leads ao cliente é "licenciar": `a confirmar` (P14). |
| Uso comercial | 3.a.viii proíbe tratar Platform Data para fins diferentes dos permitidos nos Developer Docs; prospecção e qualificação de lead não constam nos usos listados nos documentos lidos: `a confirmar` (P14) por escrito com a Meta. 3.a.v proíbe montar ou ampliar perfis de usuários sem consentimento válido. |
| Custo e prazo | Tarifa por chamada: `não documentado` nas páginas lidas. Servir clientes exige Advanced Access: [Business Verification e App Review por permissão](https://developers.facebook.com/documentation/development/graph-api/overview/access-levels), com política de privacidade, screencast e 1 chamada bem-sucedida por permissão nos 30 dias anteriores, e Data Use Checkup anual. A Meta não publica prazo; relatos de terceiros (não oficiais) falam em 1 a 14 dias úteis para a verificação e em um caso de mais de 22 dias úteis. Planejar semanas. |
| Dado útil sem violar termos | Pela API (só contas profissionais): `biography`, `website`, `followers_count`, `media_count`, `username` e, por post, curtidas e comentários. Sem API: o link ou @ que o próprio site da empresa publica é dado do site (regra de sites); guardar só a URL não toca a plataforma. Não consultar o perfil. |
| Status | `proibido` para coleta direta. Business Discovery: `só com API/contrato`, fora do Beta (decisão), e só depois de a Meta confirmar a finalidade por escrito. |
| Fonte primária | [Termos de Uso do Instagram](https://help.instagram.com/581066165581870), [Meta Automated Data Collection Terms](https://www.facebook.com/legal/automated_data_collection_terms), [robots.txt do Instagram](https://www.instagram.com/robots.txt), [Platform Terms](https://developers.facebook.com/terms/), [visão geral da plataforma](https://developers.facebook.com/documentation/instagram-platform/overview), acesso em 2026-12-11. Não lida: página "About Business Verification" do Help Center da Meta (exige login). |

### LinkedIn

| Campo | Valor |
|---|---|
| Base legal/termos | Contrato do Usuário: proibido "desenvolver, dar suporte ou utilizar programas, dispositivos, scripts, robôs ou qualquer outro meio ou processo (como rastreadores, plugins de navegação e complementos...) para extrair ou copiar os Serviços, incluindo perfis ou outros dados", e "copiar, usar, exibir ou distribuir quaisquer informações... seja diretamente ou por meio de terceiros (como... agregadores ou intermediários de dados)" sem consentimento do proprietário. |
| Licença | Nenhuma licença de reuso. |
| Coleta automatizada | Proibida. O robots.txt diz que o acesso automatizado sem permissão expressa é "estritamente proibido". |
| Limites | Não se aplica. |
| Retenção | Não se aplica. |
| Exportação ao cliente | Proibida, inclusive via terceiros. |
| Status | `proibido`. |
| Fonte primária | [Contrato do Usuário do LinkedIn](https://www.linkedin.com/legal/user-agreement), [robots.txt do LinkedIn](https://www.linkedin.com/robots.txt), acesso em 2026-12-11. |

### Reclame Aqui

| Campo | Valor |
|---|---|
| Decisão | Decisão: fora do Beta, sem contato com o RA por enquanto. O canal oficial fica registrado para reavaliação futura. |
| Base legal/termos | Termos de Uso, item 5.9: "É expressamente proibida a atividade de raspagem de dados, scrapping, quebra de captcha, crawling ou tecnologia similar." Itens 7.1 e 7.2: o material é do RA; proibido reproduzir, duplicar, copiar ou explorar "para quaisquer fins não expressamente autorizados... sem sua autorização por escrito". 5.1: o site é de uso público e os serviços são gratuitos para os usuários. |
| Licença | Nenhuma licença de reuso. |
| Coleta automatizada | Proibida (o robots.txt, além disso, bloqueia `/busca/` para `*`). |
| Canal oficial | **RA Data Hub**, API de reputação com documentação pública em [dados.reclameaqui.com.br](https://dados.reclameaqui.com.br/) (versão 1.4.0, de 2026-11-13). Exige APIKey fornecida pelo RA. Endpoints: consulta de empresa por CNPJ, reputação por período (180/365 dias, ano ou mês) com filtros de estado e cidade, reputação por segmento, histórico de consultas e cota do contrato. Campos agregados por empresa (índice de reputação, nota média, % respondidas e resolvidas, % voltaria a fazer negócio, volume de reclamações, tempos médios, selo, top 3 e top 5 problemas, segmento, porte); sem texto de reclamação nem dado de reclamante. A "RA API" e o Conector Hugme são do lado da empresa reclamada (responder reclamações) e não servem ao Sift. |
| Limites | Cota por contrato (o endpoint de contrato mostra cota contratada, usada e disponível). Valores: `não documentado`. |
| Retenção | Os termos do site não cobrem o Data Hub, e a documentação do Data Hub não traz regra sobre guardar os dados: `a confirmar` (P15) por contrato. |
| Exportação ao cliente | Site: proibida sem autorização escrita. Data Hub: regra sobre entregar os indicadores ao cliente do Sift, uso para prospecção e uso por SaaS multi-cliente: `a confirmar` (P15) por contrato. |
| Custo e prazo | Preço e prazo de ativação: `não documentado` (API paga por contrato, com cota). Sem contato com o RA por enquanto (decisão): não contratar nem pedir proposta. |
| Dado útil sem violar termos | Sem contrato, nenhum dado do RA pode ser copiado. Com contrato (Data Hub): reputação por CNPJ, sinal de dor para qualificar lead. |
| Status | `proibido` para raspagem. Data Hub: `só com API/contrato` e `a confirmar` (P15) por contrato; fora do Beta (decisão). |
| Fonte primária | [Termos de Uso do Reclame Aqui](https://www.reclameaqui.com.br/termos-de-uso/), [robots.txt](https://www.reclameaqui.com.br/robots.txt), [RA Data Hub](https://dados.reclameaqui.com.br/), [Política de Privacidade](https://www.reclameaqui.com.br/politica-de-privacidade/), acesso em 2026-12-11. Não lidas (verificação de segurança do site, não contornada): páginas comerciais, blog, programa de parceiros e portal de desenvolvedores Hugme. |

### BrasilAPI: CNPJ

Substitui o CNPJ.biz (decisão 8).

| Campo | Valor |
|---|---|
| Base legal/termos | A página inicial diz: "Estamos em beta e ainda elaborando os Termos de Uso". Pede para não abusar, proíbe formas automatizadas de crawling ou full scan, e diz que "o volume de consultas deve ter a natureza de uma pessoa real requisitando um determinado dado". Não há termos formais publicados; o teto do Sift está em [P7](#respostas-sobre-as-fontes-condicionais). O código do projeto é MIT, o que vale para o código e não para os dados. |
| Licença | Dados: sem licença própria publicada. O endpoint `GET /api/cnpj/v1/{cnpj}` consulta o [Minha Receita](https://minhareceita.org/), que declara usar a base aberta da RFB (licença e atribuição da RFB: ver "Dados abertos RFB/CNPJ"). Origem lida na página do Minha Receita e no código da BrasilAPI ([`services/cnpj.js`](https://github.com/BrasilAPI/BrasilAPI/blob/main/services/cnpj.js)). |
| Coleta automatizada | Só consulta avulsa de um CNPJ por vez, por demanda (decisão da etapa 2). Varredura, lote e crawling vão contra o pedido do serviço. O volume vem do dump da RFB (mesma decisão). Hospedar uma instância própria do Minha Receita, software aberto que carrega e serve o mesmo dump da RFB por API, seria só outra forma de servir esse dump. **Não foi decidido**: fica como proposta futura, fora do manifesto vigente. |
| Limites | Limite numérico: não publicado. Minha Receita: "nenhuma consulta por CNPJ é ou será recusada por limite de uso", sem cadastro, sem chave e sem SLA. O código da BrasilAPI usa timeout de 5 s e devolve 503 se o provedor falhar, sem cache. No Sift: 1 requisição por segundo, uma consulta por ação do usuário, sem lote ([P7](#respostas-sobre-as-fontes-condicionais)). |
| Retenção | Sem regra publicada pelo serviço. O Sift não guarda a resposta e não usa cache ([P8](#respostas-sobre-as-fontes-condicionais)). |
| Exportação ao cliente | Não: a resposta não é exportada ([P8](#respostas-sobre-as-fontes-condicionais)). |
| Status | `permitido` só para consulta avulsa (etapa 2). Qualquer uso em volume: `proibido` pelo próprio serviço. |
| Fonte primária | [BrasilAPI](https://brasilapi.com.br/), [repositório da BrasilAPI](https://github.com/BrasilAPI/BrasilAPI), [Minha Receita](https://minhareceita.org/), [código do Minha Receita](https://codeberg.org/cuducos/minha-receita), acesso em 2026-12-11. |

### BrasilAPI: CEP e geocodificação

Decisão (etapa 2): **desligada**. O Sift usa o **centroide do município**.

| Campo | Valor |
|---|---|
| Base legal/termos | O comando `geocodificar` do dockdb-cnpj consulta `brasilapi.com.br/api/cep/v2/{cep}`. A BrasilAPI consulta Correios, ViaCEP, widenet e OpenCEP para o endereço e geocodifica pelo Photon ([demo do servidor, para buscas "muito ocasionais"](https://github.com/komoot/photon)) e pelo [Open-Meteo Geocoding](https://open-meteo.com/en/terms) (API gratuita só para uso não comercial). A BrasilAPI não documenta a licença das coordenadas, e os termos de Correios, ViaCEP, widenet e OpenCEP não foram lidos. |
| Licença | `a confirmar` (P10). Não há base para uso comercial com as coordenadas da BrasilAPI. |
| Coleta automatizada | Desligada (etapa 2): não rodar `geocodificar`. Sem chamada à BrasilAPI de CEP. |
| Alternativa | Centroide do município: é o padrão do dockdb-cnpj quando `geocodificar` não roda (`geo_precisao = municipio`). A tabela de centroides vem de [kelvins/municipios-brasileiros](https://github.com/kelvins/municipios-brasileiros) (MIT, segundo o [README do dockdb-cnpj](https://github.com/mateuspestana/dockdb-cnpj)); a origem das coordenadas dessa tabela e a licença delas: `a confirmar` (P9). **Proposta futura, não decidida:** geocodificação de endereço local com OSM (Photon ou Nominatim próprios, ODbL). A decisão 4 trata só da exportação dos campos OSM sob a ODbL e não aprova geocodificar endereços. A decisão vigente é geocodificação desligada e centroide do município (etapa 2). |
| Status | Desligada (decisão da etapa 2). |
| Fonte primária | [BrasilAPI](https://brasilapi.com.br/), [README do dockdb-cnpj](https://github.com/mateuspestana/dockdb-cnpj), [código do `geocodificar` (`geo.py`)](https://github.com/mateuspestana/dockdb-cnpj/blob/main/src/dockdb_cnpj/geo.py), acesso em 2026-12-11. |

### Fontes descartadas

**CNPJ.biz.** Substituída pela BrasilAPI (decisão 8). Os termos de uso nunca foram lidos: o site exigiu verificação de segurança (desafio do Cloudflare) na página inicial, que não foi contornada, e uma busca na web por "cnpj.biz termos de uso" não encontrou a página. A origem dos dados do CNPJ.biz não está confirmada: não há fonte primária do fornecedor lida. O robots.txt permite `/` ao grupo `*` e define `Crawl-delay` de 1 s a 10 s conforme o robô, mas robots.txt não é autorização ([robots.txt do CNPJ.biz](https://cnpj.biz/robots.txt), acesso em 2026-12-11).

## Bibliotecas candidatas

Dados de PyPI e da API pública do GitHub, consultados em 2026-12-11. "Último commit" é o commit mais recente na branch padrão.

| Biblioteca | Licença | Último release | Último commit | Issues abertas | Observação |
|---|---|---|---|---|---|
| [dockdb-cnpj](https://github.com/mateuspestana/dockdb-cnpj) | MIT | v0.8.0 (GitHub release, 2026-09-28); não publicada no PyPI | 2026-11-03 ("Release v0.9.0", sem tag nem release publicado) | 0 | Um mantenedor; 17 estrelas; criado em 2026-09-23. Baixa ~25 GB e pede ~60–70 GB no pico de carga (README). O comando `geocodificar` fica desligado (etapa 2). |
| [Pyosmium](https://github.com/osmcode/pyosmium) (`osmium`) | BSD-2-Clause | 4.4.0 (PyPI, 2026-12-10) | 2026-12-10 | 12 | Mantido pela osmcode; ativo. |
| [HTTPX](https://github.com/encode/httpx) | BSD-3-Clause | 0.29.0 (PyPI, 2026-11-26) | 2026-11-26 | 203 | Ativo. |
| [lxml](https://github.com/lxml/lxml) | BSD-3-Clause | 6.2.1 (PyPI, 2026-11-29) | 2026-12-11 | 63 | Ativo; bugs no [Launchpad](https://bugs.launchpad.net/lxml). |
| [Extruct](https://github.com/scrapinghub/extruct) | BSD-3-Clause | 0.18.0 (PyPI, 2024-11-08) | 2026-10-15 | 55 | Commits recentes, mas sem release há mais de 2 anos. |

Fontes: páginas PyPI `https://pypi.org/pypi/<pacote>/json` e API `https://api.github.com/repos/<dono>/<repo>` (licença, issues abertas, último commit), acesso em 2026-12-11.

**Crawl4AI: retirado das candidatas** (decisão 9: não usar). O protótipo deixou de usá-lo em 20/12/2026 (parte 5 da #38): a coleta passou a usar o conector HTTPX + lxml/Extruct, e ele saiu de `pyproject.toml`, `src/raio_x/coleta.py` e `subir.sh`. Como não será usado, a exigência de atribuição da licença dele deixa de valer para o Sift.

## Perguntas a confirmar

As dez perguntas da versão 1 foram respondidas pelo responsável pelo produto (ver "Decisões registradas"). Das 15 perguntas abaixo, P2, P3, P4, P5, P7, P8, P12, P13 e P14 registram a decisão de produto (as cinco últimas em [Respostas sobre as fontes condicionais](#respostas-sobre-as-fontes-condicionais)). As demais continuam pendentes. Até a resposta, o ponto não vale como permissão. As recomendações são do time, não decisões.

| P | Onde | Pergunta | Recomendação |
|---|---|---|---|
| P1 | RFB, Licença | Qual é o texto exato de atribuição do dados.gov.br e qual versão da licença Creative Commons vale? (A decisão 3 manda usar o texto do dados.gov.br e confirmar a versão com a fonte.) | Até a resposta, atribuir "Fonte: Receita Federal do Brasil, dados abertos do CNPJ" em toda exportação. |
| P2 | OSM, Exportação | Qual é o texto de atribuição e como separar, na base entregue, os campos OSM (ODbL) dos de outras fontes (RFB, com atribuição própria)? | [Respondida](#atribuição-do-openstreetmap-p2). Crédito com o endereço da ODbL na coluna `atribuicao`, sem arquivo de licenças à parte, com o limite registrado. |
| P3 | RFB, OSM e Sites, Retenção | Qual é a política interna de retenção para os dados da RFB, os extratos OSM e os trechos literais dos sites? As licenças não definem prazo. | [Respondida](https://github.com/RafaelMKn/Sift/issues/353#issuecomment-8081069471). RFB e OSM mantêm a política da #111. [Páginas de site](../engenharia/persistencia-sqlite.md#descarte-de-páginas-de-site) expiram após 90 dias. Trecho, URL e data permanecem. |
| P4 | Sites, Exportação | Quais trechos literais e quais dados pessoais que aparecem nas páginas (nome, e-mail, telefone de pessoa) podem ser exportados ao cliente? | [Respondida](https://github.com/RafaelMKn/Sift/issues/331#issuecomment-7995981406). Exportar só dados de contato institucional. |
| P5 | Busca web, Brave | Que URL o Sift pode registrar após a busca? | [Respondida](https://github.com/RafaelMKn/Sift/issues/52#issuecomment-7859113949). Descartar a pista transitória. Só registrar a URL confirmada pelo próprio site, com essa origem, mesmo se coincidir com a pista. Sem confirmação, domínio desconhecido. Nenhuma autorização contratual decorre dessa decisão. |
| P6 | Busca web, Brave | A conta do Brave será contratada, e quem aprova? (As decisões registradas não tratam disso.) O crédito grátis mensal é US$ 5 ou "até US$ 20" (páginas divergem)? O Brave retém os dados do Sift (Enterprise e ZDR)? | Confirmar o crédito no painel e perguntar a retenção ao Brave antes de contratar. |
| P7 | BrasilAPI CNPJ, Termos | Qual é o teto de consultas avulsas aceitável, já que os termos formais não existem (a página diz "ainda elaborando") e o serviço pede "volume de pessoa real"? | [Respondida](#respostas-sobre-as-fontes-condicionais). |
| P8 | BrasilAPI CNPJ, Retenção e Exportação | Pode-se guardar e entregar ao cliente as respostas da BrasilAPI? Vale a política da RFB? | [Respondida](#respostas-sobre-as-fontes-condicionais). |
| P9 | Geocodificação, Centroide | Qual é a origem e a licença das coordenadas da tabela de centroides (kelvins/municipios-brasileiros)? | Conferir se a origem é o IBGE e atribuir a ele. |
| P10 | Geocodificação, Licença | Só se a geocodificação de endereço for reativada: qual é a licença das coordenadas da BrasilAPI? Geocodificar com OSM (Photon ou Nominatim próprios) é aceito? | Mantida desligada. A decisão 4 não cobre isso; tratar como proposta futura. |
| P11 | Busca web, Exa e Tavily | Exa e Tavily não foram escolhidos. Só se forem reavaliados: o provedor permite guardar, exportar e usar o Output em IA? | Perguntar ao provedor só se o responsável pelo produto reabrir a escolha. |
| P12 | Google Maps | Só se o Google Maps for reavaliado (decisão 6: não contratar): quais são as cotas e as regras de cache do Places para nome, endereço e telefone? | [Respondida](#respostas-sobre-as-fontes-condicionais). A resposta não informa cotas nem regras de cache. |
| P13 | Instagram, Limites | Qual é o limite numérico oficial de Business Discovery (Platform Rate Limit)? A Meta diz não divulgar o valor por usuário. | [Respondida](#respostas-sobre-as-fontes-condicionais). O valor numérico não foi informado. |
| P14 | Instagram, Exportação e Uso comercial | A Meta confirma por escrito que Business Discovery pode alimentar uma lista de leads B2B entregue ao cliente que a contratou, sem reuso entre clientes, e que entregar a lista não é "licenciar" Platform Data? | [Respondida](#respostas-sobre-as-fontes-condicionais). A resposta não traz confirmação da Meta. |
| P15 | Reclame Aqui, Retenção e Exportação | Só se o RA Data Hub for reavaliado: qual é o preço, a cota, o prazo, o direito de guardar e de entregar os indicadores ao cliente, e o uso para prospecção e SaaS multi-cliente? | Sem contato com o RA por enquanto; fora do Beta (decisão). |

## Manutenção

Releia os termos e atualize a data de acesso antes do benchmark e sempre que uma fonte mudar de status. Mudança de status exige PR com a nova fonte primária citada.
