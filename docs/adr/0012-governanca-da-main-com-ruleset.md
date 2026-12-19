# 0012 · Governança da main com ruleset no repositório público

Status: Aceita

Data: 19/12/2026

Esta decisão substitui a [ADR 0006](0006-governanca-sem-protecao-de-branch.md). O texto da 0006 fica como registro histórico, sem reescrita. Issue: #15.

## Contexto

A ADR 0006 partia de um repositório de visibilidade privada, no plano gratuito, em que a `main` não tinha proteção no servidor. O repositório agora é público e a `main` é protegida por um ruleset. A leitura abaixo foi feita pela API REST do GitHub em 19/12/2026, às 02:19 UTC, com a conta dona do repositório. Toda afirmação desta ADR sobre o servidor vem dela.

| Leitura | Endpoint | Campos lidos |
| --- | --- | --- |
| Repositório | `GET /repos/RafaelMKn/Sift` | `visibility: public`, `private: false`, `default_branch: main`, `allow_squash_merge: true`, `allow_merge_commit: false`, `allow_rebase_merge: false`, `delete_branch_on_merge: false`, `owner.type: User`, `permissions.admin: true` |
| Rulesets | `GET /repos/RafaelMKn/Sift/rulesets` | Dois rulesets com `enforcement: active`: 29929231 (`main protegida`, `target: branch`) e 29929232 (`tags v* protegidas`, `target: tag`) |
| Ruleset da `main` | `GET /repos/RafaelMKn/Sift/rulesets/29929231` | `conditions.ref_name.include: ["~DEFAULT_BRANCH"]`, `bypass_actors: []`, `current_user_can_bypass: never`, quatro regras, detalhadas abaixo |
| Regras ativas na `main` | `GET /repos/RafaelMKn/Sift/rules/branches/main` | As mesmas quatro regras, todas com `ruleset_id: 29929231` |

## Decisão

### 1. A `main` é protegida pelo ruleset 29929231

O ruleset `main protegida` está ativo e vale para a branch padrão. A leitura mostra estas regras:

| Regra (`type`) | Parâmetros lidos | Efeito declarado |
| --- | --- | --- |
| `deletion` | — | A `main` não pode ser apagada. |
| `non_fast_forward` | — | Não há force push na `main`. |
| `pull_request` | `required_approving_review_count: 0`, `require_code_owner_review: false`, `require_last_push_approval: false`, `required_review_thread_resolution: false`, `dismiss_stale_reviews_on_push: false`, `allowed_merge_methods: [merge, squash, rebase]` | A mudança entra por PR. O ruleset não exige aprovação nem revisão de code owner. |
| `required_status_checks` | `strict_required_status_checks_policy: false`, `do_not_enforce_on_create: false`, cinco contextos (tabela abaixo) | O PR precisa dos cinco checks. Não é exigido que a branch esteja atualizada com a `main`. |

Pontos que a leitura sustenta e que importam para o resto do fluxo:

- Não há atores de bypass no ruleset da `main` (`bypass_actors: []`), e a conta da leitura aparece como `current_user_can_bypass: never`.
- O repositório permite só squash merge (`allow_squash_merge: true`, os outros dois `false`), que é o que o [runbook](../engenharia/governanca.md) usa. A regra `pull_request` lista os três métodos; esta ADR não testou qual das duas configurações prevalece.
- A revisão humana ou de IA não é imposta pelo ruleset (zero aprovações). Ela continua nos controles do repositório descritos na seção 3.
- O ruleset 29929232 cobre `refs/tags/v*` com as regras `creation`, `update` e `deletion`, e tem um ator de bypass (`actor_type: RepositoryRole`, `actor_id: 5`, `bypass_mode: always`). Esta ADR não decide nada sobre tags e releases; o fluxo de tag e release está no [runbook de release](../engenharia/runbooks/release.md).

### 2. Checks obrigatórios

A lista versionada é [`qualidade/checks-obrigatorios.txt`](../../qualidade/checks-obrigatorios.txt), lida por `scripts/mesclar-pr.sh`. O ruleset exige os mesmos cinco checks, pelo nome do job (sem o prefixo do workflow):

