# Worktrees de desenvolvimento

## Criar um worktree isolado

No checkout principal, confira a issue no [GitHub Issues](../../agents/issue-tracker.md), atualize a referência remota e crie uma branch dedicada. Use um diretório fora do checkout principal:

```bash
git fetch origin main
mkdir -p "$HOME/worktrees/sift"
worktree="$HOME/worktrees/sift/issue-N"
git worktree add -b doit/sift-issue-N "$worktree" origin/main
cd "$worktree"
git config core.hooksPath .githooks
git status --short --branch
```

Troque `N` pelo número da issue. Em um run `/doit`, use a branch e o worktree designados, com a ponta de integração que o run indicar. Instale as dependências no worktree e não copie `.env` do checkout principal.

O caminho relativo de hooks é compartilhado na configuração do clone e resolvido na raiz de cada worktree. Use uma base que já contenha `.githooks/pre-push` e confira `git config --get core.hooksPath` (deve imprimir `.githooks`) e `test -x .githooks/pre-push`. O hook barra push para `main`; siga a [governança de merge](../governanca.md).

## Limpar depois da integração

De volta ao checkout principal, com os processos dos worktrees encerrados e sem outras sessões escrevendo neles:

```bash
git fetch origin main
./scripts/limpar-worktrees.sh            # o padrão é --dry-run
./scripts/limpar-worktrees.sh --aplicar  # só depois de conferir a lista
```

O script compara cada ponta `doit/*` com a referência **local** `origin/main`; ele não faz fetch nem escreve no GitHub. Só remove um worktree vinculado se a ponta for ancestral de `origin/main` e não houver alterações rastreadas, arquivos novos nem ignorados fora da lista de regeneráveis: `.venv/`, `node_modules/`, `web/dist/`, `__pycache__/`, `.pytest_cache/`, `*.egg-info/`, `*.tsbuildinfo` e `.coverage*`. `.env`, `saida/` e outros ignorados impedem a remoção. Se o Git recusar a remoção, o script remove só os regeneráveis listados e tenta novamente sem `--force`.

O checkout principal, o worktree atual, worktrees travados ou inexistentes, HEADs destacados e branches fora de `doit/*` não são candidatos. O script não apaga branches órfãs, sem worktree vinculado. Depois de um squash, conteúdo equivalente não prova ancestralidade: se a ponta não for ancestral, o script preserva o worktree. Se uma operação do Git falhar, o script para; se o worktree já tiver sido removido mas a branch não, revise a mensagem antes de decidir o que fazer com a branch restante.

## Verificar documentação vigente

Na raiz, execute `./scripts/checar-docs-vigentes.sh`. O check acusa o caminho e a linha onde aparecer o caminho do tracker local desativado em Markdown, reStructuredText ou AsciiDoc. As regras não se aplicam a código e testes: os docstrings em `src/raio_x/` e `tests/` citam specs antigas como origem de regras, não como tracker. A única citação histórica tolerada pelo check é o parágrafo preexistente de contexto do ADR 0003; qualquer nova ocorrência no mesmo ADR é reportada.
