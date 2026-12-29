# Etiquetas do OpenStreetMap e Tipo de negócio no recorte do Beta

Lista de etiquetas (`chave=valor`) do OpenStreetMap (OSM) que o importador de pontos do catálogo regional do Beta usa para escolher objetos, com o **Tipo de negócio esperado** de cada uma. Este documento só define a seleção por etiqueta. Ele não traz dados de empresas, pontos nem coordenadas.

Issue do importador: [#114](https://github.com/RafaelMKn/Sift/issues/114), parte 3 da [#33](https://github.com/RafaelMKn/Sift/issues/33). O código que lê a lista é [`catalogo/osm.py`](../../src/raio_x/catalogo/osm.py). O formato segue o [mapa de CNAE](cnae-tipos-de-negocio.md).

## Escopo e situação

- **Tudo neste documento é Proposta.** Nenhuma linha tem decisão registrada do responsável pelo produto. A lista é um ponto de partida para decidir depois; até lá, o importador a usa como está e a troca por outra é uma mudança de código e de documento no mesmo PR.
- **Tipos de negócio:** os cinco valores de `CONTEXT.md` e do passo 4 de [`docs/decisoes.md`](../decisoes.md). Este documento não cria tipo novo.
- **O Tipo é um perfil esperado, não uma classificação.** Como no CNAE, o Tipo de negócio do Lead continua vindo do conteúdo do site; a etiqueta só diz o que se espera de um objeto do OSM que a tem.
- **O ponto do OSM não guarda o Tipo.** A tabela `ponto_osm` do catálogo não tem coluna de Tipo de negócio. O importador usa a lista só para escolher os objetos; `tipos_esperados` devolve o Tipo de uma etiqueta para quem precisar dele depois (por exemplo, a resolução de candidatos da [#35](https://github.com/RafaelMKn/Sift/issues/35)).
- **Critério de escolha das linhas:** as linhas imitam o recorte do [mapa de CNAE](cnae-tipos-de-negocio.md), cuja decisão está registrada na [#83](https://github.com/RafaelMKn/Sift/issues/83): varejo de produto não perecível que pode ser enviado em `ecommerce`; serviços a empresas em `b2b_servicos`; saúde em `clinica`; hospedagem, ensino livre, imobiliárias, agências de viagem e academias em `outro`. A correspondência entre uma etiqueta e uma subclasse da CNAE é aproximada e não foi conferida linha a linha.
- **Definição das etiquetas:** as chaves e os valores são os do vocabulário do OSM (página Map Features do wiki). As descrições em português são nossas e não foram conferidas contra o wiki nesta entrega. A lista também não foi comparada com o uso real das etiquetas no extrato do RJ. O teste de carga de 29/12/2026 leu o extrato do Sudeste de 18/12/2026 e aceitou 6.878 pontos do RJ com estas etiquetas, sem fazer essa comparação ([relatório](catalogo-rj.md)).

## Como ler a tabela

- **Etiqueta:** `chave=valor`. O objeto entra se alguma das suas etiquetas está na lista. Um valor com vários itens separados por `;` (por exemplo `shop=books;gift`) entra se algum item está na lista.
- **Tipo de negócio:** o perfil esperado do objeto. Se um objeto tem etiquetas de Tipos diferentes, `tipos_esperados` devolve todos eles.
- **Situação:** `Proposta` em todas as linhas.
- O objeto também precisa estar dentro da fronteira administrativa do RJ que vem no extrato (relação com `boundary=administrative`, `admin_level=4` e `ISO3166-2=BR-RJ`). O catálogo guarda só as chaves de seleção (`shop`, `amenity`, `office`, `healthcare`, `tourism`, `leisure`) e `name`; contato, endereço e as demais etiquetas do objeto não entram.

## Mapeamento por Tipo de negócio

Total: 23 etiquetas em `ecommerce`, 7 em `b2b_servicos`, 13 em `clinica`, 0 em `saas` e 7 em `outro`.

### `ecommerce`

| Etiqueta | Descrição no OSM | Tipo de negócio | Situação | Justificativa |
|---|---|---|---|---|
| `shop=appliance` | loja de eletrodomésticos | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=art` | loja de arte | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=bag` | loja de bolsas e malas | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=bicycle` | loja de bicicletas | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=books` | livraria | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=clothes` | loja de roupas | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=computer` | loja de informática | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=cosmetics` | loja de cosméticos | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=electronics` | loja de eletrônicos | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=fashion_accessories` | loja de acessórios de moda | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=furniture` | loja de móveis | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=gift` | loja de presentes | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=jewelry` | joalheria | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=mobile_phone` | loja de celulares | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=musical_instrument` | loja de instrumentos musicais | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=optician` | óptica | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=perfumery` | perfumaria | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=pet` | loja de artigos para animais | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=shoes` | loja de calçados | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=sports` | loja de artigos esportivos | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=stationery` | papelaria | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=toys` | loja de brinquedos | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |
| `shop=video_games` | loja de jogos eletrônicos | `ecommerce` | Proposta | Varejo de produto não perecível que pode ser enviado por entrega. |

### `b2b_servicos`

| Etiqueta | Descrição no OSM | Tipo de negócio | Situação | Justificativa |
|---|---|---|---|---|
| `office=accountant` | escritório de contabilidade | `b2b_servicos` | Proposta | Serviço prestado a empresas. |
| `office=advertising_agency` | agência de publicidade | `b2b_servicos` | Proposta | Serviço prestado a empresas. |
| `office=consulting` | consultoria | `b2b_servicos` | Proposta | Serviço prestado a empresas. |
| `office=employment_agency` | agência de emprego | `b2b_servicos` | Proposta | Serviço prestado a empresas. |
| `office=engineer` | escritório de engenharia | `b2b_servicos` | Proposta | Serviço prestado a empresas. |
| `office=it` | empresa de tecnologia da informação | `b2b_servicos` | Proposta | Serviço de TI prestado a empresas; software por assinatura (`saas`) não tem etiqueta própria no OSM. |
| `office=tax_advisor` | assessoria tributária | `b2b_servicos` | Proposta | Serviço prestado a empresas. |

### `clinica`

| Etiqueta | Descrição no OSM | Tipo de negócio | Situação | Justificativa |
|---|---|---|---|---|
| `amenity=clinic` | clínica | `clinica` | Proposta | Serviço de saúde. |
| `amenity=dentist` | dentista | `clinica` | Proposta | Serviço de saúde. |
| `amenity=doctors` | consultório médico | `clinica` | Proposta | Serviço de saúde. |
| `amenity=hospital` | hospital | `clinica` | Proposta | Serviço de saúde. |
| `amenity=veterinary` | veterinário | `clinica` | Proposta | O perfil `clinica` inclui a clínica veterinária. |
| `healthcare=clinic` | clínica (esquema `healthcare`) | `clinica` | Proposta | Serviço de saúde. |
| `healthcare=dentist` | dentista (esquema `healthcare`) | `clinica` | Proposta | Serviço de saúde. |
| `healthcare=doctor` | médico (esquema `healthcare`) | `clinica` | Proposta | Serviço de saúde. |
| `healthcare=hospital` | hospital (esquema `healthcare`) | `clinica` | Proposta | Serviço de saúde. |
| `healthcare=laboratory` | laboratório | `clinica` | Proposta | O perfil `clinica` inclui o laboratório. |
| `healthcare=physiotherapist` | fisioterapeuta | `clinica` | Proposta | Serviço de saúde. |
| `healthcare=psychotherapist` | psicoterapeuta | `clinica` | Proposta | Serviço de saúde. |
| `shop=beauty` | salão ou clínica de estética | `clinica` | Proposta | O mapa de CNAE põe as atividades de estética em `clinica` (9602-5/02, item 5 da #83). |

### `saas`

Nenhuma etiqueta. O OSM não tem etiqueta para software ou plataforma por assinatura, e esta proposta não inventa uma. Um objeto do OSM nunca terá `saas` como Tipo esperado; o perfil `saas` do catálogo vem só da RFB.

### `outro`

| Etiqueta | Descrição no OSM | Tipo de negócio | Situação | Justificativa |
|---|---|---|---|---|
| `amenity=language_school` | escola de idiomas | `outro` | Proposta | Serviço ao consumidor com matrícula pelo site; não é venda de produto nem saúde (critério de `outro` no mapa de CNAE). |
| `amenity=prep_school` | curso preparatório | `outro` | Proposta | Mesmo critério de `outro`. |
| `leisure=fitness_centre` | academia | `outro` | Proposta | Mesmo critério de `outro`. |
| `office=estate_agent` | imobiliária | `outro` | Proposta | Mesmo critério de `outro`. |
| `shop=travel_agency` | agência de viagens | `outro` | Proposta | Mesmo critério de `outro`. |
| `tourism=apartment` | apartamento de temporada | `outro` | Proposta | Hospedagem, mesmo critério de `outro`. |
| `tourism=hotel` | hotel | `outro` | Proposta | Hospedagem, mesmo critério de `outro`. |

## O que fica fora da lista

Etiquetas que o mapa de CNAE tira do recorte por decisão registrada na [#83](https://github.com/RafaelMKn/Sift/issues/83) (item 3: varejo de alimentos, farmácia, combustíveis, materiais de construção, flores, fogos e armas; item 7: advocacia e arquitetura) não entram na lista. Por exemplo: `shop=supermarket`, `shop=convenience`, `shop=bakery`, `shop=butcher`, `shop=chemist`, `shop=hardware`, `shop=doityourself`, `shop=florist`, `amenity=pharmacy`, `amenity=fuel`, `office=lawyer` e `office=architect`. Esta lista de exemplos não é exaustiva: toda etiqueta que não está na tabela fica fora.

## Perguntas em aberto

Nenhuma delas tem decisão registrada; o importador segue a tabela acima.

- A lista de etiquetas e o Tipo de cada uma (todas as linhas).
- `saas` sem etiqueta: manter assim ou aceitar uma etiqueta aproximada (como `office=it`) com outro Tipo.
- Objeto com etiquetas de Tipos diferentes: hoje o importador o seleciona e `tipos_esperados` devolve todos os Tipos.
- Quais outras etiquetas do objeto o catálogo pode guardar (hoje só as de seleção e `name`).
- O ponto de uma via ou relação é a média dos vértices, não o centro da área; para o recorte por UF isso basta, para a resolução de candidatos pode não bastar.

## Manutenção

Quando uma Proposta for decidida, troque para Aceita com o link do registro da decisão e atualize "Escopo e situação". Mudança de linha exige alterar `ETIQUETAS_POR_TIPO` em `catalogo/osm.py` no mesmo PR; um teste compara o código com as tabelas deste documento.
