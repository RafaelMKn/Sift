#!/usr/bin/env bash
set -euo pipefail

if [[ -x .venv/bin/python ]]; then
  python=.venv/bin/python
elif [[ -x .venv/Scripts/python.exe ]]; then
  python=.venv/Scripts/python.exe
fi

if [[ -z ${python:-} ]] || ! "$python" -m ruff --version >/dev/null 2>&1; then
  printf 'Ruff ausente. Rode: uv sync --frozen --python 3.12 --extra web --extra db --extra dev\n' >&2
  exit 1
fi

# EF.11 instala a catraca nominal de C901 sobre qualidade/c901-linha-de-base.txt.
"$python" -m ruff check
exec "$python" -m ruff format --check
