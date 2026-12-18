#!/usr/bin/env bash
set -euo pipefail

case $#:${1-} in
    0:|1:--dry-run|1:--aplicar) modo=${1:---dry-run} ;;
    *) printf 'Uso: %s [--dry-run | --aplicar]\n' "$0" >&2; exit 2 ;;
esac

atual=$(git rev-parse --show-toplevel)
base=$(git rev-parse --verify 'refs/remotes/origin/main^{commit}')

processar() {
    local ref=$1 caminho=$2 branch=${1#refs/heads/} ponta entrada item codigo=0
    local -a regeneraveis=()
    [[ $ref == refs/heads/doit/* && $caminho != "$atual" ]] || return 0

    # Confirma a branch no próprio worktree, sem depender só da listagem.
    [[ $(git -C "$caminho" symbolic-ref --quiet HEAD) == "$ref" ]] || return 0
    ponta=$(git -C "$caminho" rev-parse --verify HEAD)
    git merge-base --is-ancestor "$ponta" "$base" || codigo=$?
    (( codigo == 1 )) && return 0
    (( codigo == 0 )) || return "$codigo"

    # NUL preserva espaços, aspas e quebras de linha; o marcador vazio atesta
    # que o git status terminou com sucesso (substituição de processo).
    local status_ok=0
    while IFS= read -r -d '' entrada; do
        if [[ -z $entrada ]]; then status_ok=1; break; fi
        [[ $entrada == '!! '* ]] || return 0
        item=${entrada:3}
        case $item in
            .venv/|node_modules/|*/node_modules/|web/dist/|__pycache__/|*/__pycache__/|.pytest_cache/|*/.pytest_cache/|*.egg-info/|*.tsbuildinfo|.coverage*) ;;
            *) return 0 ;;
        esac
        # Protege caminhos rastreados mesmo que regras de ignore coincidam.
        [[ -z $(git --literal-pathspecs -C "$caminho" ls-files -- "${item%/}") ]] || return 0
        regeneraveis+=("$item")
    done < <(git --no-optional-locks -C "$caminho" status --porcelain=v1 -z \
        --untracked-files=all --ignored=matching --ignore-submodules=none && printf '\0')
    (( status_ok )) || return 1
    if [[ $modo == --dry-run ]]; then
        printf '[dry-run] remover %s (%s)\n' "$caminho" "$branch"
        return 0
    fi

    # branch --delete usa o upstream (ou o HEAD local). Mapeia a primeira
    # ref de merge para origin/main só nesta invocação, sem escrever config.
    local merges merge_ref upstream
    local -a exclusao=(git -c advice.forceDeleteBranch=false
        -c "branch.$branch.remote=sift-limpeza-local"
        -c remote.sift-limpeza-local.url=.)
    if merges=$(git config --get-all "branch.$branch.merge"); then
        merge_ref=${merges%%$'\n'*}
    else
        codigo=$?
        (( codigo == 1 )) || return "$codigo"
        merge_ref=refs/heads/main
        exclusao+=(-c "branch.$branch.merge=$merge_ref")
    fi
    exclusao+=(-c "remote.sift-limpeza-local.fetch=+$merge_ref:refs/remotes/origin/main")
    upstream=$("${exclusao[@]}" rev-parse --symbolic-full-name "$branch@{upstream}")
    if [[ $upstream != refs/remotes/origin/main ]]; then
        printf 'Não foi possível usar origin/main para excluir %s\n' "$branch" >&2
        return 1
    fi

    if ! git worktree remove -- "$caminho"; then
        (( ${#regeneraveis[@]} )) || return 1
        for item in "${regeneraveis[@]}"; do
            rm -rf -- "$caminho/${item%/}"
        done
        git worktree remove -- "$caminho"
    fi
    # Se a branch mudou durante a operação, mantém a ref e sinaliza a corrida.
    if [[ $(git rev-parse --verify "$ref") != "$ponta" ]]; then
        printf 'Branch alterada durante a limpeza: %s\n' "$branch" >&2
        return 1
    fi
    "${exclusao[@]}" branch --delete -- "$branch"
}

# O primeiro registro do Git é sempre o worktree principal (ou bare).
git worktree list --porcelain -z | (
    principal=1
    caminho= ref= protegido=0
    while IFS= read -r -d '' campo; do
        case $campo in
            'worktree '*) caminho=${campo#worktree } ;;
            'branch '*) ref=${campo#branch } ;;
            locked|locked\ *|prunable|prunable\ *) protegido=1 ;;
            '')
                if (( ! principal && ! protegido )); then
                    processar "$ref" "$caminho"
                fi
                principal=0
                caminho= ref= protegido=0
                ;;
        esac
    done
)
