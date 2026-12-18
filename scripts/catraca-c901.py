"""Reprova complexidade C901 não registrada (mesmo em código com noqa)."""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from importlib import import_module
from pathlib import Path

BASELINE = Path("qualidade/c901-linha-de-base.txt")
comum = import_module("catraca-comum")
PADRAO = re.compile(r"`([^`]+)` is too complex \((\d+) > 10\)")


def diagnosticos(caminhos):
    ruff = subprocess.run(  # noqa: S603 — Ruff do ambiente travado, sem shell.
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--select=C901",
            "--ignore-noqa",
            "--output-format=json",
            "--",
            *caminhos,
        ],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if ruff.returncode not in (0, 1):
        raise ValueError(f"Ruff não concluiu a análise (exit {ruff.returncode}).")
    for item in json.loads(ruff.stdout):
        resultado = PADRAO.fullmatch(item["message"])
        if item["code"] != "C901" or resultado is None:
            raise ValueError(f"Diagnóstico inesperado do Ruff: {item['message']}")
        funcao, pontos = resultado.groups()
        yield f"{os.path.relpath(item['filename'])}:{funcao}:{pontos}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=BASELINE)
    parser.add_argument("--base-git")
    parser.add_argument("caminhos", nargs="*", default=["."])
    args = parser.parse_args()
    atuais = Counter(diagnosticos(args.caminhos))
    return comum.conferir_excecoes(
        "C901", "c901", 10, atuais, args.baseline, args.base_git
    )


if __name__ == "__main__":
    raise SystemExit(main())
