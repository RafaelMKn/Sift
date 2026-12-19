# 0010 · Glossário e fronteiras de domínio do Beta

Status: Proposta

Data: 19/12/2026

Esta ADR é uma proposta. Uma parte dela já é decisão: o item "Catálogo público", abaixo, segue a decisão do mantenedor registrada na [issue #25](https://github.com/RafaelMKn/Sift/issues/25#issuecomment-7858260106). O registro foi escrito pelo Tech Lead (agente de IA), que relata a decisão. Tudo o mais, inclusive nomes de módulos, chaves e regras de identidade, é proposta e só passa a Aceita com decisão do mantenedor registrada nessa issue.

## Contexto

Os marcos M1 a M4 do Beta trazem entidades novas: empresa, unidade, observações com origem, execuções, evidências, qualificação, listas e exportações (issues #32, #34, #35, #37, #41, #46, #48 e #49). Sem fronteiras e chaves definidas antes, cada issue tende a criar o próprio modelo e as chaves se sobrepõem. Esta ADR dá a cada entidade uma definição, uma chave própria, um dono, um módulo e uma camada. Ela destrava o plano de migração (#26) e a persistência (#32).

O que existe hoje no repositório, conferido no código desta data:

- Nenhuma das entidades da tabela abaixo existe como tipo ou tabela no código atual. O módulo `portfolio` guarda ofertas com `id` próprio em `workspace/portfolio.json`; `lotes` guarda o histórico de Lotes em `lotes/historico.json`; `exportar` gera o CSV dos resultados.
- A `Evidência` do código (`verificacao_evidencia.Evidencia`) guarda só `trecho` e `tipo` (`observado` ou `estimado`). A URL de origem e a data da coleta fazem parte da definição do [glossário](../../CONTEXT.md), não desse tipo.
- O esquema Postgres legado (`0001_schema.sql`, importador adiado pela [ADR 0003](0003-banco-de-dados-postgres.md)) tem tabelas como `evidencia`, `execucao` e `snapshot_fila`. Elas não têm `workspace_id` ([ADR 0008](0008-persistencia-e-isolamento.md), dívida conhecida), e esta ADR não as reaproveita nem as altera. O `snapshot_fila` é um retrato da fila e não é o Snapshot definido aqui.
- A [ADR 0008](0008-persistencia-e-isolamento.md) manda que toda entidade nova carregue `workspace_id`, que entra no início de toda chave única e de toda consulta. Hoje há um só Workspace.
- O contrato de camadas ([ADR 0007](0007-camadas-e-erros.md), [`.importlinter`](../../.importlinter), [guia de camadas](../engenharia/arquitetura-camadas.md)) é exaustivo: todo módulo de primeiro nível de `raio_x` precisa estar numa camada. Imports apontam para baixo; as únicas exceções ascendentes são `coleta → guardrails_url`, `db.importar → guardrails_url` e `db.importar → liberacao`. Nenhum caminho, direto ou transitivo, vai de `web` a `db`.

Sobre o armazenamento: a ADR 0011 (armazenamento do Beta) é, nesta data, uma proposta em revisão (PR #69) e não consta do índice da `main`. Esta ADR não depende do texto dela. Ela cita só o que a decisão registrada na [issue #10](https://github.com/RafaelMKn/Sift/issues/10#issuecomment-7858260118) fixou: transacional em SQLite (WAL); catálogo em Parquet particionado, em versões imutáveis, consultado com DuckDB como biblioteca; snapshots em BLOB num arquivo SQLite separado do transacional (opção S1).

## Decisão

### Catálogo público (decidido)

O catálogo público de empresas (RFB e OpenStreetMap) é **compartilhado entre Workspaces, somente leitura e versionado, sem `workspace_id`**. Fonte: o [registro na issue #25](https://github.com/RafaelMKn/Sift/issues/25#issuecomment-7858260106).

- O catálogo é a única família de dados sem `workspace_id`. É a exceção à regra "toda entidade nova carrega `workspace_id`" da ADR 0008, aberta pela própria issue #25; a regra segue valendo para todo o resto.
- O catálogo é indexado por CNPJ raiz (empresa) e por CNPJ completo (estabelecimento). Cada importação gera uma versão nova e imutável (formato decidido na #10); nenhum Workspace escreve nele. O catálogo só muda por importação (#33), nunca por investigação comercial. A chave das entradas do OpenStreetMap (tipo e identificador do elemento) é proposta, como as demais chaves da tabela.
- Company e Establishment de um Workspace podem apontar para uma entrada do catálogo, pela tripla `(fonte, versão do catálogo, chave natural)`, e nunca copiam o registro do catálogo para dentro do Workspace.
- O que um Workspace extrai do catálogo vira SourceOccurrence e FieldObservation, com `workspace_id`. O histórico comercial e as qualificações seguem isolados por Workspace.

### Entidades (proposta)

Os módulos marcados "(novo)" são propostas de contrato. Esta ADR não cria módulo nem altera o `.importlinter`: a issue que criar cada módulo confirma o nome e inclui o módulo no contrato de camadas. Os módulos existentes estão em [arquitetura-camadas.md](../engenharia/arquitetura-camadas.md).

`workspace_id` aparece no início de toda chave de dono "Workspace". "Alvo" quer dizer uma Company ou uma Establishment.

| Entidade | Definição | Chave de identidade | Dono | Módulo e camada |
| --- | --- | --- | --- | --- |
| Company | Empresa avaliada ou candidata dentro de um Workspace, conhecida pelo Sift. | `(workspace_id, company_id)`; `company_id` é opaco e gerado pelo Sift. O CNPJ raiz é um atributo opcional que relaciona Companies; não é chave. | Workspace | `empresas` (novo), Domínio |
| Establishment | Unidade, matriz ou filial, com endereço e, quando existir, CNPJ completo; pertence a exatamente uma Company. | `(workspace_id, establishment_id)`, com unicidade `(workspace_id, cnpj_completo)` quando o CNPJ existe. Sem CNPJ é permitido. | Workspace | `empresas` (novo), Domínio |
| Alias | Nome alternativo (razão social, nome fantasia, nome numa fonte) atribuído a um alvo, com a origem do nome. | `(workspace_id, alias_id)`, com unicidade `(workspace_id, alvo, nome_normalizado, origem)`. | Workspace | `empresas` (novo), Domínio |
| ResourceIdentity | Identificador canônico de um recurso externo: domínio registrável, URL canônica ou perfil de plataforma (plataforma e handle). Não fala de quem é o dono do recurso. | `(workspace_id, tipo, valor_canonico)`. O CNPJ não é um tipo: ele pertence à Establishment. | Workspace | `empresas` (novo), Domínio |
| SourceOccurrence | Aparição de um recurso, ou de uma entrada do catálogo, numa fonte, durante uma execução, com a política da fonte vigente. | `(workspace_id, occurrence_id)`, com unicidade `(workspace_id, fonte, referencia_de_origem, execucao)`. | Workspace | `observacoes` (novo), Domínio |
| Snapshot | Captura datada e imutável do conteúdo de uma fonte, ligada a uma SourceOccurrence, com o SHA-256 do conteúdo. | `(workspace_id, snapshot_id)`; o conteúdo é único por `(workspace_id, sha256)`. | Workspace | `observacoes` (novo), Domínio |
| FieldObservation | Valor de um campo (por exemplo, um telefone declarado) lido de um Snapshot e atribuído a um alvo, com origem, política da fonte, versão e datas. Só se acrescenta; uma nova leitura não sobrescreve a anterior. | `(workspace_id, observation_id)`. | Workspace | `observacoes` (novo), Domínio |
| ProspectingRun | Execução de descoberta de candidatos, com o QueryPlan congelado (#35). | `(workspace_id, prospecting_run_id)`. | Workspace | `execucao` (novo), Aplicação |
| InvestigationRun | Execução que investiga um alvo (#34); pode ter nascido de uma ProspectingRun ou ser avulsa. | `(workspace_id, investigation_run_id)`. | Workspace | `execucao` (novo), Aplicação |
| WorkItem | Unidade de trabalho de uma InvestigationRun, com lease, checkpoint e idempotência (#34). | `(workspace_id, work_item_id)`, com idempotência por `(investigation_run_id, acao, recurso, escopo)`, a mesma tríade que a #37 usa para deduplicar pistas. | Workspace | `execucao` (novo), Aplicação |
| RunEvent | Evento de uma execução, só de acréscimo, alinhado aos logs estruturados de [observabilidade](../engenharia/observabilidade.md). | `(workspace_id, event_id)`, com ordem por `(execucao, sequencia)`. | Workspace | `execucao` (novo), Aplicação |
| Claim | Afirmação sobre um alvo, com um dos estados da #41: observado, estimado, desconhecido, conflitante, restrito ou desatualizado. | `(workspace_id, claim_id)`. | Workspace | `evidencias` (novo), Domínio |
| Evidence | Trecho literal de um Snapshot, com URL de origem, data da coleta e tipo `observado` ou `estimado` (termo Evidência do glossário). | `(workspace_id, evidence_id)`. A relação Claim–Evidence é muitos-para-muitos (EvidenceRef). | Workspace | `evidencias` (novo), Domínio; o validador literal continua em `verificacao_evidencia` |
| ICP | Critérios obrigatórios, impeditivos e opcionais do cliente ideal, versionados (#46). | `(workspace_id, icp_id, versao)`. | Workspace | `qualificacao` (novo), Domínio |
| QualificationPolicy | Conjunto versionado dos gates e dos limiares de uma qualificação (#46). | `(workspace_id, policy_id, versao)`. | Workspace | `qualificacao` (novo), Domínio |
| Qualification | Veredito de um alvo para uma oferta do Portfólio, sob uma QualificationPolicy, com os estados `actionable`, `pending`, `ineligible`, `blocked` e `stale`. | `(workspace_id, qualification_id)`, com unicidade `(workspace_id, alvo, oferta_id, versao_da_policy)`. | Workspace | `qualificacao` (novo), Domínio |
| GateResult | Resultado de um gate de uma Qualification: passou, falhou, desconhecido ou bloqueado. | `(workspace_id, gate_result_id)`, com unicidade `(qualification_id, gate)`. | Workspace | `qualificacao` (novo), Domínio |
| LeadList | Lista de Leads, por oferta, criada de uma seleção ou de um resultado congelado (#48). | `(workspace_id, list_id)`. | Workspace | `listas` (novo), Aplicação |
| ListMembership | Participação de um alvo numa LeadList, para uma oferta e um escopo. | `(workspace_id, membership_id)`, com unicidade `(list_id, alvo, oferta_id, escopo)`, a chave que a #48 dá. | Workspace | `listas` (novo), Aplicação |
| ExportRun | Uma geração de arquivo de exportação, com direitos e finalidade (#49). | `(workspace_id, export_run_id)`. | Workspace | `exportar` (existente), Aplicação |
| ExportMember | Item exportado, com o retrato da seleção no momento da geração (#49). | `(workspace_id, export_member_id)`, com unicidade `(export_run_id, alvo, oferta_id)`. | Workspace | `exportar` (existente), Aplicação |
| CatalogCompany | Empresa de uma versão do catálogo da RFB. | `(fonte, versao_do_catalogo, cnpj_raiz)`. | Global, somente leitura | `catalogo` (novo), Infraestrutura |
| CatalogEstablishment | Estabelecimento de uma versão do catálogo da RFB. | `(fonte, versao_do_catalogo, cnpj_completo)`. | Global, somente leitura | `catalogo` (novo), Infraestrutura |
| CatalogPlace | Elemento de uma versão do extrato do OpenStreetMap. | `(fonte, versao_do_catalogo, tipo_do_elemento, id_do_elemento)`. | Global, somente leitura | `catalogo` (novo), Infraestrutura |

Observações sobre a tabela:

- Nenhuma chave se repete: cada entidade tem identificador próprio, e o CNPJ completo é só atributo único da Establishment, não a chave de outra entidade. Nenhuma definição é circular: Company não cita Establishment, Evidence não cita Claim e GateResult é definido a partir de Qualification, e não o contrário.
- As entidades que as issues dos marcos citam e esta ADR não define (por exemplo, DeliveryHistory, Opportunity e o Fit versionado) continuam nas issues #44 e #48. Elas seguem as mesmas regras: `workspace_id` e chave própria.
- O Lead e o Lote atuais continuam como termos do produto. O mapeamento deles para Company e Establishment é assunto do plano de migração (#26).

### Regras de identidade (proposta)

Os exemplos são sintéticos. Os CNPJs foram gerados por sorteio, com dígitos verificadores calculados (módulo 11), sem consulta a cadastro, e não pertencem a empresa conhecida.

1. **O CNPJ raiz relaciona Companies; não as funde.** Duas Companies com a mesma raiz ficam ligadas pela relação `mesma_raiz`, e cada uma mantém o próprio `company_id`.
   Exemplo: "Empresa Exemplo Norte" e "Empresa Exemplo Sul", duas marcas da mesma pessoa jurídica de raiz `15740317`, são duas Companies ligadas por `mesma_raiz`.
2. **O CNPJ completo identifica a unidade.** Ele é guardado como texto, só com os 14 caracteres, e é único por Workspace. Reimportar a mesma linha reencontra a Establishment; não cria outra.
   Exemplo: `15.740.317/0001-31` e `15.740.317/0002-12` têm a mesma raiz e são duas Establishments diferentes, a matriz e uma filial.
3. **Domínio compartilhado não funde filiais.** O domínio é uma ResourceIdentity, que pode aparecer em várias unidades. Um dado lido de uma página só vai para uma unidade quando a Evidence cita um dado dessa unidade, como o CNPJ completo ou o endereço; sem isso, a FieldObservation fica na Company e na ResourceIdentity.
   Exemplo: as unidades `...0001-31` e `...0002-12` declaram o site `www.example.com`. Há uma só ResourceIdentity `(dominio, example.com)`, duas Establishments e nenhuma fusão. O telefone da página `https://www.example.com/contato` não é atribuído a nenhuma das duas, porque o trecho não cita o CNPJ nem o endereço de uma delas.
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
- A persistência de cada entidade do Workspace é um adaptador em `db` (Infraestrutura). Como o contrato de camadas não deixa a Infraestrutura importar o Domínio e proíbe qualquer caminho de `web` a `db`, o mecanismo de acesso é **pergunta aberta**, a resolver na #32: ou as camadas de cima recebem o acesso por injeção, a partir de `cli` ou `__main__`, ou o contrato muda na issue que o exigir. Esta ADR não altera o `.importlinter`.
- O `catalogo` só lê o catálogo e só o importador o escreve. Nenhum módulo do Workspace escreve nele.
- A qualificação, as listas, as exportações e o histórico de execuções são sempre por Workspace: nenhuma consulta delas atravessa Workspaces.

## Consequências

- As issues #26 e #32 podem usar os nomes, as chaves e os donos desta tabela. Enquanto a ADR estiver como Proposta, qualquer mudança de nome ou de chave se faz nesta ADR, antes de virar código.
- O catálogo único evita multiplicar disco e tempo de importação por Workspace. Em troca, o acesso a ele exige cuidado: um Workspace nunca pode gravar nele, e a referência de um Workspace ao catálogo carrega a versão, para que uma importação nova não altere uma observação antiga.
- A exceção ao `workspace_id` vale só para o catálogo. Se alguma tabela do catálogo vier a ser criada por migração SQL, o teste de engenharia da ADR 0008 exigirá `workspace_id` ou uma isenção nominal; essa mudança pertence à issue que a criar. Esta ADR não altera a ADR 0008.
- Os módulos novos só existem como proposta. Cada issue que criar um módulo confirma o nome e inclui o módulo no `.importlinter`; só então a camada passa a valer.
- A mecânica de acesso da web às entidades (pergunta aberta acima) pode obrigar uma mudança no contrato de camadas. Ela deve ser decidida antes da primeira entidade persistida.
- Como verificar: `python3 scripts/checar-adr.py` valida o `Status`; `./verificar.sh docs` valida os links. Revisite esta ADR quando o mantenedor decidir o status e quando a #32 definir o esquema.
