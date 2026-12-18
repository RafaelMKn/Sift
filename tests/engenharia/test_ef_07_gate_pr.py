import json
import os
import re
import shutil
import subprocess  # noqa: S404 — executa a CLI versionada com um gh falso.
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "ef_07"
SCRIPT = ROOT / "scripts" / "checar-pr.py"


@pytest.fixture
def checar(tmp_path):
    gh = tmp_path / "gh"
    shutil.copyfile(FIXTURES / "gh", gh)
    gh.chmod(0o700)
    entrada = tmp_path / "pr.json"

    def executar(*, body=None, branch=None, author=None, estado="OPEN", via_gh=False):
        pr = json.loads((FIXTURES / "pr-ok.json").read_text(encoding="utf-8"))
        if body is not None:
            pr["body"] = body
        if branch is not None:
            pr["headRefName"] = branch
        if author is not None:
            pr["author"] = author
        entrada.write_text(json.dumps(pr), encoding="utf-8")
        return subprocess.run(  # noqa: S603 — executáveis controlados pelo teste.
            [
                sys.executable,
                str(SCRIPT),
                *(["9"] if via_gh else ["--json", str(entrada)]),
            ],
            cwd=ROOT,
            env={
                **os.environ,
                "GH": str(gh),
                "ESTADO_ISSUE": estado,
                "PR_FIXTURE": str(entrada),
            },
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )

    return executar


@pytest.fixture
def corpo_ok():
    return json.loads((FIXTURES / "pr-ok.json").read_text(encoding="utf-8"))["body"]


def test_aceita_pr_com_issue_aberta(checar):
    resultado = checar()
    assert resultado.returncode == 0, resultado.stderr
    assert "#53" in resultado.stdout


@pytest.mark.parametrize(
    "fechamento",
    ["", "Refs #53", "Closes #", "<!--\nCloses #53\n-->", "```md\nCloses #53\n```"],
)
def test_exige_fechamento_local_no_corpo(checar, corpo_ok, fechamento):
    resultado = checar(body=corpo_ok.replace("Closes #53", fechamento))
    assert resultado.returncode == 1
    assert "Closes #N" in resultado.stderr


@pytest.mark.parametrize(
    ("estado", "mensagem"),
    [("CLOSED", "precisa estar aberta"), ("erro", "consultar gh issue")],
)
def test_rejeita_issue_fechada_ou_nao_confirmada(checar, estado, mensagem):
    resultado = checar(estado=estado)
    assert resultado.returncode == 1
    assert mensagem in resultado.stderr


@pytest.mark.parametrize(
    "branch", ["doit/sift-issue-53", "doit/sift-issue-53-gate", "docs/53-atualiza-gate"]
)
def test_aceita_branch_da_issue(checar, branch):
    resultado = checar(branch=branch)
    assert resultado.returncode == 0, resultado.stderr


@pytest.mark.parametrize(
    "branch",
    ["doit/sift-p0-ef-task-07", "feat/53-", "feat/54-gate", "doit/sift-issue-530"],
)
def test_rejeita_branch_fora_do_padrao_ou_de_outra_issue(checar, branch):
    resultado = checar(branch=branch)
    assert resultado.returncode == 1
    assert "branch" in resultado.stderr


@pytest.mark.parametrize(
    "secao",
    [
        "",
        "## Evidência\n\n<!-- Comando: pytest; Resultado: 12 passed -->\n\n",
        "## Evidência\n\nComando: pytest\nResultado:  \n\n",
        "## Evidência\n\nComando: \nResultado: 12 passed\n\n",
        "## Evidência\n\nComando: pytest\n\n## Riscos\nResultado: 12 passed\n\n",
    ],
)
def test_exige_comando_e_resultado_na_secao_de_evidencia(checar, corpo_ok, secao):
    body = re.sub(r"## Evidência\n.*?(?=## Revisão)", secao, corpo_ok, flags=re.DOTALL)
    resultado = checar(body=body)
    assert resultado.returncode == 1
    assert "Evidência" in resultado.stderr


@pytest.mark.parametrize(
    ("revisao", "mensagem"),
    [
        ("", "Revisão independente:"),
        ("Revisão independente: Modelo B — ", "Revisão independente:"),
        ("Revisão independente: Modelo A — aprovado", "diferente"),
        ("Revisão independente: modelo   a — aprovado", "diferente"),
        ("Revisão independente: @Autor-exemplo — aprovado", "diferente"),
    ],
)
def test_exige_revisor_distinto_e_veredito(checar, corpo_ok, revisao, mensagem):
    resultado = checar(
        body=corpo_ok.replace("Revisão independente: Modelo B — aprovado", revisao)
    )
    assert resultado.returncode == 1
    assert mensagem in resultado.stderr


def test_exige_autor_declarado(checar, corpo_ok):
    resultado = checar(body=corpo_ok.replace("Autor: Modelo A", "Autor: "))
    assert resultado.returncode == 1
    assert "Autor:" in resultado.stderr


def test_consulta_pr_por_numero(checar):
    resultado = checar(via_gh=True)
    assert resultado.returncode == 0, resultado.stderr
    assert "#53" in resultado.stdout


DEPENDABOT = {"is_bot": True, "login": "app/dependabot"}
CORPO_DEPENDABOT = "Bumps x from 1 to 2."


def test_aceita_pr_do_dependabot_sem_issue_nem_evidencia(checar):
    resultado = checar(
        body=CORPO_DEPENDABOT,
        branch="dependabot/uv/python-bca8d070f5",
        author=DEPENDABOT,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert "isento de issue, evidência e revisão" in resultado.stdout


@pytest.mark.parametrize(
    ("author", "branch"),
    [
        ({"login": "app/dependabot"}, "dependabot/uv/python-bca8d070f5"),
        ({"is_bot": True, "login": "app/renovate"}, "dependabot/uv/python-bca8d070f5"),
        (
            {"is_bot": "true", "login": "app/dependabot"},
            "dependabot/uv/python-bca8d070f5",
        ),
        ({"login": "autor-exemplo"}, "dependabot/uv/python-bca8d070f5"),
        (DEPENDABOT, "feat/sem-issue"),
    ],
)
def test_nao_isenta_pr_fora_da_excecao_dependabot(checar, author, branch):
    resultado = checar(body=CORPO_DEPENDABOT, branch=branch, author=author)
    assert resultado.returncode == 1
    assert "Closes #N" in resultado.stderr


def test_agents_e_um_indice_curto_com_links_locais_validos():
    agents = ROOT / "AGENTS.md"
    texto = agents.read_text(encoding="utf-8")
    assert len(texto.splitlines()) < 120, "AGENTS.md deve ter menos de 120 linhas"

    links_locais = set()
    for destino in re.findall(r"!?\[[^\]\n]+\]\(([^)\s]+)\)", texto):
        link = urlsplit(destino)
        if link.scheme or link.netloc:
            continue
        caminho = unquote(link.path)
        assert not Path(caminho).is_absolute(), f"link deve ser relativo: {destino}"
        assert (agents.parent / caminho).exists(), f"link sem destino: {destino}"
        links_locais.add(caminho)

    engenharia = ROOT / "docs" / "engenharia"
    obrigatorios = [
        "pr.md",
        "runbooks/worktrees.md",
        "testes.md",
        "governanca.md",
        "ci.md",
        "lint.md",
    ]
    obrigatorios.extend(
        nome for nome in ("tipos.md", "contratos.md") if (engenharia / nome).is_file()
    )
    assert {f"docs/engenharia/{nome}" for nome in obrigatorios} <= links_locais
