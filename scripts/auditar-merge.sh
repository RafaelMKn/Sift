#!/usr/bin/env bash
set -euo pipefail

diretorio_auditoria=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=scripts/mesclar-pr.sh
source "$diretorio_auditoria/mesclar-pr.sh"
gh=${GH:-gh}

registrar_incidente() {
  local sha=$1 motivo=$2 pr=${3-} link_pr='' corpo
  if [[ -n $pr ]]; then
    printf -v link_pr '\nPR de origem: https://github.com/%s/pull/%s\n' "$GH_REPO" "$pr"
  fi
  printf -v corpo 'Commit na main: https://github.com/%s/commit/%s\n%s\n%s' \
    "$GH_REPO" "$sha" "$link_pr" "$motivo"
  printf '%s\n' "$corpo" >&2
  "$gh" issue create --repo "$GH_REPO" --label merge-sem-gate \
    --title "merge-sem-gate: ${sha:0:12}" --body "$corpo" || return 2
  return 1
}

auditar_commit() {
  local sha=$1 assoc pr metadados merged_at motivo codigo
  assoc=$("$gh" api "repos/{owner}/{repo}/commits/$sha/pulls?per_page=100" --paginate --slurp) || return 2
  pr=$(jq -er --arg sha "$sha" '
    if type != "array" or any(.[]; type != "array") then error("associações inválidas")
    else [ .[][] | select(.merge_commit_sha == $sha and .base.ref == "main" and .merged_at != null) ]
         | if length == 0 then "" elif length == 1 then .[0].number
           else error("mais de um PR corresponde ao commit") end
    end
  ' <<< "$assoc") || return 2
  if [[ -z $pr ]]; then
    registrar_incidente "$sha" 'Nenhum PR mesclado na main corresponde ao SHA do commit.'
    return $?
  fi
  [[ $pr =~ ^[1-9][0-9]*$ ]] || return 2
  metadados=$("$gh" pr view "$pr" --json mergedAt,labels,changedFiles) || return 2
  merged_at=$(jq -er '.mergedAt | select(type == "string") | select(fromdateiso8601 > 0)' <<< "$metadados") || return 2

  # O primeiro desvio confirmado já basta para abrir a issue.
  if motivo=$(checar_checks_pr "$pr" "$merged_at" 2>&1) && \
     motivo=$(checar_caminhos_sensiveis "$pr" "$metadados" 2>&1); then
    printf 'OK %s via PR #%s\n' "$sha" "$pr"
  else
    codigo=$?
    if (( codigo != 1 )); then
      printf 'Auditoria inconclusiva para %s (PR #%s): %s\n' "$sha" "$pr" "$motivo" >&2
      return 2
    fi
    registrar_incidente "$sha" "$motivo" "$pr"
  fi
}

if [[ $# != 2 || ! $1 =~ ^[0-9a-f]{40}$ || ! $2 =~ ^[0-9a-f]{40}$ ]]; then
  printf 'Uso: %s <SHA antes do push> <SHA depois do push>\n' "$0" >&2
  exit 2
fi
if [[ -z ${GH_REPO:-} ]]; then
  GH_REPO=$("$gh" repo view --json nameWithOwner --jq .nameWithOwner) || exit 2
fi
if [[ ! $GH_REPO =~ ^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$ ]]; then
  printf 'GH_REPO deve ser OWNER/REPO.\n' >&2
  exit 2
fi
export GH_REPO

intervalo="$1..$2"
if [[ $1 == 0000000000000000000000000000000000000000 ]]; then
  intervalo=$2
fi
commits=$(git rev-list --reverse "$intervalo" --) || exit 2
resultado=0
while IFS= read -r sha; do
  [[ -n $sha ]] || continue
  if auditar_commit "$sha"; then
    continue
  else
    codigo=$?
    if (( codigo > resultado )); then resultado=$codigo; fi
  fi
done <<< "$commits"
exit "$resultado"
