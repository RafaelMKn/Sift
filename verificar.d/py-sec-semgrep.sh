#!/usr/bin/env bash
set -euo pipefail

if ! command -v semgrep >/dev/null; then
  dica='semgrep ausente — instale a versão indicada em docs/engenharia/seguranca.md'
  if [[ ${CI:-} == true || ${GITHUB_ACTIONS:-} == true ]]; then
    printf 'ERRO: %s\n' "$dica" >&2
    exit 2
  fi
  printf 'PULADO: %s\n' "$dica" >&2
  exit 77
fi

cd -- "$(dirname -- "$0")/.."
configs=()
for regra in .semgrep/*.yml; do
  [[ -f $regra ]] && configs+=(-c "$regra")
done
if (( ${#configs[@]} == 0 )); then
  printf 'Nenhuma regra versionada em .semgrep/*.yml.\n' >&2
  exit 1
fi
if (( $# == 0 )); then
  if [[ ${CI:-} == true || ${GITHUB_ACTIONS:-} == true ]]; then
    configs+=(-c p/python -c p/secrets -c p/typescript -c p/react -c p/github-actions)
  fi
  set -- src web/src .github
  if [[ -d experiments ]]; then set -- "$@" experiments; fi
fi
# Não publique no Semgrep Cloud e não aceite supressões inline.
exec semgrep scan --error --disable-version-check --metrics=off --disable-nosem \
  "${configs[@]}" -- "$@"
