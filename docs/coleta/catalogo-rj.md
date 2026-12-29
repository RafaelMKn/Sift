# Carga do catálogo do RJ em modo de teste (29/12/2026)

Relatório do teste da carga do [catálogo](../engenharia/catalogo.md) do Beta, feito numa pasta temporária. **O teste não publicou nada.** A publicação é registrada na [#116](https://github.com/RafaelMKn/Sift/issues/116), depois da confirmação do mantenedor.

Aqui só há números agregados e nomes de município: nenhum nome de empresa ou de pessoa, CNPJ, telefone, endereço ou site.

- **Código:** commit `98ed6f6`, o head do [PR #573](https://github.com/RafaelMKn/Sift/pull/573). Os arquivos do catálogo (`src/`, `scripts/`, `pyproject.toml` e `uv.lock`) são iguais na `main` `1689cba`.
- **Fontes:** dados abertos do CNPJ da Receita Federal (RFB), referência 2026-12, e extrato do OpenStreetMap da região Sudeste de 18/12/2026.
- **Versão gerada:** `000001-948ec441776c1308`, com `entrada_sha256` `948ec441776c13081aa6f98e980f00af53a1441b35d51413a77a1ade0339a7cc`.

## Medidas

Uma execução, em máquina compartilhada e com prioridade baixa. O tempo total, a CPU total e o pico de memória residente vêm do sistema operacional, ao fim do processo. A memória anônima, a memória disponível e o disco vêm de amostras a cada 2 s (o tamanho das pastas, a cada 10 s). Os tempos por etapa vêm do log do produto.

| Medida | Valor |
|---|---:|
| Tempo total (relógio) | 2.000 s (33 min 20 s) |
| CPU | 1.968 s |
| Pico de memória anônima | 784 MiB |
| Pico de memória residente (RSS) | 1.756 MiB |
| Menor memória disponível na máquina | 4.227 MiB |
| Pico do disco temporário | 2.951 MiB |
| Tamanho da versão gravada | 35,6 MiB |
| Linhas lidas da RFB | 74.791.846 |
| Estabelecimentos no catálogo | 1.388.216 |
| Pontos do OpenStreetMap no catálogo | 6.878 |

| Etapa | Tempo (s) | CPU (s) | Memória anônima, pico (MiB) |
|---|---:|---:|---:|
| Leitura da RFB | 1.723 | 1.651 | 248 |
| Leitura do OpenStreetMap | 203 | 241 | 395 |
| Gravação da versão | 64 | 69 | 784 |

O disco temporário é o da pasta temporária (`TMPDIR`). Durante a leitura da RFB ela chegou a 1.128 MiB e, ao fim dela, ocupava 779 MiB. O pico veio durante a leitura do OpenStreetMap. A pasta do catálogo chegou a 757 MiB durante a gravação, e a soma das duas não passou de 2.951 MiB nas amostras.

## Leitura dos arquivos da RFB

O importador aceitou os arquivos de 2026-12: nenhuma linha descartada por codificação e nenhum estabelecimento perdido por empresa descartada. Houve 28 campos com problema de codificação que a leitura não usou, por serem de coluna que o código não lê ou de linha fora do recorte, e essas linhas não foram descartadas (colunas contadas a partir de 0): `rfb_empresas` coluna 1 (utf8): 2; `rfb_estabelecimentos` coluna 14 (nul): 1; `rfb_estabelecimentos` coluna 15 (utf8): 1; `rfb_estabelecimentos` coluna 16 (nul): 1; `rfb_estabelecimentos` coluna 16 (utf8): 18; `rfb_estabelecimentos` coluna 17 (utf8): 1; `rfb_estabelecimentos` coluna 27 (c1): 4.

## Máscara do CPF

A regra está em [CPF em texto livre](../engenharia/mascara-cpf.md). No catálogo, ela vale para o nome empresarial e o nome fantasia de todo registro, em qualquer natureza jurídica ([#572](https://github.com/RafaelMKn/Sift/issues/572)).

A conferência aplicou o detector do produto (`tem_sequencia_sensivel`) aos dois campos de nome de cada registro do catálogo gerado: **0 em 1.388.216 registros**.

Saída da conferência, só os campos do total:

```json
{
  "linhas": 1388216,
  "criterio_nomes_com_sequencia_9_a_11": 0
}
```

## Cobertura

Os 92 municípios do RJ têm estabelecimentos. Nomes na grafia da RFB (`PARATI` é Paraty no IBGE).

| Situação cadastral | Estabelecimentos | % |
|---|---:|---:|
| ativa | 518.190 | 37,3 |
| baixada | 630.678 | 45,4 |
| inapta | 229.300 | 16,5 |
| suspensa | 5.334 | 0,4 |
| nula | 4.714 | 0,3 |
| **Total** | 1.388.216 | 100,0 |

| Tipo de negócio | Total | ativa | baixada | inapta | suspensa | nula |
|---|---:|---:|---:|---:|---:|---:|
| clinica | 183.633 | 109.171 | 54.991 | 18.234 | 906 | 331 |
| ecommerce | 850.773 | 245.879 | 439.333 | 159.466 | 2.461 | 3.634 |
| saas | 15.422 | 7.935 | 4.951 | 2.396 | 132 | 8 |
| b2b_servicos | 240.217 | 113.679 | 89.479 | 35.056 | 1.531 | 472 |
| outro | 98.123 | 41.496 | 41.914 | 14.141 | 303 | 269 |
| sem tipo | 48 | 30 | 10 | 7 | 1 | 0 |
| **Total** | 1.388.216 | 518.190 | 630.678 | 229.300 | 5.334 | 4.714 |

`sem tipo`: entraram só por CNAEs secundários de tipos diferentes, sem perfil único ([A14](cnae-tipos-de-negocio.md#a14-perfil-esperado)).

<details>
<summary>Estabelecimentos por município</summary>

| Município | Total | Ativas | clinica | ecommerce | saas | b2b_servicos | outro | sem tipo |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ANGRA DOS REIS | 13.309 | 4.844 | 1.402 | 9.258 | 28 | 1.174 | 1.445 | 2 |
| APERIBE | 657 | 287 | 57 | 525 | 2 | 48 | 25 | 0 |
| ARARUAMA | 9.612 | 3.562 | 1.014 | 6.980 | 67 | 1.003 | 547 | 1 |
| AREAL | 934 | 340 | 79 | 586 | 18 | 192 | 59 | 0 |
| ARMACAO DOS BUZIOS | 6.509 | 2.491 | 484 | 3.815 | 28 | 455 | 1.727 | 0 |
| ARRAIAL DO CABO | 3.187 | 1.188 | 212 | 2.018 | 9 | 223 | 725 | 0 |
| BARRA DO PIRAI | 6.588 | 2.228 | 657 | 4.729 | 35 | 784 | 383 | 0 |
| BARRA MANSA | 14.241 | 4.871 | 1.551 | 10.149 | 87 | 1.783 | 671 | 0 |
| BELFORD ROXO | 19.369 | 6.136 | 2.001 | 14.838 | 55 | 1.594 | 881 | 0 |
| BOM JARDIM | 2.195 | 899 | 172 | 1.761 | 8 | 164 | 90 | 0 |
| BOM JESUS DO ITABAPOANA | 2.832 | 1.032 | 369 | 2.093 | 7 | 260 | 103 | 0 |
| CABO FRIO | 23.896 | 8.452 | 2.644 | 16.741 | 98 | 2.345 | 2.067 | 1 |
| CACHOEIRAS DE MACACU | 3.391 | 1.187 | 334 | 2.396 | 79 | 373 | 208 | 1 |
| CAMBUCI | 787 | 289 | 79 | 608 | 9 | 57 | 34 | 0 |
| CAMPOS DOS GOYTACAZES | 34.485 | 12.140 | 3.597 | 25.647 | 190 | 3.421 | 1.630 | 0 |
| CANTAGALO | 1.197 | 421 | 137 | 854 | 7 | 117 | 81 | 1 |
| CARAPEBUS | 559 | 203 | 50 | 438 | 1 | 47 | 23 | 0 |
| CARDOSO MOREIRA | 601 | 249 | 52 | 481 | 1 | 45 | 22 | 0 |
| CARMO | 1.080 | 393 | 116 | 750 | 13 | 134 | 67 | 0 |
| CASIMIRO DE ABREU | 3.310 | 1.040 | 400 | 2.407 | 24 | 283 | 196 | 0 |
| COMENDADOR LEVY GASPARIAN | 946 | 277 | 55 | 428 | 68 | 370 | 25 | 0 |
| CONCEICAO DE MACABU | 1.225 | 422 | 66 | 1.018 | 3 | 72 | 66 | 0 |
| CORDEIRO | 1.905 | 696 | 209 | 1.375 | 14 | 214 | 93 | 0 |
| DUAS BARRAS | 653 | 254 | 56 | 499 | 5 | 62 | 31 | 0 |
| DUQUE DE CAXIAS | 56.139 | 18.649 | 5.922 | 42.109 | 209 | 5.493 | 2.402 | 4 |
| ENGENHEIRO PAULO DE FRONTIN | 712 | 232 | 52 | 496 | 7 | 66 | 91 | 0 |
| GUAPIMIRIM | 3.701 | 1.271 | 275 | 2.068 | 263 | 901 | 194 | 0 |
| IGUABA GRANDE | 1.995 | 736 | 200 | 1.491 | 15 | 160 | 129 | 0 |
| ITABORAI | 11.413 | 3.975 | 1.303 | 7.915 | 47 | 1.467 | 681 | 0 |
| ITAGUAI | 7.522 | 2.364 | 754 | 5.635 | 19 | 705 | 408 | 1 |
| ITALVA | 769 | 270 | 60 | 619 | 3 | 57 | 30 | 0 |
| ITAOCARA | 1.816 | 694 | 174 | 1.401 | 13 | 155 | 73 | 0 |
| ITAPERUNA | 9.347 | 3.429 | 1.281 | 6.664 | 41 | 972 | 388 | 1 |
| ITATIAIA | 2.694 | 967 | 190 | 1.838 | 21 | 249 | 396 | 0 |
| JAPERI | 3.256 | 1.053 | 285 | 2.507 | 13 | 304 | 147 | 0 |
| LAJE DO MURIAE | 356 | 112 | 29 | 287 | 3 | 26 | 11 | 0 |
| MACAE | 21.137 | 7.821 | 2.508 | 13.522 | 121 | 3.435 | 1.551 | 0 |
| MACUCO | 545 | 196 | 54 | 409 | 2 | 51 | 29 | 0 |
| MAGE | 15.350 | 4.840 | 1.280 | 10.667 | 150 | 2.632 | 621 | 0 |
| MANGARATIBA | 2.735 | 963 | 234 | 1.851 | 8 | 281 | 361 | 0 |
| MARICA | 14.992 | 6.518 | 2.044 | 10.121 | 81 | 1.708 | 1.038 | 0 |
| MENDES | 1.253 | 399 | 123 | 873 | 7 | 159 | 91 | 0 |
| MESQUITA | 8.776 | 2.802 | 1.050 | 6.278 | 27 | 928 | 492 | 1 |
| MIGUEL PEREIRA | 2.947 | 965 | 216 | 1.536 | 88 | 923 | 184 | 0 |
| MIRACEMA | 1.873 | 621 | 216 | 1.444 | 10 | 131 | 72 | 0 |
| NATIVIDADE | 1.001 | 381 | 146 | 713 | 3 | 104 | 35 | 0 |
| NILOPOLIS | 11.458 | 3.360 | 1.745 | 7.901 | 39 | 1.202 | 571 | 0 |
| NITEROI | 64.486 | 28.371 | 12.223 | 31.053 | 1.025 | 14.888 | 5.296 | 1 |
| NOVA FRIBURGO | 21.040 | 8.907 | 1.823 | 15.989 | 136 | 1.968 | 1.124 | 0 |
| NOVA IGUACU | 53.537 | 16.920 | 6.227 | 39.565 | 165 | 5.032 | 2.546 | 2 |
| PARACAMBI | 2.826 | 961 | 279 | 2.110 | 20 | 287 | 130 | 0 |
| PARAIBA DO SUL | 3.051 | 1.093 | 315 | 2.146 | 22 | 420 | 148 | 0 |
| PARATI | 4.382 | 1.755 | 298 | 2.549 | 13 | 280 | 1.242 | 0 |
| PATY DO ALFERES | 1.622 | 684 | 172 | 1.208 | 9 | 131 | 102 | 0 |
| PETROPOLIS | 30.534 | 10.853 | 3.297 | 20.561 | 358 | 4.162 | 2.151 | 5 |
| PINHEIRAL | 1.803 | 616 | 127 | 1.365 | 10 | 204 | 97 | 0 |
| PIRAI | 1.686 | 522 | 131 | 1.243 | 11 | 166 | 135 | 0 |
| PORCIUNCULA | 1.215 | 418 | 131 | 916 | 6 | 110 | 52 | 0 |
| PORTO REAL | 1.164 | 444 | 107 | 816 | 14 | 158 | 69 | 0 |
| QUATIS | 780 | 283 | 97 | 537 | 7 | 90 | 49 | 0 |
| QUEIMADOS | 7.023 | 2.444 | 703 | 5.106 | 26 | 799 | 389 | 0 |
| QUISSAMA | 1.037 | 383 | 76 | 807 | 4 | 87 | 63 | 0 |
| RESENDE | 12.239 | 4.260 | 1.650 | 8.035 | 85 | 1.623 | 845 | 1 |
| RIO BONITO | 6.459 | 2.304 | 1.049 | 2.779 | 244 | 2.114 | 272 | 1 |
| RIO CLARO | 816 | 299 | 79 | 642 | 7 | 47 | 41 | 0 |
| RIO DAS FLORES | 653 | 142 | 40 | 263 | 5 | 308 | 37 | 0 |
| RIO DAS OSTRAS | 14.123 | 5.345 | 1.632 | 9.526 | 54 | 1.865 | 1.045 | 1 |
| RIO DE JANEIRO | 649.330 | 256.691 | 97.544 | 344.466 | 9.956 | 145.960 | 51.385 | 19 |
| SANTA MARIA MADALENA | 459 | 174 | 49 | 323 | 6 | 43 | 38 | 0 |
| SANTO ANTONIO DE PADUA | 3.305 | 1.149 | 306 | 2.575 | 16 | 276 | 132 | 0 |
| SAO FIDELIS | 2.200 | 775 | 227 | 1.689 | 10 | 159 | 115 | 0 |
| SAO FRANCISCO DE ITABAPOANA | 1.882 | 728 | 130 | 1.540 | 4 | 115 | 93 | 0 |
| SAO GONCALO | 51.441 | 16.541 | 6.437 | 35.860 | 236 | 6.079 | 2.829 | 0 |
| SAO JOAO DA BARRA | 2.293 | 865 | 176 | 1.703 | 16 | 246 | 151 | 1 |
| SAO JOAO DE MERITI | 28.323 | 7.563 | 2.549 | 22.183 | 85 | 2.073 | 1.430 | 3 |
| SAO JOSE DE UBA | 301 | 127 | 36 | 221 | 0 | 34 | 10 | 0 |
| SAO JOSE DO VALE DO RIO PRETO | 1.158 | 497 | 127 | 880 | 5 | 89 | 57 | 0 |
| SAO PEDRO DA ALDEIA | 7.730 | 2.692 | 823 | 5.520 | 47 | 776 | 564 | 0 |
| SAO SEBASTIAO DO ALTO | 369 | 124 | 24 | 312 | 2 | 21 | 10 | 0 |
| SAPUCAIA | 1.185 | 444 | 112 | 871 | 30 | 120 | 52 | 0 |
| SAQUAREMA | 10.391 | 3.414 | 1.020 | 5.071 | 261 | 3.497 | 542 | 0 |
| SEROPEDICA | 3.398 | 1.192 | 330 | 2.554 | 17 | 302 | 195 | 0 |
| SILVA JARDIM | 1.157 | 397 | 76 | 785 | 4 | 217 | 75 | 0 |
| SUMIDOURO | 624 | 260 | 58 | 493 | 0 | 47 | 26 | 0 |
| TANGUA | 1.342 | 505 | 118 | 1.010 | 4 | 128 | 82 | 0 |
| TERESOPOLIS | 14.082 | 5.757 | 2.079 | 8.587 | 178 | 2.086 | 1.152 | 0 |
| TRAJANO DE MORAES | 476 | 183 | 31 | 378 | 1 | 47 | 19 | 0 |
| TRES RIOS | 7.694 | 2.715 | 889 | 4.875 | 87 | 1.475 | 368 | 0 |
| VALENCA | 4.919 | 1.640 | 550 | 3.625 | 22 | 438 | 284 | 0 |
| VARRE-SAI | 470 | 211 | 70 | 346 | 3 | 28 | 23 | 0 |
| VASSOURAS | 2.543 | 921 | 302 | 1.795 | 15 | 276 | 155 | 0 |
| VOLTA REDONDA | 25.413 | 9.102 | 3.180 | 17.156 | 150 | 3.617 | 1.309 | 1 |
| **Total** | 1.388.216 | 518.190 | 183.633 | 850.773 | 15.422 | 240.217 | 98.123 | 48 |

</details>

## OpenStreetMap

- 6.878 pontos no RJ, todos com município: 4.965 nós (`node`), 1.882 vias (`way`) e 31 relações (`relation`).
- **Com site aproveitável: 566** (8,2%), em 478 domínios distintos.
- Contagens do leitor: `pontos_com_site` 566, `pontos_com_sites_divergentes` 0, `sites_descartados` 48, `pontos_sem_municipio` 0, `relacoes_descartadas_incompletas` 0, `relacoes_ignoradas_fora_do_recorte` 395.

## Consultas e ADR 0011

As três consultas do estudo da [ADR 0011](../adr/0011-armazenamento-beta.md), adaptadas às colunas do catálogo (que não tem Workspace), com o CNAE e o município de mais estabelecimentos. DuckDB direto sobre o Parquet da versão, 50 execuções depois de uma de aquecimento. Estas medidas e as da API vêm de um teste anterior do mesmo dia, no commit `f290112`, com os mesmos arquivos de origem; entre os dois commits, em `src/`, só mudou a leitura dos arquivos da RFB, pela máscara da #572.

| Consulta (ms, p50 / p95) | Teste (1.388.216 estabelecimentos) | Estudo da ADR 0011 (100 mil sintéticas) |
|---|---:|---:|
| UF + CNAE + ativas | 19,9 / 32,7 | 5,9 / 7,4 |
| Município + CNAE (contagem) | 12,1 / 16,9 | 10,4 / 14,0 |
| UF agrupada por CNAE | 9,6 / 11,6 | 5,4 / 8,0 |

A API do produto, com o mesmo catálogo (50 execuções cada; com leitores ao mesmo tempo, 10 s por rodada):

| API do produto (ms) | p50 | p95 |
|---|---:|---:|
| Município + CNAE, 1 item | 38,1 | 51,9 |
| UF + tipo `clinica`, 100 itens | 38,5 | 72,8 |
| UF + CNAE + ativas, 200 itens | 44,5 | 61,6 |
| 1 leitor ao mesmo tempo (22,7 leituras/s, 0 erros) | 42,5 | 56,3 |
| 4 leitores ao mesmo tempo (20,7 leituras/s, 0 erros) | 199,3 | 262,7 |

Abrir o catálogo, que confere o SHA-256 dos arquivos, levou 53,7 ms na mediana de 5 aberturas. A concorrência do estudo tinha um escritor junto dos leitores; aqui há só leitores, então esses números não se comparam.

**Conclusão do Tech Lead (agente de IA), registrada na [#116](https://github.com/RafaelMKn/Sift/issues/116#issuecomment-8186946793):** o desenho da ADR 0011 se mantém. Com 14 vezes o número de linhas do estudo, as consultas continuam em dezenas de milissegundos.

A exceção nas tabelas acima é a API com 4 leitores ao mesmo tempo: p95 de 262,7 ms, sem erro.

**Quando rever:** a ADR manda revisitar a decisão quando o recorte real for medido, o que este teste fez, ou quando a Fase 2 trouxer o Postgres. Fica o segundo momento. A ADR também registra como pendente repetir a medição numa máquina ociosa, e isso continua pendente: este teste rodou em máquina compartilhada.

## Volta

Feito numa cópia do catálogo do teste, com publicações que mudam só a tabela `ponto_osm` (30 pontos sintéticos). Uma falha foi injetada em cada uma das quatro etapas da publicação; depois, `reverter` sem versão anterior, uma segunda versão e `reverter` de novo. Saída do teste (só os campos de resultado):

```json
{
  "falha_injetada": {"gravacao": {"estado_identico": true, "falhou": true, "restos": 0}, "manifesto": {"estado_identico": true, "falhou": true, "restos": 0}, "ponteiro": {"estado_identico": true, "falhou": true, "restos": 0}, "promocao": {"estado_identico": true, "falhou": true, "restos": 0}},
  "staging_vazio": true,
  "reverter_sem_anterior": {"estado_identico": true, "saida": 1},
  "segunda_versao": {"atual_mudou": true, "gravou": true, "linhas": {"estabelecimento": 1388216, "ponto_osm": 30}},
  "reverter": {"atual_voltou": true, "consulta_igual": true, "linhas_iguais": true, "saida": 0}
}
```

Em cada etapa a publicação falhou, o catálogo ficou igual ao de antes e nada sobrou na área de preparo. `reverter` sem anterior recusou, e depois da segunda versão voltou à primeira, com as mesmas linhas e o mesmo resultado de consulta.

## O que falta

- **Localização ([#568](https://github.com/RafaelMKn/Sift/issues/568)):** `precisao_geo` é `indisponivel` nos 1.388.216 estabelecimentos. Os centroides da tabela oficial do IBGE, decididos na [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419), não estão no código, e a licença da tabela precisa ser conferida antes do uso.
- **Poda das versões antigas ([#567](https://github.com/RafaelMKn/Sift/issues/567)):** a [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419) decidiu guardar as 2 últimas versões, mas a poda não roda sozinha nem tem comando. Ela faz falta a partir da terceira carga.
- **48 estabelecimentos sem Tipo de negócio:** entraram só por CNAEs secundários de tipos diferentes, sem perfil único ([A14](cnae-tipos-de-negocio.md#a14-perfil-esperado)). Contam também nas classificações em Proposta, abaixo.
- **77.780 classificações em Proposta:** entraram por CNAE secundário (o perfil esperado por secundário ainda é Proposta, A14) ou por uma linha do [mapa de CNAE](cnae-tipos-de-negocio.md) ainda não aceita.

Os dois últimos itens não têm issue aberta: o que falta decidir ficou fora do [registro da #83](https://github.com/RafaelMKn/Sift/issues/83#issuecomment-7859061705), já fechada.
