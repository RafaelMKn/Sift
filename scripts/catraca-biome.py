"""Compara as funções acima do limite cognitivo do Biome com a linha de base."""

import argparse
import json
import re
import subprocess
from collections import Counter
from pathlib import Path

from importlib import import_module

comum = import_module("catraca-comum")
REGRA = "complexity/noExcessiveCognitiveComplexity"
PADRAO = re.compile(r"Excessive complexity of (\d+) detected \(max: 15\)\.")


def diagnosticos(biome):
    analise = subprocess.run(  # noqa: S603 — Biome travado pelo lockfile do front.
        [
            str(biome),
            "lint",
            f"--only={REGRA}",
            "--diagnostic-level=info",
            "--reporter=json",
            "--max-diagnostics=none",
            "web",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if analise.returncode:
        raise ValueError(analise.stdout + analise.stderr)
    relatorio = json.loads(analise.stdout)
    if (
        relatorio["summary"]["diagnosticsNotPrinted"]
        or not relatorio["summary"]["unchanged"]
    ):
        raise ValueError("Biome não concluiu a análise do front.")
    for item in relatorio["diagnostics"]:
        pontos = PADRAO.fullmatch(item["message"])
        if item["category"] != f"lint/{REGRA}" or pontos is None:
            raise ValueError(f"Diagnóstico inesperado do Biome: {item['message']}")
        local = item["location"]
        arquivo = Path(local["path"])
        # A assinatura não depende do número da linha; callbacks têm o trecho da declaração.
        declaracao = (
            arquivo.read_text(encoding="utf-8")
            .splitlines()[local["start"]["line"] - 1]
            .strip()
        )
        yield f"{arquivo.as_posix()}:{declaracao}:{pontos[1]}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--biome", type=Path, default=Path("web/node_modules/.bin/biome")
    )
    parser.add_argument(
        "--baseline", type=Path, default=Path("qualidade/biome-linha-de-base.txt")
    )
    parser.add_argument("--base-git")
    args = parser.parse_args()
    atuais = Counter(diagnosticos(args.biome))
    return comum.conferir_excecoes(
        "Biome", "biome", 15, atuais, args.baseline, args.base_git
    )


if __name__ == "__main__":
    raise SystemExit(main())
