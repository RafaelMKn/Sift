#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

# No CI a base é explícita (SHA base do PR ou `before` do push). Vazia, a comparação
# cairia em origin/main e poderia aprovar sem comparar com a base certa: falha fechada.
# O fallback para origin/main vale só para uso local.
if [[ -z ${SIFT_DIFF_BASE:-} && ( -n ${CI:-} || -n ${GITHUB_ACTIONS:-} ) ]]; then
    echo "FALHA: SIFT_DIFF_BASE vazio no CI; a base do diff precisa ser explícita." >&2
    exit 1
fi

python=.venv/bin/python
[[ -x $python ]] || python=.venv/Scripts/python.exe
exec "$python" scripts/checar-migracoes-imutaveis.py --base-git "${SIFT_DIFF_BASE:-origin/main}"
