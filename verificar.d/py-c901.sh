#!/usr/bin/env bash
set -euo pipefail

python=.venv/bin/python
[[ -x $python ]] || python=.venv/Scripts/python.exe
export SIFT_QUALIDADE_PUBLICAR=1
exec "$python" scripts/catraca-c901.py --base-git "${SIFT_DIFF_BASE:-origin/main}"
