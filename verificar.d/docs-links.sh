#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

provisionar_ci() (
  local arquivo=lychee-x86_64-unknown-linux-gnu.tar.gz
  local sha=1f4e0ef7f6554a6ed33dd7ac144fb2e1bbed98598e7af973042fc5cd43951c9a
  temporario=$(mktemp -d "$PWD/.venv/lychee.XXXXXX")
  trap 'rm -rf -- "$temporario"' EXIT
  curl --fail --silent --show-error --location --retry 3 --max-time 60 \
    "https://github.com/lycheeverse/lychee/releases/download/lychee-v0.24.2/$arquivo" \
    --output "$temporario/$arquivo"
  printf '%s  %s\n' "$sha" "$temporario/$arquivo" | sha256sum --check --strict
  tar -xzf "$temporario/$arquivo" -C "$temporario" --strip-components=1 "${arquivo%.tar.gz}/lychee"
  install -m 755 "$temporario/lychee" .venv/bin/lychee
)

lychee=lychee
if [[ -x .venv/bin/lychee ]]; then
  lychee=.venv/bin/lychee
elif ! command -v lychee >/dev/null; then
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    provisionar_ci
    lychee=.venv/bin/lychee
  elif [[ ${CI:-} == true ]]; then
    printf 'lychee ausente no CI; instale a versão 0.24.2 (CONTRIBUTING.md).\n' >&2
    exit 1
  else
    printf 'PULADO: lychee ausente no PATH; veja CONTRIBUTING.md.\n' >&2
    exit 77
  fi
fi

if (( $# == 0 )); then
  set -- '*.md' .github/pull_request_template.md 'docs/**/*.md'
fi
exec "$lychee" --config lychee.toml --offline -- "$@"
