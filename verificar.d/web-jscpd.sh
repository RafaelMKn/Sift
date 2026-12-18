#!/usr/bin/env bash
set -euo pipefail

alvo=${1:-web/src}
saida=${2:-saida/qualidade/jscpd}
status=0
rm -f -- "$saida/jscpd-report.json"
web/node_modules/.bin/jscpd --config .jscpd.json --no-colors --fail-on-empty --output "$saida" -- "$alvo" || status=$?
if [[ $# == 0 && -f $saida/jscpd-report.json ]]; then
  python=.venv/bin/python
  if [[ ! -x $python ]]; then python=.venv/Scripts/python.exe; fi
  if [[ ! -x $python ]]; then python=python3; fi
  SIFT_QUALIDADE_PUBLICAR=1 "$python" scripts/catraca-metricas.py jscpd "$saida/jscpd-report.json" .jscpd.json \
    --base-git "${SIFT_DIFF_BASE:-origin/main}"
elif [[ $# == 0 && $status == 0 ]]; then
  printf 'jscpd não gerou o relatório JSON.\n' >&2
  exit 1
fi
exit "$status"
