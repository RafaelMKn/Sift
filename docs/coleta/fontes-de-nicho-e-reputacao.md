# Fontes de nicho e de reputação: CNES, diretórios e avaliações

Estudo documental da [#266](https://github.com/RafaelMKn/Sift/issues/266), parte 1 da #54. Complementa o [manifesto de política por fonte](politicas-fontes.md) e não o substitui. As fontes já decididas lá (Google Maps, Instagram, LinkedIn, BrasilAPI e Reclame Aqui) não são reabertas.

## Regras de leitura

- **Só páginas públicas** de termos, licença, robots e documentação, lidas em **2026-12-23**. Nenhuma conta, chave, contato, download de base ou página de empresa ou de pessoa. A leitura é do time e não é parecer jurídico.
- **Veredito** usa os quatro valores do [manifesto](politicas-fontes.md#regras-de-leitura): `permitido`, `só com API/contrato`, `proibido` e `não testável`. É **recomendação do time**: nada aqui muda o manifesto nem a [tabela de direitos](../engenharia/pistas.md#direitos-por-fonte), e quem decide é o responsável pelo produto.
- **a confirmar** marca o que não foi lido ou ficou ambíguo. Não é permissão.
- Os trechos são literais e ficam na língua da página. As páginas do planalto.gov.br foram lidas por ferramenta de leitura web, porque recusaram a conexão direta. As páginas de conjunto do dados.gov.br carregam por script e foram lidas em navegador. No PDA-MS, a extração de texto do apêndice perde os acentos; nos dois trechos citados eles foram restaurados.
- robots.txt não é autorização de acesso (ver o manifesto).

## Resumo

| Fonte | Grupo | Veredito proposto | Conector no Beta |
|---|---|---|---|
| CNES (estabelecimentos) | dado aberto, `clinica` | `permitido` (conjunto aberto oficial), com pendências | 1º, depois de ler o dicionário |
| Consumidor.gov.br | avaliações | `permitido` só para baixar o conjunto aberto, com pendências | 2º, só indicador agregado |
| Doctoralia | diretório, `clinica` | `proibido` | não |
| B2B Stack | diretório, `saas` | `não testável` | não |
| Clutch | diretório, `b2b_servicos` | `não testável` | não |
| Associados ABComm | diretório, `ecommerce` | `não testável` | não |
| Trustpilot | avaliações | `proibido` | não |
| Foursquare Places API | avaliações | `proibido` | não |

## CNES: Cadastro Nacional de Estabelecimentos de Saúde

O CNES registra estabelecimentos e, em base separada, profissionais e equipes. **Este estudo só considera o estabelecimento.**

| Item | Achado | Trecho literal | Fonte (lida em 2026-12-23) |
|---|---|---|---|
| Licença do conjunto no portal | O dados.gov.br lista o conjunto como aberto, com atribuição. Versão da licença: **a confirmar**. | "Licença: Creative Commons Attribution" | [Conjunto do CNES no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/cnes-cadastro-nacional-de-estabelecimentos-de-saude) |
| Decreto de dados abertos | Libera o uso dos dados disponibilizados pelo Executivo federal. | "são de livre utilização pelos Poderes Públicos e pela sociedade" | [Decreto 8.777/2016, art. 4º](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2016/decreto/d8777.htm) |
| Definição usada pelo Ministério da Saúde | Dado aberto é o que sai sob licença aberta, com crédito à fonte. | "limitando-se a creditar a autoria ou a fonte" | [Dados abertos, Ministério da Saúde](https://www.gov.br/saude/pt-br/acesso-a-informacao/dados-abertos) |
| Forma oficial de obter e atualização | O Plano de Dados Abertos inventaria a "Relação de estabelecimentos cadastrados" como passível de abertura, mensal, sem conteúdo sigiloso e não disponível no dados.gov.br. A periodicidade mensal vem só do plano. Endereço do arquivo e da API: **a confirmar**. | "As bases de dados das informações são disponibilizadas por competência mensal." | [PDA-MS 2026-2028](https://www.gov.br/saude/pt-br/acesso-a-informacao/dados-abertos/pda/plano-de-dados-abertos-2026-2028.pdf/view) |
| Divergência entre plano e portal | Ao contrário do plano, o portal lista o conjunto, catalogado em 31/03/2023, com arquivo alterado em 18/12/2026, nos formatos API, CSV, JSON e XML. Sobre a periodicidade, o portal não confirma o "mensal". | "Atualização não verificável" | [Conjunto do CNES no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/cnes-cadastro-nacional-de-estabelecimentos-de-saude) |
| Campos por estabelecimento | O dicionário federal não foi lido. Uma republicação estadual (SES de Goiás) lista, entre outros, `cnes`, `razao_social`, `nome_fantasia`, endereço, `telefone`, `email`, `natureza_juridica` e `tipo_estabelecimento`. Ela não vale como layout federal. | "cnes NUMÉRICO CNES" | [Dicionário CNES, dados abertos de Goiás](https://dadosabertos.go.gov.br/dataset/cnes-cadastro-nacional-de-estabelecimentos-de-saude/resource/c1e645c3-76bb-4a6d-a5d6-f0be5a4ab829) |
| CNPJ para ligar ao catálogo | **A confirmar.** A republicação estadual lida não tem coluna de CNPJ, e o dicionário federal não abriu. Sem CNPJ, ligar por razão social e município seria heurística, sem precisão medida. | (nenhum trecho oficial federal lido) | idem |
| Licença da republicação estadual | Não serve de licença do conjunto. | "Nenhuma Licença Fornecida" | [recurso no portal de Goiás](https://dadosabertos.go.gov.br/dataset/cnes-cadastro-nacional-de-estabelecimentos-de-saude/resource/c1e645c3-76bb-4a6d-a5d6-f0be5a4ab829) |
| Dado pessoal | O cadastro inclui estabelecimento de pessoa física. | "seja pessoa física ou jurídica" | [CNES, institucional](https://cnes.datasus.gov.br/pages/sobre/institucional.jsp) |
| Sigilo na publicação | O plano exige sigilo da informação pessoal. | "não sendo permitido o rastreio ou identificação de qualquer cidadão" | [PDA-MS 2026-2028](https://www.gov.br/saude/pt-br/acesso-a-informacao/dados-abertos/pda/plano-de-dados-abertos-2026-2028.pdf/view) |
| Custo | Uso gratuito das bases do Executivo federal cujo direito autoral é da União. | "Fica autorizada a utilização gratuita das bases de dados" | [Decreto 8.777/2016, art. 4º, § 1º](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2016/decreto/d8777.htm) |
| Retenção | **A confirmar** (nada lido sobre prazo). | — | — |
| Atribuição | A licença do portal é de atribuição e a definição do Ministério pede crédito à fonte (linhas acima). Versão da licença e texto do crédito: **a confirmar**. | — | — |
| Exportação ao cliente | Decorre do reúso irrestrito, só para pessoa jurídica e sem dado pessoal. É inferência do time sobre o decreto e a licença do portal, cuja versão não foi lida. | "permissão irrestrita de reuso das bases de dados publicadas em formato aberto" | [Decreto 8.777/2016, art. 3º, IV](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2016/decreto/d8777.htm) |
| Dado agregado | Não é fonte de avaliação: não há nota. Contagem de estabelecimentos por município e competência mensal pode ser calculada a partir da base. | — | — |
| robots | O host do CNES responde 404 para `robots.txt`. Os hosts `dadosabertos`, `opendatasus` e `apidadosabertos` não responderam. | sem trecho: resposta 404 | [cnes.datasus.gov.br/robots.txt](https://cnes.datasus.gov.br/robots.txt) |

O rodapé do gov.br diz "Todo o conteúdo deste site está publicado sob a licença Creative Commons Atribuição-SemDerivações 3.0 Não Adaptada" ([termos do gov.br](https://www.gov.br/pt-br/termos-de-uso)). O time **entende** que isso cobre o conteúdo do site, não as bases de dados abertas, porque o portal declara licença própria para o conjunto (linha acima).

**Fica fora:** a base de profissionais e equipes; nome, CPF ou registro de diretor, responsável técnico ou profissional; todo estabelecimento de pessoa física (o registro inteiro é dado pessoal); e-mail e telefone que identifiquem uma pessoa. Recomendação do time: usar só estabelecimento de pessoa jurídica.

## Diretórios de nicho

Nenhum perfil, listagem de resultados ou nome de empresa foi coletado. Escala, contagem e período dos dados agregados ficam **a confirmar** nos quatro.

### Doctoralia (`clinica`)

| Item | Achado | Trecho literal | Fonte (lida em 2026-12-23) |
|---|---|---|---|
| Termos | Atualizados em 17/09/2026. Proíbem copiar e extrair o conteúdo sem permissão escrita. | "você não deverá, e não tentará, (i) reproduzir, copiar, modificar, publicar, fazer download, extrair" | [Termos e Condições (PDF)](https://www.doctoralia.com.br/public/doc/br/2026_10_termos_e_condicoes.pdf) |
| Finalidade | O site só pode ser usado para receber os serviços da própria Doctoralia. | "usar nosso Site para quaisquer fins que não sejam o recebimento de Nossos Serviços" | idem |
| robots | Libera a raiz e bloqueia caminhos como `/api/` e `/pesquisa?`. Não altera os termos. | "Disallow: /api/" | [robots.txt](https://www.doctoralia.com.br/robots.txt) |
| Custo, retenção, atribuição, exportação | Nenhum canal de dados ou API para terceiros foi lido: **a confirmar**. | — | — |
| Dado pessoal | Perfis de profissionais e opiniões de pacientes. Tudo fica fora. | "controladores de dados em relação às opiniões" | [Termos e Condições (PDF)](https://www.doctoralia.com.br/public/doc/br/2026_10_termos_e_condicoes.pdf) |
| Veredito | `proibido`: o termo veda a extração e não foi lido canal oficial que cubra o uso do Sift. | — | — |

### B2B Stack (`saas`)

| Item | Achado | Trecho literal | Fonte (lida em 2026-12-23) |
|---|---|---|---|
| Termos | Revisados em 01/01/2024. Reservam direito autoral sobre as páginas. A busca no texto não achou cláusula sobre coleta automatizada: **não documentado**. | "são propriedade da B2B Stack e estão protegidas por direitos autorais" | [Termos de uso](https://www.b2bstack.com.br/termos-de-uso) |
| robots | Libera tudo. | "Allow: /" | [robots.txt](https://www.b2bstack.com.br/robots.txt) |
| Custo, retenção, atribuição, exportação | Os termos lidos não tratam de reúso de dados por terceiros: **a confirmar**. | — | — |
| Dado pessoal | Contas e avaliações trazem dados do avaliador. Ficam fora. | "nome, email, cargo e foto de perfil" | [Termos de uso](https://www.b2bstack.com.br/termos-de-uso) |
| Veredito | `não testável`: sem licença de reúso nem permissão clara. | — | — |

### Clutch (`b2b_servicos`)

| Item | Achado | Trecho literal | Fonte (lida em 2026-12-23) |
|---|---|---|---|
| Termos | A página respondeu 403 à leitura automática. Não houve segunda via. | sem trecho: resposta 403 | [clutch.co/terms](https://clutch.co/terms) |
| robots | Também 403. | sem trecho: resposta 403 | [clutch.co/robots.txt](https://clutch.co/robots.txt) |
| Custo, retenção, atribuição, exportação, dado pessoal | **A confirmar**. | — | — |
| Veredito | `não testável`. | — | — |

### Associados ABComm (`ecommerce`)

| Item | Achado | Trecho literal | Fonte (lida em 2026-12-23) |
|---|---|---|---|
| Termos | A página de associados não liga a termos de uso de dados. Um endereço presumido de termos no domínio principal respondeu 404: **a confirmar**. | "A Abcomm possui material protegido por direitos de propriedade intelectual" | [Associados](https://selos.abcomm.org/associados/) |
| Alcance da proibição | O aviso cita sobretudo os selos, usados por quem não é autorizado. | "é terminantemente proibida a utilização, reprodução" | idem |
| robots | `selos.abcomm.org/robots.txt` devolve uma página HTML, sem regras. O domínio `abcomm.org` redireciona para `abiacom.org`, que não bloqueia nada. | "Disallow:" (vazio) | [abiacom.org/robots.txt](https://abiacom.org/robots.txt) |
| Custo, retenção, atribuição, exportação, dado pessoal | **A confirmar**. | — | — |
| Veredito | `não testável`. | — | — |

## Fontes de avaliações

### Consumidor.gov.br (Senacon)

| Item | Achado | Trecho literal | Fonte (lida em 2026-12-23) |
|---|---|---|---|
| Canal oficial | A plataforma oferece os dados das reclamações em formato aberto, e o dados.gov.br lista o conjunto com arquivos CSV e PDF, alterado em 07/07/2026. | "é possível a qualquer interessado baixar os dados das reclamações registradas no Consumidor.gov.br, em formato aberto" | [Painel estatístico](https://www.consumidor.gov.br/pages/conteudo/publico/62); [conjunto no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/reclamacoes-do-consumidor-gov-br1) |
| Licença do conjunto | Atribuição, sem versão indicada. Versão da licença, campos e CNPJ: **a confirmar**. | "Licença: Creative Commons Attribution" | [Conjunto no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/reclamacoes-do-consumidor-gov-br1) |
| Termos de Uso, item 3 (versão de 08/06/2022) | A consulta a relatórios e estatísticas do site é aberta. | "a realização de consultas a relatórios e estatísticas divulgados pelo site é aberta a qualquer pessoa, independentemente da finalidade do uso da informação" | [Termos de Uso](https://www.consumidor.gov.br/pages/conteudo/publico/7) |
| Termos de Uso, item 5 | O usuário do site não pode desviar o serviço da sua finalidade. O time **entende** que baixar o conjunto aberto sob a licença do portal não esbarra nisso; é leitura do time. | "utilizar os serviços do Consumidor.gov.br para fins diversos das finalidades do site" | [Termos de Uso](https://www.consumidor.gov.br/pages/conteudo/publico/7) |
| Cobertura | Só empresas que aderiram. A ausência não significa boa reputação. | "a participação de empresas é voluntária" | [Conheça o Consumidor.gov.br](https://www.consumidor.gov.br/pages/conteudo/publico/1) |
| Escala | Satisfação de 1 a 5. | "uma nota entre 1 e 5, sendo 1 o nível mais baixo de satisfação e 5 o mais alto" | idem |
| Contagem e período | Total de reclamações finalizadas, por data de finalização. Canceladas e encerradas não entram. | "A seleção de período considera a data de finalização das reclamações" | idem |
| Índice de solução | Conta como resolvida a reclamação não avaliada. Isso precisa aparecer ao usuário. | "mais as reclamações finalizadas não avaliadas pelos consumidores" | idem |
| robots | Bloqueia, entre outros, o caminho das reclamações individuais. | "Disallow: /pages/reclamacao/" | [robots.txt](https://www.consumidor.gov.br/robots.txt) |
| Custo | Serviço público gratuito. | "O Consumidor.gov.br é um serviço público e gratuito" | [Conheça o Consumidor.gov.br](https://www.consumidor.gov.br/pages/conteudo/publico/1) |
| Retenção, atribuição, exportação | A licença pede atribuição; as condições dependem da versão: **a confirmar**. Recomendação: citar a fonte e o período em todo número. | — | — |
| Dado pessoal | O relato do consumidor é público, mas é texto de pessoa. Ficam fora relatos, respostas, comentários e recorte por consumidor. | "sendo públicas apenas as informações relacionadas ao relato de sua reclamação" | [Conheça o Consumidor.gov.br](https://www.consumidor.gov.br/pages/conteudo/publico/1) |
| Veredito | `permitido` só para o download do conjunto aberto. Versão da licença, campos e CNPJ ficam **a confirmar**. O indicador por empresa depende disso. | — | — |

### Trustpilot

| Item | Achado | Trecho literal | Fonte (lida em 2026-12-23) |
|---|---|---|---|
| Coleta direta | Proibida. | "You must not carry out in any way (including facilitating, permitting or authorising) any text mining, data mining or web scraping" | [Termos para consumidores](https://corporate.trustpilot.com/legal/for-reviewers/terms-of-use-for-consumers) |
| API: finalidade | A API oficial (Data Solutions) veda o uso para prospecção e segmentação. | "to enable or support any form of advertising, profiling, targeting, or direct marketing" | [Data Solutions Terms, 3.2.3](https://corporate.trustpilot.com/legal/for-businesses/data-solutions-terms-and-conditions/) |
| Exportação ao cliente | Proibido publicar, distribuir ou entregar a terceiros. | "commercially exploit, sell, license, rent, assign, publish, distribute, or otherwise make the Data Solutions or Trustpilot Content available to third parties" | idem, 3.2.5 |
| Exceção do 3.2.5 | Permite análise agregada para uso interno e não comercial, com atribuição. Não cobre o uso do Sift. | "except that you may create and use analytical outputs and research findings derived from Trustpilot Content for your internal, non-commercial business purposes" | idem, 3.2.5 |
| Custo | Por pedido comercial; valor **a confirmar**. | "the fees you need to pay to Trustpilot as stated in the Order Form" | idem, 1.1.15 |
| Retenção | Ao fim do contrato, apagar ou devolver. Cache de nota: renovar a cada 24 h. | "You must immediately delete or return to Trustpilot" | idem, 13.1.5; [cache](https://developers.trustpilot.com/ds-caching-best-practices/) |
| Atribuição | Obrigatória quando a exibição for permitida. | "must clearly attribute Trustpilot as the source of the Trustpilot Content" | [Data Solutions Terms, 3.4.1](https://corporate.trustpilot.com/legal/for-businesses/data-solutions-terms-and-conditions/) |
| Dado agregado | Nota (TrustScore), estrelas e número de avaliações. Valores da escala e período: **a confirmar**. | "Get a business’s TrustScore, star rating, category and number of reviews." | [Data Solutions, primeiros passos](https://developers.trustpilot.com/data-solutions-get-started/) |
| robots | No site brasileiro, o grupo geral bloqueia tudo. | "User-agent: * Disallow: /" | [br.trustpilot.com/robots.txt](https://br.trustpilot.com/robots.txt) |
| Dado pessoal | Avaliações são de pessoas. Ficam fora. | "the reviews on our platform which are owned by the reviewers who created them" | [Termos para empresas](https://corporate.trustpilot.com/legal/for-businesses/terms-of-use-and-sale-for-businesses) |
| Veredito | `proibido`: a coleta direta é vedada e o canal oficial lido não cobre o uso do Sift. | — | — |

### Foursquare Places API

| Item | Achado | Trecho literal | Fonte (lida em 2026-12-23) |
|---|---|---|---|
| Finalidade | A licença de autoatendimento (atualizada em 29/02/2024) veda o uso central do Sift. | "Use Places Data to contact businesses included in Places Data as prospective customers." | [Places API EULA, 2.5.4](https://foursquare.com/legal/terms/apilicenseagreement/) |
| Exportação ao cliente | Sem entrega em lote a terceiros. | "Make Places Data available to third parties in bulk" | idem, 2.5.2 |
| Outro uso | Exige consentimento escrito. Contrato enterprise não foi lido: **a confirmar**. | "You may not use the Places API for any other purpose without Foursquare’s prior written consent." | idem, seção 1 |
| Retenção | Regras de cache em página de "Usage Guidelines" não encontrada: **a confirmar**. | "You must comply with the Places API caching and query rate limitations" | idem, 2.1 |
| Atribuição | Marca visível onde o dado aparecer. | "‘Powered by Foursquare’" | idem, 2.2 |
| Custo | Há franquia e cobrança por uso; preço unitário **a confirmar**. | "Enjoy up to 10,000 free calls on Pro endpoints." | [Preços](https://foursquare.com/pricing/) |
| Dado agregado | Escala, contagem e período da nota: **a confirmar**. | — | — |
| robots | O grupo geral bloqueia caminhos como `/search`; a documentação libera a raiz. | "Disallow: /search" | [robots.txt](https://foursquare.com/robots.txt) |
| Dado pessoal | Conteúdo de usuários da Foursquare ficaria fora. | — | — |
| Veredito | `proibido` para o uso do Sift, pela licença da API. Os termos do site e os "Master Terms", aos quais a licença se subordina, não foram lidos. | — | — |

## Recomendação para o Beta

Nenhum **diretório** nem fonte de avaliação privada merece conector. Se o responsável pelo produto quiser conector complementar, a ordem é:

1. **CNES, só estabelecimento de pessoa jurídica.** Fonte oficial, mensal segundo o plano, sem cobrança, e atende ao tipo `clinica`. Só começa depois de ler o dicionário federal. Sem CNPJ no layout, o ganho cai muito e o time recomenda não fazer.
2. **Consumidor.gov.br, só indicador agregado por empresa.** Fonte oficial e gratuita, mas cobre apenas quem aderiu. Só começa depois de confirmar a versão da licença e de ler os campos do arquivo, inclusive a chave de ligação.

Custo de implementação e taxa de ligação com o catálogo: **não medidos**.

## Perguntas ao responsável pelo produto

Nenhuma está decidida. A numeração é própria deste documento.

| Q | Pergunta | Opções | Recomendação do time |
|---|---|---|---|
| Q1 | CNES entra no Beta? | **A.** Sim, só pessoa jurídica, depois de ler o dicionário e confirmar a versão da licença. **B.** Só depois do Beta. **C.** Não usar. | **A.** O portal declara licença de atribuição e o decreto cobre o reúso; sem o dicionário, não implementar. |
| Q2 | Mostrar indicador do Consumidor.gov.br? O conjunto traz "Licença: Creative Commons Attribution" ([portal](https://dados.gov.br/dados/conjuntos-dados/reclamacoes-do-consumidor-gov-br1), lido em 2026-12-23). Os [Termos de Uso](https://www.consumidor.gov.br/pages/conteudo/publico/7) (lidos em 2026-12-23) dizem, no item 3, que a consulta a estatísticas é aberta, "independentemente da finalidade do uso da informação", e vedam, no item 5, "utilizar os serviços do Consumidor.gov.br para fins diversos das finalidades do site". | **A.** Sim, agregado, com fonte, período e a regra do índice de solução, depois de confirmar versão da licença e chave. **B.** Só depois do Beta. **C.** Não usar. | **A** se houver CNPJ no arquivo; sem CNPJ, **B**, porque ligar por nome pode atribuir reclamação à empresa errada. |
| Q3 | Vale pedir autorização escrita a algum diretório? | **A.** Não; diretórios ficam fora do Beta. **B.** O mantenedor contata B2B Stack, sem cláusula de coleta lida, ou ABComm, cujo [aviso](https://selos.abcomm.org/associados/) (lido em 2026-12-23) proíbe "a utilização, reprodução" de "qualquer material", com destaque para os selos. | **A.** Sem licença nem volume medido, o custo de negociar não se justifica agora. |

## O que não foi lido

- Páginas do conjunto do CNES em `dadosabertos.saude.gov.br` e `opendatasus.saude.gov.br`, a API em `apidadosabertos.saude.gov.br` e o wiki do CNES: sem resposta.
- O dicionário do SCNES no site do CNES: o serviço que lista os arquivos respondeu 503.
- Os arquivos e a aba de recursos dos conjuntos do CNES e do Consumidor.gov.br no dados.gov.br: campos e CNPJ.
- Termos e robots do Clutch: 403.
- Diretrizes de cache, termos do site e "Master Terms" da Foursquare, e contratos enterprise de Foursquare e Trustpilot.

## Manutenção

Releia as fontes e atualize a data antes de qualquer conector. Mudança de status continua exigindo PR no [manifesto](politicas-fontes.md) com a fonte primária.
