# CI mínimo do Sift (EF.03)

O [workflow CI](../../.github/workflows/ci.yml) roda em PRs e em pushes na `main` que alteram arquivos da raiz, workflows, código, testes, dados, banco, design system ou scripts. Mudanças restritas a `docs/` não disparam o workflow. Para cada execução selecionada:

| Job | O que roda |
| --- | --- |
| `python` | `uv sync --frozen --python 3.12 --extra web --extra db --extra dev` e `./verificar.sh py`: actionlint, pinagem de actions e pytest offline (sem a marca `llm`). O cache do uv usa `uv.lock`. Depois, só se `./verificar.sh py` passar, o passo "Baseline de latência no resumo" roda `scripts/medir-baseline.py --repeticoes 100` e anexa a tabela p50/p95 por etapa ao resumo do job (`$GITHUB_STEP_SUMMARY`); não sobe artefato (veja [baseline](baseline.md)). O passo pode reprovar `CI / python` por erro do script (etapa sem métrica, execuções por etapa divergentes entre repetições, número de amostras diferente do esperado ou HTTP diferente de 200 na API em processo), nunca por limiar de latência: não há limiar. |
| `web` | Node de `.nvmrc`, `npm ci` com cache do npm por `web/package-lock.json`, e `./verificar.sh web`: TypeScript (`tsc -b`), build Vite e Vitest. |
| `resumo` | Mostra o resultado dos dois jobs no sumário, mesmo se um falhar. Só fica verde se os dois passarem. |

Todo PR dispara o CI, inclusive os que só alteram documentação. Em pushes para `main`, o filtro de caminhos é mantido. O token do workflow tem `contents: read`, o checkout não grava credenciais para etapas seguintes, os jobs têm timeout e uma execução mais nova cancela a anterior na mesma ref.

## Workflows e testes de banco

- Em `uses:`, fixe actions externas e workflows reutilizáveis externos pelo SHA Git completo de 40 caracteres, com a versão publicada em comentário. Referências locais `./…` já vêm do checkout. O check `bash verificar.d/py-actions-fixadas.sh` lê o YAML de `.github/workflows/` e reprova tags móveis, inclusive em jobs reutilizáveis; não confunde texto em `run:` com `uses:`.
- O CI baixa o [actionlint 1.7.12](https://github.com/rhysd/actionlint/releases/tag/v1.7.12) para Linux amd64 e confere o SHA256 do arquivo compactado antes de extraí-lo: `8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8`. Para rodar localmente, instale essa versão para sua plataforma em `~/.local/bin` e confira o checksum do release. O plugin `py-actionlint` é opcional sem o binário no `PATH` local; no GitHub Actions, a ausência falha.
- O job Python define `SIFT_CI_DB_OBRIGATORIO=1`: um skip de banco é falha, seja na coleta de `test_db_*.py`, no setup da fixture Postgres ou durante um teste `db`. Para novos testes de banco fora de `test_db_*.py`, use `@pytest.mark.db`; quem usa `_pg_url` direta ou indiretamente já é detectado. Para um skip ao importar um módulo inteiro de banco, mantenha o nome `test_db_*.py`, pois ainda não existem marcadores de teste na coleta. Sem a variável, os skips mantêm o comportamento do pytest. O modo obrigatório não altera skips de testes que não usam banco nem resultados esperados de `xfail`.
- Os canários locais rodam com `.venv/bin/pytest -q tests/engenharia/test_ef_03_*.py`. Eles verificam uma referência fixa e uma móvel, e simulam `pgserver` e `psycopg` ausentes com e sem o modo obrigatório.

O extra Python `dev` inclui Ruff, mypy, import-linter, pytest-socket, pytest-cov e diff-cover para os próximos checks do marco, além de PyYAML para o check de pinagem e jsonschema para os contratos. O `devDependencies` do front inclui Biome, `@vitest/coverage-v8` e jscpd. Instalar os pacotes não ativa regras de lint, tipos, cobertura ou duplicação.

## Como medir

Na raiz, com as dependências instaladas e `actionlint` no `PATH`:

```bash
uv sync --frozen --python 3.12 --extra web --extra db --extra dev
(cd web && npm ci --no-audit --no-fund)
time SIFT_CI_DB_OBRIGATORIO=1 ./verificar.sh py
time ./verificar.sh web
```

Medição local de 09/12/2026 (Linux amd64, Python 3.12.16, Node 26.8.2), sem contar instalação: **17,178 s** para `py` e **5,780 s** para `web`. Os tempos não equivalem ao tempo no GitHub Actions.

No PR, abra a execução do workflow CI na aba **Actions**, registre o link, a duração de ponta a ponta exibida e se os caches de uv e npm tiveram hit ou miss. Não some as durações de Python e Web: os jobs rodam em paralelo. A meta é **menos de 6 min** por PR. A primeira medição remota, o log com zero skips de banco e o link de uma execução vermelha no PR canário ficam pendentes até a publicação do run.
