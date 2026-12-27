# Arquitetura do Sift

O pacote [`raio_x`](../src/raio_x/) expõe a CLI e a API HTTP; a interface TypeScript fica em [`web/`](../web/). O fluxo de produto (entrada de URL/CSV, coleta, verificação de evidência, Raio-X e Fit) usa os termos do [glossário](../CONTEXT.md). O snapshot [OpenAPI](api/openapi.json) descreve a fronteira entre a interface web e a API Python.

## Mapa de dependências Python

A fonte de verdade é o [`.importlinter`](../.importlinter). O mapa abaixo lista as camadas do contrato exaustivo de `raio_x`, da entrada ao núcleo. Imports apontam para baixo; não é necessário passar pela camada imediatamente seguinte. Módulos separados por `:` no contrato podem depender uns dos outros, desde que não formem ciclos.

| Camada (de cima para baixo) | Módulos em `raio_x` |
| --- | --- |
| Ponto de entrada | `__main__` |
| CLI e entrada de dados | `cli`, `zona_abertura` |
| Interface HTTP | `web` |
| Migração do Beta | `migracao_beta` |
| Aplicação | `pipeline`, `lotes`, `exportar`, `execucao`: [investigação](engenharia/investigacao.md), [alvo e cadastro](engenharia/alvo-e-cadastro.md), [passos da análise](engenharia/analise.md), [gates da qualificação](engenharia/gates-da-qualificacao.md), `listas`: [listas e bloqueio de contato](engenharia/listas.md), `exportar`: [exportação](engenharia/exportacao.md) |
| Validador semântico com IA (Domínio) | `validador_ia` |
| Rubricas (Domínio) | `rubricas` |
| Qualificação (Domínio) | `qualificacao`: [oito gates](engenharia/qualificacao.md) |
| Ranking (Domínio) | `ranking`: [ranking explicável](engenharia/ranking.md) |
| Hipótese e pergunta por IA (Domínio) | `proposicao_ia`: [contrato](engenharia/oportunidades.md#hipótese-e-pergunta-por-ia-314) |
| Evidências (Domínio) | `evidencias` |
| Domínio | `analise`, `contatos`, `guardrails_crawl`, `guardrails_lead`, `guardrails_url`, `liberacao`, `portfolio`, `verificacao_evidencia`, `planejador_ia`, `site` |
| Orquestração (Domínio) | `orquestracao` |
| Observações, pistas, descoberta e frescor (Domínio) | `observacoes`, `pistas`, `discovery`, `frescor` |
| Histórico do ICP (Domínio) | `icp_historico`: [leitura do CSV e comparação por oferta](engenharia/icp-historico.md) |
| Empresas (Domínio) | `empresas` |
| Infraestrutura | `coleta`, `db`, `catalogo`, `provedores_ia` |
| Núcleo compartilhado | `erros`, `sanitizacao`, `arquivos`, `observabilidade` |

Outros contratos do mesmo arquivo proíbem, entre outras coisas, ciclos entre módulos irmãos e dependências de `raio_x.web` para `raio_x.db` e para `raio_x.catalogo`, diretas ou transitivas (o [catálogo](engenharia/catalogo.md) é o armazenamento do catálogo regional). As exceções ao sentido das camadas são as listadas em `ignore_imports`, no contrato `camadas`; elas não relaxam os outros contratos. O mapa descreve imports estáticos, não a sequência de execução nem imports dinâmicos.

## Entidades de domínio do Beta

A [ADR 0010](adr/0010-glossario-e-fronteiras-de-dominio.md), Aceita desde 19/12/2026, define as entidades, as chaves, o dono (`workspace_id` ou global) e o módulo de cada uma. Estão aceitos os nomes, as chaves de identidade e as regras de identidade. A [#249](https://github.com/RafaelMKn/Sift/issues/249) registra a aceitação das três chaves do catálogo e da indexação por CNPJ raiz e completo. Seguem como proposta os demais detalhes de contrato do catálogo público e os módulos que ainda não existem. Dos módulos da ADR, `empresas`, `observacoes`, `evidencias`, `catalogo` e `execucao` já existem em `src/raio_x` e constam do [`.importlinter`](../.importlinter); `qualificacao` (#306) e `listas` (#317) já existem, e cada issue que criar um módulo o inclui no contrato. O diagrama mostra as relações, não imports.

```mermaid
flowchart LR
    subgraph global["Global: somente leitura, versionado, sem workspace_id"]
        CatEmp["CatalogCompany"]
        CatEst["CatalogEstablishment"]
        CatLocal["CatalogPlace"]
    end
    subgraph ws["Workspace: toda entidade carrega workspace_id"]
        Company["Company"]
        Establishment["Establishment"]
        Alias["Alias"]
        Recurso["ResourceIdentity"]
        Ocorrencia["SourceOccurrence"]
        Snapshot["Snapshot"]
        Observacao["FieldObservation"]
        Evidence["Evidence"]
        Claim["Claim"]
        Prospeccao["ProspectingRun"]
        Investigacao["InvestigationRun"]
        Item["WorkItem"]
        Evento["RunEvent"]
        Politica["QualificationPolicy"]
        Qualificacao["Qualification"]
        Gate["GateResult"]
        Lista["LeadList"]
        Membro["ListMembership"]
        Exportacao["ExportRun"]
        ExpMembro["ExportMember"]
    end
    Company -->|"agrupa"| Establishment
    Company -->|"mesma_raiz"| Company
    Company -->|"tem"| Alias
    Establishment -->|"tem"| Alias
    Recurso -->|"aparece em"| Ocorrencia
    CatEmp -.->|"extraída em"| Ocorrencia
    CatEst -.->|"extraída em"| Ocorrencia
    CatLocal -.->|"extraída em"| Ocorrencia
    Ocorrencia -->|"gera"| Snapshot
    Ocorrencia -->|"produz"| Observacao
    Snapshot -->|"contém"| Evidence
    Observacao -->|"origem"| Recurso
    Observacao -.->|"alvo opcional"| Company
    Observacao -.->|"alvo opcional"| Establishment
    Claim -->|"sustentada por"| Evidence
    Prospeccao -->|"origina"| Investigacao
    Investigacao -->|"divide em"| Item
    Investigacao -->|"emite"| Evento
    Investigacao -->|"registra"| Ocorrencia
    Politica -->|"rege"| Qualificacao
    Qualificacao -->|"contém"| Gate
    Lista -->|"reúne"| Membro
    Exportacao -->|"reúne"| ExpMembro
```

## Onde alterar

- Regras de análise, portfólio e evidência ficam no domínio. Erros esperados derivam de `ErroSift`; a tradução para HTTP fica na borda `web.erros`, não nas regras de negócio.
- Coordenação de lotes e etapas do Raio-X fica na aplicação. Por compatibilidade, `web.tarefas` ainda coordena a execução a partir da borda.
- A coleta e os provedores de IA são adaptadores de infraestrutura. O Beta persiste localmente; o uso de arquivos por lotes e portfólio não autoriza a web a importar `db`. Veja [persistência](engenharia/persistencia.md) e o status adiado do [ADR 0003](adr/0003-banco-de-dados-postgres.md). O que cada fonte de coleta permite está no [manifesto de política por fonte](coleta/politicas-fontes.md).
- A migração dos JSON de `saida/` para a persistência transacional do Beta, com o rollback e os contratos de compatibilidade, está no [plano de migração do Beta](engenharia/migracao-beta.md).
- A lista de empresas e a página de identidade, com o que ainda falta para as empresas chegarem ao banco no uso normal, estão em [base de empresas](engenharia/base-de-empresas.md).

Execute `bash verificar.d/py-importlinter.sh` na raiz (também roda em `./verificar.sh py`). O [guia de camadas](engenharia/arquitetura-camadas.md) detalha as exceções, o tratamento de erros e os canários. A decisão está no [ADR 0007](adr/0007-camadas-e-erros.md). Para mudar uma fronteira HTTP ou JSON, siga o [guia de contratos](engenharia/contratos.md).
