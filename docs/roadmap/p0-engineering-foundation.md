# P0 — Engineering Foundation (proposta)

Status: publicado em 09/12/2026.
Data: 09/12/2026.

Nota de 19/12/2026: este documento registra o plano e o diagnóstico de 09/12/2026, quando o repositório era privado. Hoje o repositório é público e a `main` é protegida por ruleset; a governança vigente está na [ADR 0012](../adr/0012-governanca-da-main-com-ruleset.md), que substituiu a [ADR 0006](../adr/0006-governanca-sem-protecao-de-branch.md). As menções ao plano gratuito e à ausência de proteção abaixo descrevem aquele momento.

## 0. Como esta análise foi feita (evidências)

As seções 0 e 1 registram o diagnóstico anterior à publicação do marco, descrita na seção 8.

| Verificação | Resultado observado |
|---|---|
| `pytest` (venv local, Python 3.12.16) | 463 passed, 13 skipped, 11 deselected (`llm`), 7,9 s |
| Os 13 skips | Todos são testes de banco: `psycopg` ausente no venv. **Pulam sem avisar** |
| Cobertura Python (coverage.py, medida fora do repo) | **81%** no total. `db/importar.py` 0%, `db/seed.py` 19%, `db/migracoes.py` 20%, `zona_abertura.py` 27%, `guardrails_crawl.py` 64% |
| `vitest` (main local) | 80 testes em 10 arquivos, 5,8 s (o relato de um PR anterior é de 111) |
| `tsc -b` | 0 erros. `strict`, `noUnusedLocals` e `noUnusedParameters` já estão ligados |
| `npm audit --omit=dev` | 0 vulnerabilidades |
| `ruff` 0.17.6 (E,F,W,B,S,BLE,C90,UP,SIM,PL) | 631 achados, sendo 467 `E501`. Há 10 funções com complexidade ciclomática acima de 10; `criar_app` chega a **61** e `avaliar_url` a 26. Também aparecem 13 `except` genéricos, 6 `S310` e 3 `S608` |
| `ruff format --check` | 51 de 67 arquivos seriam reformatados |
| Proteção de branch e rulesets (API) | **HTTP 403: "Upgrade to GitHub Pro or make this repository public"** |
| PRs anteriores | 8 PRs com merge e **0 status checks** cada |
| `.github/` | não existe |
| Labels do repositório | só os padrões do GitHub. `needs-triage`, `ready-for-agent` e os demais citados em `docs/agents/triage-labels.md` não existem |
| Milestones | nenhuma. O marco aparece só no título (`[M0.01][P0]`) |
| Histórico Git (busca por padrões de chave) | 11 ocorrências, todas de chaves públicas de browser (Google Maps/Firebase) dentro do HTML raspado de capturas de terceiros, que não são mais versionadas. São falso-positivo para qualquer scanner de segredo |
| Imports internos | Há um ciclo `provedores_ia ↔ verificacao_evidencia`, contornado por import tardio em `provedores_ia.py:284` |
| Persistência | Arquivos JSON em `saida/` (lotes, portfólio, `config_ia.json`). Postgres é opcional e fica para a Fase 2 (ADR 0003/0005). Só existe a migração `0001_schema.sql` |
| Árvore de trabalho | Há arquivos não versionados: `Sift/` (695 MB, cópia antiga com seus próprios `AGENTS.md`/`CLAUDE.md`), `CLAUDE.md` (briefing do protótipo) e `opencode.json`. Também há 5 worktrees de `doit` e cerca de 40 branches `doit/*` sem limpeza |

**Lacuna:** o "roadmap técnico" citado nas issues do marco está em links `chatgpt.com/space/...`. Esses links não são acessíveis ao agente e ficam fora do repositório. A integração abaixo usa só o que está nas issues e em `docs/`.

## 1. Diagnóstico por pilar

### 1.1 CI/CD
- **Existe:** `subir.sh`/`subir.ps1` (instala, faz o build e sobe) e suítes rápidas (~8 s Python, ~6 s front). O padrão `~/.local/share/sift-local/<sha>` (worktree detached) já funciona como embrião de "versão implantada".
- **Lacunas:** não há CI nem lockfile Python (`pyproject` só tem `>=`), então o build não é reprodutível. Também faltam a versão do Node fixada (o README pede 20+, a máquina usa 26), release, staging e rollback. O `subir.ps1` (Windows) nunca foi verificado.
- **Risco:** todo merge até hoje foi feito sem verificação automática, e uma issue do marco cobra "CI reproduzível" sem dono técnico.

