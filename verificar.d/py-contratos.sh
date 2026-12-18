#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

snapshot=docs/api/openapi.json
python=.venv/bin/python
bin_venv=.venv/bin
if [[ -x .venv/Scripts/python.exe ]]; then
  python=.venv/Scripts/python.exe
  bin_venv=.venv/Scripts
fi
export PATH="$PWD/$bin_venv:$PATH"

preparar_ci() {
  if [[ ! -x $bin_venv/oasdiff ]]; then
    local arquivo=oasdiff_1.41.0_linux_amd64.tar.gz
    local sha=96365453163118e6503eb71742643d9ee67f91aedbaadd1a1ce9c6213e3b71c7
    curl --fail --silent --show-error --location --retry 3 \
      "https://github.com/oasdiff/oasdiff/releases/download/v1.41.0/$arquivo" \
      --output "$temporario/$arquivo"
    printf '%s  %s\n' "$sha" "$temporario/$arquivo" | sha256sum --check
    mkdir -p -- "$bin_venv"
    tar -xzf "$temporario/$arquivo" -C "$bin_venv" oasdiff
  fi
}

validar_local() {
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    preparar_ci
  fi
  if ! "$python" -c 'import jsonschema' 2>/dev/null; then
    printf 'Ambiente dos contratos incompleto. Rode: uv sync --frozen --python 3.12 --extra web --extra db --extra dev\n' >&2
    return 1
  fi
  "$python" scripts/gerar-openapi.py --check
  "$python" scripts/gerar-openapi.py --validar-fixtures
}

comparar_arquivos() {
  local base=$1 revisao=$2
  shift 2
  local -a politica=(--fail-on WARN)
  if [[ ${1-} == --aprovado ]]; then
    politica=()
    shift
    printf 'breaking-aprovado: quebras serão reportadas, mas não bloquearão.\n'
  fi
  if (( $# != 0 )); then
    printf 'Opção de comparação desconhecida: %s\n' "$1" >&2
    return 2
  fi
  if ! command -v oasdiff >/dev/null; then
    printf 'Instale oasdiff 1.41.0 conforme docs/engenharia/contratos.md.\n' >&2
    return 1
  fi
  printf '{}\n' > "$temporario/oasdiff.yaml"
  oasdiff breaking --config "$temporario/oasdiff.yaml" --allow-external-refs=false \
    --color never "${politica[@]}" -- "$base" "$revisao"
}

comparar_main() {
  local entrada
  git rev-parse --verify 'origin/main^{commit}' >/dev/null
  entrada=$(git ls-tree origin/main -- "$snapshot")
  if [[ -z $entrada ]]; then
    printf 'Bootstrap: origin/main ainda não tem %s; sem base para oasdiff.\n' "$snapshot"
    return 0
  fi
  git show "origin/main:$snapshot" > "$temporario/base.json"
  comparar_arquivos "$temporario/base.json" "$snapshot" "$@"
}

temporario=$(mktemp -d)
trap 'rm -rf -- "$temporario"' EXIT

case ${1-} in
  '')
    validar_local
    ;;
  comparar-main)
    shift
    comparar_main "$@"
    ;;
  comparar-arquivos)
    shift
    comparar_arquivos "$@"
    ;;
  *)
    printf 'Uso: %s [comparar-main [--aprovado] | comparar-arquivos BASE REVISÃO [--aprovado]]\n' "$0" >&2
    exit 2
    ;;
esac
