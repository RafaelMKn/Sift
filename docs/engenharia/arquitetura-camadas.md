# Arquitetura de camadas (EF.12)

A [ADR 0007](../adr/0007-camadas-e-erros.md) registra a decisão. A [configuração do import-linter](../../.importlinter) classifica todo módulo de primeiro nível em `raio_x`. A dependência estática segue de cima para baixo:

| Camada | Módulos |
| --- | --- |
| Pontos de entrada | `__main__` → `cli`, `zona_abertura` |
| Interface HTTP | `web` e seus submódulos |
| Aplicação | `pipeline`, `lotes`, `exportar`, `execucao` (#145), com a [captura e os contratos da investigação](investigacao.md) (#350) e o [alvo e o cadastro da análise](alvo-e-cadastro.md) (#355), [passos da análise](analise.md) (#374), `listas` (#317): [listas e bloqueio de contato](listas.md), [exportação](exportacao.md) (#331) |
| Domínio, acima de `evidencias` | `validador_ia` (#218): o [validador semântico com IA](validador-semantico.md), injetado no serviço de evidências; `evidencias` não o importa |
| Domínio, acima de `evidencias` | `rubricas` (#252): [cobertura por eixo](rubricas.md), sem IA, banco, rede nem relógio; não depende de `db`, `web`, `coleta` ou `catalogo`, nem importa `provedores_ia` diretamente |
| Domínio, acima de `evidencias` | `claims_site` (#283), na mesma linha de `rubricas`: [Claims a partir do site](rubricas.md#claims-a-partir-do-site-283); não depende de `db`, `web`, `coleta` ou `catalogo`, nem importa `provedores_ia` ou `validador_ia` diretamente |
| Domínio, acima de `proposicao_ia` | `proposta_icp_ia` (#443): [proposta de critérios de ICP por IA](icp-historico.md#proposta-de-critérios-por-ia-443); importa `icp_historico`, `proposicao_ia` e `provedores_ia`; não depende de `db`, `web`, `coleta`, `catalogo`, `execucao`, `qualificacao`, `ranking` ou `listas` |
| Domínio, acima de `oportunidades` | `proposicao_ia` (#314): [hipótese e pergunta por IA](oportunidades.md#hipótese-e-pergunta-por-ia-314); importa `oportunidades` e `provedores_ia`; não depende de `db`, `web`, `coleta` ou `catalogo` |
| Domínio, acima de `evidencias` | `oportunidades` (#292, #315): [oportunidade por oferta e briefing](oportunidades.md), com regras sem IA, banco, rede nem relógio e gravação por uma porta; não depende de `db`, `web`, `coleta` ou `catalogo`, nem importa `provedores_ia` diretamente |
| Domínio, acima de `oportunidades` | `qualificacao` (#306, #319): [oito gates](qualificacao.md), com regras sem IA, banco, rede nem relógio e gravação por uma porta; não depende de `db`, `web`, `coleta` ou `catalogo`, nem importa `provedores_ia` ou `validador_ia` |
| Domínio, acima de `oportunidades` | `ranking` (#316), na mesma linha de `qualificacao`, sem import entre os dois: [ranking explicável](ranking.md), sem IA, banco, rede nem relógio; não depende de `db`, `web`, `coleta`, `catalogo`, `provedores_ia` nem `validador_ia` |
| Domínio, acima de `empresas` | `icp_historico` (#318), na mesma linha de `observacoes`. [Histórico comercial e critérios do ICP](icp-historico.md) em memória, sem dependência de banco, web, coleta, catálogo, IA ou qualificação. |
| Domínio | `analise`, `contatos`, `guardrails_*`, `liberacao`, `nota_do_fit` (#584: [nota do Fit a partir dos critérios](oportunidades.md), função pura), `portfolio`, `verificacao_evidencia`, `planejador_ia` (#203); `orquestracao` (#196), acima de `observacoes`, `pistas` (#150), `discovery` (#153), [`frescor`](frescor.md) (#269) e [`reputacao`](../coleta/fontes-de-nicho-e-reputacao.md#reputação-por-estabelecimento-no-beta) (#54), e, abaixo deles, `empresas` (#102); `site` (#169, #170), na mesma linha de `contatos`, com o [conector de sites](site.md): transporte e extração; `evidencias` (#200), acima de `verificacao_evidencia` e `observacoes`, que usa a função literal e as portas de leitura (contrato em [evidências](evidencias.md)) |
| Infraestrutura | `coleta`, `db`, `catalogo`, `provedores_ia` |
| Núcleo compartilhado | `erros`, `sanitizacao`, `arquivos`, `observabilidade`, `mascara_cpf` |

Uma camada pode alcançar diretamente uma camada inferior; o contrato não exige que todos os imports passem pela camada imediatamente abaixo. Módulos de uma mesma camada podem depender uns dos outros sem ciclos. Nenhum caminho estático de `web` para `db` ou para `catalogo` é permitido, nem via aplicação.

## Particularidades da organização atual

- `web.tarefas` está na borda por compatibilidade do módulo, embora orquestre casos de uso com `pipeline` e `lotes`. Sua fábrica de coleta e a configuração de IA ainda ligam diretamente à infraestrutura. `web.app` também consome `ConfigIA`, e `web.erros` conhece os tipos de erro dessa configuração. Os imports diretos de `web` a regras de domínio, como contatos e portfólio, são permitidos na direção descendente. `lotes` e `portfolio` ainda persistem em arquivos locais: isso não autoriza imports de `db` pela web.
- `coleta → guardrails_url` mantém as regras de URL na coleta. `coleta → guardrails_crawl` reaproveita a conferência de conteúdo nas páginas do site além da inicial (#586). `db.importar → guardrails_url` e `db.importar → liberacao` reaproveitam a normalização e o cálculo de liberação ao importar dados legados. Na carga do OpenStreetMap, `catalogo.modelo → guardrails_url` aplica `avaliar_url` sem acesso à rede e `catalogo.modelo → empresas` usa `normalizar_recurso` para obter o domínio canônico do candidato. As duas exceções valem apenas para esses imports de `catalogo.modelo`. No [leitor sintético do CNES](../coleta/fontes-de-nicho-e-reputacao.md#leitor-sintético-desligado), a exceção `catalogo.cnes → empresas` permite reutilizar `normalizar_cnpj` e tratar `IdentidadeInvalida` sem duplicar a validação dos dígitos. O catálogo permanece na infraestrutura. O check de ciclos e o de `web → db` enxergam o grafo sem essas exceções.
- `sanitizacao` usa apenas a biblioteca padrão; `provedores_ia` e `verificacao_evidencia` a importam no topo do módulo. `verificacao_evidencia.sanitizar` continua disponível para consumidores existentes. Imports em função também entram no grafo estático; não os use para esconder dependências. Importação dinâmica por nome, como `runpy.run_module` na CLI, não é coberta pelo analisador.

## Acesso às entidades do Workspace (#102)

`empresas` e `observacoes` definem as portas de persistência; o adaptador SQLite fica em `db` (`db.sqlite*`) e não importa o Domínio. Quem liga os dois é a `cli`, por injeção (`raio_x.cli.ligar_persistencia`). `observacoes` fica numa camada acima de `empresas` porque usa `ResourceIdentity` e `Alvo`; os dois ficam abaixo de `analise` e dos demais módulos de Domínio, sem importá-los. O contrato do `.importlinter` só ganhou essas duas linhas de camada; nenhuma exceção nova. Detalhes do armazenamento: [banco transacional SQLite](persistencia-sqlite.md).

`evidencias` (#200) define a porta `ArmazenamentoEvidencias`, e o adaptador SQLite fica em `db` ([`raio_x.db.sqlite_evidencias`](../../src/raio_x/db/sqlite_evidencias.py), `ArmazenamentoSqlite.evidencias`, #217). Ele recebe e devolve linhas (`dict`) e não importa `evidencias`; o contrato `evidencias-sem-infraestrutura` continua valendo no sentido contrário (`evidencias` não importa `db`). A `cli` liga os dois, por injeção, no comando `raio-x evidencias claim`. Persistência, migração e caminho de volta: [evidências](evidencias.md#persistência-sqlite-217).

A `web` lê as empresas pela porta `LeitorDeEmpresas`, definida em `web.empresas_leitura`, e a `cli` a liga ao adaptador SQLite em `ligar_empresas`, que abre uma conexão por pedido: [base de empresas](base-de-empresas.md).

`frescor` (#269) é função pura sobre a própria configuração. O contrato `frescor-sem-infraestrutura` proíbe `frescor` de importar `db`, `web`, `coleta`, `catalogo` e `provedores_ia`. Quem o importa é a `web`, em `web.empresas` e `web.empresas_leitura` (#322): [política de frescor](frescor.md).

## Erros

Defina falhas esperadas no módulo responsável, derivando de [`ErroSift`](../../src/raio_x/erros.py). Preserve a classe padrão anterior (`ValueError`, `LookupError` etc.) quando ela fizer parte da interface legada. O domínio não importa FastAPI e não decide status HTTP.

Em [`web.erros`](../../src/raio_x/web/erros.py), mapeie tipos concretos para o contrato público. Os erros de CSV mantêm a estrutura de `detail` com dados por linha. Os erros de corrupção retornam uma mensagem fixa sem o caminho absoluto nem a causa interna. A validação de configuração de IA não devolve os valores rejeitados. Deixe falhas inesperadas no tratamento padrão do framework e `HTTPException` para erros específicos da borda HTTP.

## Verificação

```bash
bash verificar.d/py-importlinter.sh
.venv/bin/pytest -q tests/engenharia/test_ef_12_camadas.py tests/test_erros_snapshot.py
```

O plugin roda em `./verificar.sh py` e, por esse comando, no CI. Os testes de engenharia chamam o binário com uma cópia da configuração real: um pacote conforme passa; os canários com acesso direto/indireto ao banco, ciclo e import ascendente falham. O [snapshot HTTP](../../tests/snapshots/erros-http.json) compara status e corpo capturados antes da refatoração em rotas existentes. Atualize-o apenas quando uma alteração de contrato tiver sido aprovada, não para acomodar regressões.