| Contexto no ruleset | Linha em `checks-obrigatorios.txt` | Origem no repositório |
| --- | --- | --- |
| `python` | `CI / python` | job `python` em `.github/workflows/ci.yml` |
| `web` | `CI / web` | job `web` em `.github/workflows/ci.yml` |
| `resumo` | `CI / resumo` | job `resumo` em `.github/workflows/ci.yml` |
| `titulo-e-caminhos` | `Governança de PR / titulo-e-caminhos` | job `titulo-e-caminhos` em `.github/workflows/pr-governanca.yml` |
| `Issue, evidência e revisão` | `Gate de PR por issue / Issue, evidência e revisão` | `name:` do job em `.github/workflows/pr-issue.yml` |

As duas listas são mantidas em lugares diferentes: o arquivo no repositório e a configuração do ruleset no GitHub. Nenhum script, workflow ou teste lê o ruleset (`git grep -ni ruleset -- scripts .github tests qualidade` só acha um comentário em `.github/CODEOWNERS`), então nada compara as duas. Elas conferem na leitura de 19/12/2026, 02:19 UTC. Esta ADR registra só essa constatação datada e não cria regra para mantê-las em sincronia; veja a proposta em Consequências.

### 3. O que continua valendo dos scripts de governança

Os controles abaixo existem no repositório, estão descritos no [runbook de governança](../engenharia/governanca.md) e seguem em vigor. O ruleset passa a ser uma barreira a mais no servidor, não a substitui.

- **Via de merge.** `scripts/mesclar-pr.sh N` continua sendo o caminho documentado: exige título Conventional Commits, os checks de `qualidade/checks-obrigatorios.txt` e, em caminho sensível, o label `revisao-humana`, e faz squash.
- **Hook local.** `.githooks/pre-push` recusa push para `refs/heads/main`. Deixa de ser a única barreira contra escrita direta na `main`; segue recusando o push local.
- **Caminhos sensíveis.** `qualidade/caminhos-sensiveis.txt` e o check `titulo-e-caminhos` (obrigatório no ruleset) exigem o label `revisao-humana`. A ordem laudo do QA, parecer do revisor de IA, label e merge, no mesmo head SHA, e a lista de regras de controle ficam no runbook. A nota da 0006 sobre essa revisão já está refletida no runbook, que traz a mesma ordem.
- **Gate de PR por issue.** O check `Issue, evidência e revisão`, de `.github/workflows/pr-issue.yml`, agora é obrigatório no servidor, não só no caminho do script.
- **Auditoria pós-merge.** `.github/workflows/auditoria-main.yml` roda em push na `main` e chama `scripts/auditar-merge.sh`. Para cada commit do push, procura o PR mesclado correspondente e confere checks e label de caminho sensível (`auditar_commit`, `scripts/auditar-merge.sh:22-52`). Sem PR ou com desvio confirmado, `registrar_incidente` (`scripts/auditar-merge.sh:9-20`) abre uma issue com o label `merge-sem-gate`. O corpo sempre traz o link do commit e só traz o link do PR quando há PR associado. Uma falha de consulta torna inconclusivo só aquele commit: não abre issue e devolve 2 para ele (na checagem de checks e caminhos, com a mensagem `Auditoria inconclusiva` no stderr). O loop (`scripts/auditar-merge.sh:71-82`) segue para os outros commits e o script sai com o maior código encontrado, o que deixa o job vermelho.

### 4. Auditoria pós-merge mantida (decisão do mantenedor, opção B, registrada pelo Tech Lead na #23)

A pergunta em aberto da issue #23 era o que fazer com a auditoria pós-merge e o label `merge-sem-gate` diante do ruleset. A decisão do mantenedor foi a **opção B**: manter os dois e prová-los com teste local, sem forçar merge fora do gate. Ela foi dada fora do GitHub e registrada pelo Tech Lead, um agente de IA, na [issue #23](https://github.com/RafaelMKn/Sift/issues/23#issuecomment-7859113805); o comentário se identifica como registro de agente, não como texto do mantenedor. O motivo anotado nele é que os merges do time saem pela conta dona do repositório, que poderia estar na lista de bypass do ruleset, e que a auditoria segue como rede de segurança.

