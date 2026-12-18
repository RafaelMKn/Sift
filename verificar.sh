#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [ -f .githooks/pre-push ] && git rev-parse --is-inside-work-tree >/dev/null 2>&1 &&
   [ "$(git config --get core.hooksPath)" != .githooks ]; then
  git config core.hooksPath .githooks
fi

grupo=${1-tudo}
if (( $# > 1 )) || [[ $grupo != py && $grupo != web && $grupo != docs && $grupo != e2e && $grupo != tudo ]]; then
  printf 'Uso: ./verificar.sh [py|web|docs|e2e|tudo]\n' >&2
  exit 2
fi

diretorio=${VERIFICAR_D:-verificar.d}
logs=$(mktemp -d)
trap 'rm -rf -- "$logs"' EXIT
shopt -s nullglob
ok=0 pulados=0

executar_grupo() {
  local grupo=$1 plugin nome inicio codigo motivo
  local LC_ALL=C
  set -- "$diretorio"/"$grupo"-*.sh
  if (( $# == 0 )); then
    printf 'Nenhum plugin %s-*.sh em %s\n' "$grupo" "$diretorio" >&2
    return 1
  fi
  for plugin in "$@"; do
    nome=${plugin##*/}
    inicio=$SECONDS
    if bash -- "$plugin" >"$logs/saida" 2>"$logs/erro"; then
      ok=$((ok + 1))
      printf 'OK %s (%ds)\n' "${nome%.sh}" "$((SECONDS - inicio))"
    else
      codigo=$?
      if (( codigo == 77 )); then
        IFS= read -r motivo < "$logs/erro" || true
        motivo=${motivo#PULADO: }
        printf 'PULADO %s (%s)\n' "${nome%.sh}" "${motivo:-sem motivo informado}"
        pulados=$((pulados + 1))
        continue
      fi
      printf 'FALHA %s (%ds), exit %d\n' "${nome%.sh}" "$((SECONDS - inicio))" "$codigo"
      cat -- "$logs/saida" "$logs/erro" >&2
      return "$codigo"
    fi
  done
}

case "$grupo" in
  py|web|docs|e2e) executar_grupo "$grupo" ;;
  tudo) executar_grupo py; executar_grupo web; executar_grupo docs ;;
esac

printf '%d OK, %d PULADO\n' "$ok" "$pulados"
