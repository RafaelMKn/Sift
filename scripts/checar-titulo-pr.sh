#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

if [[ $# != 1 ]]; then
  printf 'Uso: %s <título do PR>\n' "$0" >&2
  exit 2
fi

padrao='^[a-z][a-z0-9-]*(\([a-zA-Z0-9_./-]+\))?!?: [^[:space:]].*$'
if [[ $1 == *$'\n'* || $1 == *$'\r'* || ! $1 =~ $padrao ]]; then
  printf 'O título do PR deve seguir Conventional Commits (ex.: fix(coleta): corrige origem).\n' >&2
  exit 1
fi
