import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/limpar-worktrees.sh"


def git(cwd, *args):
    return subprocess.run(  # noqa: S603 — comando de teste fixo, com argumentos da fixture.
        ["git", "-c", "core.hooksPath=/dev/null", *args],  # noqa: S607 — comando de teste fixo, com argumentos da fixture.
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def criar_fixture(tmp_path):
    repo = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    git(repo, "config", "user.email", "ef01@example.invalid")
    git(repo, "config", "user.name", "Fixture EF.01")
    (repo / "rastreado.txt").write_text("base\n", encoding="utf-8")
    (repo / ".gitignore").write_text("*.local\n", encoding="utf-8")
    git(repo, "add", "rastreado.txt", ".gitignore")
    git(repo, "commit", "-qm", "base")

    worktrees = {}
    for branch in (
        "doit/integrada",
        "doit/nao-integrada",
        "doit/suja",
        "doit/ignorado",
        "doit/travada",
        "avulsa",
    ):
        caminho = tmp_path / f"worktree {branch.split('/')[-1]}"
        git(repo, "worktree", "add", "-q", "-b", branch, str(caminho), "main")
        worktrees[branch] = caminho

    integrada = worktrees["doit/integrada"]
    git(integrada, "commit", "-q", "--allow-empty", "-m", "integrado só na main remota")
    git(
        repo,
        "update-ref",
        "refs/remotes/origin/main",
        git(integrada, "rev-parse", "HEAD"),
    )

    git(
        worktrees["doit/nao-integrada"],
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "não integrado",
    )
    (worktrees["doit/suja"] / "novo.txt").write_text(
        "trabalho local\n", encoding="utf-8"
    )
    (worktrees["doit/ignorado"] / "config.local").write_text(
        "dados locais\n", encoding="utf-8"
    )
    git(repo, "worktree", "lock", str(worktrees["doit/travada"]))
    return repo, worktrees


def test_dry_run_lista_apenas_worktree_limpo_e_integrado_sem_remover(tmp_path):
    repo, worktrees = criar_fixture(tmp_path)
    for args in ([], ["--dry-run"]):
        resultado = subprocess.run(  # noqa: S603 — comando de teste fixo, com argumentos da fixture.
            ["bash", str(SCRIPT), *args],  # noqa: S607 — comando de teste fixo, com argumentos da fixture.
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        assert resultado.returncode == 0, resultado.stderr
        assert str(worktrees["doit/integrada"]) in resultado.stdout
        assert "doit/integrada" in resultado.stdout
        for branch, caminho in worktrees.items():
            if branch != "doit/integrada":
                assert str(caminho) not in resultado.stdout
            assert caminho.is_dir()
            assert git(repo, "show-ref", "--verify", f"refs/heads/{branch}")


@pytest.mark.parametrize("com_upstream", [False, True])
def test_aplicar_remove_so_o_worktree_e_a_branch_elegiveis(tmp_path, com_upstream):
    repo, worktrees = criar_fixture(tmp_path)
    if com_upstream:
        git(repo, "remote", "add", "origin", "https://example.invalid/sift.git")
        git(repo, "branch", "--set-upstream-to=origin/main", "doit/integrada")

    resultado = subprocess.run(  # noqa: S603 — comando de teste fixo, com argumentos da fixture.
        ["bash", str(SCRIPT), "--aplicar"],  # noqa: S607 — comando de teste fixo, com argumentos da fixture.
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )

    assert resultado.returncode == 0, resultado.stderr
    assert not worktrees["doit/integrada"].exists()
    assert str(worktrees["doit/integrada"]) not in git(
        repo, "worktree", "list", "--porcelain"
    )
    branches = set(
        git(
            repo, "for-each-ref", "--format=%(refname:short)", "refs/heads"
        ).splitlines()
    )
    assert branches == {"main", *worktrees} - {"doit/integrada"}
    assert all(
        caminho.is_dir() for branch, caminho in worktrees.items() if branch in branches
    )
    assert (worktrees["doit/suja"] / "novo.txt").read_text(
        encoding="utf-8"
    ) == "trabalho local\n"
    assert (worktrees["doit/ignorado"] / "config.local").read_text(
        encoding="utf-8"
    ) == "dados locais\n"


def test_limpeza_aceita_ignorados_regeneraveis_mas_bloqueia_env(tmp_path):
    repo, worktrees = criar_fixture(tmp_path)
    with (repo / ".gitignore").open("a", encoding="utf-8") as ignorados:
        ignorados.write(
            ".venv/\nnode_modules/\nweb/dist/\n__pycache__/\n*.tsbuildinfo\n.coverage*\n.env\n"
        )
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-qm", "ignorar artefatos regeneráveis")
    ponta = git(repo, "rev-parse", "HEAD")
    for branch in ("doit/integrada", "doit/ignorado"):
        pasta = worktrees[branch]
        git(pasta, "merge", "--no-edit", ponta)
        for nome in (
            ".venv/cache",
            "web/node_modules/cache",
            "web/dist/index.html",
            "src/__pycache__/cache",
            "web/tsconfig.tsbuildinfo",
            ".coverage.local",
        ):
            alvo = pasta / nome
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.touch()
    bloqueado = worktrees["doit/ignorado"]
    (bloqueado / "config.local").unlink()
    (bloqueado / ".env").write_text("DADO=canário\n", encoding="utf-8")
    git(repo, "merge", "--no-edit", "doit/integrada", "doit/ignorado")
    git(repo, "update-ref", "refs/remotes/origin/main", git(repo, "rev-parse", "HEAD"))
    bash = "/bin/bash"
    for modo in ("--dry-run", "--aplicar"):
        resultado = subprocess.run(  # noqa: S603 — script versionado em repo de teste.
            [bash, str(SCRIPT), modo],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        assert resultado.returncode == 0, resultado.stderr
        if modo == "--dry-run":
            assert str(worktrees["doit/integrada"]) in resultado.stdout
            assert (worktrees["doit/integrada"] / ".venv/cache").exists()
    assert not worktrees["doit/integrada"].exists()
    assert (bloqueado / ".env").read_text(encoding="utf-8") == "DADO=canário\n"
    assert (bloqueado / ".venv/cache").exists()
