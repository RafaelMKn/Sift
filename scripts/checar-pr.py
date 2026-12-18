#!/usr/bin/env python3
"""Valida o PR por arquivo JSON ou por consulta somente leitura ao GitHub."""

import argparse
import json
import os
import re
import subprocess  # noqa: S404 — executa gh sem shell.
import sys
import unicodedata
from pathlib import Path
from typing import Any

# O gate só reconhece os campos do template, não exemplos em comentários ou blocos de código.
BLOCOS_IGNORADOS = re.compile(
    r"^ {0,3}((`|~)\2{2,})[^\n]*\n.*?(?:^ {0,3}\1\2*[ \t]*(?=\n|\Z)|\Z)|<!--.*?(?:-->|\Z)",
    re.MULTILINE | re.DOTALL,
)
BRANCH_DA_ISSUE = re.compile(
    r"(?:doit/sift-issue-([1-9][0-9]*)(?:[^0-9\s]\S*)?|[A-Za-z][A-Za-z0-9_-]*/([1-9][0-9]*)-[A-Za-z0-9][A-Za-z0-9_-]*)"
)


class GateError(ValueError):
    """O PR não atende ao gate ou a consulta não pôde ser validada."""


def consultar_gh(*args: str) -> Any:
    executavel = os.environ.get("GH", "gh")
    try:
        resposta = subprocess.run(  # noqa: S603 — executável configurado localmente, argumentos sem shell.
            [executavel, *args], capture_output=True, text=True, timeout=30, check=True
        )
        return json.loads(resposta.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as erro:
        raise GateError(f"não foi possível consultar gh {' '.join(args)}.") from erro


def validar_evidencia(corpo: str) -> None:
    secao = re.search(
        r"^## Evidência[ \t]*\n(.*?)(?=^ {0,3}#{1,6}[ \t]|\Z)",
        corpo,
        re.MULTILINE | re.DOTALL,
    )
    if secao is None or not all(
        re.search(rf"^{campo}:[ \t]*\S", secao[1], re.MULTILINE)
        for campo in ("Comando", "Resultado")
    ):
        raise GateError("preencha `Comando:` e `Resultado:` na seção `## Evidência`.")


def normalizar_identidade(nome: str) -> str:
    return " ".join(
        unicodedata.normalize("NFKC", nome).casefold().split()
    ).removeprefix("@")


def validar_revisao(corpo: str, autor_github: Any) -> None:
    login = autor_github.get("login") if isinstance(autor_github, dict) else None
    if not isinstance(login, str) or not normalizar_identidade(login):
        raise GateError("JSON do PR sem o login do autor no GitHub.")

    autores = re.findall(r"^Autor:(.*)$", corpo, re.MULTILINE)
    if len(autores) != 1 or not normalizar_identidade(autores[0]):
        raise GateError("declare uma única linha `Autor: <modelo/pessoa>`.")

    revisoes = re.findall(r"^Revisão independente:(.*)$", corpo, re.MULTILINE)
    if len(revisoes) != 1:
        raise GateError(
            "registre uma única linha `Revisão independente: <modelo/pessoa> — <veredito>`."
        )
    nome, _, veredito = revisoes[0].partition(" — ")
    revisor = normalizar_identidade(nome)
    if not revisor or not veredito.strip():
        raise GateError(
            "preencha `Revisão independente: <modelo/pessoa> — <veredito>`."
        )
    if revisor in {normalizar_identidade(autores[0]), normalizar_identidade(login)}:
        raise GateError(
            "a revisão deve ser feita por modelo/pessoa diferente do autor."
        )


def validar_pr(pr: Any) -> str | None:
    if not isinstance(pr, dict) or not isinstance(pr.get("body"), str):
        raise GateError("JSON do PR sem corpo válido.")
    autor = pr.get("author")
    branch_dependabot = pr.get("headRefName")
    if (
        isinstance(autor, dict)
        and autor.get("is_bot") is True
        and autor.get("login") == "app/dependabot"
        and isinstance(branch_dependabot, str)
        and branch_dependabot.startswith("dependabot/")
    ):
        return None
    corpo = BLOCOS_IGNORADOS.sub("\n", pr["body"].replace("\r\n", "\n"))
    fechamentos = re.findall(r"^Closes[ \t]+#([1-9][0-9]*)[ \t]*$", corpo, re.MULTILINE)
    if not fechamentos:
        raise GateError("informe `Closes #N` em uma linha própria.")
    branch = pr.get("headRefName")
    match = BRANCH_DA_ISSUE.fullmatch(branch) if isinstance(branch, str) else None
    if match is None:
        raise GateError("use uma branch `doit/sift-issue-N*` ou `<tipo>/N-<slug>`.")
    numero = match[1] or match[2]
    if numero not in fechamentos:
        raise GateError("o número da branch deve corresponder à issue em `Closes #N`.")
    issue = consultar_gh("issue", "view", numero, "--json", "state")
    if not isinstance(issue, dict) or issue.get("state") != "OPEN":
        raise GateError(f"a issue #{numero} precisa estar aberta.")
    validar_evidencia(corpo)
    validar_revisao(corpo, pr.get("author"))
    return numero


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    entrada = parser.add_mutually_exclusive_group(required=True)
    entrada.add_argument(
        "--json",
        type=Path,
        metavar="ARQUIVO",
        help="JSON com body, headRefName e author",
    )
    entrada.add_argument(
        "pr", nargs="?", metavar="N", help="número do PR para consultar via gh"
    )
    args = parser.parse_args()
    try:
        if args.pr is not None:
            if not re.fullmatch(r"[1-9][0-9]*", args.pr):
                parser.error("o número do PR deve ser um inteiro positivo")
            pr = consultar_gh(
                "pr", "view", args.pr, "--json", "body,headRefName,author"
            )
        else:
            pr = json.loads(args.json.read_text(encoding="utf-8"))
        numero = validar_pr(pr)
    except (OSError, ValueError) as erro:
        print(f"Gate de PR: {erro}", file=sys.stderr)
        return 1
    if numero is None:
        print("Gate de PR: PR do Dependabot isento de issue, evidência e revisão.")
    else:
        print(f"Gate de PR: issue #{numero} validada.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
