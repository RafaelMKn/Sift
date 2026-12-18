#!/usr/bin/env bash
set -euo pipefail

python=.venv/bin/python
if [[ ! -x $python ]]; then python=.venv/Scripts/python.exe; fi
if [[ ! -x $python ]]; then python=python3; fi
base=${SIFT_DIFF_BASE:-origin/main}
status=0
SIFT_QUALIDADE_PUBLICAR=1 "$python" scripts/catraca-biome.py --base-git "$base" || status=$?
(cd web && npm test -- --coverage)
SIFT_QUALIDADE_PUBLICAR=1 "$python" scripts/catraca-metricas.py web saida/qualidade/web/coverage-summary.json \
  qualidade/web-cobertura-piso.txt --base-git "$base"
exit "$status"
