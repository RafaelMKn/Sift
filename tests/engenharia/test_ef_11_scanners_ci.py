"""EF.11: o job python do CI instala os scanners com as mesmas versões e checksums do workflow Segurança."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CHAVES = (
    "GITLEAKS_VERSION",
    "GITLEAKS_SHA256",
    "OSV_VERSION",
    "OSV_SHA256",
    "SEMGREP_WHEEL_URL",
    "SEMGREP_SHA256",
)


def _pins(texto: str) -> dict[str, str | None]:
    pins: dict[str, str | None] = {}
    for chave in CHAVES:
        achado = re.search(rf"^\s*{chave}:\s*'?(\S+?)'?\s*$", texto, re.MULTILINE)
        pins[chave] = achado.group(1) if achado else None
    return pins


def test_ci_python_usa_mesmos_pins_de_scanners_que_seguranca():
    ci = (RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    seguranca = (RAIZ / ".github/workflows/seguranca.yml").read_text(encoding="utf-8")

    pins_ci = _pins(ci)
    pins_seguranca = _pins(seguranca)

    assert all(pins_seguranca.values()), pins_seguranca
    assert pins_ci == pins_seguranca
    assert re.fullmatch(r"[0-9a-f]{64}", pins_ci["GITLEAKS_SHA256"] or "")


def test_ci_python_faz_checkout_completo_para_gitleaks():
    ci = (RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    # corpo do job `python`: até a próxima chave de job (indentação de 2 espaços)
    job_python = re.split(r"\n  [a-z0-9_-]+:\n", ci.split("\n  python:\n", 1)[1])[0]

    assert "fetch-depth: 0" in job_python


def _rodar_actionlint_sem_binario(github_actions: str):
    bash = shutil.which("bash")
    assert bash
    return subprocess.run(  # noqa: S603 — plugin local, PATH vazio, sem entrada externa.
        [bash, str(RAIZ / "verificar.d/py-actionlint.sh")],
        env={"PATH": "", "GITHUB_ACTIONS": github_actions},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_actionlint_ausente_avisa_localmente_e_falha_no_ci():
    local = _rodar_actionlint_sem_binario("")
    assert local.returncode == 77
    assert "PULADO: actionlint ausente" in local.stderr

    no_ci = _rodar_actionlint_sem_binario("true")
    assert no_ci.returncode == 1
    assert "actionlint obrigatório" in no_ci.stderr


def test_ci_python_instala_oasdiff_com_mesma_versao_e_sha256_do_script():
    ci = (RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    script = (RAIZ / "verificar.d/py-contratos.sh").read_text(encoding="utf-8")
    job_python = re.split(r"\n  [a-z0-9_-]+:\n", ci.split("\n  python:\n", 1)[1])[0]
    passo = job_python.split("- name: Instalar oasdiff verificado", 1)[1].split(
        "- name:", 1
    )[0]

    versao_ci = re.search(
        r"^\s*OASDIFF_VERSION:\s*'?([0-9.]+)'?\s*$", passo, re.MULTILINE
    )
    sha_ci = re.search(
        r"^\s*OASDIFF_SHA256:\s*'?([0-9a-f]{64})'?\s*$", passo, re.MULTILINE
    )
    versao_script = re.search(r"releases/download/v([0-9.]+)/", script)
    sha_script = re.search(r"^\s*local sha=([0-9a-f]{64})\s*$", script, re.MULTILINE)

    assert versao_ci and sha_ci and versao_script and sha_script
    assert versao_ci.group(1) == versao_script.group(1)
    assert sha_ci.group(1) == sha_script.group(1)
    assert job_python.index("Instalar oasdiff verificado") < job_python.index(
        "name: Verificar Python"
    )
    assert "oasdiff-bin" in passo and "$GITHUB_PATH" in passo
