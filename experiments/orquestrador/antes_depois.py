"""Conta, em N repetições, as fases que caem em `BancoOcupado` com o `src/` que o PYTHONPATH der.

```bash
PYTHONPATH=<src do commit a comparar>:experiments python -m orquestrador.antes_depois
```

Uma fase é uma passada completa da prospecção sintética, com o orçamento sugerido. Uma fase
em que algum processo cai com `BancoOcupado` conta como queda; outro erro interrompe o
comando. As disputas perdidas (#424) só são contadas nas fases que terminaram.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from typing import Any

import raio_x
from orquestrador.bancada import OCUPADO, Fase, ProcessoFalhou, preparar, rodar


def contar_quedas(workers: int, repeticoes: int, semente: int) -> dict[str, Any]:
    quedas = disputas = 0
    cargas: list[float] = []
    for _ in range(repeticoes):
        with tempfile.TemporaryDirectory(prefix="sift-m51-") as pasta:
            fase = Fase(pasta, semente, 1, workers=workers)
            preparar(fase)
            cargas.append(round(os.getloadavg()[0], 2))
            try:
                resultados = rodar(fase)
            except ProcessoFalhou as erro:
                if OCUPADO not in erro.codigos:
                    raise
                quedas += 1
            else:
                disputas += sum(r["disputas_perdidas"] for r in resultados if r)
    return {
        "workers": workers,
        "repeticoes": repeticoes,
        "fases_com_banco_ocupado": quedas,
        "disputas_perdidas": disputas,
        "carga_min": min(cargas),
        "carga_max": max(cargas),
    }


def principal(argv: Sequence[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__)
    analisador.add_argument("--repeticoes", type=int, default=10)
    analisador.add_argument("--semente", type=int, default=51)
    args = analisador.parse_args(argv)
    if args.repeticoes < 1:
        analisador.error("--repeticoes começa em 1")
    sys.stdout.write(f"src: {os.path.dirname(raio_x.__file__)}\n")
    for workers in (2, 4):
        linha = contar_quedas(workers, args.repeticoes, args.semente)
        sys.stdout.write(json.dumps(linha, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
