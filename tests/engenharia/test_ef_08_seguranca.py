import os
import shutil
import string
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_08"


def exigir(ferramenta):
    if shutil.which(ferramenta):
        return
    if any(os.getenv(chave) == "true" for chave in ("CI", "GITHUB_ACTIONS")):
        pytest.fail(f"{ferramenta} ausente no CI")
    pytest.skip(f"{ferramenta} ausente")


def executar(*args, cwd=RAIZ, env=None):
    return subprocess.run(  # noqa: S603 — comandos fixos dos checks, sobre fixtures sintéticas.
        [str(arg) for arg in args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_gitleaks_bloqueia_segredo_sintetico(tmp_path):
    exigir("gitleaks")
    git = shutil.which("git")
    assert git
    script = RAIZ / "verificar.d/py-sec-gitleaks.sh"
    for args in (
        ("init", "-q"),
        ("config", "user.name", "Canário"),
        ("config", "user.email", "canario@example.invalid"),
    ):
        assert executar(git, *args, cwd=tmp_path).returncode == 0
    caminho = Path("docs/exemplo.txt")
    arquivo = tmp_path / caminho
    arquivo.parent.mkdir(parents=True)
    shutil.copyfile(FIXTURES / "segredo.txt", arquivo)
    shutil.copyfile(RAIZ / ".gitleaks.toml", tmp_path / ".gitleaks.toml")
    assert executar(git, "add", caminho, cwd=tmp_path).returncode == 0
    assert executar(git, "commit", "-qm", "limpo", cwd=tmp_path).returncode == 0
    base = executar(git, "rev-parse", "HEAD", cwd=tmp_path).stdout.strip()
    ok = executar("bash", script, cwd=tmp_path)
    assert ok.returncode == 0, ok.stderr

    hex_minusculo = string.digits + string.ascii_lowercase[:6]
    corpo = hex_minusculo * 5 + string.ascii_uppercase[:8] + string.digits[1:6]
    valor = "".join(("sk", "-ant", "-api03-", corpo, "AA"))
    arquivo.write_text(f"ANTHROPIC_API_KEY={valor}\n", encoding="utf-8")
    assert executar(git, "add", caminho, cwd=tmp_path).returncode == 0
    assert executar(git, "commit", "-qm", "canário", cwd=tmp_path).returncode == 0
    shutil.copyfile(FIXTURES / "segredo.txt", arquivo)
    assert executar(git, "add", caminho, cwd=tmp_path).returncode == 0
    assert (
        executar(git, "commit", "-qm", "remove canário", cwd=tmp_path).returncode == 0
    )
    achado = executar("bash", script, base, "HEAD", cwd=tmp_path)
    if valor in achado.stderr + achado.stdout:
        pytest.fail("gitleaks exibiu o valor sintético")
    assert achado.returncode == 1, achado.stderr
    assert "leaks found: 1" in achado.stderr


def test_semgrep_bloqueia_shell_true():
    exigir("semgrep")
    script = RAIZ / "verificar.d/py-sec-semgrep.sh"
    ok = executar("bash", script, FIXTURES / "sast_ok.py")
    assert ok.returncode == 0, ok.stderr
    achado = executar("bash", script, FIXTURES / "sast_shell.py")
    assert achado.returncode == 1, achado.stderr
    assert "sift.subprocess-shell" in achado.stdout


@pytest.mark.rede
def test_osv_bloqueia_dependencia_com_cve_conhecida():
    exigir("osv-scanner")
    script = RAIZ / "verificar.d/py-sec-osv.sh"
    ok = executar("bash", script, FIXTURES / "osv-ok/package-lock.json")
    assert ok.returncode == 0, ok.stderr
    assert "No issues found" in ok.stdout
    achado = executar("bash", script, FIXTURES / "osv-canario/package-lock.json")
    assert achado.returncode == 1, achado.stderr
    assert "GHSA-35jh-r3h4-6jhm" in achado.stdout


def test_semgrep_aplica_politicas_locais():
    exigir("semgrep")
    achado = executar(
        "bash", RAIZ / "verificar.d/py-sec-semgrep.sh", FIXTURES / "sast_politicas.py"
    )
    assert achado.returncode == 1, achado.stderr
    for regra in (
        "httpx-timeout",
        "verify-desligado",
        "claude-fora-do-provedor",
        "chave-fora-do-provedor",
    ):
        assert f"sift.{regra}" in achado.stdout


@pytest.mark.parametrize(
    ("plugin", "ferramenta"),
    [("gitleaks", "gitleaks"), ("semgrep", "semgrep"), ("osv", "osv-scanner")],
)
def test_ausencia_do_scanner_e_falha_no_ci(plugin, ferramenta):
    bash = shutil.which("bash")
    assert bash
    script = RAIZ / f"verificar.d/py-sec-{plugin}.sh"
    ambiente = {"PATH": "", "CI": "", "GITHUB_ACTIONS": ""}
    local = executar(bash, script, env=ambiente)
    assert local.returncode == 77
    assert f"PULADO: {ferramenta} ausente — instale" in local.stderr
    for chave in ("CI", "GITHUB_ACTIONS"):
        no_ci = executar(bash, script, env=ambiente | {chave: "true"})
        assert no_ci.returncode == 2
        assert f"ERRO: {ferramenta} ausente" in no_ci.stderr


@pytest.mark.parametrize("ci", [None, "CI", "GITHUB_ACTIONS"])
def test_semgrep_registry_so_no_ci_e_inclui_experiments(tmp_path, ci):
    plugins = tmp_path / "verificar.d"
    plugins.mkdir()
    script = plugins / "py-sec-semgrep.sh"
    script.write_bytes((RAIZ / "verificar.d" / script.name).read_bytes())
    (tmp_path / "experiments").mkdir()
    regras = tmp_path / ".semgrep"
    regras.mkdir()
    for nome in ("sift.yml", "outra.yml"):
        (regras / nome).touch()
    semgrep = tmp_path / "semgrep"
    semgrep.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
    semgrep.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "CI": "",
        "GITHUB_ACTIONS": "",
    }
    if ci:
        env[ci] = "true"
    resultado = executar("bash", script, env=env)
    assert resultado.returncode == 0, resultado.stderr
    args = resultado.stdout.splitlines()
    assert "experiments" in args
    assert {arg for arg in args if arg.startswith(".semgrep/")} == {
        ".semgrep/sift.yml",
        ".semgrep/outra.yml",
    }
    assert {arg for arg in args if arg.startswith("p/")} == (
        {"p/python", "p/secrets", "p/typescript", "p/react", "p/github-actions"}
        if ci
        else set()
    )
