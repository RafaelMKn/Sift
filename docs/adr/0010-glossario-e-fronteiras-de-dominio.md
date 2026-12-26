# 0010 · Glossário e fronteiras de domínio do Beta

Status: Aceita

Data: 19/12/2026

Esta ADR está Aceita desde 19/12/2026, por decisão do mantenedor registrada no [comentário da issue #105](https://github.com/RafaelMKn/Sift/issues/105#issuecomment-7871241221) e na [issue #128](https://github.com/RafaelMKn/Sift/issues/128). O registro foi escrito pelo Tech Lead (agente de IA), que relata a decisão do mantenedor no chat. A aceitação cobre os nomes das entidades, as chaves de identidade fora do catálogo e as regras de identidade, além das cinco respostas da seção "Decisões do mantenedor (#105)". Em 21/12/2026, o mantenedor aceitou as três chaves do catálogo e a indexação por CNPJ raiz e CNPJ completo, conforme o [registro por agente de IA na issue #249](https://github.com/RafaelMKn/Sift/issues/249).

O item "Catálogo público" segue a decisão do mantenedor registrada na [issue #25](https://github.com/RafaelMKn/Sift/issues/25#issuecomment-7858260106), também relatada pelo Tech Lead. Continuam como proposta ou pergunta aberta os demais detalhes de contrato do catálogo, os módulos e as camadas, a extração de uma entrada do catálogo, o armazenamento das entidades que a #10 não cita e a fronteira entre módulos.

## Contexto

Os marcos M1 a M4 do Beta trazem entidades novas: empresa, unidade, observações com origem, execuções, evidências, qualificação, listas e exportações (issues #32, #34, #35, #37, #41, #46, #48 e #49). Sem fronteiras e chaves definidas antes, cada issue tende a criar o próprio modelo e as chaves se sobrepõem. Esta ADR dá a cada entidade uma definição, uma chave própria, um dono, um módulo e uma camada. Ela destrava o plano de migração (#26) e a persistência (#32).

O que existe hoje no repositório, conferido no código desta data:

- Na `main` de 20/12/2026 (862f329), existem como tipo as entidades `Company`, `Establishment`, `Alias` e `ResourceIdentity` (`src/raio_x/empresas.py`, classes nas linhas 60, 69, 79 e 90) e `SourceOccurrence`, `Snapshot` e `FieldObservation` (`src/raio_x/observacoes.py`, linhas 48, 61 e 72). Essas sete são também tabelas SQLite (`src/raio_x/db/migrations/sqlite/transacional/0001_fundacao.sql`), e o conteúdo dos Snapshots fica na tabela `conteudo` do arquivo separado (`.../snapshots/0001_conteudo.sql`). `Execucao` (a InvestigationRun), `WorkItem` e `RunEvent` existem como tipos em `src/raio_x/execucao/modelo.py` (classes nas linhas 93, 121 e 146), e as tabelas `investigation_run`, `work_item` e `run_event` existem pela migração `.../transacional/0003_execucao_duravel.sql` (a `investigation_run` nasceu na `0002_migracao_beta.sql`, e a 0003 a refaz com o estado de execução). `Evidence` existe só como tabela, criada para a migração (`.../transacional/0002_migracao_beta.sql`, `evidence`), sem tipo de Domínio. Nenhuma das outras entidades da tabela (`ProspectingRun`, `Claim`, `ICP`, `QualificationPolicy`, `Qualification`, `GateResult`, `LeadList`, `ListMembership`, `ExportRun`, `ExportMember`, `CatalogCompany`, `CatalogEstablishment` e `CatalogPlace`) existe como tipo ou tabela em `src/` (`ProspectingRun` aparece só como coluna e parâmetro `prospecting_run_id`, como valor de `tipo_execucao` e em comentários, e `0003_execucao_duravel.sql:10` registra que a tabela ainda não existe e que a #154 a cria); o pacote `src/raio_x/catalogo` usa os tipos `Estabelecimento` e `PontoOsm` (`modelo.py`, linhas 91 e 113). O módulo `portfolio` guarda ofertas com `id` próprio em `workspace/portfolio.json`; `lotes` guarda o histórico de Lotes em `lotes/historico.json`; `exportar` gera o CSV dos resultados.
- Atualização em 22/12/2026 (`main` 3a48103), sobre o item anterior: `Claim`, `Evidence` e `EvidenceRef` já existem como tipos em `src/raio_x/evidencias/tipos.py` e como tabelas (`claim`, `claim_evidence` e `claim_evidence_ref`) pela migração `src/raio_x/db/migrations/sqlite/transacional/0007_evidencias.sql`. A ProspectingRun existe como o tipo `Prospeccao` (`src/raio_x/execucao/prospeccao_modelo.py`) e como a tabela `prospecting_run` (`.../transacional/0004_prospecting_run.sql`).
- A `Evidência` do código (`verificacao_evidencia.Evidencia`) guarda só `trecho` e `tipo` (`observado` ou `estimado`). A URL de origem e a data da coleta fazem parte da definição do [glossário](../../CONTEXT.md), não desse tipo.
- O esquema Postgres legado (`0001_schema.sql`, importador adiado pela [ADR 0003](0003-banco-de-dados-postgres.md)) tem tabelas como `evidencia`, `execucao` e `snapshot_fila`. Elas não têm `workspace_id` ([ADR 0008](0008-persistencia-e-isolamento.md), dívida conhecida), e esta ADR não as reaproveita nem as altera. O `snapshot_fila` é um retrato da fila e não é o Snapshot definido aqui.
- A [ADR 0008](0008-persistencia-e-isolamento.md) manda que toda entidade nova carregue `workspace_id`, que entra no início de toda chave única e de toda consulta. Hoje há um só Workspace.
- O contrato de camadas ([ADR 0007](0007-camadas-e-erros.md), [`.importlinter`](../../.importlinter), [guia de camadas](../engenharia/arquitetura-camadas.md)) é exaustivo: todo módulo de primeiro nível de `raio_x` precisa estar numa camada. Imports apontam para baixo; as exceções ascendentes são as listadas em `ignore_imports`, no contrato `camadas`. Nenhum caminho, direto ou transitivo, vai de `web` a `db`.

Sobre o armazenamento: a [ADR 0011](0011-armazenamento-beta.md) registra o armazenamento do Beta (Aceita). Esta ADR não depende do texto dela. Ela cita só o que a decisão registrada na [issue #10](https://github.com/RafaelMKn/Sift/issues/10#issuecomment-7858260118) fixou: transacional em SQLite (WAL); catálogo em Parquet particionado, em versões imutáveis, consultado com DuckDB como biblioteca; snapshots em BLOB num arquivo SQLite separado do transacional (opção S1).

## Decisão

### Decisões do mantenedor (#105)

O mantenedor aceitou no chat, em 19/12/2026, as cinco respostas recomendadas na [#105](https://github.com/RafaelMKn/Sift/issues/105). O registro é o [comentário da #105](https://github.com/RafaelMKn/Sift/issues/105#issuecomment-7871241221), escrito pelo Tech Lead (agente de IA). Os itens abaixo repetem o sentido dele; "pergunta" e "opção" são os da descrição da #105.

1. **Leads do mesmo domínio não se fundem.** É a opção (a) da pergunta 1: cada Lead vira uma Company, coerente com a regra de identidade 3. Esta ADR continua sem regra de fusão.
2. **Contato migrado sem empresa definida fica sem empresa.** É a opção (a) da pergunta 2: o contato fica sem alvo, ligado só à origem; uma atribuição posterior entra como observação nova, sem reescrever a anterior.
3. **Atribuição pela opção A: só quando a evidência aponta exatamente uma empresa.** É a condição (A) da regra de identidade 3, que exige que a evidência resolva exatamente uma Company ou uma Establishment do Workspace.
4. **Formatos antigos (JSON e Lotes) valem até o fim da M6.** É o limite da pergunta 4. Os detalhes da convivência dos formatos pertencem ao [plano de migração](../engenharia/migracao-beta.md); esta ADR não os especifica.
5. **Esta ADR passa a Aceita.** Pergunta 5: nomes, chaves e regras de identidade deixam de ser proposta.

As decisões 1, 2 e 4 regem a migração (#26, #104), que esta ADR não implementa. A #128 registra a decisão 5 e as demais nesta ADR; ela não altera código nem outras ADRs.

### Catálogo público (decidido)

O catálogo público de empresas (RFB e OpenStreetMap) é **compartilhado entre Workspaces, somente leitura e versionado, sem `workspace_id`**. Fonte: o [registro na issue #25](https://github.com/RafaelMKn/Sift/issues/25#issuecomment-7858260106).

- O que um Workspace extrai do catálogo vira SourceOccurrence e FieldObservation, com `workspace_id`. O histórico comercial e as qualificações seguem isolados por Workspace. Fonte: o mesmo registro da #25.
- Cada versão do catálogo é imutável: depois de publicada, não muda. O catálogo fica em Parquet particionado e é consultado com DuckDB como biblioteca. Fonte: a [decisão da #10](https://github.com/RafaelMKn/Sift/issues/10#issuecomment-7858260118). A #10 não diz quando uma versão nova é publicada; essa condição está em proposta, abaixo.
- O catálogo é a única família de dados sem `workspace_id`. Isso decorre da decisão acima e abre a exceção à regra "toda entidade nova carrega `workspace_id`" da ADR 0008, que segue valendo para todo o resto (a própria #25 prevê a exceção, "salvo o que a pergunta abaixo decidir").

### Catálogo público: chaves e indexação (decididas)

A [issue #249](https://github.com/RafaelMKn/Sift/issues/249) registra a decisão do mantenedor de 21/12/2026. Pela decisão, o catálogo da RFB é indexado por CNPJ raiz para empresas e por CNPJ completo para estabelecimentos, e a chave de uma entrada do OpenStreetMap inclui o tipo e o identificador do elemento. Fonte e versão do catálogo compõem as três chaves de identidade da tabela abaixo.

O que já existe no código (`main` 3a48103, 22/12/2026): o catálogo publicado tem duas tabelas (`TABELAS`, em `src/raio_x/catalogo/modelo.py`): `estabelecimento`, com a coluna `cnpj`, e `ponto_osm`, com as colunas `tipo_objeto` e `osm_id`. Nenhuma delas é uma tabela de empresas por CNPJ raiz: essa parte da decisão ainda não está implementada.

### Catálogo público: detalhes de contrato (proposta)

O registro da #25 e a decisão da #10 não fixam os itens abaixo. Eles são proposta e passam a decisão só com registro do mantenedor. O [esclarecimento na #249](https://github.com/RafaelMKn/Sift/issues/249#issuecomment-7971399268), registrado por agente, menciona a referência pela tripla; esta ADR a mantém como proposta.

- **Referência:** Company e Establishment de um Workspace podem apontar para uma entrada do catálogo pela tripla `(fonte, versão do catálogo, chave natural)`.
- **Sem cópia:** o Workspace não copia o registro do catálogo para dentro de si; guarda só a referência e o que extraiu (SourceOccurrence e FieldObservation).
- **Criação de versão:** cada importação (#33) publica uma versão nova do catálogo. A #10 fixa a imutabilidade das versões, não a condição que cria uma versão.
- **Escrita:** o catálogo só muda por importação, nunca por investigação comercial, e nenhum Workspace escreve nele.

### Entidades

A decisão 5 da #105 aceitou os nomes das entidades e as chaves de identidade fora do catálogo. A #249 registra a aceitação das chaves de `CatalogCompany`, `CatalogEstablishment` e `CatalogPlace`. Os módulos marcados "(novo)" e as camadas da última coluna continuam como proposta de contrato, salvo os que já existem: `empresas`, `observacoes`, `evidencias`, `catalogo` e `execucao` estão em `src/raio_x` e no contrato `camadas` do `.importlinter`, nas camadas da tabela. Esta ADR não cria módulo nem altera o `.importlinter`: a issue que criar cada módulo confirma o nome e inclui o módulo no contrato de camadas. Os módulos existentes estão em [arquitetura-camadas.md](../engenharia/arquitetura-camadas.md).

`workspace_id` aparece no início de toda chave de dono "Workspace", primária ou alternativa (de unicidade, de idempotência ou de ordenação). "Alvo" é o par de tipo e id de uma Company ou de uma Establishment: `company_id` e `establishment_id` são identificadores independentes, e só o tipo os distingue.

| Entidade | Definição | Chave de identidade | Dono | Módulo e camada |
| --- | --- | --- | --- | --- |
| Company | Empresa avaliada ou candidata dentro de um Workspace, conhecida pelo Sift. | `(workspace_id, company_id)`; `company_id` é opaco e gerado pelo Sift. O CNPJ raiz é um atributo opcional que relaciona Companies; não é chave. | Workspace | `empresas` (novo), Domínio |
| Establishment | Unidade, matriz ou filial, com endereço e, quando existir, CNPJ completo; pertence a exatamente uma Company. | `(workspace_id, establishment_id)`, com unicidade `(workspace_id, cnpj_completo)` quando o CNPJ existe. Sem CNPJ é permitido. | Workspace | `empresas` (novo), Domínio |
| Alias | Nome alternativo (razão social, nome fantasia, nome numa fonte) atribuído a um alvo, com a origem do nome. | `(workspace_id, alias_id)`, com unicidade `(workspace_id, alvo, nome_normalizado, origem)`. | Workspace | `empresas` (novo), Domínio |
| ResourceIdentity | Identificador canônico de um recurso externo: domínio registrável, URL canônica ou perfil de plataforma (plataforma e handle). Na proposta da regra 3, uma entrada do catálogo também é um recurso (tipo `entrada_de_catalogo`). Não fala de quem é o dono do recurso. | `(workspace_id, tipo, valor_canonico)`. O CNPJ não é um tipo: ele pertence à Establishment. Na `main`, `normalizar_recurso` (`src/raio_x/empresas.py:254`) chama `_dominio` (`src/raio_x/empresas.py:178`), que para o tipo `dominio` devolve o domínio registrável (eTLD+1) pela lista de sufixos públicos (`privatesuffix`, `src/raio_x/empresas.py:204`): `www.example.com` e `loja.example.com` dão `example.com`. O alinhamento do código a essa chave foi a [#141](https://github.com/RafaelMKn/Sift/issues/141), entregue pelo PR #144. | Workspace | `empresas` (novo), Domínio |
| SourceOccurrence | Aparição de um recurso, ou de uma entrada do catálogo, numa fonte, durante uma execução, com a política da fonte vigente. | `(workspace_id, occurrence_id)`, com unicidade `(workspace_id, fonte, referencia_de_origem, execucao)`. | Workspace | `observacoes` (novo), Domínio |
| Snapshot | Captura datada e imutável do conteúdo de uma fonte, ligada a uma SourceOccurrence, com o SHA-256 do conteúdo. | `(workspace_id, snapshot_id)`; o conteúdo é único por `(workspace_id, sha256)`. | Workspace | `observacoes` (novo), Domínio |
| FieldObservation | Valor de um campo (por exemplo, um telefone declarado) lido de um Snapshot, com origem, política da fonte, versão e datas. O vínculo com o recurso de origem (Snapshot, SourceOccurrence e ResourceIdentity) é obrigatório. O alvo é opcional: uma Company, uma Establishment ou nenhum, conforme as condições de atribuição abaixo (decididas na pergunta 3 da #105). Só se acrescenta; uma nova leitura não sobrescreve a anterior. | `(workspace_id, observation_id)`; o alvo, quando existe, é atributo, com tipo e id. | Workspace | `observacoes` (novo), Domínio |
| ProspectingRun | Execução de descoberta de candidatos, com o QueryPlan congelado (#35). | `(workspace_id, prospecting_run_id)`. | Workspace | `execucao` (novo), Aplicação |
| InvestigationRun | Execução que investiga um alvo (#34); pode ter nascido de uma ProspectingRun ou ser avulsa. | `(workspace_id, investigation_run_id)`. | Workspace | `execucao` (novo), Aplicação |
| WorkItem | Unidade de trabalho de uma InvestigationRun, com lease, checkpoint e idempotência (#34). | `(workspace_id, work_item_id)`, com idempotência por `(workspace_id, investigation_run_id, acao, recurso, escopo)`, a mesma tríade de ação, recurso e escopo que a #37 usa para deduplicar pistas. | Workspace | `execucao` (novo), Aplicação |
| RunEvent | Evento de uma execução, só de acréscimo, alinhado aos logs estruturados de [observabilidade](../engenharia/observabilidade.md). | `(workspace_id, event_id)`, com ordem por `(workspace_id, execucao, sequencia)`. A sequência é por execução, com `execucao` o par de tipo e id de uma ProspectingRun ou InvestigationRun, e começa em 1 em cada uma; não é global nem por Workspace. | Workspace | `execucao` (novo), Aplicação |
| Claim | Afirmação sobre um alvo, com um dos estados da #41: observado, estimado, desconhecido, conflitante, restrito ou desatualizado. | `(workspace_id, claim_id)`. | Workspace | `evidencias` (novo), Domínio |
| Evidence | Trecho literal de um Snapshot, com URL de origem, data da coleta e tipo `observado` ou `estimado` (termo Evidência do glossário). | `(workspace_id, evidence_id)`. A relação Claim–Evidence é muitos-para-muitos (EvidenceRef), com chave `(workspace_id, claim_id, evidence_id)`. | Workspace | `evidencias` (novo), Domínio; o validador literal continua em `verificacao_evidencia` |
| ICP | Critérios obrigatórios, impeditivos e opcionais do cliente ideal, versionados (#46). | `(workspace_id, icp_id, versao)`. | Workspace | `qualificacao` (novo), Domínio |
| QualificationPolicy | Conjunto versionado dos gates e dos limiares de uma qualificação (#46). | `(workspace_id, policy_id, versao)`. | Workspace | `qualificacao` (novo), Domínio |
| Qualification | Veredito de um alvo para uma oferta do Portfólio, sob uma QualificationPolicy, com os estados `actionable`, `pending`, `ineligible`, `blocked` e `stale`. | `(workspace_id, qualification_id)`, com unicidade `(workspace_id, alvo, oferta_id, policy_id, versao)`, em que `policy_id` e `versao` completam a identidade da QualificationPolicy versionada `(workspace_id, policy_id, versao)`. Duas políticas diferentes na versão 1 não colidem. | Workspace | `qualificacao` (novo), Domínio |
| GateResult | Resultado de um gate de uma Qualification: passou, falhou, desconhecido ou bloqueado. | `(workspace_id, gate_result_id)`, com unicidade `(workspace_id, qualification_id, gate)`. | Workspace | `qualificacao` (novo), Domínio |
| LeadList | Lista de Leads, por oferta, criada de uma seleção ou de um resultado congelado (#48). | `(workspace_id, list_id)`. | Workspace | `listas` (novo), Aplicação |
| ListMembership | Participação de um alvo numa LeadList, para uma oferta e um escopo. | `(workspace_id, membership_id)`, com unicidade `(workspace_id, list_id, alvo, oferta_id, escopo)`, a chave que a #48 dá, com o escopo do Workspace na frente. | Workspace | `listas` (novo), Aplicação |
| ExportRun | Uma geração de arquivo de exportação, com direitos e finalidade (#49). | `(workspace_id, export_run_id)`. | Workspace | `exportar` (existente), Aplicação |
| ExportMember | Item exportado, com o retrato da seleção no momento da geração (#49). | `(workspace_id, export_member_id)`, com unicidade `(workspace_id, export_run_id, alvo, oferta_id)`. | Workspace | `exportar` (existente), Aplicação |
| CatalogCompany | Empresa de uma versão do catálogo da RFB. | `(fonte, versao_do_catalogo, cnpj_raiz)`. | Global, somente leitura | `catalogo` (novo), Infraestrutura |
| CatalogEstablishment | Estabelecimento de uma versão do catálogo da RFB. | `(fonte, versao_do_catalogo, cnpj_completo)`. | Global, somente leitura | `catalogo` (novo), Infraestrutura |
| CatalogPlace | Elemento de uma versão do extrato do OpenStreetMap. | `(fonte, versao_do_catalogo, tipo_do_elemento, id_do_elemento)`. | Global, somente leitura | `catalogo` (novo), Infraestrutura |

Observações sobre a tabela:

- Escopo: toda chave primária e toda chave alternativa das entidades de dono Workspace começa por `workspace_id`; a mesma identificação local em dois Workspaces nunca colide.
- Nenhuma chave se repete: cada entidade tem identificador próprio, e o CNPJ completo é só atributo único da Establishment, não a chave de outra entidade. Nenhuma definição é circular: Company não cita Establishment, Evidence não cita Claim e GateResult é definido a partir de Qualification, e não o contrário.
- As entidades que as issues dos marcos citam e esta ADR não define (por exemplo, DeliveryHistory, Opportunity e o Fit versionado) continuam nas issues #44 e #48. Elas seguem as mesmas regras: `workspace_id` e chave própria.
- O Lead e o Lote atuais continuam como termos do produto. O mapeamento deles para Company e Establishment é assunto do plano de migração (#26).
- Nota de 26/12/2026 (#434), sem mudar a decisão: a unicidade da Qualification na tabela acima vale para a qualificação **vigente**, uma por alvo, oferta e política, conforme a [decisão da #319](https://github.com/RafaelMKn/Sift/issues/319#issuecomment-7995963023). Na [migração `0013`](../../src/raio_x/db/migrations/sqlite/transacional/0013_qualificacao.sql), a chave única das linhas gravadas é `(workspace_id, alvo_tipo, alvo_id, oferta_id, policy_id, policy_versao, chave_da_entrada)`: a `chave_da_entrada` faz parte dela, então o mesmo alvo pode ter várias linhas, e as anteriores ficam como histórico. A vigente é a última pela ordem de vigência (`qualification_vigencia`) daquele alvo e oferta, qualquer que seja a política.

### Regras de identidade

Os exemplos são sintéticos. Os CNPJs foram gerados por sorteio, com dígitos verificadores calculados (módulo 11), sem consulta a cadastro, e não pertencem a empresa conhecida.

1. **O CNPJ raiz relaciona Companies; não as funde.** Duas Companies com a mesma raiz ficam ligadas pela relação `mesma_raiz`, e cada uma mantém o próprio `company_id`.
   Exemplo: "Empresa Exemplo Norte" e "Empresa Exemplo Sul", duas marcas da mesma pessoa jurídica de raiz `15740317`, são duas Companies ligadas por `mesma_raiz`.
2. **O CNPJ completo identifica a unidade.** Ele é guardado como texto, só com os 14 caracteres, e é único por Workspace. Reimportar a mesma linha reencontra a Establishment; não cria outra.
   Exemplo: `15.740.317/0001-31` e `15.740.317/0002-12` têm a mesma raiz e são duas Establishments diferentes, a matriz e uma filial.
3. **Domínio compartilhado não funde filiais.** O domínio é uma ResourceIdentity, que pode aparecer em várias unidades. Uma FieldObservation lida de uma página sempre aponta para o Snapshot, a SourceOccurrence e a ResourceIdentity de origem. Nos três ramos abaixo muda só o alvo; os três vínculos de origem ficam em todos. O alvo é decidido pela Evidence (condições abaixo, decididas na pergunta 3 da #105: opção A), e a evidência precisa resolver exatamente uma Company ou uma Establishment no Workspace:
   - **Establishment:** o trecho cita o CNPJ completo, ou o endereço, de uma única unidade do Workspace.
   - **Company:** o trecho identifica exatamente uma Company do Workspace, mas não uma unidade: cita um CNPJ raiz que só tem uma Company no Workspace, ou um Alias que designa uma só Company.
   - **Sem alvo:** o trecho não resolve nenhuma Company nem unidade, ou resolve mais de uma. A simples menção a um CNPJ raiz que tem duas Companies no Workspace cai aqui. A observação mantém os três vínculos de origem e não é atribuída a nenhuma Company nem Establishment. Uma atribuição posterior, com Evidence suficiente, é uma nova FieldObservation (a entidade só se acrescenta).

   Exemplo: as unidades `...0001-31` e `...0002-12` declaram o site `www.example.com`. Há uma só ResourceIdentity `(dominio, example.com)`, duas Establishments e nenhuma fusão. O telefone da página `https://www.example.com/contato` não cita o CNPJ, o endereço nem o nome de uma delas: a FieldObservation fica sem alvo, com Snapshot, SourceOccurrence e a ResourceIdentity de `example.com`. Se o mesmo trecho citasse o CNPJ completo `...0002-12`, o alvo seria essa Establishment.

   Exemplo de raiz compartilhada: "Empresa Exemplo Norte" e "Empresa Exemplo Sul" (regra 1) são duas Companies do mesmo Workspace com a raiz `15740317`. Um trecho que só cita a raiz `15740317` resolve duas Companies: a FieldObservation fica sem alvo. Um trecho que cita o Alias exato de "Empresa Exemplo Norte", que só designa essa Company, atribui a observação a ela.

   Extração de uma entrada RFB ou OSM (proposta; a #105 não a decide): a própria entrada do catálogo é o recurso. A ResourceIdentity tem tipo `entrada_de_catalogo` e valor canônico `(fonte, versão do catálogo, chave natural)`, a mesma tripla da referência proposta acima; o Snapshot guarda o registro lido e a SourceOccurrence registra a leitura. O alvo segue as mesmas condições. Não há decisão sobre isso na #25 nem na #10. O que o Snapshot guarda nessa leitura (a entrada inteira ou só os campos extraídos) segue como proposta, e esta ADR não o decide. A decisão fica com a primeira issue que gravar uma FieldObservation lida do catálogo, que deve decidir o que o Snapshot guarda. Na `main` de 20/12/2026 (aee0a48), o único chamador de `registrar_observacao` em `src` é a carga da migração do Beta (`src/raio_x/migracao_beta/carga.py`, linha 327), que grava a partir de Leads, não do catálogo.

   Opções consideradas para a condição de atribuição (o mantenedor escolheu a (A) na pergunta 3 da #105):
   - **(A) Escolhida pelo mantenedor, acima.** Evita atribuir um dado à unidade ou à Company errada, e deixa a atribuição posterior como nova observação, sem reescrever a anterior.
   - **(B) Exigir sempre uma Establishment e nunca atribuir à Company.** Não escolhida: perde a observação de uma Company que se identifica no texto sem citar uma unidade.
   - **(C) Atribuir à Company por padrão quando o domínio só aparece em unidades da mesma Company.** Não escolhida; fica como alternativa registrada: atribui sem que o trecho identifique a Company, o que a (A) evita.
4. **Homônimos não se fundem.** Nome igual gera, no máximo, um Alias. Um candidato ambíguo não é promovido nem unido a outra Company (critério da #35).
   Exemplo: o cadastro traz "Empresa Exemplo" no Município Exemplo A, com o CNPJ `99.955.400/0001-18`, e um candidato do OpenStreetMap chamado "Empresa Exemplo" no Município Exemplo B, sem CNPJ. São duas Companies, e cada nome é um Alias do seu titular.

Esta ADR não define regra de fusão. Unir duas Companies exigiria uma regra própria, com evidência, em ADR futura.

### Onde mora cada entidade (o que a #10 decidiu)

| Entidade | Armazenamento |
| --- | --- |
| Company, Establishment, Alias, ResourceIdentity, SourceOccurrence, FieldObservation | Transacional: SQLite em modo WAL (#10). |
| Snapshot | BLOB num arquivo SQLite separado do transacional, opção S1 (#10). |
| CatalogCompany, CatalogEstablishment, CatalogPlace | Parquet particionado em versões imutáveis, consultado com DuckDB como biblioteca (#10). |
| ProspectingRun, InvestigationRun, WorkItem, RunEvent, Claim, Evidence, ICP, QualificationPolicy, Qualification, GateResult, LeadList, ListMembership, ExportRun, ExportMember | A #10 não os cita. **Proposta:** transacional (SQLite WAL), como as demais entidades do Workspace. |

Esta ADR não detalha esquema, índices nem formato de arquivo; isso pertence às issues de implementação.

### Fronteiras entre módulos (proposta)

- Os módulos `empresas`, `observacoes`, `evidencias` e `qualificacao` ficam no Domínio e guardam tipos e regras. Os módulos `execucao` e `listas`, com o `exportar` existente, ficam na Aplicação. O `catalogo` fica na Infraestrutura, ao lado de `coleta` e `db`.
- A persistência de cada entidade do Workspace é um adaptador em `db` (Infraestrutura). O contrato de camadas não deixa a Infraestrutura importar o Domínio e proíbe qualquer caminho de `web` a `db`; por isso o acesso é por injeção. **Fato do código** na `main` de 20/12/2026 (aee0a48), sem mudar o contrato: `empresas` e `observacoes` definem as portas (`ArmazenamentoEmpresas`, em `src/raio_x/empresas.py`, linha 284; `ArmazenamentoObservacoes`, em `src/raio_x/observacoes.py`, linha 99) e os serviços `ServicoEmpresas` e `ServicoObservacoes`. A função `ligar_persistencia` (`src/raio_x/cli.py`, linhas 116 a 129, chamada de raiz de composição no próprio docstring) abre o `ArmazenamentoSqlite` e injeta as portas nesses dois serviços. `web` e o Domínio não importam `db`: o contrato `web-sem-db` do `.importlinter` (linhas 4 a 8) proíbe o caminho, e `cli` fica acima de `db` na lista de camadas (linhas 26 a 36). O `ArmazenamentoSqlite` também é aberto e injetado nos mesmos dois serviços por `migracao_beta` (`src/raio_x/migracao_beta/__init__.py`, linhas 127 a 136). Nenhum código de `src` chama `ligar_persistencia` além da própria definição; os chamadores estão em `tests/persistencia_sqlite/test_ligacao_cli.py`. Esta ADR não altera o `.importlinter`.
- O `catalogo` só lê o catálogo e só o importador o escreve. Nenhum módulo do Workspace escreve nele.
- A qualificação, as listas, as exportações e o histórico de execuções são sempre por Workspace: nenhuma consulta delas atravessa Workspaces.

## Consequências

- As issues #26 e #32 podem usar os nomes, as chaves e os donos desta tabela. Com a ADR Aceita, mudar um nome ou uma chave aceita é uma nova decisão, registrada conforme o [índice de ADRs](README.md) (status `Substituída` e link para o registro novo).
- O catálogo único evita multiplicar disco e tempo de importação por Workspace. Em troca, o acesso a ele exige cuidado: um Workspace nunca pode gravar nele (somente leitura, decidido). Na proposta de referência acima, a referência carrega a versão do catálogo, para que uma versão nova não altere uma observação antiga.
- A exceção ao `workspace_id` vale só para o catálogo. Se alguma tabela do catálogo vier a ser criada por migração SQL, o teste de engenharia da ADR 0008 exigirá `workspace_id` ou uma isenção nominal; essa mudança pertence à issue que a criar. Esta ADR não altera a ADR 0008.
- Os módulos `qualificacao` e `listas` só existem como proposta (nenhum está em `src/raio_x` nem no `.importlinter`); `empresas`, `observacoes`, `evidencias`, `catalogo` e `execucao` já foram criados e constam do `.importlinter`. Cada issue que criar um módulo confirma o nome e inclui o módulo no `.importlinter`; só então a camada passa a valer.
- O acesso das camadas de cima às entidades persistidas é por injeção a partir da `cli` (`ligar_persistencia`, descrita em "Fronteiras entre módulos"). Isso é um fato do código na `main` de 20/12/2026 (aee0a48), não uma decisão nova desta ADR, e dispensou mudar o contrato de camadas. Uma eventual mudança do contrato de camadas fica com a issue que demonstrar a necessidade e registrar a decisão; esta ADR não a antecipa.
- Como verificar: `python3 scripts/checar-adr.py` valida o `Status`; `./verificar.sh docs` valida os links. Revisite esta ADR quando a #32 definir o esquema e quando o mantenedor decidir os itens que seguem como proposta.
