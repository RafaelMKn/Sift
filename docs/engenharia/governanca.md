# Governança da main (EF.06)

A [ADR 0006](../adr/0006-governanca-sem-protecao-de-branch.md) registra o risco aceito no GitHub Free: a `main` não tem proteção no servidor. O fluxo abaixo vale também para mudanças só de documentação.

## Do worktree ao merge

1. Crie um [worktree isolado](runbooks/worktrees.md) e confira `git config --get core.hooksPath` e `test -x .githooks/pre-push`. `./subir.sh` e `./verificar.sh` ativam o hook com `git config core.hooksPath .githooks`. O hook recusa qualquer atualização para `refs/heads/main`, incluindo refspecs de outra branch e deleção. Publique a branch de trabalho, nunca a `main`.
2. Abra um PR para a `main` usando o [template](../../.github/pull_request_template.md). Preencha `Closes #`, evidência, revisão independente e riscos. Use título Conventional Commits, por exemplo `fix(coleta): corrige origem`. O script usa esse título como assunto do squash.
3. Consulte [a lista versionada de caminhos sensíveis](../../qualidade/caminhos-sensiveis.txt). Um `/` final inclui o diretório inteiro; um `*` final marca um prefixo; o restante são caminhos exatos a partir da raiz. Caminhos removidos e ambos os nomes em renomeações contam. Solicite revisão humana e aplique o label `revisao-humana` depois da revisão. Não há CODEOWNERS. O [workflow de PR](../../.github/workflows/pr-governanca.yml) verifica título e caminho × label e volta a rodar quando título, commits ou labels mudam.
4. Com o merge autorizado, execute `./scripts/mesclar-pr.sh N` na raiz (troque `N` pelo número do PR). O script utiliza `gh` autenticado e `jq`. Pode-se definir `GH_REPO=RafaelMKn/Sift` para explicitar o alvo; `GH=` troca o executável para testes. O script recusa PR fechado, rascunho, base diferente da `main`, título fora do padrão, falta de label em caminho sensível e checks ausentes, pendentes, vermelhos ou cancelados. Exige sucesso em cada par workflow/job de [`qualidade/checks-obrigatorios.txt`](../../qualidade/checks-obrigatorios.txt). Check obrigatório pulado equivale a check ausente; só checks não obrigatórios podem ser pulados. Se aprovado, solicita squash e exclusão da branch, exigindo que o SHA do head ainda seja o que foi consultado. Se uma consulta não puder ser concluída, não faça merge pela UI como atalho.

## Arquivos que controlam o merge (EF.24)

`qualidade/checks-obrigatorios.txt` define quais checks bloqueiam o merge. Ele está na [lista de caminhos sensíveis](../../qualidade/caminhos-sensiveis.txt), como a própria lista. Qualquer mudança nele, inclusive remover uma linha ou renomear o arquivo, exige revisão humana e o label `revisao-humana`. Os testes do EF.24 em [`test_ef_06_governanca.py`](../../tests/engenharia/test_ef_06_governanca.py) rodam `scripts/checar-caminhos-sensiveis.sh` com um `gh` falso: sem o label o script reprova; com o label, aprova.

## Auditoria de push

O [workflow da auditoria](../../.github/workflows/auditoria-main.yml) inspeciona os commits introduzidos nos pushes para `main`. Para cada SHA, procura um PR mesclado na `main` cujo `merge_commit_sha` seja igual ao SHA enviado. Confere o estado dos checks reportados pelo GitHub (incluindo se a conclusão foi posterior a `mergedAt`) e a regra de caminhos sensíveis com os labels retornados na execução. Sem PR correspondente ou com uma violação confirmada, abre uma issue `merge-sem-gate` com links para o commit e, se houver, o PR, e deixa o job vermelho. Só o job de auditoria tem `issues: write`.

A auditoria não reconstitui toda a história de checks ou labels. Reexecuções, mudanças de label após o merge, indisponibilidade da API ou falta do SHA anterior no histórico local podem afetar a evidência. Um erro de consulta deixa o job vermelho e não é registrado como violação confirmada; investigue o log e reexecute depois de resolver a causa. Checks verdes e label correto não demonstram que o script de merge foi usado. Trate a auditoria como detecção, não como proteção de branch.

Evidência local, sem GitHub: `.venv/bin/pytest -q tests/engenharia/test_ef_06_*.py` usa Git bare local e um `gh` falso. `actionlint .github/workflows/pr-governanca.yml .github/workflows/auditoria-main.yml` valida os workflows.

## Pendências remotas — não executar no run local

Após autorização separada, aplicar a configuração e conferir a leitura de volta:

```bash
gh repo edit RafaelMKn/Sift --enable-squash-merge --enable-merge-commit=false --enable-rebase-merge=false --delete-branch-on-merge --squash-merge-commit-message pr-title
gh repo view RafaelMKn/Sift --json squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed,deleteBranchOnMerge
```

Esperado, na ordem dos campos acima: `true`, `false`, `false`, `true`. Confirme que os labels existentes `revisao-humana` e `merge-sem-gate` continuam disponíveis.

Com o workflow já publicado e autorização explícita para o merge canário, confirme o número do PR de teste (`N`) e que ele está com check vermelho. O comando deliberadamente fora do gate é `gh pr merge "$N" --repo RafaelMKn/Sift --squash --delete-branch`. Não o execute em um PR de entrega. Confirme em uma execução da auditoria a issue com label `merge-sem-gate` e os links do commit e do PR. Registre também os links de PR/CI para título inválido, check pendente e caminho sensível sem label, junto do caso verde. O run local não executa nem comprova essas operações.
