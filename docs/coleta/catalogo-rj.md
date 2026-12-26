# Catálogo do RJ — relatório prévio da carga de teste

A carga do recorte do RJ para a [issue #116](https://github.com/RafaelMKn/Sift/issues/116) rodou em modo de teste no commit [`d408c6b`](https://github.com/RafaelMKn/Sift/commit/d408c6b933b63e383cb6e9cdc42fa88b8c8fc92e). O resumo da execução registra `publicado: false`. As tabelas transcrevem os agregados do resumo e da conferência da máscara dessa execução.

## Conferência da máscara

| Indicador após a carga de teste | Contagem |
| --- | ---: |
| Linhas de empresário individual (natureza jurídica 2135) | 787.812 |
| Campos de nome com máscara aplicada | 439.299 |
| Nomes com sequência de 9 a 11 dígitos após a máscara | **0** |
| Nomes empresariais com sequência após a máscara | 0 |
| Nomes fantasia com sequência após a máscara | 0 |

O resumo e a conferência da máscara coincidem nas contagens de linhas, campos mascarados e nomes com sequência. O resumo também registra zero para cada comprimento (9, 10 e 11 dígitos). A unidade da contagem de máscara é o campo de nome, empresarial ou fantasia. A conferência agrupa os registros pela natureza jurídica e a fonte disponível não identifica o enquadramento como MEI separadamente.

## Volume processado

| Fonte | Linhas lidas | Linhas aceitas | Linhas recusadas | Problemas registrados |
| --- | ---: | ---: | ---: | ---: |
| Receita Federal (RFB) | 74.791.846 | 1.388.216 | 0 | 0 |
| OpenStreetMap (OSM) | Não informado | 6.878 | 0 | 0 |

## Consumo medido

| Etapa | Tempo decorrido (s) | Tempo de CPU (s) | Pico de memória anônima residente (MiB) | Pico de RSS total (MiB) |
| --- | ---: | ---: | ---: | ---: |
| Leitura RFB | 1.824,4 | 1.697,0 | 253 | 281 |
| Leitura OSM | 180,3 | 201,0 | 358 | 1.305 |
| Escrita de teste | 71,4 | 73,0 | 700 | 741 |

Tempo decorrido é o tempo de relógio. Tempo de CPU soma o tempo de processamento e pode superar o tempo de relógio em uma etapa. RSS é a memória total residente em RAM, incluindo a parte anônima.

O resumo global das 1.040 amostras registra 2.076,0 s de relógio, 1.974,7 s de CPU, pico de 700 MiB de memória anônima e mínimo de 4.371 MiB de memória disponível no sistema. O maior RSS entre as etapas registradas foi 1.305 MiB na leitura OSM. A soma dos valores por etapa dá 2.076,1 s de relógio e 1.971,0 s de CPU. Os totais reportados são os do resumo global.

O pico de uso do diretório temporário foi 2.948 MiB e o mínimo de disco livre observado foi 24 GiB. O tamanho da versão do catálogo fica pendente de medição.

### Estimativa das fases da leitura RFB

| Fase inferida | Tempo decorrido estimado (s) | CPU estimada (s) |
| --- | ---: | ---: |
| Empresas | 426,0 | 404,0 |
| Estabelecimentos | 895,0 | 822,0 |
| Junção | 503,4 | 473,0 |

Os tempos decorridos são diferenças entre os marcos inferidos no resumo. As fases somam 1.824,4 s de relógio e 1.699,0 s de CPU estimada. A CPU medida para a leitura RFB consta na tabela de etapas.

## Pendências da carga publicada

- Demonstrar a cobertura por município, Tipo de negócio e situação cadastral, explicando eventuais ausências.
- Medir o tamanho da versão e o desempenho das consultas. Comparar os resultados com o [spike da ADR 0011](../adr/0011-armazenamento-beta.md) para reavaliar o desenho.
- Comprovar a preservação da versão vigente diante de falha injetada em uma segunda carga.
- Verificar a aplicação da política de retenção da [issue #111](https://github.com/RafaelMKn/Sift/issues/111) após a publicação.
