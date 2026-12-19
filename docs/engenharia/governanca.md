# Governança da main (EF.06)

A [ADR 0012](../adr/0012-governanca-da-main-com-ruleset.md) registra a governança vigente: a `main` é protegida por ruleset, que exige PR e os checks de [`qualidade/checks-obrigatorios.txt`](../../qualidade/checks-obrigatorios.txt), e os scripts abaixo continuam valendo. Ela substitui a [ADR 0006](../adr/0006-governanca-sem-protecao-de-branch.md). O fluxo abaixo vale também para mudanças só de documentação.

## Do worktree ao merge

1. Crie um [worktree isolado](runbooks/worktrees.md) e confira `git config --get core.hooksPath` e `test -x .githooks/pre-push`. `./subir.sh` e `./verificar.sh` ativam o hook com `git config core.hooksPath .githooks`. O hook recusa qualquer atualização para `refs/heads/main`, incluindo refspecs de outra branch e deleção. Publique a branch de trabalho, nunca a `main`.
2. Abra um PR para a `main` usando o [template](../../.github/pull_request_template.md). Preencha `Closes #`, evidência, revisão independente e riscos. Use título Conventional Commits, por exemplo `fix(coleta): corrige origem`. O script usa esse título como assunto do squash.
3. Consulte [a lista versionada de caminhos sensíveis](../../qualidade/caminhos-sensiveis.txt). Um `/` final inclui o diretório inteiro; um `*` final marca um prefixo; o restante são caminhos exatos a partir da raiz. Caminhos removidos e ambos os nomes em renomeações contam. Obtenha a revisão descrita em [Revisão de caminhos sensíveis](#revisão-de-caminhos-sensíveis) e só depois aplique o label `revisao-humana`. O [`.github/CODEOWNERS`](../../.github/CODEOWNERS) atribui todos os caminhos (`*`) ao mantenedor, mas não entra no gate: o ruleset da `main` tem `require_code_owner_review: false` ([ADR 0012](../adr/0012-governanca-da-main-com-ruleset.md), seção 1) e nenhum script de merge lê o arquivo. O [workflow de PR](../../.github/workflows/pr-governanca.yml) verifica título e caminho × label e volta a rodar quando título, commits ou labels mudam.
4. Com o merge [autorizado](#autorização-de-merge), execute `./scripts/mesclar-pr.sh N` na raiz (troque `N` pelo número do PR). O script utiliza `gh` autenticado e `jq`. Pode-se definir `GH_REPO=RafaelMKn/Sift` para explicitar o alvo; `GH=` troca o executável para testes. O script recusa PR fechado, rascunho, base diferente da `main`, título fora do padrão, falta de label em caminho sensível e checks ausentes, pendentes, vermelhos ou cancelados. Exige sucesso em cada par workflow/job de [`qualidade/checks-obrigatorios.txt`](../../qualidade/checks-obrigatorios.txt). Check obrigatório pulado equivale a check ausente; só checks não obrigatórios podem ser pulados. Se aprovado, solicita squash e exclusão da branch, exigindo que o SHA do head ainda seja o que foi consultado. Se uma consulta não puder ser concluída, não faça merge pela UI como atalho.

## Arquivos que controlam o merge

`qualidade/checks-obrigatorios.txt` define quais checks bloqueiam o merge. Ele está na [lista de caminhos sensíveis](../../qualidade/caminhos-sensiveis.txt), como a própria lista. Qualquer mudança nele, inclusive remover uma linha ou renomear o arquivo, segue a ordem de [Revisão de caminhos sensíveis](#revisão-de-caminhos-sensíveis): laudo do QA, parecer do revisor de IA e label `revisao-humana` aplicado por quem faz o merge. Os testes de caminhos sensíveis em [`test_ef_06_governanca.py`](../../tests/engenharia/test_ef_06_governanca.py) rodam `scripts/checar-caminhos-sensiveis.sh` com um `gh` falso: sem o label o script reprova; com o label, aprova.

## Auditoria de push

O [workflow da auditoria](../../.github/workflows/auditoria-main.yml) inspeciona os commits introduzidos nos pushes para `main`. Para cada SHA, procura um PR mesclado na `main` cujo `merge_commit_sha` seja igual ao SHA enviado. Confere o estado dos checks reportados pelo GitHub (incluindo se a conclusão foi posterior a `mergedAt`) e a regra de caminhos sensíveis com os labels retornados na execução. Sem PR correspondente ou com uma violação confirmada, abre uma issue `merge-sem-gate` com links para o commit e, se houver, o PR, e deixa o job vermelho. Só o job de auditoria tem `issues: write`.

A auditoria não reconstitui toda a história de checks ou labels. Reexecuções, mudanças de label após o merge, indisponibilidade da API ou falta do SHA anterior no histórico local podem afetar a evidência. Um erro de consulta deixa o job vermelho e não é registrado como violação confirmada; investigue o log e reexecute depois de resolver a causa. Checks verdes e label correto não demonstram que o script de merge foi usado. Trate a auditoria como detecção, não como proteção de branch. Com a `main` protegida por ruleset, ela continua como rede de segurança, por decisão registrada na [ADR 0012](../adr/0012-governanca-da-main-com-ruleset.md); a prova é o teste local abaixo, sem merge fora do gate.

Evidência local, sem GitHub: `.venv/bin/pytest -q tests/engenharia/test_ef_06_*.py` usa Git bare local e um `gh` falso. `actionlint .github/workflows/pr-governanca.yml .github/workflows/auditoria-main.yml` valida os workflows.

## Autorização de merge

Quem faz o merge usa `./scripts/mesclar-pr.sh N` em todos os casos. O que o PR exige no head SHA atual depende do que ele toca. A coluna do script é o que `scripts/mesclar-pr.sh` e os checks obrigatórios conferem; a coluna do rito é o que nenhum script lê e quem faz o merge confere antes de rodar o script:

| O PR toca | O script e os checks conferem | Rito, conferido por quem faz o merge |
| --- | --- | --- |
| Nenhum caminho sensível | PR aberto, fora de rascunho e destinado à `main`; título; sucesso em cada check de [`qualidade/checks-obrigatorios.txt`](../../qualidade/checks-obrigatorios.txt). | Laudo `APROVADO PARA MERGE` do QA no head SHA atual. Não há aprovação do mantenedor a cada PR. |
| Caminho sensível de [`qualidade/caminhos-sensiveis.txt`](../../qualidade/caminhos-sensiveis.txt) | O mesmo, mais o label `revisao-humana` (`checar-caminhos-sensiveis.sh`, também no check `titulo-e-caminhos`). | Laudo do QA e parecer `REVISÃO SENSÍVEL: OK` do revisor de IA no head SHA atual, antes do label, na [ordem abaixo](#revisão-de-caminhos-sensíveis). |
| [Regra de controle](#regras-de-controle) fora de `qualidade/caminhos-sensiveis.txt` | O mesmo da primeira linha: o script não pede o label. | O mesmo rito do caminho sensível, inclusive o label aplicado por quem faz o merge. |

O check `Issue, evidência e revisão` confere a linha `Revisão independente` do corpo do PR ([gate de PR](pr.md)), não o laudo nem o parecer. Isso vale também para o PR que altera este fluxo. Os checks obrigatórios e o script de merge não mudam. A tabela trata só do merge na `main`. Tags `v*` têm ruleset próprio, lido na [ADR 0012](../adr/0012-governanca-da-main-com-ruleset.md) (seção 1), e o release sai da tag pelo [runbook de release](runbooks/release.md).

## Revisão de caminhos sensíveis

Nos PRs que tocam [caminhos sensíveis](../../qualidade/caminhos-sensiveis.txt), inclusive as [regras de controle](#regras-de-controle), a revisão reforçada é feita por um **revisor de IA**, um agente distinto do autor, depois do laudo do QA. Como o check `Governança de PR / titulo-e-caminhos` só passa depois do label, a ordem é:

1. **Laudo do QA.** O QA revisa o head SHA atual. Se o único check obrigatório vermelho for `titulo-e-caminhos` e a causa for só a falta de `revisao-humana`, o QA pode emitir `APROVADO PARA MERGE` e registra no laudo essa única pendência. Qualquer outra falha bloqueia.
2. **Parecer.** Quem faz o merge encaminha o PR ao revisor de IA. Ele avalia o risco (segurança, governança, migrações, guardrails, provedor de IA e liberação) e confere a mudança contra a issue e as ADRs aceitas. Depois publica um comentário que começa com `REVISÃO SENSÍVEL: OK` ou `REVISÃO SENSÍVEL: BLOQUEADO` e cita o head SHA atual completo.
3. **Label.** Com o laudo e o parecer `OK` no mesmo head SHA, quem faz o merge aplica `revisao-humana`. O workflow roda de novo.
4. **Merge.** Quem faz o merge executa o script quando todos os checks obrigatórios, inclusive `titulo-e-caminhos`, estiverem verdes nesse head.

Laudo, parecer e label valem só para o head SHA em que foram emitidos. Um novo push invalida os três: o label sai e o ciclo recomeça no passo 1. Hoje o label continua no PR depois de um push e o gate não lê o parecer. Enquanto isso não for automatizado, quem aplicou `revisao-humana` o remove quando chega um commit novo.

O revisor de IA não mescla, não aplica labels, não corrige código, não envia review do GitHub e não escreve `APROVADO PARA MERGE`, que é do QA. O label mantém o nome `revisao-humana` porque o script de merge, o workflow e a auditoria dependem dele.

### Regras de controle

Estes caminhos formam a superfície de controle do gate. O PR que toca qualquer um deles, inclusive por remoção ou renomeação, segue a mesma ordem dos caminhos sensíveis: laudo do QA, parecer do revisor de IA, label e merge por quem faz o merge.

- `qualidade/caminhos-sensiveis.txt` e `qualidade/checks-obrigatorios.txt`;
- `scripts/mesclar-pr.sh`, `scripts/auditar-merge.sh`, `scripts/checar-caminhos-sensiveis.sh`, `scripts/checar-titulo-pr.sh` e `scripts/checar-pr.py`;
- `.github/workflows/ci.yml`, `.github/workflows/pr-governanca.yml`, `.github/workflows/pr-issue.yml` e `.github/workflows/auditoria-main.yml`;
- `.githooks/`, o diretório inteiro;
- `docs/engenharia/governanca.md` e a [ADR 0012](../adr/0012-governanca-da-main-com-ruleset.md), que substituiu a [ADR 0006](../adr/0006-governanca-sem-protecao-de-branch.md) e sua nota sobre a revisão de caminhos sensíveis.

Esta lista só existe neste documento. Confira `qualidade/caminhos-sensiveis.txt`: um caminho da lista que não conste nele, como `scripts/checar-pr.py` e `docs/engenharia/governanca.md`, não faz o check de caminhos sensíveis pedir label. Mesmo assim, quem faz o merge o trata como caminho sensível e segue a ordem acima. `.github/workflows/ci.yml` já é coberto por `.github/`.

**Identidade no GitHub.** Agentes e pessoas podem publicar pela mesma conta, e o GitHub não registra quem escreveu um comentário, uma review ou um label nela. Até existirem contas separadas, a autoria depende de disciplina: todo texto de agente se identifica como tal, o laudo do QA e o parecer do revisor de IA não são aprovação do mantenedor, e só quem faz o merge aplica `revisao-humana`, depois do laudo e do parecer `OK` no mesmo head SHA.

**Independência.** O parecer sensível é uma revisão a mais e não substitui a linha `Revisão independente` do PR, preenchida conforme o [gate de PR](pr.md).

## Pendências remotas — não executar no run local

Após autorização separada, aplicar a configuração e conferir a leitura de volta:

```bash
gh repo edit RafaelMKn/Sift --enable-squash-merge --enable-merge-commit=false --enable-rebase-merge=false --delete-branch-on-merge --squash-merge-commit-message pr-title
gh repo view RafaelMKn/Sift --json squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed,deleteBranchOnMerge
```

Esperado, na ordem dos campos acima: `true`, `false`, `false`, `true`. Confirme que os labels existentes `revisao-humana` e `merge-sem-gate` continuam disponíveis.

Não faça merge canário fora do gate: a decisão registrada na [ADR 0012](../adr/0012-governanca-da-main-com-ruleset.md) (opção B da issue #23) mantém a auditoria e o label `merge-sem-gate` e os prova só com o teste local `.venv/bin/pytest -q tests/engenharia/test_ef_06_governanca.py -k auditoria`, que roda o script contra um Git temporário e um `gh` falso e não exercita o workflow no GitHub. Registre também os links de PR/CI para título inválido, check pendente e caminho sensível sem label, junto do caso verde. O run local não executa nem comprova as operações remotas.
