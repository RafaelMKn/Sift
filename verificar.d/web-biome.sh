#!/usr/bin/env bash
set -euo pipefail

biome=web/node_modules/.bin/biome
if [[ ! -x $biome ]]; then
  printf 'Biome ausente. Rode: cd web && npm ci --no-audit --no-fund\n' >&2
  exit 1
fi

# Lint, formatação e imports de todo o escopo do biome.json; avisos também reprovam.
"$biome" ci --error-on-warnings --colors=off
# Canários do contrato do Biome (Node nativo, não depende de venv nem de uv).
node --test tests/engenharia/test_ef_04_biome.mjs
