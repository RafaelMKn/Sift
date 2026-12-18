#!/usr/bin/env bash
set -euo pipefail

if [[ -x .venv/bin/python ]]; then
  python=.venv/bin/python
elif [[ -x .venv/Scripts/python.exe ]]; then
  python=.venv/Scripts/python.exe
fi

if [[ -z ${python:-} ]] || ! "$python" -c 'import bs4, playwright.sync_api, pytest_socket, raio_x, uvicorn' 2>/dev/null; then
  printf 'Ambiente E2E incompleto. Rode: uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra crawl\n' >&2
  exit 1
fi

if [[ ! -d web/node_modules ]]; then
  printf 'Dependências web ausentes. Rode: cd web && npm ci --no-audit --no-fund\n' >&2
  exit 1
fi

npm --prefix web run build
exec "$python" -m pytest -q -m e2e --allow-hosts=127.0.0.1,localhost tests/e2e
