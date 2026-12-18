import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
GIT = shutil.which("git") or "git"


def git(cwd, *args, check=True):
    return subprocess.run(  # noqa: S603 — Git opera apenas nos repositórios temporários da fixture.
        [GIT, *args], cwd=cwd, capture_output=True, text=True, check=check, timeout=10
    )


@pytest.mark.parametrize("vinculado", [False, True], ids=["clone", "worktree"])
def test_hook_bloqueia_ref_remota_main_e_aceita_outra_branch(tmp_path, vinculado):
    repo = tmp_path / "repo"
    remoto = tmp_path / "remoto.git"
    git(tmp_path, "init", "-qb", "main", str(repo))
    git(tmp_path, "init", "-q", "--bare", str(remoto))
    shutil.copytree(RAIZ / ".githooks", repo / ".githooks")
    git(repo, "config", "core.hooksPath", ".githooks")
    git(repo, "add", ".githooks/pre-push")
    git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=ef06@example.invalid",
        "commit",
        "-qm",
        "base",
    )
    git(repo, "remote", "add", "origin", str(remoto))

    origem = repo
    if vinculado:
        origem = tmp_path / "worktree novo"
        git(repo, "worktree", "add", "-qb", "feature", str(origem))

    aceito = git(origem, "push", "origin", "HEAD:refs/heads/feature", check=False)
    assert aceito.returncode == 0, aceito.stderr
    assert (
        git(remoto, "rev-parse", "refs/heads/feature").stdout
        == git(origem, "rev-parse", "HEAD").stdout
    )

    recusado = git(origem, "push", "origin", "HEAD:refs/heads/main", check=False)
    assert recusado.returncode == 1
    assert "Push direto para refs/heads/main recusado" in recusado.stderr
    assert (
        git(remoto, "show-ref", "--verify", "refs/heads/main", check=False).returncode
        != 0
    )