A leitura de 19/12/2026 não confirmou esse motivo: `bypass_actors` está vazio no ruleset da `main`. A decisão B não depende dele; ela vale como decisão do mantenedor, registrada pelo Tech Lead na #23. As opções A (trocar pelo registro da tentativa recusada) e C (aposentar a auditoria) não foram adotadas.

Prova local: `tests/engenharia/test_ef_06_governanca.py::test_auditoria_sinaliza_push_sem_gates`, com nove casos (`verde`, `vermelho`, `pendente`, `tardio`, `ci-ausente`, `sem-label`, `sem-pr`, `api-indisponivel`, `varios`). O teste roda `scripts/auditar-merge.sh` sobre um repositório Git temporário e um `gh` falso. Nos casos com incidente esperado, `_conferir_issues_da_auditoria` (`tests/engenharia/test_ef_06_governanca.py:244-252`) exige o número de issues, o label `merge-sem-gate` e o link do commit no corpo. O link do PR só é exigido nos casos com PR de origem (`vermelho`, `pendente`, `tardio`, `ci-ausente` e `sem-label`), não em `sem-pr` nem em `varios`. O caso `verde` espera nenhuma issue e saída 0, e `api-indisponivel` espera nenhuma issue e saída 2 (`tests/engenharia/test_ef_06_governanca.py:304-306`). Em `varios`, o push tem dois commits e só o primeiro, sem PR associado, gera issue. Nenhum caso mistura um commit inconclusivo com outros commits; a continuação do loop vem da leitura do script, não do teste. Comando: `.venv/bin/pytest -q tests/engenharia/test_ef_06_governanca.py -k auditoria`. O teste não exercita o workflow no GitHub nem o ruleset.

## Consequências

**O que muda em relação à 0006.** A premissa de que não havia proteção, rulesets nem checks obrigatórios no servidor deixa de valer. O risco aceito de que a UI, chamadas diretas e clones sem o hook podiam escrever na `main` passa a ter, no servidor, a regra `pull_request` e os checks obrigatórios, sem atores de bypass na leitura; a recusa em si não foi exercitada (lacuna abaixo). A auditoria deixa de ser o único controle do servidor e continua como detecção depois do fato.

**Risco que permanece.**

- A conta da leitura tem `permissions.admin: true`. A leitura não testou alterar o ruleset, mas a configuração dele vive no GitHub e não no repositório, e nenhum controle versionado a compara com o que está ativo (seção 2). Esta é uma observação da leitura, não parte da decisão do mantenedor registrada na #23.
- O ruleset não exige aprovação. O gate de revisão depende do laudo do QA, do parecer do revisor de IA e do label, aplicados como descreve o runbook. Agentes e pessoas publicam pela mesma conta, então a autoria desses textos depende de disciplina.

**Lacuna.** Esta ADR registra a configuração lida. Nenhuma tentativa de push direto, de merge sem PR ou de merge com check vermelho foi feita para provar a recusa pelo servidor.

**Merge Queue.** A 0006 registrou a Merge Queue como não aplicável ao repositório pessoal, com reavaliação se o Sift migrar para uma organização com PRs simultâneos. A leitura mostra o dono como conta de usuário (`owner.type: User`). Esta ADR não decide nada novo sobre isso.

**Proposta, sem decisão registrada.** Alterar `qualidade/checks-obrigatorios.txt` e o ruleset no mesmo ciclo, já que nenhum controle versionado compara as duas listas. Nem a #15 nem a #23 tratam disso; depende de decisão do mantenedor.

**Como verificar e quando revisitar.** Releia `GET /repos/RafaelMKn/Sift/rulesets/29929231` e compare com as seções 1 e 2. Revisite esta ADR se o ruleset mudar (regras, checks, atores de bypass), se a lista `qualidade/checks-obrigatorios.txt` mudar ou se o repositório mudar de dono ou de visibilidade.
