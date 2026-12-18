#!/usr/bin/env bash
set -euo pipefail

if ! command -v gitleaks >/dev/null; then
  dica='gitleaks ausente — instale a versão indicada em docs/engenharia/seguranca.md'
  if [[ ${CI:-} == true || ${GITHUB_ACTIONS:-} == true ]]; then
    printf 'ERRO: %s\n' "$dica" >&2
    exit 2
  fi
  printf 'PULADO: %s\n' "$dica" >&2
  exit 77
fi

if [[ $(git rev-parse --is-shallow-repository) != false ]]; then
  printf 'gitleaks requer checkout com histórico completo.\n' >&2
  exit 2
fi
case $# in
  0) intervalo=HEAD ;;
  2)
    base=$(git rev-parse --verify --end-of-options "$1^{commit}")
    ponta=$(git rev-parse --verify --end-of-options "$2^{commit}")
    git merge-base --is-ancestor "$base" "$ponta"
    intervalo="$base..$ponta"
    ;;
  *) printf 'Uso: %s [base ponta]\n' "$0" >&2; exit 2 ;;
esac

raiz=$(git rev-parse --show-toplevel)
git_dir=$(git rev-parse --absolute-git-dir)
# Consulte o banco de objetos, não a árvore do PR (incluindo .gitleaksignore).
exec gitleaks git --no-banner --redact=100 --ignore-gitleaks-allow \
  --gitleaks-ignore-path /dev/null --config "${SIFT_GITLEAKS_CONFIG:-$raiz/.gitleaks.toml}" \
  --log-opts="--full-history --diff-merges=first-parent --text --no-textconv --no-ext-diff $intervalo --" \
  "$git_dir"
