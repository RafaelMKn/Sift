# Catálogo regional em Parquet versionado

Núcleo do catálogo da [#33](https://github.com/RafaelMKn/Sift/issues/33), parte 1 ([#112](https://github.com/RafaelMKn/Sift/issues/112)), conforme a opção C da [ADR 0011](../adr/0011-armazenamento-beta.md): Parquet em versões imutáveis, consultado com o DuckDB como biblioteca. O pacote é [`src/raio_x/catalogo/`](../../src/raio_x/catalogo/) e é o contrato das partes 2 a 4 (importadores da RFB e do OSM e comandos da CLI).

Fora do escopo desta parte: ler arquivos da RFB ou do OSM (a RFB entra na parte 2, em "Importar o recorte da RFB"), a CLI e qualquer dado real. Os testes usam só dados sintéticos. A política de retenção foi decidida na [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419): guardar as 2 últimas versões, apagar os arquivos brutos depois de publicar e atualizar uma vez por mês. O programa não faz isso sozinho: a poda não é automática nem tem comando ([#567](https://github.com/RafaelMKn/Sift/issues/567)).

## Camada

`catalogo` está na camada de infraestrutura do [`.importlinter`](../../.importlinter), junto de `coleta` e `db`. O contrato `web-sem-catalogo` proíbe `raio_x.web` de importar o catálogo, direta ou indiretamente. Veja [arquitetura das camadas](arquitetura-camadas.md).

## Disposição em disco

A pasta do catálogo (`raiz`) é escolhida por quem chama.

```text
<raiz>/ATUAL                      nome da versão vigente (uma linha)
<raiz>/.publicacao.lock           trava dos publicadores (fcntl.flock)
<raiz>/staging/<tmp>/             área de trabalho de uma publicação em curso
<raiz>/versoes/<seq>-<hash16>/    versão imutável
    MANIFESTO.json                manifesto, com o SHA-256 de cada um dos outros arquivos
    LICENCAS.md                   fonte, versão, licença e atribuição de cada tabela
    estabelecimento/              Parquet da tabela da RFB (em uf=<UF>/ quando há linhas)
    ponto_osm/                    Parquet da tabela do OSM
<raiz>/uso/<versao>.lock          trava compartilhada que cada leitor aberto segura
```

- O nome da versão é a sequência (6 dígitos ou mais, crescente) e os 16 primeiros caracteres do hash da entrada.
- Uma versão publicada não é alterada. Mudar o esquema gera versão nova, com `versao_esquema` no manifesto.
- O manifesto não grava data nem hora, para a mesma entrada gerar o mesmo manifesto.

## Modelo

[`catalogo/modelo.py`](../../src/raio_x/catalogo/modelo.py) define as duas tabelas, uma por origem. O Tipo de negócio esperado é um ponto de partida; o Tipo de negócio do Lead continua vindo do conteúdo do site ([mapa de CNAE](../coleta/cnae-tipos-de-negocio.md)).

**`estabelecimento` (origem RFB).** Colunas: `cnpj` (14 dígitos, único), `nome_empresarial`, `nome_fantasia` (opcional), `cnae_principal` e `cnaes_secundarios` (CNAE de 7 dígitos, sem pontuação), `natureza_juridica`, `empresario_individual` (booleano), `situacao_cadastral`, `uf`, `municipio_codigo`, `municipio_nome`, `latitude` e `longitude`, `precisao_geo`, `tipo_negocio_esperado` e `situacao_decisao_cnae`.

- `precisao_geo` é `municipio` (latitude e longitude presentes) ou `indisponivel` (as duas vazias).
- `situacao_decisao_cnae` é `aceita` ou `proposta`: a situação da decisão que sustenta o `tipo_negocio_esperado`.
- `empresario_individual` é só o indicador; quem lê a RFB o deriva da natureza jurídica (A6 do mapa). O registro do tratamento pela LGPD está em "Importar o recorte da RFB"; a base legal e a retenção foram decididas na [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419).

**`ponto_osm` (origem OSM, ODbL).** Colunas: `osm_id`, `tipo_objeto` (`node`, `way` ou `relation`), `nome` (opcional), `etiquetas` (mapa texto→texto; guardado como JSON em `etiquetas_json`), `latitude`, `longitude`, `uf`, `municipio_codigo` e `municipio_nome` (os três opcionais), além de `dominio` (opcional, texto). A chave é `(tipo_objeto, osm_id)`.

**Fonte por tabela.** Cada tabela com dados leva uma `FonteTabela` (fonte, versão da fonte, licença e atribuição), gravada no manifesto e no `LICENCAS.md`. `fonte_rfb(versao_fonte)` e `fonte_osm(versao_fonte)` preenchem os padrões do [manifesto de fontes](../coleta/politicas-fontes.md):

- RFB, P1, a confirmar: atribuição "Fonte: Receita Federal do Brasil, dados abertos do CNPJ" e licença "Creative Commons Attribution (versão a confirmar, P1)".
- OSM, [P2 respondida](../coleta/politicas-fontes.md#atribuição-do-openstreetmap-p2): uma tabela por origem e um arquivo de licenças junto da versão; atribuição `Dados do OpenStreetMap e seus contribuidores, licença ODbL: https://opendatacommons.org/licenses/odbl/1-0/`, com o endereço da licença.

## Recorte e mapa de CNAE

- UF do recorte: `UFS_RECORTE` (RJ). Todo `uf` informado tem de estar nele; no OSM a UF pode faltar.
- [`catalogo/mapa_cnae.py`](../../src/raio_x/catalogo/mapa_cnae.py) traz as 98 subclasses do [mapa](../coleta/cnae-tipos-de-negocio.md) (`MAPA_CNAE`). Um teste compara o mapa com as tabelas do documento e com a lista de Propostas.
- `classificar_cnae(principal, secundarios)` aplica a regra de entrada da A14. Principal no mapa (`principal` ou `ambos`): perfil e situação da própria subclasse. Principal fora do mapa: entra só por secundário `ambos`; um tipo só dá esse perfil, tipos diferentes dão `tipo_negocio=None`, e a situação é `proposta` (o perfil por secundário é Proposta na A14). Sem nada no mapa devolve `None`.
- Quem monta o lote chama `classificar_cnae` e preenche `tipo_negocio_esperado` e `situacao_decisao_cnae`; a validação recusa valor diferente do calculado.

## Importar o recorte da RFB

Parte 2 da #33 ([#113](https://github.com/RafaelMKn/Sift/issues/113)): [`catalogo/rfb.py`](../../src/raio_x/catalogo/rfb.py) lê os arquivos abertos do CNPJ, aplica o recorte do Beta e entrega o lote ao `publicar`. Não altera o modelo nem a publicação.

```python
from raio_x.catalogo import importar_rfb, ler_recorte_rfb

resultado = importar_rfb(
    raiz,
    versao_fonte="2026-11",                  # a extração da RFB (por exemplo, o mês)
    empresas=[...], estabelecimentos=[...],  # um arquivo ou a lista das partes (.csv ou .zip)
    cnaes=..., municipios=..., naturezas=...,
    tamanho_lote=50_000,
)
recorte = ler_recorte_rfb(...)               # só lê e filtra; não toca o catálogo
```

**Layout.** O do documento oficial da RFB ([Novo layout dos dados abertos do CNPJ](https://www.gov.br/receitafederal/dados/cnpj-metadados.pdf), lido em 2026-12-19): separador `;`, CNAE secundária com as ocorrências separadas por vírgula, uma tabela de domínio (código e descrição) para CNAEs, municípios e naturezas jurídicas. O documento não diz como os campos são delimitados nem a codificação; o importador espera o que os arquivos publicados trazem: campos entre aspas, sem cabeçalho, ISO-8859-1. Os testes usam só arquivos sintéticos. No teste de carga de 29/12/2026, o importador aceitou os arquivos de 2026-12 com essas premissas: 74.791.846 linhas lidas, nenhuma descartada por codificação ([relatório](../coleta/catalogo-rj.md)). Cada argumento aceita um arquivo ou a lista das partes em que a RFB divide o arquivo; um `.zip` precisa ter um só arquivo dentro.

**Recorte.**

- UF em `UFS_RECORTE` (RJ) e, pelo mapa, CNAE principal `principal` ou `ambos`; CNAE secundário só vale quando a subclasse é `ambos` (`classificar_cnae`, a regra de entrada da A14). As linhas do mapa ainda Proposta entram com `situacao_decisao_cnae = proposta`. O mapa é o `MAPA_CNAE` do pacote, que um teste compara com as tabelas do [documento do mapa](../coleta/cnae-tipos-de-negocio.md); o importador também recusa uma tabela de CNAEs da RFB que não traga todas as subclasses do mapa.
- Toda situação cadastral é importada e gravada como texto: `01` nula, `2` ativa, `3` suspensa, `4` inapta, `08` baixada (códigos do layout, com ou sem zero à esquerda). Código fora dessa lista recusa o lote. O filtro por situação é da consulta.
- Empresário individual: `empresario_individual` é verdadeiro quando a natureza jurídica é `2135`, "Empresário (Individual)" ([A6](../coleta/cnae-tipos-de-negocio.md)). MEI é enquadramento, não natureza jurídica, e não é distinguido aqui; a máscara do CPF (seção de LGPD) vale para toda natureza jurídica (#572), não só para a `2135`.
- Geolocalização: `precisao_geo = indisponivel`, sem latitude e longitude. A [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419) decidiu usar os centroides da tabela oficial do IBGE, com a licença conferida antes do uso (P9), e o importador ainda não faz isso ([#568](https://github.com/RafaelMKn/Sift/issues/568)). O código e o nome do município vêm da RFB.
- Atribuição, licença e fonte: o padrão do manifesto (`fonte_rfb`). A [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419) decidiu que a atribuição à RFB e ao OSM fica em tabela separada, com o arquivo de licenças: cada origem tem a sua tabela, com fonte, licença e atribuição no manifesto, e cada versão grava o `LICENCAS.md`. A versão da licença da RFB segue a confirmar (P1).
- O quadro de sócios não é importado: nenhuma função recebe ou abre esse arquivo. Das colunas de empresas e estabelecimentos, só as usadas acima chegam ao catálogo; telefone, e-mail, endereço e as demais são descartadas na leitura e nunca gravadas.

**Recusas.** Qualquer problema recusa o lote inteiro com `LoteRecusado`, antes de a publicação gravar algo; o `ATUAL` anterior continua valendo. Códigos: `arquivo_ausente`, `arquivo_ilegivel`, `zip_com_mais_de_um_arquivo`, `colunas_inesperadas` (inclui arquivo truncado), `formato_invalido`, `codificacao_inesperada`, `codigo_repetido`, `cnae_do_mapa_ausente_na_tabela`, `municipio_desconhecido`, `natureza_desconhecida`, `empresa_ausente` e `empresa_repetida`. Codificação inesperada é o teto da seção "Codificação por campo" (NUL ou UTF-8 válido com acento nas primeiras 1.000 linhas de um arquivo, ou linhas descartadas por codificação acima de 0,01% das linhas da tabela) ou um problema de codificação numa tabela de domínio; um problema isolado num campo lido descarta só a linha e não recusa o lote. A UF de todo estabelecimento é validada antes do filtro, contra o conjunto fechado do layout da RFB (as 27 UFs e `EX`): UF fora desse conjunto, seja malformada (`R`, `rj`, vazia) ou de formato válido e inexistente (`ZZ`), recusa o lote (`formato_invalido`), e UF do conjunto fora do recorte (por exemplo, `SP` ou `EX`) é descartada. As mensagens citam tabela, linha e campo, nunca o valor. Recorte sem nenhum estabelecimento é recusado (`lote_vazio`), e `versao_fonte` vazia ou `tamanho_lote` menor que 1 levanta `ParametroInvalido`.

**Codificação por campo.** O arquivo é lido em ISO-8859-1, e a verificação é por campo, não por linha ([#160](https://github.com/RafaelMKn/Sift/issues/160)). Três problemas existem, nesta ordem de precedência quando um campo tem mais de um: `nul` (byte nulo), `utf8` (o campo é UTF-8 válido com acento, o que em ISO-8859-1 seria texto trocado; os bytes de continuação de um UTF-8 entre `0x80` e `0xBF` não contam como `c1`) e `c1` (caractere de controle, bytes `0x80` a `0x9F`). Um dado isolado assim é sujeira do arquivo, não prova de codificação errada; a prova de codificação errada é o teto abaixo.

- **Campo que o código não lê:** a linha segue e o problema é contado em `RecorteRfb.codificacao_ignorada`. Não há lista de colunas à parte: a leitura do campo é que verifica, então "lido" e "verificado" são a mesma coisa. Uma coluna que o código lê só em parte das linhas não é lida nas outras: em Estabelecimentos, os CNAEs só nas linhas da UF do recorte, e o CNPJ, o nome fantasia, a situação e o município só nas que passam também pelo mapa de CNAEs; em Empresas, a razão social e a natureza jurídica só nas empresas de um estabelecimento do recorte. A UF de Estabelecimentos e o CNPJ básico de Empresas são lidos em toda linha.
- **Campo que o código lê:** a linha é descartada, contada em `RecorteRfb.codificacao_descartada` (o campo que a descartou, um por linha) e a carga segue. O descarte pesa mais que qualquer outro problema da mesma linha: o que ela já tivesse levantado (por exemplo, um CNPJ malformado) some com ela, porque a linha não chega ao catálogo. Os outros campos ruins da linha descartada vão para `codificacao_ignorada`. As demais recusas valem como sempre para a linha legível: uma UF malformada ou inexistente, lida antes de qualquer outro campo, recusa o lote (`formato_invalido`) mesmo que o nome fantasia da mesma linha seja ilegível. A máscara do CPF (seção abaixo) e o tratamento do nome empresarial e do nome fantasia não mudam: uma linha com nome ilegível é descartada inteira, e o CPF dela não chega ao catálogo.
- **Tabelas de domínio** (CNAEs, municípios e naturezas) não toleram descarte: qualquer problema numa das duas colunas recusa o lote com `codificacao_inesperada`, a tabela e a linha, porque a linha é um código de que o resto da carga depende.
- **Empresa descartada.** Se a linha descartada é de uma empresa do recorte (razão social ou natureza ilegível), seus estabelecimentos do recorte saem da carga e são contados em `RecorteRfb.estabelecimentos_sem_empresa_descartada`; não viram `empresa_ausente`. Se o CNPJ básico da empresa é o campo ilegível, a chave se perde: o estabelecimento fica sem empresa e o lote é recusado com `empresa_ausente`, como para qualquer empresa que falte no arquivo.
- **Teto (arquivo na codificação errada).** O lote é recusado com `codificacao_inesperada` se (1) `NUL` ou `utf8` aparecem em qualquer campo, lido ou não, de uma das primeiras `LINHAS_DA_AMOSTRA` = 1.000 linhas de um arquivo (`c1` não conta nesse caso; um registro entre aspas que ocupa mais de uma linha conta pela linha em que começa, então um registro que começa na 1.000 e fecha na 1.001 ainda está na amostra, e a recusa cita a linha em que ele começa), ou (2) as linhas descartadas de uma tabela passam de 0,01% das linhas lidas dela. A conta é feita por tabela, somando todas as partes do arquivo, ao fim da leitura da tabela, com inteiros: recusa quando `descartadas × 10.000 > lidas × TETO_DESCARTE_POR_10_MIL` (o teto é 1). Exemplos: 10.000 linhas toleram 1 descarte, 9.999 linhas não toleram nenhum, 20.000 toleram 2. Uma tabela com menos de 10.000 linhas não tolera descarte nenhum, e as tabelas de domínio sempre recusam. As linhas "lidas" são os registros do arquivo, sem as linhas em branco, descartados ou não. Um arquivo inteiro em UTF-8 ou UTF-16 é recusado já na amostra.
- **Relatório.** São três grupos de contagem, sem o conteúdo de nenhum campo: `codificacao_ignorada` e `codificacao_descartada`, cada um uma tupla ordenada de `OcorrenciaCodificacao(tabela, coluna, motivo, total)` (a coluna conta a partir de 0, como as constantes `E_*` e `S_*` de `rfb.py`; o e-mail de Estabelecimentos é a 27; `total` conta campos), e `estabelecimentos_sem_empresa_descartada`. O `raio-x catalogo importar` repassa as contagens no stdout, na chave `codificacao` (`ignoradas` e `descartadas`, listas de `{tabela, coluna, motivo, total}` na mesma ordem, e `estabelecimentos_sem_empresa_descartada`), sem o conteúdo de nenhum campo. Carga recusada (inclusive pelo teto) não imprime essas contagens: sai a recusa no padrão da CLI, sem conteúdo de campo.

**Memória (#184).** Cada arquivo é lido em lotes de `tamanho_lote` registros (50.000 por padrão). Ficam na memória só as tabelas de domínio, um mapa de bits de 12,5 MB com os CNPJs básicos do recorte e o lote corrente. Esse mapa tem um conjunto de reserva, para o básico que a leitura aceita mas não tem 8 algarismos ASCII (oito caracteres que `isdigit` aceita, como `²`); só entra nele quem passou nos filtros de UF, CNAE, CNPJ e município, então ele cresce com o recorte, nunca com o arquivo (L-098). Os estabelecimentos do recorte e as empresas deles vão para um banco SQLite temporário (`sift-rfb-`, em `TMPDIR`, apagado ao fim, inclusive na recusa); a junção entre eles é uma consulta, e `recorte_rfb_em_disco` devolve os registros em fluxo. O `publicar` também trabalha em fluxo: normaliza e valida cada tabela num banco temporário (`sift-publicar-`), ordena por chave por consulta, calcula o `sha256` do NDJSON em fluxo e escreve o NDJSON aos poucos em `<raiz>/staging/<tmp>/entrada/` (pasta privada, criada pela publicação, fora de `TMPDIR`); o DuckDB roda com `memory_limit` fixo de 512 MB (constante `MEMORIA_DUCKDB`, sem opção de linha de comando nem variável de ambiente) e `temp_directory` em `<raiz>/staging/<tmp>/duckdb/`. Por isso o consumo de cada etapa não cresce com o tamanho do recorte nem dos arquivos, nem com quantos nomes trazem um número de 11 dígitos nem com as empresas e estabelecimentos de fora do recorte que têm CNPJ básico malformado (piores casos medidos em `tests/test_catalogo_memoria.py`: todo registro aciona a máscara, e 5 mil e 20 mil empresas e estabelecimentos de fora com básico malformado, ambos com o recorte fixo), e o que a leitura da RFB retém ao fim volta para perto do que havia no início. `ler_recorte_rfb` continua existindo e materializa o recorte (uso de testes e de recortes pequenos); a CLI usa o recorte em disco. A #184 não mudou o formato do catálogo, as recusas nem a máscara do CPF: o conteúdo das tabelas publicadas sobre a fixture sintética continua igual ao de antes dela (`tests/test_catalogo_memoria.py`). Disco temporário extra, proporcional ao recorte, que o código não mede nem limita: em `TMPDIR`, os bancos SQLite da RFB e da publicação e os arquivos do OSM (cerca de 1 a 2 KB por estabelecimento no SQLite); em `<raiz>/staging`, o NDJSON e o excedente do DuckDB. No teste de carga de 29/12/2026, o `TMPDIR` ocupava 779 MiB ao fim da leitura da RFB e chegou a 2.951 MiB na do OSM; a pasta do catálogo chegou a 757 MiB durante a gravação ([relatório](../coleta/catalogo-rj.md)).

**Temporários sem dado sem máscara (L-089).** Um nome da Receita pode trazer o CPF, e a máscara vale para toda natureza jurídica (#572). Por isso a razão social e o nome fantasia entram nos bancos temporários já mascarados: o texto original não é gravado nem precisa ser lembrado, e nada na memória cresce com o número de nomes que trazem CPF (L-097). O arquivo de empresas é lido uma vez, depois dos estabelecimentos, e a ordem das recusas é a de sempre (estabelecimentos antes de empresas). Os bancos da junção (`parciais.db` e `empresas.db`) são apagados assim que a junção termina, antes da leitura do OSM. Em SIGTERM e SIGINT a pasta temporária inteira some (`disco.pasta_temporaria` transforma o SIGTERM em saída normal enquanto a pasta existe, e o SIGINT já levanta `KeyboardInterrupt`); em SIGKILL ou queda da máquina nada roda, e por isso o que fica no disco já não tem CPF nos nomes. Falha do SQLite nos temporários (disco cheio, por exemplo) vira a recusa curta `erro_temporario`, sem rastreio de pilha. `tests/test_catalogo_temporarios.py` confere o disco num processo novo com `TMPDIR` próprio, `tests/test_catalogo_rfb_naturezas.py` a leitura única das empresas e `tests/test_catalogo_memoria.py` o pior caso de memória.

**Empresário individual e LGPD.** Registro do tratamento (base legal e retenção decididas na [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419)):

| Item | Registro |
|---|---|
| Finalidade | Qualificar empresas por atividade (CNAE) e local para o Fit do Workspace, a partir de dado que a RFB publica como aberto. |
| Dados do empresário individual | Os do estabelecimento: nome empresarial, nome fantasia, CNAE, natureza jurídica, situação, município. Nada do quadro de sócios, nem telefone, e-mail ou endereço. |
| Minimização | Só as colunas listadas chegam ao catálogo; as demais são descartadas na leitura. No nome empresarial e no nome fantasia, em qualquer natureza jurídica, o que a regra de [CPF em texto livre](mascara-cpf.md) reconhece é mascarado antes de gravar (seção "Máscara do CPF nos nomes"). |
| Base legal | LGPD, art. 7º, §3º, tratamento de dado de acesso público conforme a finalidade, a boa-fé e o interesse público da disponibilização, como no [manifesto](../coleta/politicas-fontes.md). Decidido na [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419). |
| Retenção | Decidida na [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419): as 2 últimas versões, arquivos brutos apagados depois de publicar e atualização mensal. A poda não é automática nem tem comando ([#567](https://github.com/RafaelMKn/Sift/issues/567)). |
| Atendimento ao titular | Não definido. |
| Conferência no arquivo real | No teste de carga de 29/12/2026, com os arquivos de 2026-12, o detector da máscara não achou sequência sensível depois dela em nenhum dos dois nomes, em 1.388.216 registros de todas as naturezas jurídicas. As formas em que o número vem escrito no arquivo não foram levantadas ([relatório](../coleta/catalogo-rj.md)). |

**Máscara do CPF nos nomes.** Decisão do Rafael na [#111](https://github.com/RafaelMKn/Sift/issues/111#issuecomment-7871241419), aplicada a toda natureza jurídica desde a [#572](https://github.com/RafaelMKn/Sift/issues/572). A regra fica só em [CPF em texto livre](mascara-cpf.md). Na leitura da RFB, `mascarar_cpf_no_nome` roda sobre o nome empresarial e o nome fantasia de todo registro, antes de o registro seguir para o `publicar`. `RecorteRfb.nomes_mascarados` conta os campos de nome em que a máscara foi aplicada; cada campo conta uma vez.

O importador não lê o arquivo do Simples Nacional: um MEI só tem `empresario_individual` verdadeiro se o registro vier com natureza `2135`, e o teste de carga não confere com que natureza cada MEI vem. A máscara não depende disso.

## Publicar

```python
from raio_x.catalogo import fonte_osm, fonte_rfb, publicar

resultado = publicar(
    raiz,
    estabelecimentos=registros_rfb,            # lista de dicts com as colunas acima
    fonte_estabelecimentos=fonte_rfb("AAAA-MM"),
    pontos_osm=registros_osm,                  # opcional
    fonte_pontos_osm=fonte_osm("AAAA-MM-DD"),
)
```

- Cada tabela é opcional. A tabela omitida (`None`) é herdada da versão vigente, com o mesmo conteúdo, o mesmo hash e a mesma fonte; sem versão vigente, fica vazia, com fonte `null` no manifesto. Lista vazia é recusada (`lote_vazio`). Informar nenhuma tabela também.
- A validação roda antes de qualquer gravação e recusa o lote inteiro com `LoteRecusado`: CNPJ ou ponto repetido, campo obrigatório ausente, UF fora do recorte, CNAE fora do mapa, classificação divergente, formato e domínio inválidos, geografia incoerente e fonte incompleta. `LoteRecusado.problemas` traz código, tabela, linha e campo (no máximo 50; `total_de_problemas` conta todos). A mensagem nunca repete o valor recusado.
- Sob `fcntl.flock`, o estado é lido de novo: o ponteiro, a versão vigente, a sequência e a mesma entrada já publicada. Entrada igual à vigente não grava nada (`gravou=False`).
- Etapas, na ordem: `staging`, `gravacao`, `manifesto`, `promocao` (a pasta de staging vira `versoes/<nome>`) e `ponteiro` (`os.replace` do `ATUAL`). Falha de E/S ou do DuckDB em qualquer uma levanta `PublicacaoFalhou` com `etapa`; o `ATUAL` anterior segue valendo e o que a publicação criou é removido. O ponto de efetivação é a troca do `ATUAL`: depois dela (inclusive numa interrupção como `KeyboardInterrupt`), a limpeza nunca apaga a pasta da versão para onde o `ATUAL` aponta, e o catálogo abre a versão nova. O que a limpeza não conseguiu remover vem em `restos` e na mensagem.
- O hash da entrada (`entrada_sha256`) cobre o conteúdo canônico de cada tabela, ordenado por chave, e as fontes. A mesma entrada, em qualquer ordem de linhas, dá o mesmo hash e o mesmo conteúdo nas tabelas. Os bytes dos arquivos Parquet podem mudar entre uma gravação e outra, por exemplo com o número de threads, então versões se comparam por `entrada_sha256` e `sha256_conteudo`.
- Se uma tabela precisa ser herdada e a versão vigente não confere com o manifesto, `publicar` recusa com `VersaoIncompleta` e não grava nada. Publicar as duas tabelas sobre uma vigente que não confere é permitido: a nova entra e a antiga fica em disco.

## Consultar

```python
from raio_x.catalogo import abrir

with abrir(raiz) as catalogo:                  # versão vigente; abrir(raiz, versao=nome) abre outra
    pagina = catalogo.estabelecimentos(uf="RJ", cnae="4751201", limite=100)
    while pagina.proximo is not None:
        pagina = catalogo.estabelecimentos(uf="RJ", cnae="4751201", limite=100, apos=pagina.proximo)
```

- `abrir` confere o nome, o manifesto, o esquema e o SHA-256 de todos os arquivos, e depois as contagens de linhas. Versão sem manifesto, com arquivo faltando, sobrando, alterado ou com contagem diferente levanta `VersaoIncompleta`; não devolve resultado parcial. Sem `ATUAL`, levanta `SemVersaoAtual`.
- O objeto aberto fixa a versão. Todas as páginas de uma consulta devem sair dele, para não misturar versões se o `ATUAL` mudar no meio. Enquanto aberto, ele segura a trava de uso da versão.
- `estabelecimentos(uf, municipio_codigo, cnae, tipo_negocio, situacao_cadastral, limite, apos)`: filtros combinados com E, ordem por CNPJ. `cnae` segue a coluna "vale como" do mapa (principal, secundário ou ambos) e recusa código fora do mapa.
- `por_cnpj(cnpj)`: a linha da RFB com esses 14 dígitos, ou `None` se a versão não a tem. Lê uma linha só; é a leitura do [cadastro da análise](alvo-e-cadastro.md).
- `pontos_osm(uf, municipio_codigo, limite, apos)`: ordem por `(tipo_objeto, osm_id)`; o cursor tem a forma `tipo:id`.
- `limite` vai de 1 a 10.000 (padrão 100). O cursor `apos` é o `proximo` da página anterior; `proximo` é `None` na última. Argumento inválido levanta `ParametroInvalido`, sem repetir o valor.
- Se o arquivo de uma versão aberta sumir ou ficar ilegível durante a leitura, a consulta levanta `VersaoIncompleta`.

## Reverter e podar

- `reverter(raiz)` aponta o `ATUAL` para a versão anterior válida e devolve o nome. A anterior é a que o manifesto da vigente declara (`versao_anterior`, a vigente no momento em que ela foi publicada); o destino passa pela mesma conferência do leitor (`abrir`: manifesto, SHA-256 dos arquivos e contagem de linhas), sob a trava; se não confere, a reversão pula para a próxima da cadeia. Sem anterior válida, levanta `ReversaoImpossivel` e a vigente continua valendo e consultável. Nenhuma versão é apagada.
- `podar(raiz, manter=N)` remove versões antigas e **nunca roda sozinha**. Mantém as N mais recentes, a vigente e a de rollback que o manifesto dela declara. Pula, e lista em `em_uso`, a versão que algum leitor mantém aberta (trava `uso/<versao>.lock`) ou cuja trava não pôde ser consultada. Só toca em pastas com nome de versão; qualquer outra coisa na pasta fica como está. Resto sem manifesto (publicação interrompida) conta como removível. `ResultadoPoda.falhas` lista o que não pôde ser removido.
- Sem `ATUAL`, `reverter` e `podar` levantam `SemVersaoAtual` e não criam nada.

## Importador do OSM (parte 3)

[`catalogo/osm.py`](../../src/raio_x/catalogo/osm.py) lê um extrato regional do OpenStreetMap (`.osm.pbf` ou `.osm`) com o Pyosmium e publica só a tabela `ponto_osm`, na issue [#114](https://github.com/RafaelMKn/Sift/issues/114). Não liga nenhum ponto a CNPJ (resolução de candidatos: [#35](https://github.com/RafaelMKn/Sift/issues/35)).

```python
from raio_x.catalogo.osm import importar_pontos_osm, ler_extrato, ler_pontos

resultado = importar_pontos_osm(raiz, "extrato-rj.osm.pbf", versao_fonte="AAAA-MM-DD")
lote = ler_pontos("extrato-rj.osm.pbf")      # só lê; não grava
# Teste sem publicar, com os registros do recorte já filtrado da Receita.
leitura = ler_extrato("extrato-rj.osm.pbf", estabelecimentos=registros_rfb)
print(leitura.relatorio.pontos_com_site, leitura.relatorio.pontos_sem_municipio)
```

- **Seleção:** entra o objeto (`node`, `way` ou área de relação `multipolygon`) com alguma etiqueta de `ETIQUETAS`, a lista proposta de [`docs/coleta/osm-etiquetas.md`](../coleta/osm-etiquetas.md) (Tipo de negócio esperado de cada uma, todas Proposta). Um teste compara a lista do código com o documento.
- **Limite da UF:** o polígono da relação `boundary=administrative`, `admin_level=4` e `ISO3166-2=BR-RJ` do próprio extrato, com buracos e ilhas. Objeto fora dele não entra; ponto exatamente sobre a borda não é definido. Os pontos aceitos levam `uf` `RJ`.
- **Município do ponto** ([#354](https://github.com/RafaelMKn/Sift/issues/354)). O leitor usa os polígonos do extrato com `boundary=administrative` e `admin_level=8` (via fechada ou relação completa). Considera ilhas e buracos. Exige um único limite contendo o ponto, mesmo que dois limites tenham o mesmo nome. Para atribuir o município, o leitor compara as posições com sete casas decimais de grau. Um ponto em divisa compartilhada, inclusive inclinada, pertence aos dois polígonos e soma uma única ocorrência em `pontos_sem_municipio`. O nome é comparado sem acentos ou distinção de caixa, com espaços normalizados e equivalências por UF em `GRAFIAS_MUNICIPAIS`. A comparação exige um único par de código e nome entre os estabelecimentos da mesma UF. Ambos os campos publicados vêm da Receita. Fora dos polígonos, com sobreposição, sem par ou com par ambíguo, o ponto entra com ambos vazios e soma um em `pontos_sem_municipio`.
- **Entrada da Receita.** O argumento opcional `estabelecimentos` de `ler_extrato`, `ler_pontos` e `importar_pontos_osm` recebe um iterável de registros do recorte. O índice mantém somente os municípios distintos. Sem essa entrada, os pontos ficam sem município. Na carga separada, passe os registros da mesma versão da Receita que será herdada.
- **Busca por município.** Se a versão tem pontos OSM e nenhum deles tem código de município, o adaptador não percorre a fase OSM e emite `catalogo:osm_nao_consultado_sem_municipio` já na primeira página. Um município sem resultados numa versão com códigos não gera esse aviso. O filtro de CNAE mantém a precedência do aviso `catalogo:osm_nao_consultado_com_cnae`.
- **Ponto de via e de relação:** média dos vértices (do primeiro anel externo, na relação).
- **O que se guarda:** as etiquetas de seleção (`shop`, `amenity`, `office`, `healthcare`, `tourism`, `leisure`) e `name`. As etiquetas de contato não entram nesse mapa.
- **Domínio sugerido.** O leitor considera `website` e `contact:website` antes de gravar os extratos temporários. Aplica `avaliar_url` localmente e reduz o host ao domínio registrável de `normalizar_recurso`, o mesmo de `Candidato.dominio`. O campo não contém esquema, porta, caminho, consulta ou fragmento. Nenhum site é acessado nessa etapa. A descoberta preserva a origem `osm` e a chave do ponto. A sugestão depende de confirmação ou troca pela pessoa antes de qualquer leitura do site.
- **Contagem de sites.** Cada etiqueta presente e inválida soma um em `sites_descartados`, sem reproduzir o valor. Isso inclui bloqueios das proteções de URL, redes sociais, IPs, credenciais e encurtadores conhecidos da lista local `ENCURTADORES`. Uma etiqueta aproveitável basta. Duas com o mesmo domínio canônico contam um ponto em `pontos_com_site`. Duas com domínios válidos diferentes deixam o ponto sem domínio e somam um em `pontos_com_sites_divergentes`. Sem etiqueta não há descarte.
- **Compatibilidade.** A publicação aceita `dominio` ausente, nulo ou canônico. Um valor bruto nesse campo recusa o lote com `formato_invalido`. Na ausência de domínio o conteúdo canônico mantém o hash anterior. A leitura identifica a coluna no Parquet da versão aberta. Versões sem a coluna devolvem `None` sem regravação.
- **Licença e atribuição:** `fonte_osm(versao_fonte)`, com o texto da [P2](../coleta/politicas-fontes.md#atribuição-do-openstreetmap-p2) (ODbL, com o endereço da licença). A tabela da RFB é herdada da versão vigente, como em `publicar`.
- **Recorte e integridade da geometria (#165):** o extrato regional pode ser maior que o RJ (o do Sudeste traz SP, MG, ES e RJ). A geometria só é exigida das relações da lista (`multipolygon` ou `boundary` com etiqueta de `ETIQUETAS`) que **tocam o recorte**: a relação toca quando alguma de suas vias-membro tem um nó de posição conhecida dentro da caixa envolvente da fronteira do RJ (`Fronteira.caixa`, bordas incluídas; a caixa, e não o polígono, é o critério).
  - Não toca: é **ignorada** e contada em `relacoes_ignoradas_fora_do_recorte`, completa ou não. Nenhum ponto sai dela e nada dela é guardado.
  - Toca e está incompleta (a área não foi montada, ou falta via-membro, nó ou anel): é **descartada** e contada em `relacoes_descartadas_incompletas`. Nunca vira ponto, porque uma área montada em parte daria um ponto malformado.
  - Teto: se as descartadas passarem de 1% das que tocam o recorte (`TETO_DESCARTADAS_POR_CEM`; 1 em 100 passa, 2 em 100 recusam), o extrato é cortado ou corrompido e a carga é recusada com `geometria_incompleta`. Só as que tocam entram na conta.
  - Relação cujos nós conhecidos estão todos fora da caixa, com membro desconhecido (extrato cortado na borda de outra UF): é ignorada, porque não há nó conhecido dentro da caixa. Relação sem nenhuma via-membro no extrato (via ausente ou relação sem membros) também não tem nó conhecido e é ignorada e contada. Quando os nós conhecidos estão na caixa e falta uma via, a relação toca e é descartada.
  - **Limite conhecido:** a via que cruza a caixa sem ter nenhum nó dentro dela (por exemplo, um anel grande que envolve o RJ com todos os vértices fora) não toca o recorte: a relação dela é ignorada, e a via da lista solta nessa condição não vira ponto. O teste `test_via_que_cruza_a_caixa_sem_nenhum_no_dentro_e_ignorada_limite_conhecido` fixa o comportamento.
  - **Subárea de fora:** a relação da lista inteiramente fora da caixa que uma relação que toca referencia como `subarea` volta ao extrato reduzido, porque a referência completa a carrega. Isso não muda a contagem: ela continua sendo uma relação ignorada, contada uma única vez (na classificação da origem), e não vira ponto. O teste `test_issue_165_subarea_externa_referenciada_por_relacao_aceita_conta_uma_vez` fixa o comportamento.
  - **Via recuperada como membro:** a via que cruza a caixa sem nó dentro, quando chega como membro de uma relação que toca, segue a regra de Seleção: o ponto calculado precisa cair dentro da fronteira (`Fronteira.contem` continua aplicado a todo candidato).
  - A fronteira do RJ não muda: continua obrigatória, única e inteira (`fronteira_da_uf_ausente`, `fronteira_da_uf_repetida` e `fronteira_da_uf_incompleta`).
- **Memória (#165, #184):** a leitura não carrega o extrato inteiro com localizações em memória, e o que ela retém não cresce com a parte do extrato que fica fora do RJ nem com o espaço de ids do OSM. Ela cria uma pasta temporária (em `TMPDIR`) e a apaga ao fim, inclusive na recusa. Nela grava dois extratos reduzidos: (1) só a relação da fronteira do RJ, com as vias e os nós dela, e (2) o do recorte, feito por `reduzir_para_o_recorte`, que classifica antes de qualquer anel ser montado:
  1. os ids das vias que decidem: as vias dos limites municipais, as vias-membro das relações da lista e as vias da lista, de dentro e de fora da caixa (leituras que só entregam ao Python relações ou vias, sem nenhum nó). Esses ids vão para um banco SQLite em disco (`_ViasCandidatas`, na pasta temporária), não para um conjunto do Pyosmium: um conjunto denso custaria 4 MiB por faixa de 33,5 milhões de ids tocada, e as vias de relações de fora do recorte, com ids espalhados, fariam a memória crescer com o extrato;
  2. as vias de (1) que têm algum nó com posição conhecida dentro da caixa da fronteira: as vias do extrato passam uma a uma pelo Python, só o id é consultado no banco de (1) e, para as que decidem, o índice em disco (abaixo) por id de nó, sem nenhum conjunto de nós em memória; só os ids das vias que tocam a caixa ficam guardados (o tamanho do recorte);
  3. a relação da lista toca a caixa se alguma via-membro dela está em (2): se não está, é ignorada e contada nessa passagem, e **nada dela é gravado**; a via da lista solta sem nó na caixa também fica de fora.
  Entram no extrato reduzido os limites municipais que tocam a caixa, o nó da lista dentro da caixa, a via da lista que tem nó na caixa, a relação da lista que toca e, de cada via e relação gravada, as vias-membro e todos os nós, **inclusive os que ficam fora da caixa** (a referência completa, que a montagem da área exige). Um teste sintético confere que, com o RJ fixo, 0, 25 e 250 relações inteiramente fora da caixa deixam exatamente o mesmo conjunto de nós, vias e relações no extrato reduzido, e que o pico de alocações do Python não cresce com elas. Só os extratos reduzidos são relidos com as áreas montadas. O extrato de origem não é alterado.
  - **Por que não `BackReferenceWriter` (#184):** os conjuntos de ids do Pyosmium (`IdSet`, `IdTracker`, `IdFilter`, que o `BackReferenceWriter` usa) são densos: 4 MiB por faixa de 33,5 milhões de ids. Ids de nó espalhados até ~1,2e10, como no OSM real, custam até ~1,4 GiB, e a memória não volta ao sistema dentro da etapa; foi isso que derrubou a leitura em 3,8 GiB. O `_EscritorReduzido` guarda os ids de nós referenciados num `array('q')` (8 bytes por nó), as vias e relações referenciadas num `set`, e no fim completa os nós pela posição no índice em disco. Só os ids de via e de relação do que fica no recorte passam por `IdFilter`, o que limita a memória a um teto constante de cerca de 170 MiB (ids de via até ~1,4e9); os ids das vias de fora do recorte nunca entram nele (ficam no banco em disco). O teste `test_issue_184_relacoes_externas_espalhadas_nao_aumentam_o_pico` confere, com 1, 20, 40 e 160 relações de fora com ids de via espalhados por todo o espaço de ids, que o pico de `RssAnon` não cresce. O teste `test_issue_184_o_escritor_reduzido_guarda_o_mesmo_que_o_back_reference_writer` confere que o extrato reduzido guarda as mesmas vias, relações e posições que o `BackReferenceWriter` guardava.
- **Índice de localizações em disco (#165):** o padrão do Pyosmium (`flex_mem`) guarda a posição de todos os nós na memória, e foi isso que estourou o limite com o extrato do Sudeste. A leitura nunca usa esse índice: toda leitura com localizações (a do extrato de origem, para decidir quais vias tocam a caixa, e as dos dois extratos reduzidos) usa `sparse_file_array`, criado por um único ponto do código (`_indice_de_localizacoes`) num arquivo próprio da pasta temporária da leitura, que some com ela, também na recusa e em erro. A escolha: o `sparse_file_array` guarda um registro por nó e não depende do maior id; o `dense_file_array` ocupa o espaço de todos os ids até o maior, e os ids do OSM passam de 10 bilhões. Ele exige o extrato ordenado por id, como o `.osm.pbf` do Geofabrik. Os testes conferem, por um espião no `with_locations`, que todo índice é desse tipo e fica na pasta temporária, que cada leitura tem o seu arquivo, que o arquivo é apagado no sucesso, na recusa e em erro inesperado, e que a passada de origem só consulta o índice para os nós das vias que decidem (as outras vias passam pelo Python só pelo id).
- **Critério de memória e disco temporário (#165, #184):** o limite de menos de 2 GiB vale para a memória anônima do processo (`RssAnon`), com o `MemAvailable` do servidor nunca abaixo de 700 MiB; as páginas do índice em disco, mapeadas pelo kernel, não contam. Disco temporário em `TMPDIR`: os dois extratos reduzidos e os arquivos de índice, sem medição nem limite no código. No teste de carga de 29/12/2026, com o extrato do Sudeste de 18/12/2026, o `TMPDIR` passou de 779 MiB, deixados pela leitura da RFB, a 2.951 MiB nas amostras durante a leitura do OSM, o pico da carga ([relatório](../coleta/catalogo-rj.md)).
- **Saída:** `ler_extrato` devolve `LeituraOsm` (`pontos` e `relatorio`, um `RelatorioOsm` com as contagens de relações, sites e pontos sem município); `ler_pontos` devolve só o lote. A CLI fornece os registros do recorte ao leitor e abre um novo iterador para publicar a tabela completa. Mostra as contagens em `relatorio_osm` no stdout do `importar`, sem id, etiqueta nem coordenada de objeto.
- **Recusas, antes de gravar:** `ExtratoInvalido` com `motivo`: `extrato_ausente`, `extrato_ilegivel` (arquivo que o Pyosmium não lê ou vértice sem localização), `localizacao_invalida` (nó da lista sem posição), `fronteira_da_uf_ausente`, `fronteira_da_uf_repetida` e `fronteira_da_uf_incompleta` (o Pyosmium montou só parte da relação) e `geometria_incompleta` (descartadas acima do teto, descrito acima; abaixo do teto o extrato é aceito, sem as relações descartadas). Extrato sem nenhum objeto da lista dentro da UF levanta `LoteRecusado` (`lote_vazio`). Em todos os casos o catálogo publicado fica intacto.
- **Medido no teste de carga de 29/12/2026** (extrato do Sudeste de 18/12/2026): a leitura do OSM levou 203 s, a memória anônima do processo chegou a 395 MiB nessa etapa, e saíram 6.878 pontos no RJ ([relatório](../coleta/catalogo-rj.md)). O teste do volume de relações de fora mede só as alocações do Python com dados sintéticos, não o índice do Pyosmium. O teste de pertinência ao polígono é em Python puro, sem índice espacial.

Como verificar: `uv run pytest tests/test_catalogo_osm.py tests/test_catalogo_osm_recorte.py tests/test_catalogo_osm_sugestao.py tests/test_catalogo_memoria.py`. O benchmark antes/depois (entrada simples e dobrada, com o mesmo recorte) está em [`experiments/catalogo_memoria/`](../../experiments/catalogo_memoria/README.md).

## CLI do catálogo (parte 4)

Parte 4 da #33 ([#115](https://github.com/RafaelMKn/Sift/issues/115)): [`catalogo/comandos.py`](../../src/raio_x/catalogo/comandos.py) liga o pacote à CLI `raio-x` (ou `python -m raio_x`). Os comandos chamam `ler_recorte_rfb`, `ler_extrato`, `publicar`, `reverter_versoes` e `abrir`; não leem arquivo da RFB nem do OSM por conta própria, e não alteram `rfb.py`, `osm.py` nem `modelo.py`. No pacote, duas mudanças pequenas servem à CLI: `reverter_versoes` (`publicacao.py`; `reverter` passa a chamá-la) e a contagem completa dos problemas do lote (`ContadorProblemas` e `ContagemTabela` em `erros.py`, preenchidos pela `Coleta` de `validacao.py`). Toda opção é nomeada e `--raiz` é a pasta do catálogo.

| Comando | O que faz | Saída (stdout, JSON com chaves ordenadas) |
|---|---|---|
| `raio-x catalogo importar --raiz R --rfb PASTA --osm EXTRATO --versao-rfb V --versao-osm V` | Lê a RFB e o OSM e publica **uma** versão com as duas tabelas (`publicar` com as duas fontes). Entrada igual à vigente não grava (`gravou: false`). | `versao`, `gravou`, `versao_anterior`, `entrada_sha256`, `linhas` (por tabela), `relatorio_osm` (contagens `relacoes_ignoradas_fora_do_recorte`, `relacoes_descartadas_incompletas`, `pontos_com_site`, `sites_descartados`, `pontos_com_sites_divergentes` e `pontos_sem_municipio`) e `codificacao` (contagens de campos ignorados e linhas descartadas por codificação na leitura da RFB; veja "Codificação por campo") |
| `raio-x catalogo reverter --raiz R` | `reverter`: aponta o `ATUAL` para a versão anterior válida; não apaga versão. | `versao` (a vigente agora) e `revertida` (a que saiu); as duas vêm da própria operação, lidas sob a trava de publicação (`reverter_versoes`) |
| `raio-x catalogo situacao --raiz R` | Versão ATUAL, versão anterior declarada, esquema, hash da entrada e, por tabela, `linhas`, `fonte`, `versao_fonte`, `licenca`, `atribuicao` e `herdada_de`. | idem |
| `raio-x catalogo consultar --raiz R [--uf UF] [--municipio COD] [--cnae C] [--tipo-negocio T] [--situacao-cadastral S] [--limite N] [--apos CURSOR]` | `estabelecimentos` da versão ATUAL, com os filtros combinados com E, em ordem de CNPJ. `--limite` vai de 1 a 10.000 (padrão 100): só dígitos `0` a `9` (zeros à esquerda valem pelo valor); a faixa é conferida no texto, antes de converter, então texto numérico longo demais é recusa como qualquer valor fora da faixa. | `versao`, `itens` (as colunas de `estabelecimento`) e `proximo` (o cursor de `--apos`; `null` na última página) |

- **Pasta da RFB.** `--rfb` é uma pasta com arquivos `.csv` ou `.zip` cujo nome começa por `empresas`, `estabelecimentos`, `cnaes`, `municipios` ou `naturezas`, seguido só de dígitos (`Empresas0.zip`, `Empresas1.zip`, `Cnaes.csv`). Os arquivos de um grupo são lidos como partes. Os demais nomes da pasta, como o do quadro de sócios, são ignorados e nunca abertos. Falta de um grupo, link simbólico ou algo que não é arquivo comum num nome do padrão recusa a importação.
- **`--situacao-cadastral`** aceita `nula`, `ativa`, `suspensa`, `inapta` ou `baixada`, o texto que o importador da RFB grava. A biblioteca (`estabelecimentos(situacao_cadastral=...)`) compara com o texto gravado, sem lista fixa.
- **O que `consultar` devolve.** As colunas de `estabelecimento` como estão gravadas, sem acrescentar nem derivar campo. Não há coluna de documento pessoal; a máscara do CPF nos nomes é feita na leitura da RFB, pelo importador, e não aqui.
- **Mesma resposta.** O stdout não traz tempo nem data: duas consultas sobre a mesma versão devolvem o mesmo texto. Uma versão nova pode mudar a resposta (o campo `versao` diz de qual versão veio a resposta).
- **Recusa.** Toda recusa sai no stderr como `Execução recusada: <motivo>`, com código de saída 1 e sem traceback. O motivo é um texto fixo ou o código do catálogo (`LoteRecusado`: tabela, linha, campo e código; `ExtratoInvalido`: o motivo). O motivo não repete o valor recebido (opção, campo de arquivo) nem mostra caminho (um teste passa um valor-sentinela em cada opção e confere o stderr); da `PublicacaoFalhou` não saem a causa nem os caminhos dos restos, apenas a etapa e a quantidade. Uso incorreto da linha de comando (subcomando ou opção desconhecidos, opção sem valor, `--raiz` ou outra obrigatória ausente) também sai como recusa, com o texto fixo `uso inválido`, porque o `argparse` repetiria o valor. Erro de programação (exceção não prevista) não é recusa e mantém o traceback. Uma recusa antes da publicação não cria nem apaga arquivo (a pasta do catálogo nem chega a ser criada), exceto a trava de uso (`uso/<versao>.lock`) que todo leitor cria; a recusa na publicação segue as regras de "Publicar".
- **Valores que o código não confere.** `--tipo-negocio`, `--cnae`, `--uf` e `--apos` são conferidos pela biblioteca (`ParametroInvalido`), e o texto dessa recusa é o dela. `--municipio` é só um texto não vazio: um código inexistente devolve zero itens.
- **Métrica.** Uma linha de log `catalogo_metrica` por execução, recusada ou não e em qualquer `SIFT_LOG_NIVEL` (`DEBUG`, `INFO`, `WARNING` ou `ERROR`), com `comando`, `resultado` (`ok`, `recusada` ou `falhou`), `recusa` (o código da recusa), `etapas_s` e `linhas`. Por fonte (`rfb`, `osm`), `problemas` e `recusadas_por_motivo` contam problemas (uma linha pode ter vários), `recusadas` conta linhas e `diagnosticos_na_amostra` diz quantos problemas a amostra do erro guarda (a contagem completa vai além do limite da amostra). Formato e campos em [observabilidade](observabilidade.md).

Como verificar: `uv run pytest tests/test_catalogo_cli.py tests/test_catalogo_consulta.py`.

## Limites conhecidos

- A trava é `fcntl.flock` num arquivo local: vale entre processos do mesmo host e não vale em disco de rede (ADR 0011). Onde `fcntl` não existe, `publicar`, `reverter` e `podar` levantam `CatalogoIndisponivel`; a leitura continua, sem a trava de uso.
- A poda só enxerga leitores que seguram a trava de uso. Um leitor que não a conseguiu criar (pasta somente leitura) não é visto; ele só fica protegido se a versão for a vigente ou a de rollback.
- O manifesto prova a integridade dos arquivos contra o próprio manifesto, não contra adulteração conjunta dos dois.
- Uma publicação morta à força (`kill -9`) pode deixar uma pasta em `staging/`; ela não é lida por ninguém e pode ser apagada à mão quando nenhuma publicação estiver rodando.
- Volume medido no teste de carga de 29/12/2026: 1.388.216 estabelecimentos e 6.878 pontos do OSM, numa versão de 35,6 MiB, com as consultas do estudo da ADR 0011 repetidas ([relatório](../coleta/catalogo-rj.md)). Repetir numa máquina ociosa continua pendente, como a ADR registra. `abrir` calcula o SHA-256 de todos os arquivos da versão a cada abertura (53,7 ms na mediana do teste).

## Como verificar

```bash
uv run pytest tests/test_catalogo_mapa_cnae.py tests/test_catalogo_validacao.py \
  tests/test_catalogo_publicacao.py tests/test_catalogo_consulta.py \
  tests/test_catalogo_concorrencia.py tests/test_catalogo_rfb.py tests/test_catalogo_rfb_cpf.py tests/test_catalogo_rfb_digitos.py \
  tests/test_catalogo_cli.py \
  tests/engenharia/test_ef_12_camadas.py
bash verificar.d/py-importlinter.sh
```
