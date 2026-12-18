#!/usr/bin/env python3
"""Valida o campo Status no cabeçalho das decisões de arquitetura."""

import argparse
import re
import sys
from itertools import takewhile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
STATUS_VALIDOS = ("Proposta", "Aceita", "Substituída", "Adiada")
INICIO_CORPO = re.compile(r"\s*(?:#{2,}\s|`{3,}|~{3,})")
STATUS = re.compile(r" {0,3}Status:\s*(.*)")
# Estes ADRs anteriores ao template têm contexto no mesmo campo.
STATUS_LEGADO = {
    "0001-verificacao-de-evidencia-por-llm.md": "Aceita no núcleo de verificação (",
    "0002-pacote-raio-x.md": "Aceita.",
    "0003-banco-de-dados-postgres.md": "Adiada para a Fase 2 (",
    "0004-provedor-ia-hibrido-e-compliance-claude.md": "Aceita (implementação vinculada",
}


def status_valido(adr: Path) -> bool:
    cabecalho = takewhile(
        lambda linha: not INICIO_CORPO.match(linha),
        adr.read_text(encoding="utf-8").splitlines(),
    )
    valores = [
        campo[1].strip() for linha in cabecalho if (campo := STATUS.fullmatch(linha))
    ]
    if len(valores) != 1:
        return False
    legado = STATUS_LEGADO.get(adr.name)
    return valores[0] in STATUS_VALIDOS or (
        legado is not None and valores[0].startswith(legado)
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diretorio", nargs="?", type=Path, default=RAIZ / "docs/adr")
    diretorio = parser.parse_args().diretorio
    decisoes = sorted(
        adr
        for adr in diretorio.glob("*.md")
        if adr.name not in {"README.md", "template.md"}
    )
    if not decisoes:
        print(f"{diretorio}: nenhum ADR encontrado", file=sys.stderr)
        return 1
    invalidos = [adr for adr in decisoes if not status_valido(adr)]
    for adr in invalidos:
        print(
            f"{adr}: informe um único Status no cabeçalho: {' | '.join(STATUS_VALIDOS)}",
            file=sys.stderr,
        )
    if invalidos:
        return 1
    print(f"ADRs: {len(decisoes)} com Status válido")
    return 0


if __name__ == "__main__":
    sys.exit(main())
