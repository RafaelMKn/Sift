# Descoberta de candidatos (QueryPlan e catálogo)

Parte 1 da [#35](https://github.com/RafaelMKn/Sift/issues/35), na issue [#153](https://github.com/RafaelMKn/Sift/issues/153). O pacote é [`src/raio_x/discovery/`](../../src/raio_x/discovery/). É a parte pura do planner: o plano congelado, um adaptador de descoberta sobre o catálogo e a resolução dos candidatos contra as empresas do Workspace.

Fora desta parte, e não feito no código:

- gravar `ProspectingRun` e a prévia com seleção (parte 2, depois do esquema de execução da [#145](https://github.com/RafaelMKn/Sift/issues/145)): entregue na [#154](https://github.com/RafaelMKn/Sift/issues/154), em [prospecção](prospeccao.md);
- busca web e qualquer fonte que o [manifesto de fontes](../coleta/politicas-fontes.md) não autorize para descoberta;
- interpretar `icp` e `oferta` (o ICP versionado é da [#46](https://github.com/RafaelMKn/Sift/issues/46));
- alterar o catálogo, `empresas.py`, `tarefas.py`, a web ou a CLI. A CLI `catalogo consultar` da [#115](https://github.com/RafaelMKn/Sift/issues/115) usa a mesma API de leitura do catálogo e não é usada aqui.

## Camada

`discovery` está na camada `observacoes : discovery` do [`.importlinter`](../../.importlinter): acima de `empresas` e do `catalogo`, abaixo de `analise` e dos demais módulos de Domínio. Importa `raio_x.catalogo`, `raio_x.empresas` e `raio_x.erros`. É uma linha de camada nova; nenhuma exceção. Veja [arquitetura das camadas](arquitetura-camadas.md). Os módulos novos estão em `qualidade/mypy-estritos.txt`.

## QueryPlan

[`plano.py`](../../src/raio_x/discovery/plano.py). Dataclass imutável (`frozen`), só com argumentos nomeados. `meta` e `orcamento` são obrigatórios.

| Campo | Tipo | Regra |
|---|---|---|
| `texto` | texto | até 200 caracteres, espaços colapsados, sem caractere de controle |
| `ufs` | lista | duas letras maiúsculas |
| `municipios` | lista | código do município da RFB (`municipio_codigo` do catálogo) |
| `cnaes` | lista | CNAE de 7 dígitos ASCII (`0-9`) |
| `tipos_negocio` | lista | um dos cinco tipos do Beta (`raio_x.catalogo.TIPOS_NEGOCIO`) |
| `icp`, `oferta` | texto ou `None` | referência opaca, até 200 caracteres, não vazia quando presente |
| `meta` | inteiro | de 1 a 10.000: quantos candidatos promovíveis o plano quer |
| `orcamento` | inteiro | de 1 a 1.000.000 e não menor que `meta`: o máximo de registros que as fontes entregam ao adaptador como conteúdo de página, inclusive os descartados (a sondagem de presença do adaptador do catálogo fica fora; veja "Adaptador de descoberta") |
| `escopo` | texto | `novas`, `conhecidas` ou `ambas` (padrão `ambas`) |
| `exclusoes` | lista | identidades de candidato: `cnpj:<14 dígitos ASCII>` ou `osm:<tipo>:<id>`, com o id em dígitos ASCII, sem zero à esquerda |

- Cada lista tem no máximo 20 valores (1.000 nas exclusões). Dentro de um filtro, os valores valem como OU; entre filtros, como E. O produto de `ufs`, `municipios`, `cnaes` e `tipos_negocio` pode ter no máximo 64 combinações, porque cada combinação é uma consulta ao catálogo, feita uma de cada vez.
- **Dígitos ASCII:** `cnaes`, `cnpj:` e `osm:` aceitam só os dígitos `0-9`. Dígito decimal de outro sistema (arábico-índico, arábico-índico estendido, largura total) é recusado como valor fora do formato, sem ecoar o valor, porque o catálogo só tem códigos ASCII e o valor bruto entraria no hash. O padrão é o mesmo da recusa de `--limite` na CLI (#149). `municipios` já usa `[0-9A-Za-z]`. A regra não muda a forma canônica nem o hash dos planos ASCII, e `versao_plano` continua 1. A mesma regra vale para os cursores da descoberta, da prévia e do adaptador do catálogo (`rfb:`, `osm:` e `<impressão>.<posição>`), para o CNPJ do candidato e do catálogo e para os nomes de versão do catálogo e de migração (#188): dígito de outro sistema é recusado, e o cursor ASCII segue igual.
- Plano sem texto e sem filtro é recusado (plano vazio).
- O plano se normaliza ao ser criado: listas sem repetição e em ordem, texto em NFC e sem espaços repetidos. Para editar, use `dataclasses.replace`: a validação roda de novo.
- **Serialização canônica:** `canonico()` devolve o JSON com chaves em ordem, sem espaços e em ASCII, com `versao_plano` igual a 1. `sha256` é o SHA-256 desse texto. Planos equivalentes têm o mesmo hash. `QueryPlan.de_json` e `QueryPlan.de_dict` fazem o caminho de volta e recusam campo desconhecido, chave repetida, `NaN`, versão diferente de 1 e `meta` ou `orcamento` ausentes.
- **Recusas:** `PlanoInvalido` (também `ValueError`) com o nome do campo e sem o valor recebido.

## Adaptador de descoberta

[`adaptador.py`](../../src/raio_x/discovery/adaptador.py). O protocolo `AdaptadorDescoberta` tem quatro métodos:

- `capabilities()`: `Capacidades(nome, filtros)`, com o nome estável do adaptador e os filtros do plano que ele aplica de fato (`texto`, `ufs`, `municipios`, `cnaes`, `tipos_negocio`);
- `source_policy()`: os ids das fontes do manifesto que ele consulta;
- `discover(plano, limite=, apos=)`: uma `PaginaBruta` (`itens`, `proximo`, `versao`, `lidos`, `avisos`), em ordem determinística, com cursor. `limite` é o que resta do orçamento do plano: a página não pode entregar mais registros que isso;
- `normalize(bruto)`: um registro bruto vira `Candidato`.

`lidos` conta os registros entregues ao adaptador como conteúdo de página, inclusive os que ele descartou, e é o que o orçamento consome; não pode passar de `limite` (senão `AdaptadorInvalido`). `avisos` são códigos que vão para o resultado.

Regras do orçamento (valem para todo adaptador, inclusive os futuros):

1. O orçamento e `lidos` contam os registros entregues ao adaptador como conteúdo de página, mesmo os descartados.
2. O adaptador do catálogo, que lê uma versão local, sonda a presença de registro nas combinações seguintes para saber se `proximo` aponta para algo. Essa sondagem fica fora do orçamento e de `lidos`, como a leitura de um registro a mais que o próprio catálogo já faz por página, e tem duas restrições: no máximo um registro por combinação, e esse registro não é devolvido nem processado.
3. Um adaptador de fonte remota conta qualquer sondagem em `lidos` e no orçamento: a isenção da regra 2 vale só para a leitura local do catálogo.

## Fontes autorizadas

[`fontes.py`](../../src/raio_x/discovery/fontes.py) espelha o quadro "Resumo" de [`politicas-fontes.md`](../coleta/politicas-fontes.md): `POLITICAS` tem uma entrada por linha do quadro, com o nome e o texto do status iguais aos do documento (o teste `test_discovery_fontes.py` compara os dois). O campo `descoberta` é verdadeiro só para `rfb` e `osm`, as fontes com status `permitido` simples e presentes no Beta. Busca web, sites das empresas e as demais ficam fora.

O adaptador não declara a própria autorização. Antes de consultar qualquer coisa, o `Descobridor` passa o `source_policy` de todos os adaptadores por `exigir_autorizadas`; uma fonte desconhecida ou não autorizada levanta `FonteNaoAutorizada` e nenhum adaptador é consultado. Um candidato cuja origem não esteja no `source_policy` do adaptador que o devolveu também levanta `FonteNaoAutorizada`.

## Adaptador do catálogo

[`catalogo.py`](../../src/raio_x/discovery/catalogo.py). `AdaptadorCatalogo(catalogo)` recebe uma `VersaoCatalogo` já aberta (`raio_x.catalogo.abrir`), que quem chama fecha. Só usa `estabelecimentos` e `pontos_osm`; não altera o catálogo. Como todas as páginas saem do mesmo objeto, a versão não muda no meio.

- **Fluxo:** primeiro os estabelecimentos da RFB; depois os pontos do OSM. Cursores: `rfb:<combinação>:<cnpj>` e `osm:<combinação>:<tipo>:<id>`, com a chave vazia no início da combinação. O cursor só aponta para onde há registro: ao terminar uma combinação, o adaptador sonda as seguintes (no máximo um registro por combinação, como o catálogo faz ao ler um a mais por página) e devolve `proximo` `None` se todas estiverem vazias. A sondagem fica fora de `lidos` e do orçamento (regra 2 do "Adaptador de descoberta"): lê no máximo um registro por combinação, e esse registro não é devolvido nem processado. `test_issue_153_sonda_le_no_maximo_um_registro_por_combinacao_e_nao_o_entrega` instrumenta o catálogo e confere os dois limites.
- **Filtros em lista:** uma consulta ao catálogo por combinação (UF, município, CNAE e Tipo de negócio, na ordem canônica do plano), uma de cada vez e cada uma com no máximo o `limite` que resta, então o total lido respeita o orçamento. A ordem é por combinação e, dentro dela, por CNPJ (RFB) ou por tipo e id (OSM). O mesmo registro que casa com duas combinações (por exemplo, dois CNAEs) é mesclado depois, pela deduplicação, e a leitura repetida conta no orçamento.
- **RFB:** `ufs`, `municipios`, `cnaes` e `tipos_negocio`. Cada registro vira um candidato com `fonte` `rfb`, o CNPJ, `nome_fantasia` (ou o nome empresarial), o CNAE principal e o Tipo de negócio esperado.
- **OSM:** `ufs` e `municipios` vão para a consulta; `tipos_negocio` filtra pelo tipo esperado das etiquetas (`raio_x.catalogo.osm.tipos_esperados`). O ponto vira um candidato com `fonte` `osm`, a chave `<tipo>:<id>`, sem CNPJ.
- **O que o catálogo não tem:** o ponto do OSM não traz CNPJ e a RFB não traz site. Nenhum cruzamento por nome, domínio ou posição é feito, então um ponto do OSM é sempre um candidato próprio e todo candidato do catálogo tem `dominio` `None`. Empresa sem site continua candidata. O campo `dominio` existe para adaptadores que o tragam.
- **Com `cnaes` no plano**, o OSM não é consultado (o ponto não tem CNAE) e o resultado traz o aviso `catalogo:osm_nao_consultado_com_cnae`. O aviso depende só do plano: sai em toda página e, portanto, em qualquer parada (meta, orçamento ou fim das fontes), inclusive na primeira combinação.
- **`texto`** não é aplicado pelo catálogo; o resultado traz o aviso `catalogo:filtro_nao_aplicado:texto`.
- Parâmetro recusado pelo catálogo (por exemplo, CNAE fora do mapa do Beta) levanta o `ParametroInvalido` do catálogo.

## Resolução contra as empresas do Workspace

[`resolucao.py`](../../src/raio_x/discovery/resolucao.py). `ResolvedorDeEmpresas(armazenamento, workspace_id)` só lê. `ServicoEmpresas` não tem consulta por CNPJ e esta parte não altera `empresas.py`; por isso o resolvedor usa a porta `ArmazenamentoEmpresas`, a mesma que o `ServicoEmpresas` usa (`obter_estabelecimento_por_cnpj` e `listar_companies_da_raiz`). Regras, nesta ordem:

1. CNPJ completo igual ao de uma Establishment do Workspace: `conhecida`, com a Company e a unidade. O CNPJ completo é único por Workspace, então vence a raiz compartilhada.
2. Sem unidade igual, o CNPJ raiz (8 primeiros dígitos) com exatamente uma Company: `conhecida`, só com a Company (a unidade é nova). Com mais de uma Company: `ambigua`.
3. Sem correspondência, ou sem CNPJ: `nova`.

Nunca se funde por nome nem por domínio: nenhum dos dois é consultado, nem na resolução nem na deduplicação. O CNPJ só chega ao resolvedor depois de passar por `empresas.normalizar_cnpj` dentro do `Candidato`: 14 dígitos com os verificadores corretos. Registro com CNPJ inválido (por exemplo, a RFB com os dígitos errados) não vira candidato nem empresa conhecida, mesmo que a raiz seja a de uma Company do Workspace: é contado em `contagens.recusados` e listado em `recusas` com o código `cnpj_invalido`. O resolvedor compara o CNPJ válido por igualdade.

## Descobridor, escopo e deduplicação

[`descoberta.py`](../../src/raio_x/discovery/descoberta.py). `Descobridor(adaptadores, resolvedor).descobrir(plano)` devolve uma `Descoberta` e é só leitura. Os adaptadores são consultados em ordem do nome, página a página (`TAMANHO_LOTE`, 200, ou o que resta do orçamento):

- **Exclusões** do plano são descartadas e contadas.
- **Deduplicação:** o mesmo candidato (mesma identidade: o CNPJ, ou `<fonte>:<chave>`) visto de novo é mesclado: campo vazio é preenchido pelo outro e as `origens` se somam. Não há duplicata.
- **Ambíguo não é promovido:** vai para `ambiguos`, nunca para `candidatos`, em qualquer escopo. Quem decide o que fazer com ele é a revisão humana, fora desta parte.
- **Escopo:** `novas` promove só `nova`; `conhecidas`, só `conhecida`; `ambas`, as duas. O resto conta em `contagens.fora_do_escopo`.
- **Parada e orçamento:** a leitura termina ao juntar `meta` promovíveis, ao esgotar a fonte ou ao gastar o `orcamento`, que é o máximo do total de registros entregues ao adaptador como conteúdo de página (`lidos`): cada consulta recebe só o saldo (`limite`), e uma página que leu mais é recusada. `orcamento_esgotado` só é verdadeiro quando a leitura parou no orçamento antes de juntar a `meta` e havia registro a ler (confirmado pela sondagem do adaptador); se a `meta` foi atingida, ou se só restam combinações vazias, é falso, mesmo com o orçamento gasto (veja "Sinais da descoberta"). Um lote conta inteiro em `contagens.lidos`, mesmo que a `meta` seja atingida no meio dele. `contagens.lidos` nunca passa do `orcamento`.
- **Registro que não normaliza** (`CandidatoInvalido`) é contado em `contagens.recusados` e listado em `recusas` (adaptador e código, até 50), sem o valor. Códigos: `registro_nao_normalizado` e `cnpj_invalido`.
- **Adaptador fora do contrato** levanta `AdaptadorInvalido`: página incoerente (`lidos` menor que os itens), página que leu mais que o `limite`, versão da fonte diferente entre as páginas, cursor que não avança, adaptador que não progride dentro do orçamento ou dois adaptadores com o mesmo nome.
- **Avisos:** filtro do plano que o adaptador não aplica (`<adaptador>:filtro_nao_aplicado:<campo>`) e os avisos das páginas, em ordem alfabética e sem repetição.

### Sinais da descoberta

Para um catálogo com `cnaes` no plano e dois municípios (o OSM fica de fora), a saída é esta em cada parada. `lidos` é o que a leitura gastou do `orcamento`; os testes estão em `tests/discovery/test_discovery_sinais.py`.

| Como a leitura termina | `orcamento_esgotado` | Aviso do OSM |
|---|---|---|
| `meta` atingida (no primeiro registro ou depois) | `False`, mesmo com o orçamento gasto | presente |
| fontes lidas até o fim (`proximo` `None`) | `False` | presente |
| orçamento gasto exatamente no último registro, sem nada depois | `False` | presente |
| orçamento gasto e restam registros em outra combinação (ou no OSM, sem `cnaes`) | `True` | presente (com `cnaes`) |
| orçamento gasto e as combinações seguintes estão vazias | `False` | presente |

Sem `cnaes` no plano, o aviso do OSM não existe e as mesmas regras valem, contando também os pontos do OSM como "o que ler". `orcamento_esgotado` só é `True` quando há registro confirmado depois do último lido; uma combinação seguinte vazia não conta. Um adaptador seguinte que nem chegou a ser consultado porque o orçamento acabou conta como "há o que ler", pois a descoberta não lê além do orçamento para provar o contrário.

## Paginação e idempotência

`Descoberta.pagina(tamanho, apos=None)` devolve uma `PaginaDeCandidatos` (`itens`, `proximo`, `total`) sobre `candidatos`, que o resultado congela. O tamanho vai de 1 a 1.000. O cursor é `<impressão>.<posição>`: a impressão resume o hash do plano, a versão de cada adaptador e tudo o que a lista devolve de cada item: o candidato, a situação, o critério, as Companies e a Establishment resolvidas. Cursor de outro plano, de outra versão do catálogo ou de outro estado do Workspace (uma empresa que passou a ser conhecida, ou a mesma situação com outra Company ou outra Establishment) levanta `CursorInvalido`, assim como cursor malformado ou além do fim. O mesmo plano, a mesma versão do catálogo e o mesmo estado do Workspace dão a mesma `Descoberta` e as mesmas páginas; `descobrir` não grava nada no Workspace nem no catálogo.

Refazer a descoberta a cada página relê o catálogo; guardar a `Descoberta` em memória e paginá-la não. A #154 guarda a `Descoberta` na ProspectingRun e pagina por posição gravada, sem refazer a descoberta ([prospecção](prospeccao.md)).

## Como verificar

```bash
uv run pytest tests/discovery
SIFT_DIFF_BASE=origin/main bash verificar.d/py-c901.sh
bash verificar.d/py-importlinter.sh
python scripts/checar-mypy-estritos.py
```

Os testes usam um catálogo sintético publicado no próprio teste e CNPJs sintéticos com dígitos corretos (`cnpj_sintetico` de `tests/catalogo_sintetico.py`, sem empresa real). O dígito verificador errado só aparece nos testes de recusa. `tests/discovery/test_discovery_sinais.py` fixa a matriz de sinais acima. `tests/discovery/test_discovery_sqlite.py` roda a descoberta sobre o SQLite real, com Companies e Establishments registradas. Os domínios são `example.com`, reservado, e `example.com.br`, que o canário de domínios do projeto aceita como fictício.
