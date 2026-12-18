# Gate de PR por issue (EF.07)

Use o [template de PR](../../.github/pull_request_template.md) e siga a [governança da main](governanca.md). O gate lê o PR atual pelo GitHub CLI e rejeita o PR se:

- Não houver `Closes #N` em linha própria no corpo. A issue que corresponde ao número da branch tem de estar aberta **neste repositório**. Se mencionar outras issues, mantenha uma linha de fechamento por issue; o gate só valida o estado da correspondente à branch. O fechamento automático pelo GitHub vale para PRs destinados à branch padrão.
- A branch não seguir `doit/sift-issue-N` (com sufixo opcional) ou `<tipo>/N-<slug>` (por exemplo, `feat/53-gate-pr`). Branches internas do run como `doit/sift-p0-ef-task-07` não são de publicação; use `<tipo>/N-<slug>`.
- Faltarem as linhas `Comando:` e `Resultado:`, ambas preenchidas dentro de `## Evidência`. Registre os comandos realmente executados, a saída observada e links para CI/canários quando disponíveis.
- Faltar uma única linha `Autor: <modelo/pessoa>` ou uma única linha `Revisão independente: <modelo/pessoa> — <veredito>` com nome e veredito. O revisor deve ser distinto do autor declarado e do login autor do PR; a comparação ignora caixa, espaços redundantes e `@` inicial. Indique no PR onde está o parecer.

PRs do Dependabot são isentos de issue, evidência e revisão somente quando o GitHub informa o autor como bot `app/dependabot` e a branch começa com `dependabot/`; título, caminhos sensíveis com label `revisao-humana` e os checks obrigatórios continuam valendo no `./scripts/mesclar-pr.sh`.

Preencha os campos em texto direto, sem indentação. Comentários HTML e blocos de código cercados não contam. O gate confere o preenchimento e os nomes declarados; não autentica o revisor, não comprova a revisão e não verifica se o comando foi realmente executado. Não use um check verde para dispensar a leitura do parecer.

## Definition of Done do marco P0

- Entregue regra, verificação automatizada e documentação correspondente no mesmo PR.
- Rode `./verificar.sh tudo`, confira o CI e registre comandos, resultados reais e links dos canários na evidência. Se algum check não foi executado, diga qual e por quê.
- Registre revisão independente de outro modelo ou pessoa. Resolva os achados antes do merge.
- Trabalhe em [worktree isolado](runbooks/worktrees.md) e integre apenas via PR, conforme a [governança da main](governanca.md).

## Execução e diagnóstico

O [workflow](../../.github/workflows/pr-issue.yml) reexecuta ao abrir, editar, reabrir, atualizar commits ou tirar o PR do rascunho. As permissões do token são apenas de leitura. O estado da issue é consultado no momento da execução; fechar uma issue não dispara este workflow. Se houver alteração externa no estado, reexecute o check antes do merge. O GitHub Free não torna este check obrigatório no servidor; o caminho de merge é o documentado na governança.

Na raiz do worktree, para diagnosticar um PR existente apenas com operações de leitura, use `python3 scripts/checar-pr.py N` com `gh` autenticado (troque `N` pelo número do PR). `GH_REPO` pode explicitar o repositório. Para entrada de teste, `--json ARQUIVO` recebe o formato de `gh pr view --json body,headRefName,author`; a consulta da issue ainda é feita via `gh`. Defina `GH` para trocar o executável por um stub em testes. Erro de consulta reprova o gate.

```bash
.venv/bin/pytest -q tests/engenharia/test_ef_07_gate_pr.py
# Caso completo, offline
GH=tests/engenharia/fixtures/ef_07/gh ESTADO_ISSUE=OPEN \
  .venv/bin/python scripts/checar-pr.py --json tests/engenharia/fixtures/ef_07/pr-ok.json
```

Os testes passam um JSON completo e variam o corpo, a branch e o estado da issue no stub. No GitHub, ainda é preciso publicar a entrega, registrar o check verde e os links de execuções reprovadas dos PRs canário (sem `Closes #N`, sem Evidência ou com autor e revisor iguais).
