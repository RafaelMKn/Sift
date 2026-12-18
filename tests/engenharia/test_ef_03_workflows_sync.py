"""Provisionamento do ambiente Python antes dos checks no GitHub Actions."""

import re
from collections.abc import Iterator
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOWS = RAIZ / ".github/workflows"
FIXTURES = Path(__file__).with_name("fixtures") / "ef_03"

CHECK = re.compile(
    r"^\s*(?:(?:bash|sh)[ \t]+)?"
    r"(?:\./verificar\.sh[ \t]+py|(?:\./)?(?P<plugin>verificar\.d/[\w.-]+\.sh))"
    r"(?=$|[ \t;&|])",
    re.MULTILINE,
)
SYNC = re.compile(r"^\s*uv[ \t]+sync[ \t]+--frozen(?=$|[ \t;&|])", re.MULTILINE)


def exige_sync(comandos: str, raiz: Path) -> bool:
    # Exigir sync por prefixo py-* acusaria seguranca.yml: os scanners só usam o PATH.
    for chamada in CHECK.finditer(comandos):
        plugin = chamada["plugin"]
        if plugin is None or ".venv" in (raiz / plugin).read_text(encoding="utf-8"):
            return True
    return False


def passos_sem_sync(caminho: Path, raiz: Path) -> Iterator[str]:
    """Encontra invocações diretas sem um passo anterior de sync no mesmo job."""
    workflow = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    for job, definicao in workflow["jobs"].items():
        sincronizado = False
        for indice, passo in enumerate(definicao.get("steps", []), start=1):
            comandos = passo.get("run", "")
            if not sincronizado and exige_sync(comandos, raiz):
                yield f"{caminho.name}:{job}: {passo.get('name', indice)}"
            sincronizado |= bool(SYNC.search(comandos))


def test_issue_59_workflows_sincronizam_antes_dos_checks_python():
    sem_sync = [
        passo
        for workflow in sorted(WORKFLOWS.glob("*.yml"))
        for passo in passos_sem_sync(workflow, RAIZ)
    ]
    assert not sem_sync, (
        "Falta um passo anterior com `uv sync --frozen`:\n" + "\n".join(sem_sync)
    )


def test_check_de_sync_aceita_passo_anterior_e_rejeita_canario():
    assert list(passos_sem_sync(FIXTURES / "workflow-sync-ok.yml", FIXTURES)) == []
    assert list(passos_sem_sync(FIXTURES / "workflow-sync-canario.yml", FIXTURES)) == [
        "workflow-sync-canario.yml:sem-sync: Plugin Python sem sync",
        "workflow-sync-canario.yml:fora-de-ordem: Grupo Python antes do sync",
    ]


def test_check_de_sync_aceita_plugin_que_usa_so_o_path():
    workflow = FIXTURES / "workflow-sync-plugin-path.yml"
    assert list(passos_sem_sync(workflow, FIXTURES)) == []
