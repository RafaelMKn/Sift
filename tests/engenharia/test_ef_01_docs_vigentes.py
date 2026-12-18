import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/checar-docs-vigentes.sh"


def test_so_documentacao_vigente_com_tracker_legado_falha(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607 — comando de teste fixo, com argumentos da fixture.
    (tmp_path / "docs/arquivo").mkdir(parents=True)
    (tmp_path / "docs/arquivo/legado.md").write_text(
        "Issues em `.scratch/coleta/issues/`.\n", encoding="utf-8"
    )
    (tmp_path / "coleta.py").write_text(
        'if nome.endswith(".scratch/"): pass\n', encoding="utf-8"
    )
    vigente = tmp_path / "docs/tracker.md"
    vigente.write_text("# Backlog\nUse GitHub Issues.\n", encoding="utf-8")

    comando = ["bash", str(SCRIPT), str(tmp_path)]
    ok = subprocess.run(comando, capture_output=True, text=True, check=False)  # noqa: S603 — comando de teste fixo, com argumentos da fixture.
    assert ok.returncode == 0, ok.stderr

    vigente.write_text(
        "# Backlog\nPublique tickets em `.scratch/tickets/`.\n", encoding="utf-8"
    )
    canario = subprocess.run(comando, capture_output=True, text=True, check=False)  # noqa: S603 — comando de teste fixo, com argumentos da fixture.
    assert canario.returncode == 1
    assert (
        "docs/tracker.md:2:Publique tickets em `.scratch/tickets/`." in canario.stdout
    )
    assert "legado.md" not in canario.stdout
    assert "coleta.py" not in canario.stdout
