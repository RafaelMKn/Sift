#!/usr/bin/env bash
set -euo pipefail

python=.venv/bin/python
[[ -x $python ]] || python=.venv/Scripts/python.exe
base=${SIFT_DIFF_BASE:-origin/main}
base=$(git rev-parse --verify --end-of-options "$base^{commit}")
saida=saida/qualidade/python
mkdir -p "$saida"

COVERAGE_FILE="$saida/.coverage" "$python" -m pytest -q --cov \
  --cov-report=xml:"$saida/cobertura.xml" --cov-report=json:"$saida/cobertura.json"

status=0
SIFT_QUALIDADE_PUBLICAR=1 "$python" scripts/catraca-metricas.py python "$saida/cobertura.json" qualidade/cobertura-piso.txt \
  --base-git "$base" || status=$?
diff_status=0
rm -f -- "$saida/diff.json"
"$python" -m diff_cover.diff_cover_tool "$saida/cobertura.xml" \
  --compare-branch="$base" --ignore-whitespace --include-untracked --fail-under=80 \
  --total-percent-float --format "json:$saida/diff.json" || diff_status=$?
if [[ -f $saida/diff.json ]]; then
  SIFT_QUALIDADE_PUBLICAR=1 "$python" scripts/catraca-metricas.py diff "$saida/diff.json" || diff_status=$?
elif (( ! diff_status )); then
  printf 'diff-cover não gerou o relatório JSON.\n' >&2
  diff_status=1
fi
if (( status )); then exit "$status"; fi
exit "$diff_status"