### 1.2 Governança Git/GitHub
- **Existe:** fluxo issue → branch `doit/sift-issue-N` → PR com `Closes #N`.
- **Lacunas:** a `main` não tinha proteção, porque o plano de então não permitia. Squash, merge e rebase estão todos liberados, `deleteBranchOnMerge=false`, e não há CODEOWNERS, template de PR nem convenção de commit (hoje: `C-F3 ...`, `fix-03 D4+D5: ...`).
- **Bloqueios reais:**
  1. **Proteção de branch indisponível no plano de então**: nenhum check é "obrigatório" e todo gate de CI vira só aviso.
  2. **Merge Queue** só existe em repositório de organização; não se aplica aqui e nem faz falta com 1 mantenedor.
  3. **Aprovação obrigatória**: o autor de um PR não pode aprovar o próprio PR; com um único mantenedor, aprovação obrigatória travaria o merge.

### 1.3 Quality Gates
- **Existe:** TS estrito, o teste `contrato-css` (um gate de design aplicado por teste, bom precedente) e 81% de cobertura Python.
- **Lacunas:** sem linter/formatter (Python e front), sem type checking Python, sem medição de cobertura no fluxo e sem limite de complexidade ou duplicação.

### 1.4 Arquitetura
- **Existe:** monólito em `src/raio_x` (ADR 0002), cinco ADRs e falha fechada documentada (ADR 0001). Os handlers de erro do FastAPI são por exceção.
- **Lacunas:** não há camadas declaradas. `web/` importa o domínio diretamente, `guardrails_crawl` e `zona_abertura` importam o pacote raiz, e existe o ciclo `provedores_ia ↔ verificacao_evidencia`. `criar_app` (complexidade 61) concentra todas as rotas. Falta uma hierarquia de erros comum (14 `except Exception`, a maioria intencional e comentada, mas sem regra). Os ADRs não têm template nem índice, e o ADR 0005 tem o item 3 substituído no próprio texto.
- **Inconsistência:** o título do ADR 0005 ainda diz "design Ateliê".

