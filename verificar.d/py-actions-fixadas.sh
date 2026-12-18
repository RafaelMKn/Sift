#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

if [[ -x .venv/bin/python ]]; then
  python=.venv/bin/python
elif [[ -x .venv/Scripts/python.exe ]]; then
  python=.venv/Scripts/python.exe
else
  printf 'Rode uv sync com o extra dev antes de verificar as actions.\n' >&2
  exit 1
fi

exec "$python" - "${1:-.github/workflows}" <<'PY'
import re
import sys
from pathlib import Path

import yaml

workflows = Path(sys.argv[1])
arquivos = sorted((*workflows.glob("*.yml"), *workflows.glob("*.yaml")))
if not arquivos:
    sys.exit(f"{workflows}: nenhum workflow para verificar")

sha = re.compile(r"[^@\s]+@[0-9a-fA-F]{40}")
erros = []
for arquivo in arquivos:
    conteudo = yaml.safe_load(arquivo.read_text(encoding="utf-8"))
    for nome, job in conteudo["jobs"].items():
        # `uses` aparece em jobs reutilizáveis ou nos steps de um job.
        for bloco in (job, *job.get("steps", [])):
            if "uses" not in bloco:
                continue
            ref = bloco["uses"]
            if isinstance(ref, str) and (ref.startswith("./") or sha.fullmatch(ref)):
                continue
            erros.append(f"{arquivo} (job {nome}): {ref!r} exige SHA completo de 40 caracteres")
if erros:
    sys.exit("\n".join(erros))
PY
