import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_02"


def rodar_verificacao(caso: str, *argumentos: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — comando de teste fixo, com argumentos da fixture.
        [str(RAIZ / "verificar.sh"), *argumentos],
        cwd=FIXTURES,
        env={**os.environ, "VERIFICAR_D": str(FIXTURES / caso)},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


def test_tudo_executa_plugins_em_ordem_e_resume_os_passos():
    resultado = rodar_verificacao("ok", "tudo")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert resultado.stderr == ""
    assert len(resultado.stdout.splitlines()) == 5
    assert resultado.stdout.splitlines()[-1] == "4 OK, 0 PULADO"
    assert re.findall(r"^OK (\S+) \(\d+s\)$", resultado.stdout, re.MULTILINE) == [
        "py-a",
        "py-z",
        "web-a",
        "docs-a",
    ]


def test_py_preserva_exit_do_plugin_e_mostra_o_diagnostico():
    resultado = rodar_verificacao("falha", "py")

    assert resultado.returncode == 23
    assert re.fullmatch(r"FALHA py-canario \(\d+s\), exit 23\n", resultado.stdout)
    assert "diagnóstico do canário" in resultado.stderr


def test_web_sem_plugins_falha_em_vez_de_passar_sem_verificar():
    resultado = rodar_verificacao("falha", "web")

    assert resultado.returncode == 1
    assert "Nenhum plugin web-*.sh" in resultado.stderr


def test_docs_e_tudo_reprovam_plugin_de_docs_vermelho():
    for grupo in ("docs", "tudo"):
        resultado = rodar_verificacao("docs-falha", grupo)
        assert resultado.returncode == 23, resultado.stdout + resultado.stderr
        assert "FALHA docs-canario" in resultado.stdout


def test_plugin_pulado_expoe_motivo_e_contagem():
    resultado = rodar_verificacao("pulado", "py")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "PULADO py-b (binário ausente)" in resultado.stdout
    assert "1 OK, 1 PULADO" in resultado.stdout
    assert "diagnóstico extra" not in resultado.stdout


def test_py_roda_pytest_uma_vez_com_cobertura_e_reprova_teste_vermelho(tmp_path):
    plugins = tmp_path / "verificar.d"
    plugins.mkdir()
    for nome in ("py-pytest.sh", "py-cobertura.sh"):
        if (RAIZ / "verificar.d" / nome).exists():
            shutil.copyfile(RAIZ / "verificar.d" / nome, plugins / nome)
    runner = tmp_path / "verificar.sh"
    shutil.copyfile(RAIZ / "verificar.sh", runner)
    (tmp_path / ".venv/bin").mkdir(parents=True)
    python = tmp_path / ".venv/bin/python"
    python.write_text(
        f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n', encoding="utf-8"
    )
    python.chmod(0o755)
    (tmp_path / "test_canario.py").write_text(
        "def test_canario():\n    assert False\n", encoding="utf-8"
    )
    bash, git = shutil.which("bash"), shutil.which("git")
    assert bash and git
    env = {**os.environ, "VERIFICAR_D": str(plugins), "SIFT_DIFF_BASE": "HEAD"}
    git_env = {
        **env,
        "GIT_AUTHOR_NAME": "Canário",
        "GIT_AUTHOR_EMAIL": "canario@example.invalid",
        "GIT_COMMITTER_NAME": "Canário",
        "GIT_COMMITTER_EMAIL": "canario@example.invalid",
    }
    for args in (
        ("init", "-q"),
        ("-c", "core.hooksPath=/dev/null", "commit", "-qm", "base", "--allow-empty"),
    ):
        subprocess.run([git, *args], cwd=tmp_path, env=git_env, check=True)  # noqa: S603 — repo temporário.
    resultado = subprocess.run(  # noqa: S603 — script versionado em repo de teste.
        [bash, str(runner), "py"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "FAILED test_canario.py::test_canario" in resultado.stderr
    assert "FALHA py-cobertura" in resultado.stdout
    assert not (RAIZ / "verificar.d/py-pytest.sh").exists()
