"""Migração publicada é imutável: o PR não pode editar, renomear ou remover migração já publicada na base."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "checar-migracoes-imutaveis.py"
PASTA = Path("src/raio_x/db/migrations")
SQL = "CREATE TABLE exemplo (id int PRIMARY KEY);\n"


def _git(repo, *args):
    git = shutil.which("git")
    assert git is not None
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    }
    subprocess.run(  # noqa: S603 — repositório sintético.
        [git, "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path):
    pasta = tmp_path / PASTA
    pasta.mkdir(parents=True)
    (pasta / "0001_schema.sql").write_text(SQL, encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "--all")
    _git(tmp_path, "commit", "-qm", "base")
    return tmp_path


def checar(repo, base="HEAD"):
    return subprocess.run(  # noqa: S603 — script versionado sobre repositório sintético.
        [sys.executable, str(SCRIPT), "--base-git", base],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def test_migracao_intacta_e_migracao_nova_passam(repo):
    (repo / PASTA / "0002_nova.sql").write_text("SELECT 1;\n", encoding="utf-8")
    resultado = checar(repo)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "1 arquivo(s) iguais à base" in resultado.stdout


def test_crlf_do_checkout_windows_nao_conta_como_edicao(repo):
    (repo / PASTA / "0001_schema.sql").write_bytes(SQL.encode().replace(b"\n", b"\r\n"))
    resultado = checar(repo)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


@pytest.mark.parametrize(
    ("alterar", "mensagem"),
    [
        (
            lambda p: p.write_text(SQL + "-- comentário\n", encoding="utf-8"),
            "Migração publicada editada: src/raio_x/db/migrations/0001_schema.sql",
        ),
        (
            lambda p: p.rename(p.with_name("0001_esquema.sql")),
            "removida ou renomeada: src/raio_x/db/migrations/0001_schema.sql",
        ),
        (
            lambda p: p.unlink(),
            "removida ou renomeada: src/raio_x/db/migrations/0001_schema.sql",
        ),
    ],
    ids=["editada", "renomeada", "removida"],
)
def test_migracao_publicada_alterada_reprova(repo, alterar, mensagem):
    alterar(repo / PASTA / "0001_schema.sql")
    resultado = checar(repo)
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert mensagem in resultado.stderr


def test_edicao_ja_commitada_tambem_reprova(repo):
    (repo / PASTA / "0001_schema.sql").write_text("DROP TABLE x;\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "edita")
    resultado = checar(repo, "HEAD~1")
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "Migração publicada editada" in resultado.stderr


def test_link_simbolico_com_mesmo_conteudo_reprova(repo):
    original = repo / PASTA / "0001_schema.sql"
    copia = repo / "copia.sql"
    copia.write_text(SQL, encoding="utf-8")
    original.unlink()
    original.symlink_to(copia)
    resultado = checar(repo)
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "virou outro tipo de arquivo" in resultado.stderr


def test_diretorio_link_simbolico_com_mesmo_conteudo_reprova(repo):
    pasta = repo / PASTA
    copia = repo / "copia-migracoes"
    pasta.rename(copia)
    pasta.symlink_to(copia, target_is_directory=True)
    resultado = checar(repo)
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "virou outro tipo de arquivo" in resultado.stderr


def test_ancestral_link_simbolico_reprova(repo):
    pai = repo / "src" / "raio_x" / "db"
    copia = repo / "copia-db"
    pai.rename(copia)
    pai.symlink_to(copia, target_is_directory=True)
    resultado = checar(repo)
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "virou outro tipo de arquivo" in resultado.stderr


@pytest.mark.parametrize("variavel", ["CI", "GITHUB_ACTIONS"])
def test_plugin_sem_base_no_ci_falha_fechado(repo, variavel):
    plugin = RAIZ / "verificar.d" / "py-migracoes-imutaveis.sh"
    (repo / "verificar.d").mkdir()
    shutil.copy(plugin, repo / "verificar.d" / plugin.name)
    env = {k: v for k, v in os.environ.items() if k not in {"CI", "GITHUB_ACTIONS"}}
    env.update({variavel: "true", "SIFT_DIFF_BASE": ""})
    bash = shutil.which("bash")
    assert bash is not None
    resultado = subprocess.run(  # noqa: S603 — plugin versionado sobre repositório sintético.
        [bash, str(repo / "verificar.d" / plugin.name)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "SIFT_DIFF_BASE vazio no CI" in resultado.stderr


def test_base_ausente_falha_fechado(repo):
    resultado = checar(repo, "0" * 40)
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "fetch-depth: 0" in resultado.stderr


def test_base_sem_migracoes_e_bootstrap(tmp_path):
    (tmp_path / "LEIA.md").write_text("x\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "--all")
    _git(tmp_path, "commit", "-qm", "base")
    resultado = checar(tmp_path)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "Bootstrap" in resultado.stdout


def test_plugin_no_grupo_py_e_ci_com_historico_completo():
    plugin = (RAIZ / "verificar.d" / "py-migracoes-imutaveis.sh").read_text(
        encoding="utf-8"
    )
    assert "scripts/checar-migracoes-imutaveis.py" in plugin
    assert '--base-git "${SIFT_DIFF_BASE:-origin/main}"' in plugin
    ci = yaml.safe_load((RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    passos = ci["jobs"]["python"]["steps"]
    checkout = next(
        p for p in passos if p.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout["with"]["fetch-depth"] == 0
    verificar = next(p for p in passos if p.get("id") == "verificar")
    assert "./verificar.sh py" in verificar["run"]
    assert "pull_request.base.sha" in verificar["env"]["SIFT_DIFF_BASE"]
