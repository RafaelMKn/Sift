#!/usr/bin/env python3
"""Valida as referências de check ou o marcador manual dos itens da DoD."""

import argparse
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ITEM = re.compile(r"\s*(?:[-+*]|\d+[.)])\s+\[[ xX]\](?:\s+(.*))?\s*")
CHECK = re.compile(r".+ — check: \[[^\[\]]+\]\(([^\s()#:]+)\)")
MANUAL = re.compile(r".+ — manual")


def erro_do_item(texto: str, documento: Path) -> str | None:
    if MANUAL.fullmatch(texto):
        return None
    check = CHECK.fullmatch(texto)
    if not check:
        return "informe um check ou o marcador manual"
    caminho = Path(check[1])
    if caminho.is_absolute():
        return f"use um caminho relativo: {caminho}"
    destino = (documento.parent / caminho).resolve()
    if not destino.is_relative_to(RAIZ) or not destino.is_file():
        return f"arquivo inexistente no repositório: {caminho}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "documento",
        nargs="?",
        type=Path,
        default=RAIZ / "docs/engenharia/definition-of-done.md",
    )
    documento = parser.parse_args().documento.resolve()
    itens = 0
    erros = []
    for numero, linha in enumerate(
        documento.read_text(encoding="utf-8").splitlines(), 1
    ):
        if item := ITEM.fullmatch(linha):
            itens += 1
            if erro := erro_do_item((item[1] or "").strip(), documento):
                erros.append(f"{documento}:{numero}: {erro}")
    if not itens:
        erros.append(f"{documento}: nenhum item de checklist encontrado")
    if erros:
        print("\n".join(erros), file=sys.stderr)
        return 1
    print(f"DoD: {itens} itens com check ou marcador manual")
    return 0


if __name__ == "__main__":
    sys.exit(main())
