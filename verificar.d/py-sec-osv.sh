#!/usr/bin/env bash
set -euo pipefail

if ! command -v osv-scanner >/dev/null; then
  dica='osv-scanner ausente — instale a versão indicada em docs/engenharia/seguranca.md'
  if [[ ${CI:-} == true || ${GITHUB_ACTIONS:-} == true ]]; then
    printf 'ERRO: %s\n' "$dica" >&2
    exit 2
  fi
  printf 'PULADO: %s\n' "$dica" >&2
  exit 77
fi

cd -- "$(dirname -- "$0")/.."
if (( $# == 0 )); then
  set -- uv.lock web/package-lock.json
fi
entrada=()
for lockfile do
  if [[ ! -s $lockfile ]]; then
    printf 'Lockfile ausente ou vazio: %s\n' "$lockfile" >&2
    exit 2
  fi
  entrada+=(--lockfile "$lockfile")
done
# Consulte somente os lockfiles, sem resolver manifestos nem carregar exceções do checkout.
exec osv-scanner scan source --no-resolve --data-source native --config /dev/null "${entrada[@]}"
