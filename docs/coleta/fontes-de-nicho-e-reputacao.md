# Fontes de nicho e de reputação: CNES, diretórios e avaliações

Estudo documental da [#266](https://github.com/RafaelMKn/Sift/issues/266), parte 1 da #54. A parte 2 ([#299](https://github.com/RafaelMKn/Sift/issues/299)) confirmou a licença e os campos do CNES e procurou o CNPJ no Consumidor.gov.br. Complementa o [manifesto de política por fonte](politicas-fontes.md) e não o substitui. As fontes já decididas lá (Google Maps, Instagram, LinkedIn, BrasilAPI e Reclame Aqui) não são reabertas.

## Regras de leitura

- **Só páginas públicas** de termos, licença, robots e documentação, lidas em **2026-12-23**. Nenhuma conta, chave, contato, download de base ou página de empresa ou de pessoa. Do arquivo de dados do CNES, a parte 2 pediu só os primeiros 2.048 bytes, descompactou em memória, usou a linha de cabeçalho e descartou o resto. A leitura é do time e não é parecer jurídico.
- **Veredito** usa os quatro valores do [manifesto](politicas-fontes.md#regras-de-leitura): `permitido`, `só com API/contrato`, `proibido` e `não testável`. É **recomendação do time**: este estudo não muda a [tabela de direitos](../engenharia/pistas.md#direitos-por-fonte), e quem decide é o responsável pelo produto. As escolhas dele sobre CNES, Consumidor.gov.br e diretórios estão [registradas na #54](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-7978342640) por um agente.
- **a confirmar** marca o que não foi lido ou ficou ambíguo. Não é permissão.
- Os trechos são literais e ficam na língua da página. As páginas do planalto.gov.br recusaram a conexão direta: foram lidas por ferramenta de leitura web na parte 1 e reabertas em navegador na parte 2. As páginas de conjunto do dados.gov.br carregam por script e foram lidas em navegador. No PDA-MS, a extração de texto do apêndice perde os acentos; nos dois trechos citados eles foram restaurados.
- robots.txt não é autorização de acesso (ver o manifesto).

## Resumo

| Fonte | Grupo | Veredito proposto | Conector no Beta |
|---|---|---|---|
| CNES (estabelecimentos) | dado aberto, `clinica` | `permitido` (conjunto aberto oficial), só pessoa jurídica; **condições atendidas**, com pendências | leitor sintético desligado, sem carga real |
| Consumidor.gov.br | avaliações | `permitido` só para baixar o conjunto aberto; CNPJ **não confirmado** | depois do Beta, salvo confirmação do CNPJ |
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
| Licença do conjunto | Creative Commons Attribution (atribuição). **A fonte não informa a versão**: a página do conjunto não traz número nem link para o texto da licença. | "Licença: Creative Commons Attribution" | [Conjunto do CNES no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/cnes-cadastro-nacional-de-estabelecimentos-de-saude) |
| Decreto de dados abertos | Libera o uso dos dados disponibilizados pelo Executivo federal. | "são de livre utilização pelos Poderes Públicos e pela sociedade" | [Decreto 8.777/2016, art. 4º](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2016/decreto/d8777.htm) |
| Definição do Ministério da Saúde | Dado aberto é o que sai sob licença aberta, com crédito à fonte. | "limitando-se a creditar a autoria ou a fonte" | [Dados abertos, Ministério da Saúde](https://www.gov.br/saude/pt-br/acesso-a-informacao/dados-abertos) |
| Dicionário federal | Lido. É o do banco do SCNES (tabela `TB_ESTABELECIMENTO`), listado em 26/06/2026. O DOCX no ZIP tem data de modificação de 07/12/2026, segundo o [laudo da parte 2](https://github.com/RafaelMKn/Sift/pull/301#issuecomment-7989628699). O dicionário descreve o banco, não o arquivo aberto. | "TABELA DE ESTABELECIMENTOS DE SAÚDE" | [Dicionário de Dados do SCNES (ZIP com DOCX)](https://cnes.datasus.gov.br/EstatisticasServlet?path=SCNES_DICIONARIO_DE_DADOS.ZIP), listado em [Documentação do CNES](https://cnes.datasus.gov.br/pages/downloads/documentacao.jsp) |
| CNPJ do estabelecimento | **Há.** Campo `CNPJ` no banco local, `NU_CNPJ` no banco federal e no cabeçalho do CSV. | "CNPJ do Estabelecimento"; "Esse campo só é preenchido no caso do campo PFPJ_IND = 3" | [Dicionário de Dados do SCNES (ZIP com DOCX)](https://cnes.datasus.gov.br/EstatisticasServlet?path=SCNES_DICIONARIO_DE_DADOS.ZIP) e cabeçalho do [arquivo CSV (ZIP)](https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/CNES/cnes_estabelecimentos_csv.zip) |
| CNPJ da mantenedora | **Há.** Campo `CNPJ_MANT` no banco local, `NU_CNPJ_MANTENEDORA` no banco federal e no cabeçalho do CSV. | "CNPJ da Mantenedora" | idem |
| Pessoa jurídica ou física | O campo que separa é `PFPJ_IND` (`TP_PFPJ` no banco federal). **Ele não está no cabeçalho do CSV aberto.** | "Indica se é Pessoa Física ou Jurídica"; "1 - Pessoa Física", "3 - Pessoa Jurídica" | [Dicionário de Dados do SCNES (ZIP com DOCX)](https://cnes.datasus.gov.br/EstatisticasServlet?path=SCNES_DICIONARIO_DE_DADOS.ZIP) |
| Filtro no CSV | Exigir `NU_CNPJ` próprio válido, com os dois dígitos verificadores conferidos. `NU_CNPJ_MANTENEDORA` sozinho não basta. O [laudo da parte 2](https://github.com/RafaelMKn/Sift/pull/301#issuecomment-7989628699) registra que, em outra tabela (NFCES086), o campo homônimo também admite CPF. O conteúdo do CSV aberto não foi verificado. | "Esse campo só é preenchido no caso do campo PFPJ_IND = 3" | [Dicionário de Dados do SCNES (ZIP com DOCX)](https://cnes.datasus.gov.br/EstatisticasServlet?path=SCNES_DICIONARIO_DE_DADOS.ZIP) |
| Cabeçalho do CSV | Separador `;`. Colunas: `CO_CNES`, `CO_UNIDADE`, `CO_UF`, `CO_IBGE`, `NU_CNPJ_MANTENEDORA`, `NO_RAZAO_SOCIAL`, `NO_FANTASIA`, `CO_NATUREZA_ORGANIZACAO`, `DS_NATUREZA_ORGANIZACAO`, `TP_GESTAO`, `CO_NIVEL_HIERARQUIA`, `DS_NIVEL_HIERARQUIA`, `CO_ESFERA_ADMINISTRATIVA`, `DS_ESFERA_ADMINISTRATIVA`, `CO_ATIVIDADE`, `TP_UNIDADE`, `CO_CEP`, `NO_LOGRADOURO`, `NU_ENDERECO`, `NO_BAIRRO`, `NU_TELEFONE`, `NU_LATITUDE`, `NU_LONGITUDE`, `CO_TURNO_ATENDIMENTO`, `DS_TURNO_ATENDIMENTO`, `NU_CNPJ`, `NO_EMAIL`, `CO_NATUREZA_JUR`, `ST_CENTRO_CIRURGICO`, `ST_CENTRO_OBSTETRICO`, `ST_CENTRO_NEONATAL`, `ST_ATEND_HOSPITALAR`, `ST_SERVICO_APOIO`, `ST_ATEND_AMBULATORIAL`, `CO_MOTIVO_DESAB`, `CO_AMBULATORIAL_SUS`. | `CO_CNES;"CO_UNIDADE";CO_UF` | cabeçalho do [arquivo CSV (ZIP)](https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/CNES/cnes_estabelecimentos_csv.zip) |
| Endereço, formato e tamanho | CSV, JSON e XML em ZIP, mais uma API. O ZIP do CSV tem 57.349.804 bytes (cerca de 234,6 MB descompactado, pelo cabeçalho do ZIP); o do [JSON](https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/CNES/cnes_estabelecimentos_json.zip) tem 69.155.513 bytes e o do [XML](https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/CNES/cnes_estabelecimentos_xml.zip), 73.781.759. | "Formatos: API; CSV; JSON; XML" | [Conjunto do CNES no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/cnes-cadastro-nacional-de-estabelecimentos-de-saude); [arquivo CSV (ZIP)](https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/CNES/cnes_estabelecimentos_csv.zip); [API](https://apidadosabertos.saude.gov.br/v1/) (sem resposta) |
| Periodicidade | **As fontes divergem.** O plano fala em competência mensal. A página do portal mostra "Atualização não verificável"; o metadado que ela carrega traz "Frequência Atualização: diária", sem aparecer na tela. O ZIP do CSV respondeu com `Last-Modified` de 22/12/2026. | "As bases de dados das informações são disponibilizadas por competência mensal." | [PDA-MS 2026-2028](https://www.gov.br/saude/pt-br/acesso-a-informacao/dados-abertos/pda/plano-de-dados-abertos-2026-2028.pdf/view); [Conjunto do CNES no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/cnes-cadastro-nacional-de-estabelecimentos-de-saude); [arquivo CSV (ZIP)](https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/CNES/cnes_estabelecimentos_csv.zip) |
| Dado pessoal no cadastro | O cadastro inclui estabelecimento de pessoa física. | "seja pessoa física ou jurídica" | [CNES, institucional](https://cnes.datasus.gov.br/pages/sobre/institucional.jsp) |
| Sigilo na publicação | O plano exige sigilo da informação pessoal. | "não sendo permitido o rastreio ou identificação de qualquer cidadão" | [PDA-MS 2026-2028](https://www.gov.br/saude/pt-br/acesso-a-informacao/dados-abertos/pda/plano-de-dados-abertos-2026-2028.pdf/view) |
| Custo | Uso gratuito das bases do Executivo federal cujo direito autoral é da União. | "Fica autorizada a utilização gratuita das bases de dados" | [Decreto 8.777/2016, art. 4º, § 1º](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2016/decreto/d8777.htm) |
| Retenção | **A confirmar** (nada lido sobre prazo). | — | — |
| Crédito | A licença é de atribuição. **A fonte não traz texto de crédito obrigatório**, e sem a versão não se sabe o que a licença exige junto do crédito (link, aviso de alteração). Crédito adotado na [#304](https://github.com/RafaelMKn/Sift/issues/304): "Fonte: CNES, Ministério da Saúde", com o link do conjunto e a data do arquivo. | "Licença: Creative Commons Attribution" | [Conjunto do CNES no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/cnes-cadastro-nacional-de-estabelecimentos-de-saude) |
| Exportação ao cliente | Reúso com atribuição, só de pessoa jurídica e sem dado pessoal. É leitura do time sobre o decreto e a licença; as condições ligadas à versão ficam **a confirmar**. | "permissão irrestrita de reuso das bases de dados publicadas em formato aberto" | [Decreto 8.777/2016, art. 3º, IV](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2016/decreto/d8777.htm) |
| Dado agregado | Não é fonte de avaliação: não há nota. Contagem de estabelecimentos por município pode ser calculada a partir da base. | — | — |
| robots | O host do CNES responde 404 para `robots.txt`. | sem trecho: resposta 404 | [cnes.datasus.gov.br/robots.txt](https://cnes.datasus.gov.br/robots.txt) |

O rodapé do gov.br diz "Todo o conteúdo deste site está publicado sob a licença Creative Commons Atribuição-SemDerivações 3.0 Não Adaptada" ([termos do gov.br](https://www.gov.br/pt-br/termos-de-uso), lido em 2026-12-23). O time **entende** que isso cobre o conteúdo do site, não as bases de dados abertas, porque o portal declara licença própria para o conjunto. Na página do conjunto e na de documentação do CNES, não foi achado link de termos de uso próprios.

**Fica fora:** estabelecimento de pessoa física, profissionais, equipes, endereço, `NO_EMAIL` e `NU_TELEFONE`. O dicionário também menciona campos ausentes do cabeçalho e excluídos do uso, como `NU_CPF`, `CO_CPFDIRETORCLN`, `REG_DIRETORCLN`, `NO_USUARIO_GEO` e `CO_USUARIO`. Tanto `NO_RAZAO_SOCIAL` quanto `NO_FANTASIA` podem identificar uma pessoa. O leitor omite ambos para empresário individual (2135) e natureza ausente ou desconhecida.

**Conclusão do CNES: condições atendidas** na leitura do time. O dicionário federal foi lido e o portal declara licença de atribuição sem indicar a versão. Depois do estudo, a [decisão do Tech Lead, agente de IA, na #54](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-7989500127) esclareceu que a falta da versão não impede o conector. Exige crédito sempre visível, CNPJ próprio válido e teste sintético prévio. Permanecem em aberto a versão, o texto oficial do crédito, a periodicidade, a retenção e a correspondência entre o CSV e o dicionário. Não há autorização para carregar dados reais.

### Leitor sintético desligado

A [#304](https://github.com/RafaelMKn/Sift/issues/304) cobre apenas [`ler_cnes`](../../src/raio_x/catalogo/cnes.py). Recebe linhas binárias de CSV local em UTF-8, separadas por quebra de linha, com campos separados por ponto e vírgula. Quem chama passa `data_arquivo` como `date` e um `Counter` vazio em `descartes`. Na primeira iteração, data inválida ou cabeçalho ausente, inválido ou ambíguo gera `ParametroInvalido` antes dos dados.

O cabeçalho precisa trazer uma vez cada coluna abaixo, em qualquer ordem. O leitor ignora as demais.

- `CO_CNES`, `NU_CNPJ`, `NO_RAZAO_SOCIAL`, `NO_FANTASIA`, `TP_UNIDADE`, `CO_IBGE`, `CO_UF` e `CO_NATUREZA_JUR` fornecem os oito campos de saída. Município e UF saem como códigos. Cada registro também leva o crédito acima, o link do conjunto e a data informada.
- `NU_CNPJ_MANTENEDORA` serve apenas para distinguir o motivo de descarte.

Cada linha aceita gera um registro. Neste recorte, só a sociedade limitada (2062 ou 206-2) libera os nomes. Um nome vazio, com arroba ou com oito ou mais dígitos é omitido para evitar repassar contatos ou CPF. Códigos fora do formato são omitidos. O leitor não grava arquivos nem registra linhas em log.

Cada linha descartada soma uma ocorrência. Os códigos são `cnpj_ausente`, `so_mantenedora`, `cpf`, `cnpj_invalido`, `codificacao_invalida` e `linha_invalida` (CSV malformado ou largura diferente do cabeçalho). O leitor exige um registro por linha física para que aspas abertas ou falhas de codificação não consumam o registro seguinte.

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
| Licença do conjunto | Creative Commons Attribution. **A fonte não informa a versão**, o que impede fechar o texto do crédito e as demais condições da licença. | "Licença: Creative Commons Attribution" | [conjunto no dados.gov.br](https://dados.gov.br/dados/conjuntos-dados/reclamacoes-do-consumidor-gov-br1) |
| Dicionário e arquivos | O portal lista o "Dicionário de Dados" (PDF) e arquivos CSV, todos hospedados em `dados.mj.gov.br`. Em 2026-12-23 o nome **não resolveu no DNS** a partir do ambiente do time: nem o dicionário nem cabeçalho algum foi lido. | sem trecho: falha de DNS | [dicionário](https://dados.mj.gov.br/dataset/0182f1bf-e73d-42b1-ae8c-fa94d9ce9451/resource/90aedbfe-3c91-4c18-86a5-f408d07e7210/download/dicionario-de-dados---consumidorgovbr-v3.pdf); [CSV de 08/2026](https://dados.mj.gov.br/dataset/0182f1bf-e73d-42b1-ae8c-fa94d9ce9451/resource/2a959505-976a-4350-bc00-79892ca4f8fc/download/basecompleta2026-08.csv) |
| Aba "Dados Abertos" do site | A tabela da página ficou em carregamento, sem listar arquivo. | "Mostrando de 0 até 0 de 0 registros" | [Dados Abertos do Consumidor.gov.br](https://www.consumidor.gov.br/pages/dadosabertos/externo/) |
| CNPJ | **Não confirmado**: sem dicionário nem cabeçalho oficial, não se afirma que há nem que não há. | — | — |
| Número agregado por empresa e período | Os campos que o permitiriam **não foram confirmados**. O site informa que o período é o da finalização (linha abaixo). | — | — |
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
| Veredito | `permitido` só para o download do conjunto aberto. O indicador por empresa depende do CNPJ. | — | — |

**Fica fora, qualquer que seja o nome da coluna:** relato, resposta da empresa e comentário do consumidor; qualquer identificador do consumidor; e recorte por característica dele, como sexo, faixa etária, cidade ou protocolo. Os nomes das colunas ficam para quando o dicionário for lido; até lá, só entra o que o conector aceitar por lista explícita.

**Conclusão do Consumidor.gov.br: não confirmado.** Falta ler o dicionário e um cabeçalho oficial para saber se há CNPJ. A [escolha inicial registrada por um agente na #54](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-7978342640) excluiu arquivos sem CNPJ. A [decisão posterior do Tech Lead, agente de IA](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-7989500127) mantém a fonte fora do Beta até confirmar a presença de CNPJ.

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

Nenhum **diretório** nem fonte de avaliação privada merece conector.

1. **CNES, só estabelecimento de pessoa jurídica.** As condições da escolha estão atendidas, com as pendências acima. O leitor sintético exige `NU_CNPJ` próprio válido com dígitos verificadores conferidos, descarta os campos fora de uso e cita a fonte.
2. **Consumidor.gov.br.** Nada a implementar no Beta enquanto o CNPJ não for confirmado.

Custo de implementação e taxa de ligação com o catálogo: **não medidos**.

## Perguntas ao responsável pelo produto

Respondidas pelo responsável pelo produto e [registradas na #54](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-7978342640) por um agente: **Q1** CNES entra no Beta, só pessoa jurídica; **Q2** Consumidor.gov.br só agregado e só se os arquivos tiverem CNPJ, senão depois do Beta; **Q3** diretórios fora do Beta, sem pedir autorização. A tabela conserva o que foi perguntado. A numeração é própria deste documento.

| Q | Pergunta | Opções | Recomendação do time |
|---|---|---|---|
| Q1 | CNES entra no Beta? | **A.** Sim, só pessoa jurídica, depois de ler o dicionário e confirmar a versão da licença. **B.** Só depois do Beta. **C.** Não usar. | **A.** O portal declara licença de atribuição e o decreto cobre o reúso; sem o dicionário, não implementar. |
| Q2 | Mostrar indicador do Consumidor.gov.br? O conjunto traz "Licença: Creative Commons Attribution" ([portal](https://dados.gov.br/dados/conjuntos-dados/reclamacoes-do-consumidor-gov-br1), lido em 2026-12-23). Os [Termos de Uso](https://www.consumidor.gov.br/pages/conteudo/publico/7) (lidos em 2026-12-23) dizem, no item 3, que a consulta a estatísticas é aberta, "independentemente da finalidade do uso da informação", e vedam, no item 5, "utilizar os serviços do Consumidor.gov.br para fins diversos das finalidades do site". | **A.** Sim, agregado, com fonte, período e a regra do índice de solução, depois de confirmar versão da licença e chave. **B.** Só depois do Beta. **C.** Não usar. | **A** se houver CNPJ no arquivo; sem CNPJ, **B**, porque ligar por nome pode atribuir reclamação à empresa errada. |
| Q3 | Vale pedir autorização escrita a algum diretório? | **A.** Não; diretórios ficam fora do Beta. **B.** O mantenedor contata B2B Stack, sem cláusula de coleta lida, ou ABComm, cujo [aviso](https://selos.abcomm.org/associados/) (lido em 2026-12-23) proíbe "a utilização, reprodução" de "qualquer material", com destaque para os selos. | **A.** Sem licença nem volume medido, o custo de negociar não se justifica agora. |

## O que não foi lido

- Páginas do conjunto do CNES em `dadosabertos.saude.gov.br` (sem resposta em 30 s; `opendatasus.saude.gov.br` redireciona para lá), a API em `apidadosabertos.saude.gov.br` e o wiki do CNES: sem resposta em 2026-12-23.
- Um dicionário próprio do arquivo aberto do CNES, se existir, e o conteúdo dos arquivos JSON e XML.
- O dicionário e os cabeçalhos do Consumidor.gov.br: `dados.mj.gov.br` sem resolução de DNS em 2026-12-23; a aba "Dados Abertos" do site não listou arquivos.
- Termos e robots do Clutch: 403.
- Diretrizes de cache, termos do site e "Master Terms" da Foursquare, e contratos enterprise de Foursquare e Trustpilot.

## Reputação por estabelecimento no Beta

**Nenhuma fonte de avaliações está autorizada no Beta.** Conforme a [decisão da #54](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-8081129768), `reputacao_beta(cnpj)` devolve o CNPJ completo normalizado, `status="indisponível"`, `nota=None` e `contagem=None`. A ausência de fonte não permite concluir que a Unidade teve zero avaliações. O [leitor do CNES](#leitor-sintético-desligado) descreve estabelecimentos e não mede satisfação. O CNPJ no Consumidor.gov.br [continua sem confirmação](https://github.com/RafaelMKn/Sift/issues/54#issuecomment-7989500127). Diretórios, raspagem e fontes restritas continuam fora.

O [módulo de domínio](../../src/raio_x/reputacao.py) só valida dados em memória. Não há rota, tarefa, conector, gravação ou efeito no ranking. A simulação abaixo não alimenta a consulta do Beta.

### Amostra sintética e limitações

No [teste do contrato](../../tests/test_reputacao.py), a Unidade de CNPJ sintético gerado pelo contador 54 tem **12 avaliações inventadas**, média **3,5 na escala de 1 a 5**, de **01 a 31/01/2026**. A fonte sintética A, datada de 01/02/2026, indica os temas recorrentes `prazo` e `atendimento`. A média vem pronta. O exemplo não mede representatividade, frequência por tema, satisfação real ou precisão da atribuição. Os temas registram relatos de terceiros. Qualquer oportunidade sugerida seria uma hipótese a validar.

`amostras_sinteticas(entradas)` recebe uma lista de 1 a 100 dicionários com exatamente os campos abaixo e devolve uma tupla de resultados imutáveis na mesma ordem. Cada entrada permanece separada, inclusive repetições. Não se somam contagens nem se combinam médias, mesmo quando os períodos se sobrepõem.

| Campo | Regra da simulação |
| --- | --- |
| `cnpj` | Texto com CNPJ completo da Unidade. As duas funções usam `normalizar_cnpj` para conferir os dígitos e guardar no resultado os 14 algarismos. Filiais com a mesma raiz permanecem distintas. |
| `fonte` | Apenas `sintetica_a` ou `sintetica_b`. O resultado deriva `atribuicao` como “Fonte sintética A” ou “Fonte sintética B”. |
| `inicio`, `fim`, `data_fonte` | Datas Python (`date`), com início ≤ fim ≤ data da fonte. Período inclusivo. |
| `escala`, `nota` | `1-5` ou `0-10` e número finito (`int` ou `float`) dentro da escala, incluindo os extremos. |
| `contagem` | Inteiro de 2 a 1.000.000. A simulação exclui a avaliação individual. Esses limites não comprovam anonimato e não autorizam uso real. Booleanos não valem como números. |
| `temas` | Tupla sem repetição de códigos dentre `prazo`, `atendimento` e `entrega`. Tupla vazia se não houver tema recorrente. |

A saída fixa `retencao="sem_persistencia"`, `natureza="relato_de_terceiros"` e `oportunidade="hipótese"`. O contrato recusa texto livre, autores, contatos, avaliações individuais e campos extras. Falha em qualquer item recusa o lote inteiro com `ReputacaoInvalida`, sem registrar nem repetir a entrada. Os códigos são `lote_invalido`, `campos_invalidos`, `cnpj_invalido` (também na consulta), `fonte_invalida`, `periodo_invalido`, `escala_invalida`, `nota_invalida`, `contagem_invalida` e `temas_invalidos`.

### Antes de integrar

Exigir autorização para a finalidade, atribuição, retenção e eventual exportação. Confirmar o CNPJ próprio na fonte e testar a precisão da ligação por Unidade com casos conhecidos, incluindo filiais. Medir o ganho marginal frente à mesma amostra sem a fonte, comparando acertos novos e atribuições erradas. Nenhum desses resultados pode ser inferido do exemplo sintético.

Para verificar a identidade, as recusas sem eco, a separação em todas as ordens e a ausência de ativação, rode `pytest -q --disable-socket tests/test_reputacao.py`. Confira a documentação com `./verificar.sh docs`.

## Manutenção

Releia as fontes e atualize a data antes de qualquer conector. Mudança de status continua exigindo PR no [manifesto](politicas-fontes.md) com a fonte primária.
