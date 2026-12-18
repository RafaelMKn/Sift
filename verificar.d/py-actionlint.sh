#!/usr/bin/env bash
set -euo pipefail

if command -v actionlint >/dev/null 2>&1; then
  exec actionlint
fi

if [[ ${GITHUB_ACTIONS:-} == true || ${CI:-} == true ]]; then
  printf 'actionlint obrigatório no GitHub Actions, mas ausente no PATH.\n' >&2
  exit 1
fi

printf 'PULADO: actionlint ausente\n' >&2


exit 77
