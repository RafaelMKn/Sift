#!/usr/bin/env bash
set -euo pipefail

python=.venv/bin/python
[[ -x $python ]] || python=.venv/Scripts/python.exe
base=${SIFT_DIFF_BASE:-origin/main}
base=$(git rev-parse --verify --end-of-options "$base^{commit}")
saida=saida/qualidade/python
mkdir -p "$saida"

# Processos do pytest (pytest-xdist). SIFT_PYTEST_PROCESSOS aceita um inteiro >= 1 ou "auto".
# 1 roda em série. Sem a variável: no CI (CI ou GITHUB_ACTIONS = true) usa os núcleos do runner;
# fora do CI usa no máximo 2, para não furar a fila de CPU da VPS.
processos=${SIFT_PYTEST_PROCESSOS-}
if [[ -z $processos ]]; then
  nucleos=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || printf '1')
  if [[ ${CI:-} == true || ${GITHUB_ACTIONS:-} == true ]]; then
    processos=$nucleos
  elif (( nucleos > 2 )); then
    processos=2
  else
    processos=$nucleos
  fi
fi
if [[ $processos != auto ]] && ! [[ $processos =~ ^[1-9][0-9]*$ ]]; then
  printf 'SIFT_PYTEST_PROCESSOS inválido: %q (use um inteiro >= 1 ou auto).\n' "$processos" >&2
  exit 2
fi
paralelo=()
if [[ $processos != 1 ]]; then
  # load distribui teste a teste: um módulo lento (staging) não prende um único processo.
  paralelo=(-n "$processos" --dist=load)
fi
printf 'pytest com %s processo(s).\n' "$processos" >&2

COVERAGE_FILE="$saida/.coverage" "$python" -m pytest -q --cov ${paralelo[@]+"${paralelo[@]}"} \
  --durations=15 --durations-min=2.0 \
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
