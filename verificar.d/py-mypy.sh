#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

.venv/bin/python scripts/checar-mypy-estritos.py
.venv/bin/mypy --config-file mypy.ini src/raio_x
