#!/usr/bin/env bash
set -euo pipefail

diretorio_merge=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=scripts/checar-caminhos-sensiveis.sh
source "$diretorio_merge/checar-caminhos-sensiveis.sh"

# Retornos: 0 conforme, 1 viola a regra, 2 não foi possível verificar.
checar_checks_pr() {
  local pr=$1 ate=${2-} gh=${GH:-gh} checks problemas
  local obrigatorios="$diretorio_merge/../qualidade/checks-obrigatorios.txt"
  # Em modo JSON, gh pode retornar 0 mesmo com checks vermelhos ou pendentes.
  if ! checks=$(LC_ALL=C "$gh" pr checks "$pr" --json name,workflow,bucket,completedAt 2>&1); then
    if [[ $checks == 'no checks reported on the '* ]]; then
      printf 'PR #%s ainda não tem checks publicados.\n' "$pr" >&2
      return 1
    fi
    printf 'Não foi possível consultar os checks do PR #%s: %s\n' "$pr" "$checks" >&2
    return 2
  fi
  problemas=$(jq -ec --arg ate "$ate" --rawfile obrigatorios "$obrigatorios" '
    ($obrigatorios | split("\n") | map(select(length > 0 and (startswith("#") | not)))) as $regras
    | if ($regras | length) == 0 then error("lista de checks obrigatórios vazia") else . end
    | . as $checks
    | if type != "array" or any(.[]; (.name | type != "string") or (.bucket | type != "string"))
    then error("checks inválidos")
    else [ .[] | select((.bucket != "pass" and .bucket != "skipping")
                       or ($ate != "" and (.bucket == "pass" or .bucket == "skipping")
                           and ((.completedAt | fromdateiso8601) <= 0
                                or (.completedAt | fromdateiso8601) > ($ate | fromdateiso8601))))
                | {name, bucket, completedAt} ] as $problemas
         | $problemas + [ $regras[] as $regra
           | select(all($checks[]; ((.workflow // "") + " / " + .name != $regra) or .bucket != "pass"))
           | "check obrigatório ausente ou sem sucesso: \($regra)" ]
    end
  ' <<< "$checks") || return 2
  if [[ $problemas != '[]' ]]; then
    printf 'PR #%s tem checks sem sucesso: %s\n' "$pr" "$problemas" >&2
    return 1
  fi
}

mesclar_pr() {
  if [[ $# != 1 || ! $1 =~ ^[1-9][0-9]*$ ]]; then
    printf 'Uso: %s <número do PR>\n' "$0" >&2
    return 2
  fi
  local pr=$1 gh=${GH:-gh} metadados titulo head
  metadados=$("$gh" pr view "$pr" --json state,isDraft,baseRefName,headRefOid,title,labels,changedFiles) || return 2
  if ! jq -e '.state == "OPEN" and .isDraft == false and .baseRefName == "main"' \
    <<< "$metadados" >/dev/null; then
    printf 'PR #%s precisa estar aberto, pronto para revisão e destinado à main.\n' "$pr" >&2
    return 1
  fi
  titulo=$(jq -er '.title | select(type == "string")' <<< "$metadados") || return 2
  head=$(jq -er '.headRefOid | select(test("^[0-9a-f]{40}$"))' <<< "$metadados") || return 2
  "$diretorio_merge/checar-titulo-pr.sh" "$titulo" || return $?
  checar_caminhos_sensiveis "$pr" "$metadados" || return $?
  checar_checks_pr "$pr" || return $?
  "$gh" pr merge "$pr" --squash --delete-branch --match-head-commit "$head" --subject "$titulo"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  mesclar_pr "$@"
fi
