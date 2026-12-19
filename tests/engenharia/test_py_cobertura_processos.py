"""Número de processos do pytest em `verificar.d/py-cobertura.sh` (issue #124).

O plugin roda com um `python` falso que só registra os argumentos. Assim o teste
exercita a decisão real do script (variável, CI, núcleos) sem rodar a suíte.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
PLUGIN = RAIZ / "verificar.d" / "py-cobertura.sh"


def _preparar(tmp_path: Path, nucleos: int) -> tuple[Path, Path, dict[str, str]]:
    bash, git = shutil.which("bash"), shutil.which("git")
    assert bash and git
    repo = tmp_path / "repo"
    (repo / ".venv/bin").mkdir(parents=True)
    registro = tmp_path / "chamadas.txt"
    python = repo / ".venv/bin/python"
    python.write_text(
        '#!/bin/sh\nprintf "%s|%s\\n" "$SIFT_PYTEST_FASE" "$*" >> "$REGISTRO"\n',
        encoding="utf-8",
    )
    python.chmod(0o755)
    falsos = tmp_path / "bin"
    falsos.mkdir()
    nproc = falsos / "nproc"
    nproc.write_text(f"#!/bin/sh\necho {nucleos}\n", encoding="utf-8")
    nproc.chmod(0o755)
    env = {
        key: valor
        for key, valor in os.environ.items()
        if key
        not in {"CI", "GITHUB_ACTIONS", "SIFT_PYTEST_PROCESSOS", "SIFT_PYTEST_FASE"}
    }
    env |= {
        "PATH": f"{falsos}{os.pathsep}{os.environ['PATH']}",
        "REGISTRO": str(registro),
        "SIFT_DIFF_BASE": "HEAD",
        "GIT_AUTHOR_NAME": "Canário",
        "GIT_AUTHOR_EMAIL": "canario@example.invalid",
        "GIT_COMMITTER_NAME": "Canário",
        "GIT_COMMITTER_EMAIL": "canario@example.invalid",
    }
    for args in (
        ("init", "-q"),
        ("-c", "core.hooksPath=/dev/null", "commit", "-qm", "base", "--allow-empty"),
    ):
        subprocess.run([git, *args], cwd=repo, env=env, check=True)  # noqa: S603 — repo temporário.
    return repo, registro, env


def _rodar(repo: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — script versionado em repo de teste.
        [shutil.which("bash") or "bash", str(PLUGIN)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def _chamadas_pytest(registro: Path) -> list[tuple[str, str]]:
    """Chamadas do pytest como (fase, argumentos), na ordem em que ocorreram."""
    chamadas = []
    for linha in registro.read_text(encoding="utf-8").splitlines():
        fase, _, args = linha.partition("|")
        if args.startswith("-m pytest "):
            chamadas.append((fase, args))
    assert chamadas, "o plugin não chamou o pytest"
    return chamadas


# (núcleos, ambiente extra, argumentos de paralelismo esperados ou None para série)
CASOS_VALIDOS = [
    pytest.param(8, {}, "-n 2 --dist=load", id="vps-8-nucleos-limita-a-2"),
    pytest.param(4, {}, "-n 2 --dist=load", id="vps-4-nucleos-limita-a-2"),
    pytest.param(2, {}, "-n 2 --dist=load", id="vps-2-nucleos"),
    pytest.param(1, {}, None, id="vps-1-nucleo-serie"),
    pytest.param(4, {"CI": "true"}, "-n 4 --dist=load", id="ci-usa-nucleos"),
    pytest.param(
        4, {"GITHUB_ACTIONS": "true"}, "-n 4 --dist=load", id="actions-usa-nucleos"
    ),
    pytest.param(4, {"CI": "false"}, "-n 2 --dist=load", id="ci-false-e-vps"),
    pytest.param(
        8, {"SIFT_PYTEST_PROCESSOS": "1"}, None, id="variavel-1-roda-em-serie"
    ),
    pytest.param(
        2, {"SIFT_PYTEST_PROCESSOS": "6"}, "-n 6 --dist=load", id="variavel-manda"
    ),
    pytest.param(
        2,
        {"SIFT_PYTEST_PROCESSOS": "auto"},
        "-n auto --dist=load",
        id="variavel-auto",
    ),
    pytest.param(
        4,
        {"CI": "true", "SIFT_PYTEST_PROCESSOS": "3"},
        "-n 3 --dist=load",
        id="variavel-vale-sobre-o-ci",
    ),
]


@pytest.mark.parametrize(("nucleos", "extra", "esperado"), CASOS_VALIDOS)
def test_processos_do_pytest(tmp_path, nucleos, extra, esperado):
    repo, registro, env = _preparar(tmp_path, nucleos)
    _rodar(repo, env | extra)
    chamadas = _chamadas_pytest(registro)
    if esperado is None:
        assert len(chamadas) == 1
        fase, linha = chamadas[0]
        assert fase == ""
        assert "-n " not in linha and "--dist" not in linha
        assert "--cov-append" not in linha
    else:
        assert [fase for fase, _ in chamadas] == ["paralela", "serie"]
        paralela, serie = chamadas[0][1], chamadas[1][1]
        assert f" {esperado} " in f"{paralela} "
        assert "-n " not in serie and "--dist" not in serie
        assert "--cov-append" in serie


@pytest.mark.parametrize(
    "valor", ["0", "-1", "abc", "2x", "1.5", "auto2", " 2", "2 ", "00", "$(id)", ";"]
)
def test_variavel_invalida_reprova_antes_do_pytest(tmp_path, valor):
    repo, registro, env = _preparar(tmp_path, 4)
    resultado = _rodar(repo, env | {"SIFT_PYTEST_PROCESSOS": valor})
    assert resultado.returncode == 2, resultado.stdout + resultado.stderr
    assert "SIFT_PYTEST_PROCESSOS inválido" in resultado.stderr
    assert not registro.exists(), "o pytest não pode rodar com valor inválido"


def test_variavel_vazia_usa_o_padrao(tmp_path):
    repo, registro, env = _preparar(tmp_path, 8)
    _rodar(repo, env | {"SIFT_PYTEST_PROCESSOS": ""})
    assert " -n 2 --dist=load " in f"{_chamadas_pytest(registro)[0][1]} "


@pytest.mark.parametrize("processos", ["1", "4"])
def test_relatorios_de_cobertura_continuam_pedidos_em_xml_e_json(tmp_path, processos):
    repo, registro, env = _preparar(tmp_path, 4)
    _rodar(repo, env | {"SIFT_PYTEST_PROCESSOS": processos})
    linha = _chamadas_pytest(registro)[-1][1]
    assert "--cov-report=xml:saida/qualidade/python/cobertura.xml" in linha
    assert "--cov-report=json:saida/qualidade/python/cobertura.json" in linha
