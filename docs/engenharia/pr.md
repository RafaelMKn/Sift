# Gate de PR por issue (EF.07)

Use o [template de PR](../../.github/pull_request_template.md) e siga a [governança da main](governanca.md). O gate lê o PR atual pelo GitHub CLI e rejeita o PR se:

- Não houver `Closes #N` em linha própria no corpo. A issue que corresponde ao número da branch tem de estar aberta **neste repositório**. Se mencionar outras issues, mantenha uma linha de fechamento por issue; o gate só valida o estado da correspondente à branch. O fechamento automático pelo GitHub vale para PRs destinados à branch padrão.
- A branch não seguir `doit/sift-issue-N` (com sufixo opcional) ou `<tipo>/N-<slug>` (por exemplo, `feat/53-gate-pr`). Branches internas do run como `doit/sift-p0-ef-task-07` não são de publicação; use `<tipo>/N-<slug>`.
- Faltarem as linhas `Comando:` e `Resultado:`, ambas preenchidas dentro de `## Evidência`. Registre os comandos realmente executados, a saída observada e links para CI/canários quando disponíveis.
- Faltar uma única linha `Autor: <modelo/pessoa>` ou uma única linha `Revisão independente: <modelo/pessoa> — <veredito>` com nome e veredito. O revisor deve ser distinto do autor declarado e do login autor do PR; a comparação ignora caixa, espaços redundantes e `@` inicial. Indique no PR onde está o parecer.
- A linha `Revisão independente:` não trouxer um parecer decidido. O gate lê um formato estrito, sem interpretar linguagem natural. As palavras são comparadas sem caixa, acentos e caracteres invisíveis, em qualquer alfabeto.
  - **Formato:** `Revisão independente: <revisor> — <DECISÃO> contexto livre`. A decisão é a **primeira palavra** logo depois do ` — `, de uma lista fechada: `aprovado`, `reprovado`, `bloqueado`, `rejeitado` (masculino ou feminino) ou `approved`, `rejected`, `blocked`. Nos pareceres do QA: `APROVADO PARA MERGE`, `BLOQUEADO` ou `REPROVADO`.
  - **Contexto livre:** tudo o que vier depois da decisão (`;`, `.`, ` — `, `(` ou texto corrido) não é analisado e pode citar outras rodadas: `BLOQUEADO; aprovado na rodada anterior` vale como BLOQUEADO, e `APROVADO PARA MERGE — contexto com sem parecer` passa.
  - **Reprova:** qualquer outra coisa antes da decisão ou no lugar dela: decisão ausente, texto, pontuação ou formatação antes dela (`**APROVADO**`, `Revisor: APROVADO`), negação (`não foi aprovado`, `não aprovado`), ausência de parecer (`sem parecer`, `sem novo parecer; aprovado na rodada 1`), pendência (`pendente`, `aguardando laudo`, `em revisão`) e vereditos sem decisão (`OK`, `LGTM`, `revisado`, `NÃO MESCLAR`). Para dizer que não aprova, use `REPROVADO` ou `BLOQUEADO`.
  - **Revisor:** reprova quando não há nenhuma letra ou dígito (só pontuação, símbolos ou invisíveis), quando há `<...>` do template, quando alguma palavra do nome é marcador de pendência (`pendente`, `pendência`, `aguardando`, `TODO`, `TBD`, `WIP`, `pending`, `awaiting`, `rascunho`, `preencher`, `definir`) ou quando o nome declara ausência: `a definir`, `a preencher`, `n/a`, `sem parecer`, `sem revisão`, `sem laudo`, `sem veredito`, `sem decisão`, `em revisão`, `em análise`, `em andamento`. Isso vale só para o nome, antes do ` — `: `sem revisão — APROVADO` e `n/a — APROVADO` reprovam. Nomes em qualquer alfabeto passam (`李雷`, `Ольга`, `محمد`).
  - Canários de outras regras deste gate também precisam de veredito que comece pela decisão (por exemplo, `REPROVADO (canário)`); `NÃO MESCLAR` sozinho reprova nesta regra. O gate não confere a que head o parecer se refere; cite o head no contexto livre.

PRs do Dependabot são isentos de issue, evidência e revisão somente quando o GitHub informa o autor como bot `app/dependabot` e a branch começa com `dependabot/`; título, caminhos sensíveis com label `revisao-humana` e os checks obrigatórios continuam valendo no `./scripts/mesclar-pr.sh`.

Preencha os campos em texto direto, sem indentação. Comentários HTML e blocos de código cercados não contam. O gate confere o preenchimento e os nomes declarados; não autentica o revisor, não comprova a revisão e não verifica se o comando foi realmente executado. Não use um check verde para dispensar a leitura do parecer.

## Definition of Done do marco P0

- Entregue regra, verificação automatizada e documentação correspondente no mesmo PR.
- Rode `./verificar.sh tudo`, confira o CI e registre comandos, resultados reais e links dos canários na evidência. Se algum check não foi executado, diga qual e por quê.
- Registre revisão independente de outro modelo ou pessoa. Resolva os achados antes do merge.
- Trabalhe em [worktree isolado](runbooks/worktrees.md) e integre apenas via PR, conforme a [governança da main](governanca.md).

## Execução e diagnóstico

O [workflow](../../.github/workflows/pr-issue.yml) reexecuta ao abrir, editar, reabrir, atualizar commits ou tirar o PR do rascunho. As permissões do token são apenas de leitura. O estado da issue é consultado no momento da execução; fechar uma issue não dispara este workflow. Se houver alteração externa no estado, reexecute o check antes do merge. O ruleset da `main` exige este check (`Issue, evidência e revisão`) no servidor, conforme a [ADR 0012](../adr/0012-governanca-da-main-com-ruleset.md); o caminho de merge é o documentado na governança.

Na raiz do worktree, para diagnosticar um PR existente apenas com operações de leitura, use `python3 scripts/checar-pr.py N` com `gh` autenticado (troque `N` pelo número do PR). `GH_REPO` pode explicitar o repositório. Para entrada de teste, `--json ARQUIVO` recebe o formato de `gh pr view --json body,headRefName,author`; a consulta da issue ainda é feita via `gh`. Defina `GH` para trocar o executável por um stub em testes. Erro de consulta reprova o gate.

```bash
.venv/bin/pytest -q tests/engenharia/test_ef_07_gate_pr.py
# Caso completo, offline
GH=tests/engenharia/fixtures/ef_07/gh ESTADO_ISSUE=OPEN \
  .venv/bin/python scripts/checar-pr.py --json tests/engenharia/fixtures/ef_07/pr-ok.json
```

**Fluxo do time:** o PR aberto com `Revisão independente: pendente — aguardando QA` fica com o check `Gate de PR por issue` vermelho até o parecer ser registrado. Quando quem faz o merge recebe o laudo, edita o corpo do PR para `Revisão independente: <revisor> — <veredito>`; a edição reexecuta o gate. Esse vermelho é intencional: o check verde passa a significar que há um parecer declarado.

Os testes passam um JSON completo e variam o corpo, a branch e o estado da issue no stub. No GitHub, ainda é preciso publicar a entrega, registrar o check verde e os links de execuções reprovadas dos PRs canário (sem `Closes #N`, sem Evidência ou com autor e revisor iguais).
