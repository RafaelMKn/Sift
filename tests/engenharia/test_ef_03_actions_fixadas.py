import subprocess
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "ef_03" / "actions"
CHECK = RAIZ / "verificar.d" / "py-actions-fixadas.sh"


@pytest.mark.parametrize(("nome", "codigo"), [("ok.yml", 0), ("tag-movel.yml", 1)])
def test_check_de_actions_exige_sha_completo(tmp_path, nome, codigo):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / nome).write_bytes((FIXTURES / nome).read_bytes())
    resultado = subprocess.run(  # noqa: S603 — comando de teste fixo, com argumentos da fixture.
        ["bash", str(CHECK), str(workflows)],  # noqa: S607 — comando de teste fixo, com argumentos da fixture.
        check=False,
        cwd=RAIZ,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert resultado.returncode == codigo, resultado.stderr
    if codigo:
        assert "tag-movel.yml" in resultado.stderr
        assert "actions/checkout@v4" in resultado.stderr
        assert "exemplo/ci/.github/workflows/reutilizavel.yml@main" in resultado.stderr


def test_workflows_do_repo_usam_apenas_referencias_fixadas():
    resultado = subprocess.run(  # noqa: S603 — comando de teste fixo, com argumentos da fixture.
        ["bash", str(CHECK)],  # noqa: S607 — comando de teste fixo, com argumentos da fixture.
        check=False,
        cwd=RAIZ,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert resultado.returncode == 0, resultado.stderr


def test_ci_nao_exclui_prs_por_caminho():
    ci = yaml.safe_load((RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    gatilho = ci[True]["pull_request"] or {}  # PyYAML interpreta `on` como True.
    assert not {"paths", "paths-ignore"}.intersection(gatilho)


@pytest.mark.parametrize("ref", ["abc1234", "main"])
def test_check_rejeita_sha_abreviado_e_branch(tmp_path, ref):
    workflow = tmp_path / "canario.yml"
    workflow.write_text(
        f"jobs:\n  build:\n    steps:\n      - uses: actions/checkout@{ref}\n",
        encoding="utf-8",
    )
    bash = "/bin/bash"
    resultado = subprocess.run(  # noqa: S603 — check fixo e fixture local.
        [bash, str(CHECK), str(tmp_path)],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert resultado.returncode == 1
    assert f"actions/checkout@{ref}" in resultado.stderr
    assert "SHA completo de 40 caracteres" in resultado.stderr
