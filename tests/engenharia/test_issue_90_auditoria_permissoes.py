import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]


def test_auditoria_pode_ler_workflow_dos_checks_do_pr():
    script = (RAIZ / "scripts/mesclar-pr.sh").read_text(encoding="utf-8")
    listas_de_campos = re.findall(
        r"\bpr[ \t]+checks\b[^\n]*?--json(?:[ \t]+|=)['\"]?([\w,]+)",
        script,
    )
    if any("workflow" in campos.split(",") for campos in listas_de_campos):
        caminho = RAIZ / ".github/workflows/auditoria-main.yml"
        fluxo = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        permissoes = fluxo["jobs"]["auditar-push"].get("permissions", {})
        assert permissoes.get("actions") == "read", (
            "O job auditar-push precisa de actions: read para consultar o campo "
            "workflow de gh pr checks"
        )
