# Tipo de negócio e CNAE no recorte do Beta

Mapeamento de cada **Tipo de negócio** do Sift para as subclasses da CNAE que entram no catálogo regional do Beta (#33). Este documento só define o recorte por atividade econômica. Ele não traz dados de empresas nem lista de CNPJs.

Issue do mapeamento: [#80](https://github.com/RafaelMKn/Sift/issues/80). Perguntas de produto sobre as propostas: [#83](https://github.com/RafaelMKn/Sift/issues/83).

## Escopo e decisões de origem

- **Recorte decidido pelo responsável pelo produto** (registrado nos comentários da #33): o catálogo do Beta começa com a UF **RJ** e só com os CNAEs dos 5 Tipos de negócio (`ecommerce`, `b2b_servicos`, `clinica`, `saas`, `outro`).
- **Tipos de negócio:** os cinco valores de `CONTEXT.md` e do passo 4 de [`docs/decisoes.md`](../decisoes.md). Este documento não cria tipo novo.
- **O CNAE não define o Tipo de negócio do Lead.** Pelo `CONTEXT.md`, o Tipo de negócio é "Classificação inferida do Lead", e o verificador de evidência classifica "usando apenas o conteúdo coletado" (`src/raio_x/prompts/verificacao_evidencia.md`). O CNAE só decide se a empresa entra no catálogo como candidata. A coluna "Tipo de negócio" é o perfil esperado para aquela subclasse: um ponto de partida, não uma classificação.
- **Aceita** marca o que o responsável pelo produto decidiu, conforme o [registro da decisão na #83](https://github.com/RafaelMKn/Sift/issues/83#issuecomment-7859061705) (19/12/2026). **Proposta** marca o que ainda não foi decidido; até a decisão, essas linhas são provisórias. A seção "Situação das decisões" lista cada item.

## Situação das decisões

**Aceita**, pelo [registro da #83](https://github.com/RafaelMKn/Sift/issues/83#issuecomment-7859061705):

| Item da #83 | Decisão | Onde está |
|---|---|---|
| 1 | `outro` é a lista fechada das 9 subclasses da tabela `outro`; o resto fica fora do catálogo. | Tabela `outro` e seção "`outro`: critério e o que fica fora". |
| 2 | "Vale como": `principal` por padrão; `ambos` só em 4713-0/02, 4713-0/04 e 6203-1/00. | "Como ler as tabelas" e A9. |
| 3 | `ecommerce`: varejo de produto não perecível que pode ser enviado. Ficam fora farmácia, alimentos e fumo, combustíveis, materiais de construção, flores, fogos e armas. | Tabela `ecommerce`, A1, A10 e "Varejo fora de `ecommerce`". |
| 4 | 6202-3/00 e 6311-9/00 em `saas`; 6201-5/01 em `b2b_servicos`. | A2, A3 e A8. |
| 5 | `clinica`: entram 9602-5/02 e 8610-1/01; ficam fora 8610-1/02 e 8711-5/01. | A5, A7 e A13. |
| 6 | Empresário individual incluído, com o tratamento da LGPD e a base legal registrados na implementação da #33. | A6. |
| 7 | Fora do Beta: advocacia, arquitetura, limpeza, tradução, design e portais (6319-4/00). | A11 e A12. |

Continuam **Proposta**, porque o registro não as cobre:

- A4: 8599-6/04 em `b2b_servicos`.
- A14: o perfil esperado quando a empresa entra só por um CNAE secundário `ambos`.
- Em "Varejo fora de `ecommerce`": a saída de loja franca (4713-0/05), recarga de cartuchos (4751-2/02) e embarcações (4763-6/05), grupos que o item 3 não cita.

Definições usadas (texto de `src/raio_x/prompts/verificacao_evidencia.md`):

| Tipo de negócio | Definição |
|---|---|
| `ecommerce` | venda online direta de produtos físicos ou digitais com catálogo, carrinho ou checkout. |
| `b2b_servicos` | consultoria, agência, engenharia, terceirização ou prestação de serviços para empresas. |
| `clinica` | clínica médica, odontológica, estética, veterinária, laboratório ou centro de saúde. |
| `saas` | software ou plataforma na nuvem ofertada por assinatura, planos ou demonstração. |
| `outro` | negócio que não se encaixa nos quatro perfis acima ou página sem indicação clara de um deles. |

## Fonte oficial

- **Classificação:** CNAE, subclasses na **versão 2.3** (IBGE/CONCLA). A documentação da API informa que, desde 1º de janeiro de 2019, as subclasses, e somente elas, estão na versão 2.3.
- **Dados:** API de serviços de dados do IBGE, endpoint [`/api/v2/cnae/subclasses`](https://servicodados.ibge.gov.br/api/v2/cnae/subclasses), com 1.332 subclasses na resposta. Documentação: [API CNAE](https://servicodados.ibge.gov.br/api/docs/cnae?versao=2).
- **Data de consulta:** 2026-12-19.
- **Conferência:** cada código e cada descrição das tabelas abaixo foram comparados por script com a resposta da API na data de consulta: todas as linhas conferem. A descrição oficial está transcrita como a API devolve, em maiúsculas e sem correção de grafia.

## Como ler as tabelas

- **Código:** formato da CONCLA, `NNNN-N/NN`. A API usa os mesmos 7 dígitos sem pontuação (por exemplo, `8630503`).
- **Vale como:** qual CNAE do cadastro da empresa precisa bater para ela entrar no recorte.
  - `principal`: só o CNAE principal.
  - `secundário`: só um CNAE secundário.
  - `ambos`: o principal ou qualquer secundário.
- A regra de "Vale como" é **Aceita** (item 2 da #83): `principal` por padrão, para o catálogo não receber empresas cuja atividade do tipo é só acessória; `ambos` só nas três subclasses de A9. `ambos` amplia quem entra como candidata; a subclasse, principal ou secundária, não basta para afirmar o perfil (A1 e A9).
- Os nomes dos campos de CNAE principal e secundário no arquivo da RFB ficam para a #33 conferir no leiaute oficial.

## Mapeamento por Tipo de negócio

Total: 98 subclasses (40 `ecommerce`, 20 `b2b_servicos`, 26 `clinica`, 3 `saas`, 9 `outro`).

### `ecommerce`

| Código | Descrição oficial | Tipo de negócio | Vale como | Justificativa |
|---|---|---|---|---|
| 4713-0/02 | LOJAS DE VARIEDADES, EXCETO LOJAS DE DEPARTAMENTOS OU MAGAZINES | `ecommerce` | ambos | As notas incluem a loja de pequeno porte e o comércio fora de lojas via internet, telefone ou catálogo; candidata a `ecommerce` (A9). |
| 4713-0/04 | LOJAS DE DEPARTAMENTOS OU MAGAZINES, EXCETO LOJAS FRANCAS (DUTY FREE) | `ecommerce` | ambos | As notas incluem a loja organizada em departamentos e o comércio fora de lojas via internet, telefone ou catálogo; candidata a `ecommerce` (A9). |
| 4751-2/01 | COMÉRCIO VAREJISTA ESPECIALIZADO DE EQUIPAMENTOS E SUPRIMENTOS DE INFORMÁTICA | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4752-1/00 | COMÉRCIO VAREJISTA ESPECIALIZADO DE EQUIPAMENTOS DE TELEFONIA E COMUNICAÇÃO | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4753-9/00 | COMÉRCIO VAREJISTA ESPECIALIZADO DE ELETRODOMÉSTICOS E EQUIPAMENTOS DE ÁUDIO E VÍDEO | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4754-7/01 | COMÉRCIO VAREJISTA DE MÓVEIS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4754-7/02 | COMÉRCIO VAREJISTA DE ARTIGOS DE COLCHOARIA | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4754-7/03 | COMÉRCIO VAREJISTA DE ARTIGOS DE ILUMINAÇÃO | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4755-5/01 | COMÉRCIO VAREJISTA DE TECIDOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4755-5/02 | COMERCIO VAREJISTA DE ARTIGOS DE ARMARINHO | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4755-5/03 | COMERCIO VAREJISTA DE ARTIGOS DE CAMA, MESA E BANHO | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4756-3/00 | COMÉRCIO VAREJISTA ESPECIALIZADO DE INSTRUMENTOS MUSICAIS E ACESSÓRIOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4757-1/00 | COMÉRCIO VAREJISTA ESPECIALIZADO DE PEÇAS E ACESSÓRIOS PARA APARELHOS ELETROELETRÔNICOS PARA USO DOMÉSTICO, EXCETO INFORMÁTICA E COMUNICAÇÃO | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4759-8/01 | COMÉRCIO VAREJISTA DE ARTIGOS DE TAPEÇARIA, CORTINAS E PERSIANAS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4759-8/99 | COMÉRCIO VAREJISTA DE OUTROS ARTIGOS DE USO PESSOAL E DOMÉSTICO NÃO ESPECIFICADOS ANTERIORMENTE | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4761-0/01 | COMÉRCIO VAREJISTA DE LIVROS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4761-0/02 | COMÉRCIO VAREJISTA DE JORNAIS E REVISTAS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4761-0/03 | COMÉRCIO VAREJISTA DE ARTIGOS DE PAPELARIA | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4762-8/00 | COMÉRCIO VAREJISTA DE DISCOS, CDS, DVDS E FITAS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4763-6/01 | COMÉRCIO VAREJISTA DE BRINQUEDOS E ARTIGOS RECREATIVOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4763-6/02 | COMÉRCIO VAREJISTA DE ARTIGOS ESPORTIVOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4763-6/03 | COMÉRCIO VAREJISTA DE BICICLETAS E TRICICLOS; PEÇAS E ACESSÓRIOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4763-6/04 | COMÉRCIO VAREJISTA DE ARTIGOS DE CAÇA, PESCA E CAMPING | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4772-5/00 | COMÉRCIO VAREJISTA DE COSMÉTICOS, PRODUTOS DE PERFUMARIA E DE HIGIENE PESSOAL | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4773-3/00 | COMÉRCIO VAREJISTA DE ARTIGOS MÉDICOS E ORTOPÉDICOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4774-1/00 | COMÉRCIO VAREJISTA DE ARTIGOS DE ÓPTICA | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4781-4/00 | COMÉRCIO VAREJISTA DE ARTIGOS DO VESTUÁRIO E ACESSÓRIOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4782-2/01 | COMÉRCIO VAREJISTA DE CALÇADOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4782-2/02 | COMÉRCIO VAREJISTA DE ARTIGOS DE VIAGEM | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4783-1/01 | COMÉRCIO VAREJISTA DE ARTIGOS DE JOALHERIA | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4783-1/02 | COMÉRCIO VAREJISTA DE ARTIGOS DE RELOJOARIA | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4785-7/01 | COMÉRCIO VAREJISTA DE ANTIGÜIDADES | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4785-7/99 | COMÉRCIO VAREJISTA DE OUTROS ARTIGOS USADOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4789-0/01 | COMÉRCIO VAREJISTA DE SUVENIRES, BIJUTERIAS E ARTESANATOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4789-0/03 | COMÉRCIO VAREJISTA DE OBJETOS DE ARTE | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4789-0/04 | COMÉRCIO VAREJISTA DE ANIMAIS VIVOS E DE ARTIGOS E ALIMENTOS PARA ANIMAIS DE ESTIMAÇÃO | `ecommerce` | principal | Varejo de artigos e alimentos para animais de estimação, enviáveis por entrega. |
| 4789-0/05 | COMÉRCIO VAREJISTA DE PRODUTOS SANEANTES DOMISSANITÁRIOS | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4789-0/07 | COMÉRCIO VAREJISTA DE EQUIPAMENTOS PARA ESCRITÓRIO | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4789-0/08 | COMÉRCIO VAREJISTA DE ARTIGOS FOTOGRÁFICOS E PARA FILMAGEM | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |
| 4789-0/99 | COMÉRCIO VAREJISTA DE OUTROS PRODUTOS NÃO ESPECIFICADOS ANTERIORMENTE | `ecommerce` | principal | Varejo de produto não perecível que pode ser enviado por entrega. |

### `b2b_servicos`

| Código | Descrição oficial | Tipo de negócio | Vale como | Justificativa |
|---|---|---|---|---|
| 7020-4/00 | ATIVIDADES DE CONSULTORIA EM GESTÃO EMPRESARIAL, EXCETO CONSULTORIA TÉCNICA ESPECÍFICA | `b2b_servicos` | principal | Consultoria, citada na definição de `b2b_servicos`. |
| 6204-0/00 | CONSULTORIA EM TECNOLOGIA DA INFORMAÇÃO | `b2b_servicos` | principal | Consultoria em tecnologia da informação, prestada a empresas. |
| 6201-5/01 | DESENVOLVIMENTO DE PROGRAMAS DE COMPUTADOR SOB ENCOMENDA | `b2b_servicos` | principal | Software sob encomenda é serviço de projeto, não produto por assinatura. |
| 6201-5/02 | WEB DESIGN | `b2b_servicos` | principal | Criação de sites e interfaces, serviço típico de agência. |
| 6209-1/00 | SUPORTE TÉCNICO, MANUTENÇÃO E OUTROS SERVIÇOS EM TECNOLOGIA DA INFORMAÇÃO | `b2b_servicos` | principal | Suporte e manutenção de TI, serviço de terceirização. |
| 7311-4/00 | AGÊNCIAS DE PUBLICIDADE | `b2b_servicos` | principal | Agência, citada na definição de `b2b_servicos`. |
| 7319-0/03 | MARKETING DIRETO | `b2b_servicos` | principal | Marketing direto, serviço de agência para empresas. |
| 7319-0/04 | CONSULTORIA EM PUBLICIDADE | `b2b_servicos` | principal | Consultoria em publicidade. |
| 7320-3/00 | PESQUISAS DE MERCADO E DE OPINIÃO PÚBLICA | `b2b_servicos` | principal | Pesquisa de mercado, serviço contratado por empresas. |
| 7112-0/00 | SERVIÇOS DE ENGENHARIA | `b2b_servicos` | principal | Engenharia, citada na definição de `b2b_servicos`. |
| 6920-6/01 | ATIVIDADES DE CONTABILIDADE | `b2b_servicos` | principal | Contabilidade, serviço prestado a empresas. |
| 6920-6/02 | ATIVIDADES DE CONSULTORIA E AUDITORIA CONTÁBIL E TRIBUTÁRIA | `b2b_servicos` | principal | Consultoria contábil e tributária. |
| 7810-8/00 | SELEÇÃO E AGENCIAMENTO DE MÃO DE OBRA | `b2b_servicos` | principal | Seleção e agenciamento de mão de obra, serviço de RH para empresas. |
| 7820-5/00 | LOCAÇÃO DE MÃO DE OBRA TEMPORÁRIA | `b2b_servicos` | principal | Locação de mão de obra temporária, terceirização. |
| 7830-2/00 | FORNECIMENTO E GESTÃO DE RECURSOS HUMANOS PARA TERCEIROS | `b2b_servicos` | principal | Fornecimento e gestão de RH para terceiros, terceirização. |
| 8211-3/00 | SERVIÇOS COMBINADOS DE ESCRITÓRIO E APOIO ADMINISTRATIVO | `b2b_servicos` | principal | Apoio administrativo terceirizado. |
| 8220-2/00 | ATIVIDADES DE TELEATENDIMENTO | `b2b_servicos` | principal | Teleatendimento terceirizado. |
| 8291-1/00 | ATIVIDADES DE COBRANÇAS E INFORMAÇÕES CADASTRAIS | `b2b_servicos` | principal | Cobrança e informação cadastral, serviço prestado a empresas. |
| 8011-1/01 | ATIVIDADES DE VIGILÂNCIA E SEGURANÇA PRIVADA | `b2b_servicos` | principal | Vigilância privada, serviço de terceirização. |
| 8599-6/04 | TREINAMENTO EM DESENVOLVIMENTO PROFISSIONAL E GERENCIAL | `b2b_servicos` | principal | Treinamento profissional e gerencial, que empresas contratam para equipes (caso ambíguo A4). |

### `clinica`

| Código | Descrição oficial | Tipo de negócio | Vale como | Justificativa |
|---|---|---|---|---|
| 8630-5/01 | ATIVIDADE MÉDICA AMBULATORIAL COM RECURSOS PARA REALIZAÇÃO DE PROCEDIMENTOS CIRÚRGICOS | `clinica` | principal | Atendimento médico ambulatorial com procedimentos cirúrgicos (clínica médica). |
| 8630-5/02 | ATIVIDADE MÉDICA AMBULATORIAL COM RECURSOS PARA REALIZAÇÃO DE EXAMES COMPLEMENTARES | `clinica` | principal | Atendimento médico ambulatorial com exames complementares (clínica médica). |
| 8630-5/03 | ATIVIDADE MÉDICA AMBULATORIAL RESTRITA A CONSULTAS | `clinica` | principal | Consultório ou clínica médica restrita a consultas. |
| 8630-5/04 | ATIVIDADE ODONTOLÓGICA | `clinica` | principal | Clínica odontológica, citada na definição de `clinica`. |
| 8640-2/01 | LABORATÓRIOS DE ANATOMIA PATOLÓGICA E CITOLÓGICA | `clinica` | principal | Laboratório, citado na definição de `clinica`. |
| 8640-2/02 | LABORATÓRIOS CLÍNICOS | `clinica` | principal | Laboratório, citado na definição de `clinica`. |
| 8640-2/03 | SERVIÇOS DE DIÁLISE E NEFROLOGIA | `clinica` | principal | Serviço de terapia com atendimento ao paciente (centro de saúde). |
| 8640-2/04 | SERVIÇOS DE TOMOGRAFIA | `clinica` | principal | Serviço de diagnóstico com atendimento ao paciente (centro de saúde). |
| 8640-2/05 | SERVIÇOS DE DIAGNÓSTICO POR IMAGEM COM USO DE RADIAÇÃO IONIZANTE, EXCETO TOMOGRAFIA | `clinica` | principal | Serviço de diagnóstico com atendimento ao paciente (centro de saúde). |
| 8640-2/06 | SERVIÇOS DE RESSONÂNCIA MAGNÉTICA | `clinica` | principal | Serviço de diagnóstico com atendimento ao paciente (centro de saúde). |
| 8640-2/07 | SERVIÇOS DE DIAGNÓSTICO POR IMAGEM SEM USO DE RADIAÇÃO IONIZANTE, EXCETO RESSONÂNCIA MAGNÉTICA | `clinica` | principal | Serviço de diagnóstico com atendimento ao paciente (centro de saúde). |
| 8640-2/08 | SERVIÇOS DE DIAGNÓSTICO POR REGISTRO GRÁFICO - ECG, EEG E OUTROS EXAMES ANÁLOGOS | `clinica` | principal | Serviço de diagnóstico com atendimento ao paciente (centro de saúde). |
| 8640-2/09 | SERVIÇOS DE DIAGNÓSTICO POR MÉTODOS ÓPTICOS - ENDOSCOPIA E OUTROS EXAMES ANÁLOGOS | `clinica` | principal | Serviço de diagnóstico com atendimento ao paciente (centro de saúde). |
| 8640-2/10 | SERVIÇOS DE QUIMIOTERAPIA | `clinica` | principal | Serviço de terapia com atendimento ao paciente (centro de saúde). |
| 8640-2/11 | SERVIÇOS DE RADIOTERAPIA | `clinica` | principal | Serviço de terapia com atendimento ao paciente (centro de saúde). |
| 8640-2/12 | SERVIÇOS DE HEMOTERAPIA | `clinica` | principal | Serviço de terapia com atendimento ao paciente (centro de saúde). |
| 8640-2/13 | SERVIÇOS DE LITOTRIPCIA | `clinica` | principal | Serviço de terapia com atendimento ao paciente (centro de saúde). |
| 8640-2/99 | ATIVIDADES DE SERVIÇOS DE COMPLEMENTAÇÃO DIAGNÓSTICA E TERAPÊUTICA NÃO ESPECIFICADAS ANTERIORMENTE | `clinica` | principal | Complementação diagnóstica e terapêutica com atendimento ao paciente. |
| 8650-0/02 | ATIVIDADES DE PROFISSIONAIS DA NUTRIÇÃO | `clinica` | principal | Atendimento de nutrição em consultório ou clínica (caso ambíguo A6). |
| 8650-0/03 | ATIVIDADES DE PSICOLOGIA E PSICANÁLISE | `clinica` | principal | Atendimento de psicologia em consultório ou clínica (caso ambíguo A6). |
| 8650-0/04 | ATIVIDADES DE FISIOTERAPIA | `clinica` | principal | Clínica de fisioterapia (caso ambíguo A6). |
| 8650-0/05 | ATIVIDADES DE TERAPIA OCUPACIONAL | `clinica` | principal | Atendimento de terapia ocupacional em consultório ou clínica (caso ambíguo A6). |
| 8650-0/06 | ATIVIDADES DE FONOAUDIOLOGIA | `clinica` | principal | Atendimento de fonoaudiologia em consultório ou clínica (caso ambíguo A6). |
| 7500-1/00 | ATIVIDADES VETERINÁRIAS | `clinica` | principal | Clínica veterinária, citada na definição de `clinica`. |
| 9602-5/02 | ATIVIDADES DE ESTÉTICA E OUTROS SERVIÇOS DE CUIDADOS COM A BELEZA | `clinica` | principal | Estética, citada na definição de `clinica` (caso ambíguo A5). |
| 8610-1/01 | ATIVIDADES DE ATENDIMENTO HOSPITALAR, EXCETO PRONTO SOCORRO E UNIDADES PARA ATENDIMENTO A URGÊNCIAS | `clinica` | principal | Hospital tratado como centro de saúde (caso ambíguo A7). |

### `saas`

| Código | Descrição oficial | Tipo de negócio | Vale como | Justificativa |
|---|---|---|---|---|
| 6203-1/00 | DESENVOLVIMENTO E LICENCIAMENTO DE PROGRAMAS DE COMPUTADOR NÃO CUSTOMIZÁVEIS | `saas` | ambos | Desenvolvimento e licenciamento de programa não customizável; candidata a `saas`, sem que as notas separem a oferta na nuvem da venda por distribuidores e representantes (A9). |
| 6202-3/00 | DESENVOLVIMENTO E LICENCIAMENTO DE PROGRAMAS DE COMPUTADOR CUSTOMIZÁVEIS | `saas` | principal | Programa customizável licenciado; cabe em `saas` quando ofertado na nuvem (caso ambíguo A2). |
| 6311-9/00 | TRATAMENTO DE DADOS, PROVEDORES DE SERVIÇOS DE APLICAÇÃO E SERVIÇOS DE HOSPEDAGEM NA INTERNET | `saas` | principal | Provedor de serviço de aplicação e hospedagem na internet (caso ambíguo A3). |

### `outro`

| Código | Descrição oficial | Tipo de negócio | Vale como | Justificativa |
|---|---|---|---|---|
| 8593-7/00 | ENSINO DE IDIOMAS | `outro` | principal | Escola de idiomas: matrícula e venda de cursos podem ser feitas pelo site. |
| 8599-6/03 | TREINAMENTO EM INFORMÁTICA | `outro` | principal | Curso de informática: matrícula e venda de cursos podem ser feitas pelo site. |
| 8599-6/05 | CURSOS PREPARATÓRIOS PARA CONCURSOS | `outro` | principal | Curso preparatório: matrícula e venda de cursos podem ser feitas pelo site. |
| 5510-8/01 | HOTÉIS | `outro` | principal | Hotel: a reserva pode ser feita pelo site. |
| 5510-8/02 | APART HOTÉIS | `outro` | principal | Apart-hotel: a reserva pode ser feita pelo site. |
| 7911-2/00 | AGÊNCIAS DE VIAGENS | `outro` | principal | Agência de viagens: a venda de pacotes pode ser feita pelo site. |
| 6821-8/01 | CORRETAGEM NA COMPRA E VENDA E AVALIAÇÃO DE IMÓVEIS | `outro` | principal | Imobiliária: anúncio de imóveis e contato podem ser feitos pelo site. |
| 6821-8/02 | CORRETAGEM NO ALUGUEL DE IMÓVEIS | `outro` | principal | Imobiliária: anúncio de imóveis e contato podem ser feitos pelo site. |
| 9313-1/00 | ATIVIDADES DE CONDICIONAMENTO FÍSICO | `outro` | principal | Academia: planos e matrícula podem ser vendidos pelo site. |

## `outro`: critério e o que fica fora

`outro` no verificador é o perfil residual: tudo o que não se encaixa nos outros quatro. Se o catálogo seguisse esse sentido, entrariam todas as subclasses da CNAE, e o recorte do Beta deixaria de recortar.

**Critério (Aceita, item 1 da #83: lista fechada).** No catálogo, `outro` cobre só serviços ao consumidor em que matrícula, reserva, venda ou contato podem ser feitos pelo site, e que não são venda de produto (`ecommerce`), serviço a empresas (`b2b_servicos`), saúde (`clinica`) ou software (`saas`). A lista fechada é a das 9 subclasses da tabela `outro` acima: ensino livre, hotelaria, agência de viagens, imobiliária e academia. Subclasse nova em `outro` exige nova decisão.

**Não qualifica a empresa para o catálogo do Beta** toda subclasse que não está nas tabelas acima: 1.234 das 1.332 subclasses da fonte. Exemplos por seção da CNAE: agricultura e pecuária (A), indústrias (B e C), construção (F), atacado e reparação de veículos (G, fora da divisão 47), transporte (H), alimentação (I), finanças (K), administração pública (O), ensino regular (P) e serviços domésticos (T). Também fica fora o varejo da divisão 47 listado em "Varejo fora de `ecommerce`" abaixo.

Uma empresa do catálogo cujo site não confirma o perfil esperado continua no catálogo; o verificador a classifica pelo conteúdo, inclusive como `outro`.

### Varejo fora de `ecommerce`

As 36 subclasses da divisão 47 que não estão na tabela `ecommerce` não qualificam a empresa para o catálogo do Beta (caso A10). Uma empresa com uma delas como CNAE principal só entra por um CNAE secundário `ambos` (A14).

| Grupo | Subclasses | Motivo | Situação |
|---|---|---|---|
| Alimentos, bebidas e fumo | 4711-3/01, 4711-3/02, 4712-1/00, 4721-1/02, 4721-1/03, 4721-1/04, 4722-9/01, 4722-9/02, 4723-7/00, 4724-5/00, 4729-6/01, 4729-6/02, 4729-6/99 | Alimentos perecíveis e mercados com predominância de alimentos, pela descrição oficial; bebidas, doces e fumo ficam no mesmo grupo. | Aceita (item 3) |
| Combustíveis e inflamáveis | 4731-8/00, 4732-6/00, 4784-9/00 | Combustíveis, lubrificantes e GLP. | Aceita (item 3) |
| Materiais de construção | 4741-5/00, 4742-3/00, 4743-1/00, 4744-0/01, 4744-0/02, 4744-0/03, 4744-0/04, 4744-0/05, 4744-0/06, 4744-0/99 | Parte do grupo é volumosa ou a granel (cal, areia, pedra britada, tijolos, telhas, madeira, vidros); o grupo inteiro fica fora. | Aceita (item 3) |
| Farmácia | 4771-7/01, 4771-7/02, 4771-7/03, 4771-7/04 | Fora do Beta por decisão de produto. | Aceita (item 3) |
| Flores naturais | 4789-0/02 | Produto perecível. | Aceita (item 3) |
| Fogos, armas e munições | 4789-0/06, 4789-0/09 | Produtos perigosos. | Aceita (item 3) |
| Loja franca | 4713-0/05 | Loja em aeroporto, porto ou fronteira, pela descrição oficial. | Proposta |
| Recarga de cartuchos | 4751-2/02 | Serviço, não venda de produto. | Proposta |
| Embarcações | 4763-6/05 | Embarcações e outros veículos recreativos. | Proposta |

## Casos ambíguos

A coluna "Situação" diz se a regra foi decidida, com o item do [registro da #83](https://github.com/RafaelMKn/Sift/issues/83#issuecomment-7859061705), ou se continua proposta. "Fora do catálogo" vale para a subclasse: ela não qualifica a empresa, que ainda pode entrar por um CNAE secundário `ambos` (A14).

| Id | Subclasse | Ambiguidade | Regra | Situação |
|---|---|---|---|---|
| A1 | Varejo da divisão 47 em `ecommerce` | Na divisão 47 (varejo), nenhuma subclasse é exclusiva do comércio pela internet: nenhuma descrição cita a internet, e só as notas de 4713-0/02 e 4713-0/04 a citam. A subclasse não diz se a loja vende online. | Entra no catálogo, como candidata, a empresa do varejo de produto não perecível que pode ser enviado por entrega. A loja sem catálogo, carrinho ou checkout não atende à definição de `ecommerce`, e o verificador a classifica pelo conteúdo do site. | Aceita (item 3) |
| A2 | 6202-3/00 | Programa customizável licenciado: pode ser oferta na nuvem (`saas`) ou projeto de implantação (`b2b_servicos`). | `saas`, `principal`. | Aceita (item 4) |
| A3 | 6311-9/00 | Cobre hospedagem de aplicações (`saas`) e também tratamento de dados e hospedagem de páginas, serviços a empresas (`b2b_servicos`). | `saas`, `principal`. | Aceita (item 4) |
| A4 | 8599-6/04 | Treinamento profissional e gerencial: serviço a empresas (`b2b_servicos`) ou curso ao consumidor (`outro`). | `b2b_servicos`, `principal`. | Proposta |
| A5 | 9602-5/02 | Estética está na definição de `clinica`, mas a subclasse também cobre depilação, maquiagem e spas; as clínicas dermatológicas com procedimentos cirúrgicos e exames ficam em 8630-5/01, segundo as notas da subclasse. | `clinica`, `principal`. | Aceita (item 5) |
| A6 | 8650-0/02 a 8650-0/06, 8630-5/03, 9602-5/02, 6201-5/02, 7020-4/00, 7319-0/04 | Atividades exercidas também por um profissional sozinho: o CNPJ pode ser de empresário individual, cujo cadastro identifica uma pessoa física. | O empresário individual entra no catálogo. A regra não depende do CNAE: a #33 identifica o empresário individual pela natureza jurídica do cadastro e registra o tratamento conforme a LGPD e a base legal, como no [manifesto](politicas-fontes.md). Ver "A6: empresário individual e MEI". | Aceita (item 6) |
| A7 | 8610-1/01 e 8610-1/02 | Hospital e pronto-socorro não são clínicas, mas a definição de `clinica` inclui "centro de saúde". | 8610-1/01 entra em `clinica`, `principal`. 8610-1/02 (pronto-socorro e urgência) fica fora. | Aceita (item 5) |
| A8 | 6201-5/01 | Software sob encomenda: serviço de projeto (`b2b_servicos`) ou produto (`saas`). | `b2b_servicos`, `principal`. | Aceita (item 4) |
| A9 | 4713-0/02, 4713-0/04 e 6203-1/00 | As notas de 4713-0/02 e 4713-0/04 incluem o comércio fora de lojas via internet, mas também a loja física e a venda por telefone ou catálogo. As notas de 6203-1/00 incluem sistemas operacionais e programas obtidos no comércio ou por distribuidores e representantes, e remetem "o acesso a programas de computador pela internet" a 6319-4/00. A subclasse não separa a venda online nem o software na nuvem. | `ambos`: essas três subclasses tornam a empresa elegível como candidata também quando são CNAE secundário. A elegibilidade não afirma o perfil; o verificador classifica o Lead pelo conteúdo do site. As demais subclasses valem só como `principal`. | Aceita (item 2) |
| A10 | Varejo da divisão 47 fora de `ecommerce` | Qualquer varejo pode ter loja online, mas parte dele fica fora do critério de A1. | Fora do catálogo do Beta, pelos motivos da tabela "Varejo fora de `ecommerce`". | Aceita (item 3), exceto loja franca, recarga de cartuchos e embarcações (Proposta) |
| A11 | 6319-4/00 | Portais e provedores de conteúdo: cobrem desde "o acesso a programas na internet" (`saas`) até portais de notícias e certificação digital. | Fora do catálogo do Beta. | Aceita (item 7) |
| A12 | 6911-7/01, 7111-1/00, 8121-4/00, 7490-1/01, 7410-2/99 | Advocacia, arquitetura, limpeza, tradução e design atendem empresas e pessoas físicas; a subclasse não separa o cliente. | Fora do catálogo do Beta. | Aceita (item 7) |
| A13 | 8711-5/01 | O nome diz "clínicas", mas as notas descrevem moradia com alojamento, alimentação e cuidados para idosos. | Fora do catálogo do Beta. | Aceita (item 5) |
| A14 | Empresa com subclasses de dois tipos, ou com o principal fora do mapa | O CNAE principal pode estar num tipo e um secundário `ambos` em outro, ou fora do mapa. | A empresa entra se o principal ou um secundário `ambos` bater. O perfil esperado segue a tabela "A14: perfil esperado". O Tipo de negócio do Lead continua vindo do site. | Entrada: Aceita (item 2). Perfil esperado: Proposta |

### A14: perfil esperado

**Proposta.** O registro da #83 decide quem entra (item 2), mas não o perfil esperado quando só um secundário `ambos` bate. Exemplos sintéticos, com códigos públicos e sem empresa real:

| Ramo | CNAE principal | CNAEs secundários | Entra? | Perfil esperado |
|---|---|---|---|---|
| 1 | No mapa (ex.: 7020-4/00, `b2b_servicos`) | Qualquer um (ex.: 6203-1/00) | Sim | O da subclasse principal: `b2b_servicos`. |
| 2 | Fora do mapa (ex.: 4711-3/01) | Um `ambos` (ex.: 6203-1/00) | Sim | O da subclasse secundária elegível: `saas`. |
| 3 | Fora do mapa (ex.: 4711-3/01) | `ambos` do mesmo tipo (ex.: 4713-0/02 e 4713-0/04) | Sim | O tipo comum: `ecommerce`. |
| 4 | Fora do mapa (ex.: 4711-3/01) | `ambos` de tipos diferentes (ex.: 4713-0/02 e 6203-1/00) | Sim | Sem perfil esperado: a tabela não escolhe entre os tipos. |
| 5 | Fora do mapa (ex.: 4711-3/01) | Só subclasses `principal` (ex.: 4751-2/01) | Não | Não se aplica. |

Em todos os ramos, o perfil esperado é só ponto de partida: a classificação final do Lead vem do conteúdo do site.

### A6: empresário individual e MEI

- **Decisão (Aceita, item 6 da #83):** o empresário individual entra no catálogo. A #33 o identifica pela natureza jurídica do cadastro e registra o tratamento conforme a LGPD e a base legal.
- **MEI é enquadramento, não natureza jurídica.** O [Manual de Registro de Empresário Individual](https://www.gov.br/empresas-e-negocios/pt-br/drei/legislacao/instrucoes-normativas/arquivos-instrucoes-normativas-em-vigor/AnexoIIManualdeRegistrodeEmpresrioIndividual.pdf) do DREI (Anexo II, com a alteração da Instrução Normativa DREI nº 01, de 24 de janeiro de 2024; seção V, p. 43–44; consulta em 2026-12-19) define o MEI como "o empresário individual que se enquadre na definição do art. 966 do Código Civil", ou o empreendedor rural ali descrito, com receita bruta até o limite do manual, "optante pelo Simples Nacional" e não impedido pela Lei Complementar nº 123, de 2006. A inscrição do MEI é feita pelo Portal do Empreendedor; o enquadramento e o desenquadramento são comunicados pela Receita Federal e pelo Portal do Simples Nacional. O MEI precisa sair do Simei "quando adotar uma natureza jurídica diferente de Empresário Individual".
- **Consequência para a #33:** a decisão inclui o empresário individual, enquadrado ou não como MEI. Distinguir o MEI exige a informação de enquadramento correspondente; a natureza jurídica e o CNAE não bastam para isso. A decisão da #83 não pede essa distinção.

## Manutenção

Releia a fonte e atualize a data de consulta quando o IBGE publicar nova versão das subclasses. Quando uma Proposta for decidida, troque para Aceita com o link do registro da decisão e atualize "Situação das decisões". Mudança de linha exige conferir de novo o código e a descrição contra a fonte.
