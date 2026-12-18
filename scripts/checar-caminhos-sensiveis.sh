#!/usr/bin/env bash
set -euo pipefail

diretorio_caminhos=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

# Retornos: 0 conforme, 1 viola a regra, 2 não foi possível verificar.
checar_caminhos_sensiveis() {
  local pr=$1 metadados=$2 gh=${GH:-gh} arquivos sensiveis rotulado
  rotulado=$(jq -er '
    .labels | if type == "array" and all(.[]; (.name | type == "string"))
              then any(.[]; .name == "revisao-humana") | tostring
              else error("labels inválidos") end
  ' <<< "$metadados") || return 2
  [[ $rotulado != true ]] || return 0

  arquivos=$("$gh" api "repos/{owner}/{repo}/pulls/$pr/files?per_page=100" --paginate --slurp) || return 2
  if ! sensiveis=$(jq -ec --argjson pr "$metadados" \
    --rawfile lista "$diretorio_caminhos/../qualidade/caminhos-sensiveis.txt" '
      def sensivel($p; $regra):
        if ($regra | endswith("/") or endswith("*"))
        then $p | startswith($regra | rtrimstr("*"))
        else $p == $regra end;
      ($lista | split("\n") | map(select(length > 0 and (startswith("#") | not)))) as $regras
      | if type != "array" or any(.[]; type != "array") or ($regras | length) == 0
        then error("lista de arquivos ou regras inválida") else add end
      | if type != "array" or length != $pr.changedFiles
           or any(.[]; (.filename | type != "string") or ((.previous_filename // "") | type != "string"))
        then error("lista de arquivos incompleta ou inválida")
        else [ .[] | (.filename, .previous_filename // empty) as $p
               | select(any($regras[]; sensivel($p; .))) | $p ] | unique end
    ' <<< "$arquivos"); then
    printf 'Não foi possível verificar os caminhos do PR #%s.\n' "$pr" >&2
    return 2
  fi
  if [[ $sensiveis != '[]' ]]; then
    printf 'PR #%s exige o label revisao-humana. Caminhos sensíveis: %s\n' "$pr" "$sensiveis" >&2
    return 1
  fi
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  if [[ $# != 1 || ! $1 =~ ^[1-9][0-9]*$ ]]; then
    printf 'Uso: %s <número do PR>\n' "$0" >&2
    exit 2
  fi
  metadados=$("${GH:-gh}" pr view "$1" --json labels,changedFiles) || exit 2
  checar_caminhos_sensiveis "$1" "$metadados"
fi
