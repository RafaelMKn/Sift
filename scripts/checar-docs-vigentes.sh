#!/usr/bin/env bash
set -euo pipefail

if (( $# > 1 )); then
    printf 'Uso: %s [raiz-do-repositório]\n' "$0" >&2
    exit 2
fi
raiz=${1:-"$(dirname -- "${BASH_SOURCE[0]}")/.."}
raiz=$(git -C "$raiz" rev-parse --show-toplevel)

achados=$(git -C "$raiz" grep --no-color --untracked -nIiF -e '.scratch/' -- \
    ':(icase)*.md' ':(icase)*.rst' ':(icase)*.adoc' \
    ':(exclude,top)docs/arquivo/**') || {
    codigo=$?
    # git grep retorna 1 quando não encontra nada; demais erros não são sucesso.
    (( codigo == 1 )) && exit 0
    exit "$codigo"
}

# Registro factual do ADR fora do escopo do EF.01. Isenta só o texto histórico já existente.
adr=docs/adr/0003-banco-de-dados-postgres.md
historico='O `main` acrescentou o portfólio Appmax (`dados/portfolio-appmax.csv`), o spec de fit por produto (`.scratch/fit-por-produto/spec.md`), as regras determinísticas de pontuação v1.0.0 (`docs/agents/guardrails/regras_pontuacao.py`) e a validade como decisão binária (`.scratch/validade-da-empresa/spec.md`). Essas peças definem boa parte do que o banco precisa guardar.'
codigo=0
while IFS= read -r linha; do
    if [[ $linha == "$adr:"* && ${linha#*:*:} == "$historico" ]]; then
        continue
    fi
    printf '%s\n' "$linha"
    codigo=1
done <<< "$achados"
exit "$codigo"