### 1.5 DevSecOps
- **Existe:** guardrails de URL contra SSRF/IP reservado (G1–G6), o modo `claude` CLI travado por loopback e `SIFT_ALLOW_LOCAL_CLI` (ADR 0004), `.env` fora do Git e mensagens de erro de IA sem segredo (`analise.py:259`).
- **Lacunas:** não há SAST, auditoria de dependências no fluxo nem secret scanning. GitHub Secret Protection e CodeQL em repo privado são pagos (GHAS). O `db/docker-compose.yml` publica a 5432 em todas as interfaces, com senha literal `raio_x` e imagem `postgres:16` sem digest. O Chromium do Crawl4AI processava HTML hostil sem nenhuma política de isolamento registrada. *[Histórico: o Crawl4AI e o Chromium dele saíram do código em 20/12/2026 (parte 5 da #38); a coleta é HTTP, sem navegador.]*

### 1.6 Testes
- **Existe:** pytest com o marcador `llm` desligado por padrão, Postgres efêmero via `pgserver` e vitest com Testing Library.
- **Lacunas:** os testes de banco pulam sem aviso (vistos 13). Não há bloqueio de rede em teste unitário, E2E, contrato da API (OpenAPI) nem política de teste de regressão. A pasta `fixtures/` existe sem padrão documentado.

### 1.7 Governança de agentes de IA
- **Existe:** `AGENTS.md`, `/doit` com worktrees e revisão (evidências **fora do repo**) e PR body com seção "Evidence".
- **Lacunas e inconsistências:**
  - O `CLAUDE.md` local manda resumir o projeto ao iniciar e cita arquivos do protótipo que não existem mais. Ele contradiz o `AGENTS.md` e é carregado no contexto de toda sessão.
  - A pasta `Sift/` com 695 MB e um `AGENTS.md` antigo na raiz induz o agente a ler código obsoleto.
  - No diagnóstico inicial, `docs/agents/issue-tracker.md` ainda apontava para o tracker local, aposentado pela Q4. O backlog vigente está no GitHub Issues.
  - Os labels de triagem documentados não existem.
  - A evidência de execução e a revisão independente não são verificáveis pelo PR.

### 1.8 Banco de dados
- **Existe:** migrações SQL numeradas, tabela `schema_migracao` e teste de migração com `pgserver`.
- **Lacunas:** a migração editada depois de aplicada passa em silêncio (não há checksum). Não há backup nem restore do `saida/` (o dado real do Beta), nem versão de esquema nos JSON de workspace. A escrita atômica dos JSON não foi verificada, e o isolamento por workspace só existe na Fase 2.
- **Fronteira:** a escolha do armazenamento transacional é escopo de issues posteriores, não do P0.

### 1.9 Observabilidade
- **Existe:** `GET /api/status`, motivo de falha por tarefa (`web/tarefas.py`) e `print`/`logging` esparsos (6 módulos). O uvicorn roda com `log_level="warning"`.
- **Lacunas:** não há log estruturado nem ID de correlação (request/lote/rodada). Também faltam medição de tempo por etapa, consumo de tokens/custo de IA e pico de memória do crawl. issues posteriores vão precisar disso para benchmark e calibração.

### 1.10 Documentação
- **Existe:** README atualizado, `CONTEXT.md`, `docs/decisoes.md` e ADRs.
- **Lacunas:** faltam CONTRIBUTING, SECURITY, Definition of Done central (hoje copiada em cada issue, em texto livre), runbooks (release, rollback, restore, rotação de chave) e mapa de arquitetura. `docs/agents/README.md` é da era do protótipo.

## 2. Ferramentas escolhidas

Critérios: open-source, binário único quando possível, sem duplicar função, compatível com repo privado em conta Free e barato em minutos de CI.

| Função | Escolha | Por que / descartado |
|---|---|---|
| Lock e ambiente Python | **uv** (`uv.lock`) | Resolve e instala rápido, deixa o CI mais curto e já está instalado. Descartado: pip-tools (mais lento, dois arquivos) e Poetry (troca o build backend sem ganho). `pip install -e` continua funcionando para quem usa `subir.sh` |
| Lint + format + complexidade + SAST leve (Python) | **ruff** | Substitui flake8, isort, black, bandit (regras `S`) e mccabe (`C90`). Uma ferramenta só |
| Tipos (Python) | **mypy** com plugin pydantic, modo gradual | Usa o plugin pydantic do próprio projeto. `ty` ainda é jovem; o pyright traria um segundo modelo de configuração |
| Lint + format (front) | **Biome** | Um binário substitui ESLint e Prettier e já tem `useExhaustiveDependencies` e complexidade cognitiva. O projeto usa **TypeScript 7**, e o typescript-eslint depende da API do compilador. Compatibilidade **não verificada**, por isso evitamos essa dependência |
| Fronteiras de módulo e ciclos | **import-linter** | Contratos de camadas, proibições e independência verificados no CI. O ruff não detecta ciclos |
| Cobertura | **coverage.py/pytest-cov**, **diff-cover**, **@vitest/coverage-v8** | Catraca (ratchet) sobre a linha de base mais um mínimo nas linhas alteradas do PR |
| Duplicação | **jscpd** | Uma ferramenta para Python e TS |
| SAST | **Semgrep CE** (regras `p/python`, `p/typescript`, `p/react`, `p/github-actions` + regras locais) | O CodeQL em repo privado exige GHAS pago. O Bandit ficaria redundante com ruff `S` |
| Vulnerabilidade de dependências | **osv-scanner** (lê `uv.lock` e `package-lock.json`) + **Dependabot** (atualizações agrupadas, semanais) | Uma ferramenta cobre os dois ecossistemas. O Dependabot é gratuito em repo privado. Descartados como gate: pip-audit e `npm audit` (redundantes) |
| Segredos | **gitleaks** (binário, sem a action licenciada) | O secret scanning/push protection nativo em repo privado é pago |
| Containers | Endurecer o compose (bind 127.0.0.1, credencial via env, imagem por digest). **Trivy só quando existir imagem própria** | Hoje não há Dockerfile do app. Scanner sem imagem para analisar não acrescenta nada |
| Contrato da API | Snapshot do OpenAPI do FastAPI + **oasdiff** (breaking changes contra `main`) | Binário único, sem servidor |
| E2E | **Playwright Python** (extra `e2e` do `pyproject.toml`; antes vinha como dependência do Crawl4AI, retirado em 20/12/2026) + pytest | Não acrescenta outro stack de browser |
| Rede em teste | **pytest-socket** | Garante que teste unitário não chame site nem IA real |
| Observabilidade | `logging` da stdlib com formatter JSON próprio + `contextvars` | Sem Prometheus, OTel collector nem Sentry no Beta local. Volta na Fase 2 |
| Release | Tags SemVer + **notas de release automáticas do GitHub** (agrupadas pelo prefixo Conventional) | Descartados: release-please e git-cliff (mais uma ferramenta para 1 mantenedor) |
| Links e ADRs | **lychee** em modo offline (links internos) + script de lint de ADR | Rápido, binário único |
| Merge Queue | **Não aplicável** | Exige organização. Reavaliar se o repo migrar para uma org com PRs concorrentes de agentes |

Orçamento de CI: o plano gratuito do GitHub dava 2.000 min/mês para repo privado, premissa do plano de 09/12/2026. As regras são: `concurrency` com cancelamento, cache do uv/npm, filtro por caminho (front só roda se `web/` mudar), um runner Linux, Python 3.12 só (sem matriz), E2E e varredura completa de histórico só no `main` e no agendamento semanal. **Meta a medir no EF.03:** menos de 6 min por PR.

Consumo dos agentes: um único comando (`./verificar.sh`), idêntico ao CI, com saída resumida (só falhas). O `AGENTS.md` fica curto e aponta para os documentos em vez de copiá-los. Nenhum hook pre-commit é obrigatório para agentes: o gate é o CI.

## 3. Decisões (09/12/2026)

| Q | Decisão | Consequência no plano |
|---|---|---|
| Q1 (D1) | **Continua no plano Free.** O CI só avisa, e um hook pre-push versionado bloqueia push direto na `main` | Não há ruleset nem required checks. EF.06 é reescrito em torno de hook + script de merge + auditoria |
| Q2 (D3) | **uv + `uv.lock`**, com `subir.sh`/`subir.ps1` ainda compatíveis com pip | EF.02 como proposto |
| Q3 (D4) | Milestone **"P0 — Engineering Foundation"**, tickets **`[EF.NN]`**, e **milestones M0–M7** para as issues existentes | A publicação também cria as 8 milestones e associa as issues existentes pelo prefixo `[Mx.yy]` do título |
| Q4 (D5) | **Issue de inventário dividida:** CI vai para EF.02/EF.03. A issue fica com inventário, baseline, smoke e fixtures, bloqueada por EF.03 | Corpo da issue atualizado na publicação |
| Q5/Q9/Q10 (D6) | `Sift/`, `CLAUDE.md` local e `opencode.json` **apagados em 09/12/2026**. Antes, foi confirmado que `Sift/` era um clone contido no `origin/main`, sem commit sem push nem stash | EF.01 só cria o `CLAUDE.md` versionado de uma linha apontando para o `AGENTS.md` |
| Q6 | **Script de merge obrigatório + auditoria pós-merge** | Agentes só fazem merge via `scripts/mesclar-pr.sh`, que recusa PR com check vermelho ou pendente. Um workflow em `push` na `main` confere os checks do PR de origem e abre issue `merge-sem-gate` quando não estavam verdes |
| Q7 | **Sem exceção no hook:** tudo, inclusive docs, entra por PR | `--no-verify` continua tecnicamente possível; a auditoria da Q6 registra |
| Q8 | **Sem CODEOWNERS.** Caminhos sensíveis (`.github/`, `docs/adr/`, `guardrails_*`, `provedores_ia.py`, `liberacao.py`, migrações) exigem o label `revisao-humana` | O check avisa no PR, e o `mesclar-pr.sh` recusa sem o label. A auditoria cobra se faltar |
| D2 (derivada de Q1) | **Sem aprovação obrigatória**, porque ela depende da proteção de branch, indisponível no plano de então | A revisão independente fica no marcador verificado pelo EF.07 |

**Risco aceito (registrar em ADR no EF.06):** os gates **avisam e detectam, não bloqueiam**. Merge pela UI ou por `gh pr merge` direto, fora do script, continua possível. A garantia é a auditoria abrir issue depois do fato.

## 4. Issues do marco

Convenção: cada ticket entrega a regra **e** o check que a aplica, além do trecho de documentação correspondente. Os critérios são verificáveis por comando, check ou PR "canário" que precisa falhar.

### EF.01 — Higiene do workspace e fonte única de instruções para agentes
- **Bloqueado por:** nenhum. `Sift/`, o `CLAUDE.md` local e `opencode.json` já foram apagados (Q5/Q10).
- **Escopo:**
  - Criar um `CLAUDE.md` **versionado** de uma linha apontando para o `AGENTS.md`.
  - Corrigir `docs/agents/issue-tracker.md` (GitHub Issues), `triage-labels.md` e `docs/agents/README.md`.
  - Labels de triagem, `revisao-humana` e `merge-sem-gate`: já criados na publicação do marco (09/12/2026). Basta conferir e documentar no `triage-labels.md`.
  - Versionar o plano do marco (`docs/roadmap/p0-engineering-foundation.md`), hoje só local.
  - Fazer runbook e script de limpeza de worktrees e branches `doit/*` já integradas.
- **Entregáveis:** docs corrigidos, labels criados, `scripts/limpar-worktrees.sh` (com dry-run).
- **Aceite:**
  - [ ] `git status` limpo de artefatos fora do escopo.
  - [ ] `gh label list` contém os 5 labels de triagem, `revisao-humana` e `merge-sem-gate`.
  - [ ] Nenhum documento vigente aponta para o tracker local desativado.
  - [ ] O script em dry-run lista e não remove nada.

### EF.02 — Ambiente reproduzível e comando único de verificação
- **Bloqueado por:** D3.
- **Escopo:**
  - `uv.lock`.
  - Node fixado (`engines` + `.nvmrc`) e alinhado ao README.
  - `./verificar.sh` com subcomandos (`py`, `web`, `tudo`) e saída resumida.
  - `subir.sh` continua funcionando.
  - Resolver o bit de execução do `subir.sh` (hoje há mudança de modo pendente).
- **Aceite:**
  - [ ] `uv sync --frozen` em clone limpo reproduz o ambiente.
  - [ ] `./verificar.sh tudo` devolve exit 0 no `main` e diferente de 0 com um teste quebrado.
  - [ ] O README documenta um caminho só para agentes e humanos.

### EF.03 — Pipeline de CI mínimo (PR e main)
- **Bloqueado por:** EF.02.
- **Escopo:**
  - Workflow com jobs `python` (instala `[web,db,dev]`, roda pytest), `web` (tsc, vitest, build) e `resumo`.
  - `permissions: contents: read`, actions fixadas por SHA, `concurrency`, cache, filtros por caminho e timeouts.
  - Teste de banco que pula vira **falha** no CI (variável que transforma skip de `db` em erro).
  - Medir e registrar o tempo do pipeline.
- **Aceite:**
  - [ ] Um PR canário com teste quebrado fica vermelho.
  - [ ] O log do CI mostra 0 testes `db` pulados.
  - [ ] Tempo medido registrado no PR (meta < 6 min).
  - [ ] Nenhuma action referenciada por tag móvel.

### EF.04 — Lint e formatação (ruff + Biome) com linha de base
- **Bloqueado por:** EF.03.
- **Escopo:**
  - Configurar o ruff (E,F,W,B,S,BLE,C90,UP,SIM; `E501` resolvido pelo formatter) e o Biome.
  - A reformatação inicial (51 arquivos) entra em **um commit mecânico isolado**.
  - Cada violação existente é corrigida ou ganha exceção pontual com justificativa (os 13 `except` genéricos de falha fechada recebem `noqa: BLE001` comentado).
- **Aceite:**
  - [ ] `ruff check`, `ruff format --check` e `biome ci` passam no CI.
  - [ ] Canário com `except Exception:` sem justificativa falha.
  - [ ] Nenhuma mudança de comportamento: a mesma contagem de testes passa antes e depois.

### EF.05 — Type checking Python gradual (mypy)
- **Bloqueado por:** EF.03. Paralelo ao EF.04.
- **Escopo:** mypy no CI com plugin pydantic. Configuração gradual: módulos novos e `web/`, `provedores_ia`, `liberacao` em modo estrito; os demais com linha de base sem erro. Lista de módulos estritos com regra "só cresce".
- **Aceite:**
  - [ ] mypy roda no CI com 0 erros.
  - [ ] Canário com tipo errado em módulo estrito falha.
  - [ ] Teste do CI falha se um módulo sair da lista estrita.

### EF.06 — Governança da `main` por hook, script e auditoria (plano Free de 09/12/2026)
- **Bloqueado por:** EF.01 (labels) e EF.03.
- **Escopo:**
  - **Hook pre-push versionado** (`.githooks/pre-push`, ativado por `core.hooksPath` no `subir.sh`, no `verificar.sh` e no runbook de worktree). Recusa push para `main` sem exceção (Q7).
  - **`scripts/mesclar-pr.sh <N>`**, o único caminho de merge para agentes (regra no `AGENTS.md`). Recusa quando algum check está vermelho ou pendente, quando falta `revisao-humana` em caminho sensível ou quando o título não é Conventional. Faz squash e apaga a branch.
  - **Workflow de auditoria** em `push` na `main`. Acha o PR de origem do commit e confere os checks e o label. Abre issue `merge-sem-gate` com o link quando o commit não veio de PR ou quando o PR não estava verde. Usa `permissions: issues: write` só nesse job.
  - Check de **caminhos sensíveis** que exige o label `revisao-humana` (Q8). **Sem CODEOWNERS.**
  - Configurações disponíveis no Free: só squash merge e `deleteBranchOnMerge=true`.
  - Check de título Conventional Commits em script local, sem action de terceiro. O título vira a mensagem do squash.
  - Template de PR (issue, evidência, revisão independente, riscos).
  - ADR de governança da `main` (a 0006, depois substituída pela 0012), com o risco aceito e o gatilho de reavaliação do Pro. Merge Queue registrado como não aplicável.
- **Aceite:**
  - [ ] Com o hook ativo, `git push origin main` é recusado, inclusive num worktree novo criado pelo runbook.
  - [ ] `mesclar-pr.sh` recusa um PR canário com check vermelho, outro com check pendente e outro em `docs/adr/` sem `revisao-humana`, e faz merge de um PR verde.
  - [ ] Um merge canário feito por `gh pr merge` direto com check vermelho gera issue `merge-sem-gate` em até 1 execução da auditoria.
  - [ ] PR com título `ajusta coisas` fica vermelho; `fix(coleta): ...` passa.
  - [ ] `gh repo view --json squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed,deleteBranchOnMerge` = `true,false,false,true`.

### EF.07 — Gate de PR orientado a issue para agentes
- **Bloqueado por:** EF.01, EF.06.
- **Escopo:**
  - Check que exige `Closes #N` apontando para issue aberta.
  - Nome de branch no padrão (`doit/sift-issue-N*` ou `<tipo>/<N>-<slug>`).
  - Seção "Evidência" não vazia, com comandos e resultados.
  - Marcador de revisão independente (`Revisão independente: <modelo/pessoa> — <veredito>`) feito por modelo/pessoa diferente do autor declarado.
  - Reescrita enxuta do `AGENTS.md`: comandos, DoD, regra de worktree, proibições e links. Hoje o arquivo diz que o design é TailAdmin e que a implementação só ocorre por issue designada; isso se mantém.
- **Aceite:**
  - [ ] PR canário sem `Closes #` falha.
  - [ ] Sem seção de evidência, falha.
  - [ ] Revisor igual ao autor falha.
  - [ ] `AGENTS.md` com menos de 120 linhas e sem duplicar conteúdo de `docs/`.

### EF.08 — Workflow de segurança: segredos, SAST e dependências
- **Bloqueado por:** EF.02 (lockfiles) e EF.03.
- **Escopo:**
  - gitleaks em todo PR (diff) e varredura completa semanal, sem allowlist (as capturas de terceiros não são versionadas).
  - Semgrep CE com os rulesets citados e regras locais: proibir `subprocess` com `shell=True`, `verify=False`, `httpx` sem timeout, invocação do `claude` fora de `provedores_ia`, leitura de `*_API_KEY` fora do módulo de configuração.
  - osv-scanner nos dois lockfiles.
  - Dependabot (pip/uv, npm, github-actions), agrupado e semanal.
  - `SECURITY.md` (como reportar, política de segredos, regras do ADR 0004).
- **Aceite:**
  - [ ] Canário com `sk-ant-...` fictício falha.
  - [ ] Canário com `shell=True` falha.
  - [ ] Dependência com CVE conhecida falha.
  - [ ] A varredura completa do histórico passa sem allowlist.

### EF.09 — Menor privilégio em infraestrutura local e no CI
- **Bloqueado por:** EF.03. Paralelo ao EF.08.
- **Escopo:**
  - Compose com bind `127.0.0.1`, credenciais via `.env` e imagem por digest.
  - Revisão de `permissions` por job.
  - Política de isolamento do Chromium do Crawl4AI: sem `--no-sandbox` fora do CI, perfil efêmero, sem credenciais no ambiente do browser. *[Histórico: entregue no EF.09 e retirada com o Crawl4AI em 20/12/2026; não há navegador na coleta.]*
  - Regra para quando existir Dockerfile (usuário não root, Trivy no CI). **Não criar Dockerfile neste marco.**
- **Aceite:**
  - [ ] `ss -ltn` com o compose de pé mostra 5432 só em loopback.
  - [ ] Teste/semgrep falha se o compose voltar a `0.0.0.0` ou a senha literal.
  - [ ] Nenhum job com `write` sem justificativa no YAML.

### EF.10 — Estratégia de testes, marcadores e isolamento
- **Bloqueado por:** EF.03.
- **Escopo:**
  - `docs/engenharia/testes.md` com a pirâmide (unitário, integração, contrato, E2E, `llm` e `rede` manuais).
  - Marcadores pytest registrados com `--strict-markers`.
  - pytest-socket bloqueando rede por padrão.
  - Padrão de fixtures sintéticas sem dado pessoal (compartilhado com a issue de inventário).
  - Regra "bug corrigido = teste de regressão nomeado com a issue".
  - `experiments/` fora da cobertura e dentro do gate de segurança.
- **Aceite:**
  - [ ] Teste unitário que abre socket falha.
  - [ ] Marcador desconhecido falha.
  - [ ] `pytest -m llm` continua excluído por padrão.
  - [ ] Documento linkado no `AGENTS.md`.

### EF.11 — Quality gates: cobertura, complexidade e duplicação em catraca
- **Bloqueado por:** EF.04, EF.10.
- **Escopo:**
  - Cobertura Python com piso = linha de base medida (hoje 81%), que só sobe.
  - diff-cover ≥ 80% nas linhas alteradas.
  - Cobertura vitest com linha de base.
  - `C901` com limite 10 e as 10 funções atuais listadas como exceção nominal (catraca: a lista só diminui).
  - Complexidade cognitiva no Biome.
  - jscpd com limite = linha de base.
  - Relatório resumido no job `resumo`.
- **Aceite:**
  - [ ] PR canário que remove testes de um módulo coberto falha.
  - [ ] Função nova com complexidade 11 falha.
  - [ ] Bloco duplicado acima do limite falha.
  - [ ] Linhas de base registradas no PR, com números reais.

### EF.12 — Fronteiras de módulo e padrão de erros
- **Bloqueado por:** EF.04.
- **Escopo:**
  - Contratos import-linter com as camadas atuais: `web` → aplicação (`pipeline`, `tarefas`, `lotes`, `exportar`) → domínio (`guardrails_*`, `liberacao`, `analise`, `verificacao_evidencia`, `portfolio`, `contatos`) → infraestrutura (`provedores_ia`, `coleta`, `db`). Ajustar ao que o código mostrar.
  - Proibição de ciclos: quebrar `provedores_ia ↔ verificacao_evidencia` movendo `sanitizar` para módulo neutro.
  - Proibir `web` → `db`.
  - Hierarquia `ErroSift` com mapeamento HTTP central, sem mudar os contratos de resposta atuais.
  - ADR "Camadas e erros" (Proposta → Aceita).
  - Fronteiras de domínio (Company/Establishment/Run) **ficam numa issue posterior**, que depois só atualiza os contratos.
- **Aceite:**
  - [ ] `lint-imports` passa no CI.
  - [ ] Canário com import de `raio_x.db` em `web/` falha.
  - [ ] Ciclo removido sem import tardio.
  - [ ] Teste de snapshot das respostas de erro existentes inalterado.

### EF.13 — Contratos de API e de schemas
- **Bloqueado por:** EF.03. Paralelo.
- **Escopo:**
  - Snapshot versionado do `openapi.json` gerado pelo app, com teste que falha em diferença não registrada.
  - oasdiff contra `main` bloqueando breaking change sem label `breaking-aprovado`.
  - Validação das fixtures contra `src/raio_x/schemas/*.json`.
  - Regra de compatibilidade das rotas legadas (exigida por issues posteriores).
- **Aceite:**
  - [ ] Remover campo de resposta falha.
  - [ ] Adicionar campo opcional passa com o snapshot atualizado.
  - [ ] Fixture inválida falha.

### EF.14 — Harness E2E mínimo com fixtures locais
- **Bloqueado por:** EF.10 (padrão de fixtures). Usa as fixtures da issue de inventário se já existirem; senão cria as mínimas.
- **Escopo:**
  - Playwright (Python) contra o app compilado, com sites fixture servidos localmente e provedor de IA falso.
  - Jornadas: URL avulsa → fila → Raio-X; CSV → lote → exportação CSV; portfólio CRUD.
  - Roda no `main`, no agendamento e em PR que toque `web/` ou `src/raio_x/web/`.
  - O mesmo harness vira a base de uma issue posterior.
- **Aceite:**
  - [ ] 3 jornadas verdes sem rede externa (pytest-socket liberando só localhost).
  - [ ] Canário quebrando a rota de exportação falha.
  - [ ] Tempo do job medido e registrado.

### EF.15 — Padrão de persistência, migrações, backup e restore
- **Bloqueado por:** EF.10.
- **Escopo:**
  - Checksum das migrações aplicadas (migração editada depois de aplicada → erro).
  - Política forward-only com backup antes de migrar.
  - Campo `versao_esquema` e escrita atômica (tmp + rename) nos JSON de `saida/workspace`.
  - `sift backup` / `sift restaurar` para `saida/`, com teste de ida e volta.
  - Runbook de restore.
  - ADR curto com a regra de isolamento: toda entidade nova carrega `workspace_id`, para não fechar a porta da Fase 2.
  - A escolha SQLite/DuckDB/Postgres **segue em issues posteriores**.
- **Aceite:**
  - [ ] Editar `0001_schema.sql` após aplicação faz o teste falhar.
  - [ ] Backup → apagar → restaurar → testes de leitura passam com dados idênticos (hash).
  - [ ] Escrita interrompida não corrompe o JSON (teste com falha simulada).

### EF.16 — Observabilidade base: logs estruturados e consumo de recursos
- **Bloqueado por:** EF.12 (erros padronizados).
- **Escopo:**
  - Logging JSON da stdlib, nível configurável e `request_id`/`lote_id`/`rodada_id` via `contextvars`.
  - Filtro de redação de segredos (testado).
  - Por rodada: duração por etapa, tokens e custo estimado por chamada de IA, páginas e bytes coletados, pico de RSS.
  - Exposição em `GET /api/status` (agregados) e no registro da rodada.
  - Formato alinhado ao `RunEvent` e às métricas pedidas em issues posteriores.
  - Sem stack externa.
- **Aceite:**
  - [ ] Teste confirma que `ANTHROPIC_API_KEY` fictícia nunca aparece no log.
  - [ ] Uma rodada sobre fixture produz linhas JSON com `rodada_id` em todas as etapas.
  - [ ] `/api/status` mostra as métricas da última rodada.

### EF.17 — Release, staging local e rollback
- **Bloqueado por:** EF.14, EF.15.
- **Escopo:**
  - Tag SemVer gera release com notas automáticas e artefato `web/dist`.
  - `scripts/implantar.sh <tag>`: instala em `~/.local/share/sift-local/<tag>`, faz backup de `saida/`, roda smoke E2E, troca o symlink `atual`.
  - `scripts/reverter.sh`: volta o symlink e restaura o backup.
  - "Staging" = o mesmo script com porta e `SAIDA` separados, usando cópia dos dados.
  - Runbooks de release e de rollback.
  - Deploy em servidor fica na Fase 2.
- **Aceite:**
  - [ ] Implantar a tag N, depois a N+1, depois reverter: a versão N responde e os dados são idênticos ao backup.
  - [ ] Smoke com falha aborta a troca de symlink.

### EF.18 — Documentação de engenharia e Definition of Done verificável
- **Bloqueado por:** EF.07, EF.11, EF.12, EF.17.
- **Escopo:**
  - `CONTRIBUTING.md` (fluxo issue → worktree → PR → checks).
  - `docs/engenharia/definition-of-done.md`, em que cada item aponta para o check que o garante e os itens não automatizáveis aparecem marcados como tal.
  - `docs/arquitetura.md` (mapa de camadas a partir dos contratos import-linter).
  - Template e índice de ADR, com lint de status (`Proposta | Aceita | Substituída | Adiada`).
  - Corrigir o título do ADR 0005.
  - lychee offline para links internos.
  - Índice de runbooks.
- **Aceite:**
  - [ ] ADR sem campo `Status` válido falha.
  - [ ] Link interno quebrado falha.
  - [ ] Todo item da DoD tem check associado ou o marcador "manual".

### EF.19 — Encerramento do marco: prova dos gates e realinhamento do backlog
- **Bloqueado por:** todos.
- **Escopo:**
  - Rodar a bateria de PRs canário (um por regra, incluindo o merge direto que deve gerar `merge-sem-gate`) e anexar os links mostrando cada falha.
  - Atualizar as dependências e o bloco DoD das issues do marco para apontar a DoD central.
  - Mover o CI da issue de inventário para "feito no P0".
  - Registrar o tempo médio do CI.
- **Aceite:**
  - [ ] Tabela regra → PR canário → check que bloqueou, sem lacuna.
  - [ ] Nenhuma issue aberta com DoD em texto livre divergente.

## 5. Ordem de implementação e paralelismo

```
Onda 0  EF.01                      (decisões D1–D6 fechadas em 09/12)
Onda 1  EF.02 ──► EF.03                                  (caminho crítico, sequencial)
Onda 2  após EF.03, em paralelo:  EF.04 · EF.05 · EF.06(EF.01) · EF.08 · EF.09 · EF.10 · EF.13
Onda 3  EF.07(EF.01,EF.06) · EF.11(EF.04,EF.10) · EF.12(EF.04) · EF.14(EF.10) · EF.15(EF.10)
Onda 4  EF.16(EF.12) · EF.17(EF.14,EF.15)
Onda 5  EF.18 ──► EF.19
```

- **Caminho crítico:** EF.02 → EF.03 → EF.10 → EF.14/EF.15 → EF.17 → EF.18 → EF.19.
- **Pontos de conflito:** `pyproject.toml`, `verificar.sh` e os workflows. Na onda 2, cada ticket mexe em uma seção própria do `pyproject` e em um job próprio; o rebase é barato. EF.04 (reformatação em massa) precisa entrar **antes** dos demais da onda 2 ou num intervalo combinado, porque reescreve 51 arquivos.
- **Não paralelizar:** EF.04 com EF.12 (ambos tocam código de produção).

## 6. Fora do escopo do P0 (de propósito)

Merge Queue, Dockerfile do app, Kubernetes ou deploy em nuvem, OpenTelemetry/Prometheus/Sentry, matriz de versões Python/Node, CI em Windows (no máximo `workflow_dispatch` manual para `subir.ps1`), meta global de cobertura arbitrária e escolha do banco transacional (fica em issues posteriores).
