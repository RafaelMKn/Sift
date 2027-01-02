"""Tabela PASSOU ou FALHOU por passo, a partir de PASSOS = toJSON(steps)."""

import json
import os
import sys
from pathlib import Path

NOMES = json.loads(Path(__file__).with_name("nomes.json").read_text(encoding="utf-8"))
RESULTADOS = {"success": "PASSOU", "failure": "FALHOU"}

sys.stdout.reconfigure(encoding="utf-8")
passos = json.loads(os.environ["PASSOS"])
sistema = os.environ.get("SO", "windows")
linhas = [
    f"### {sistema}: commit {os.environ.get('SHA', '?')[:10]}",
    "",
    "| passo | o que é | resultado |",
    "|---|---|---|",
]
for ident, dados in passos.items():
    linhas.append(f"| {ident} | {NOMES.get(ident, ident)} | {RESULTADOS.get(dados['outcome'], 'não rodou')} |")

pasta = Path(os.environ.get("ENSAIO_TMP", "."))
for arquivo in ("notas.txt", "duracoes.txt"):
    if (pasta / arquivo).is_file():
        linhas.append("")
        linhas += [f"- {l}" for l in (pasta / arquivo).read_text(encoding="utf-8-sig").splitlines() if l.strip()]
texto = "\n".join(linhas) + "\n"

print(texto)
if resumo := os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(resumo, "a", encoding="utf-8") as f:
        f.write(texto)
