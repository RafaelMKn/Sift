#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

exec .venv/bin/lint-imports --no-cache --no-logo .importlinter
