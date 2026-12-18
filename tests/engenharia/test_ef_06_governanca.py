import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_06"
BASH = shutil.which("bash") or "bash"
GIT = shutil.which("git") or "git"


@pytest.fixture
def caso_gh(tmp_path):
    dados = json.loads((FIXTURES / "ok.json").read_text(encoding="utf-8"))
    entrada = tmp_path / "caso.json"
    log = tmp_path / "gh-chamadas.jsonl"
    env = {
        **os.environ,
        "PATH": os.pathsep.join(
            (str(FIXTURES), str(Path(sys.executable).parent), os.environ["PATH"])
        ),
        "GH_REPO": "exemplo/ef06",
        "EF06_GH_CASO": str(entrada),
        "EF06_GH_LOG": str(log),
        "PYTHONUNBUFFERED": "1",
    }
    env.pop("GH", None)

    def rodar(script, *args, cwd=tmp_path, gh_injetado=False):
        entrada.write_text(json.dumps(dados), encoding="utf-8")
        log.write_text("", encoding="utf-8")
        ambiente = {**env, "GH": str(FIXTURES / "gh")} if gh_injetado else env
        resultado = subprocess.run(  # noqa: S603 — scripts do ticket usam somente o gh falso no PATH.
            [BASH, str(RAIZ / "scripts" / script), *args],
            cwd=cwd,
            env=ambiente,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        chamadas = [
            json.loads(linha) for linha in log.read_text(encoding="utf-8").splitlines()
        ]
        return resultado, chamadas

    return dados, rodar


@pytest.mark.parametrize(
    ("arquivo", "rotulado", "codigo"),
    [
        pytest.param({"filename": "docs/adrs/guia.md"}, False, 0, id="nao-sensivel"),
        pytest.param({"filename": "docs/adr/novo.md"}, True, 0, id="rotulado"),
        pytest.param({"filename": "docs/adr/novo.md"}, False, 1, id="canario"),
        pytest.param(
            {"filename": "docs/guia.md", "previous_filename": "docs/adr/0001.md"},
            False,
            1,
            id="renomeado",
        ),
    ],
)
def test_check_de_caminhos_sensiveis(caso_gh, arquivo, rotulado, codigo):
    dados, rodar = caso_gh
    dados["arquivos"] = [[arquivo]]
    if rotulado:
        dados["pr"]["labels"] = [{"name": "revisao-humana"}]
    resultado, _ = rodar("checar-caminhos-sensiveis.sh", "42")
    assert resultado.returncode == codigo, resultado.stderr
    if codigo:
        assert "revisao-humana" in resultado.stderr
        assert "docs/adr/" in resultado.stderr


@pytest.mark.parametrize(
    ("arquivo", "rotulado", "codigo"),
    [
        pytest.param(
            {"filename": "qualidade/checks-obrigatorios.txt"},
            False,
            1,
            id="sem-label",
        ),
        pytest.param(
            {"filename": "qualidade/checks-obrigatorios.txt"},
            True,
            0,
            id="com-label",
        ),
        pytest.param(
            {
                "filename": "qualidade/checks-excluidos.txt",
                "previous_filename": "qualidade/checks-obrigatorios.txt",
            },
            False,
            1,
            id="renomeado",
        ),
        pytest.param(
            {"filename": "qualidade/checks-obrigatorios.txt.bak"},
            False,
            0,
            id="nome-parecido-nao-conta",
        ),
    ],
)
def test_checks_obrigatorios_sao_caminho_sensivel(caso_gh, arquivo, rotulado, codigo):
    dados, rodar = caso_gh
    dados["arquivos"] = [[arquivo]]
    if rotulado:
        dados["pr"]["labels"] = [{"name": "revisao-humana"}]
    resultado, _ = rodar("checar-caminhos-sensiveis.sh", "42")
    assert resultado.returncode == codigo, resultado.stderr
    if codigo:
        assert "revisao-humana" in resultado.stderr
        assert "qualidade/checks-obrigatorios.txt" in resultado.stderr


def test_lista_de_caminhos_sensiveis_inclui_checks_obrigatorios(pytestconfig):
    # Raiz pelo pytest, não por constante do módulo: vale com ou sem conftest.
    lista = pytestconfig.rootpath / "qualidade" / "caminhos-sensiveis.txt"
    regras = [
        linha
        for linha in lista.read_text(encoding="utf-8").splitlines()
        if linha and not linha.startswith("#")
    ]
    assert "qualidade/checks-obrigatorios.txt" in regras
    assert "qualidade/caminhos-sensiveis.txt" in regras


@pytest.mark.parametrize(
    ("caso", "codigo", "mensagem"),
    [
        ("verde", 0, ""),
        ("vermelho", 1, "CI / resumo"),
        ("pendente", 1, "CI / resumo"),
        ("cancelado", 1, "CI / resumo"),
        ("sensivel", 1, "revisao-humana"),
        ("titulo", 1, "Conventional Commits"),
        ("base-errada", 1, "main"),
        ("indisponivel", 2, "checks"),
    ],
    ids=lambda valor: valor if isinstance(valor, str) else None,
)
def test_mesclar_pr_emite_squash_apenas_quando_gates_passam(
    caso_gh, caso, codigo, mensagem
):
    dados, rodar = caso_gh
    if caso in {"vermelho", "pendente", "cancelado"}:
        dados["checks"][0]["bucket"] = {
            "vermelho": "fail",
            "pendente": "pending",
            "cancelado": "cancel",
        }[caso]
    if caso == "sensivel":
        dados["arquivos"] = [[{"filename": "docs/adr/0006.md"}]]
    if caso == "titulo":
        dados["pr"]["title"] = "ajusta coisas"
    if caso == "base-errada":
        dados["pr"]["baseRefName"] = "otra"
    if caso == "indisponivel":
        dados["erro_checks"] = 4

    resultado, chamadas = rodar("mesclar-pr.sh", "42", gh_injetado=True)
    assert resultado.returncode == codigo, resultado.stderr
    merges = [args for args in chamadas if args[:2] == ["pr", "merge"]]
    if codigo == 0:
        assert merges == [
            [
                "pr",
                "merge",
                "42",
                "--squash",
                "--delete-branch",
                "--match-head-commit",
                "1111111111111111111111111111111111111111",
                "--subject",
                "fix(coleta): corrige origem",
            ]
        ]
    else:
        assert mensagem in resultado.stderr
        assert not merges


@pytest.mark.parametrize(
    "caso", ["ausente", "incompleto", "pendente", "pulado", "workflow-errado"]
)
def test_mesclar_pr_exige_todos_os_checks_obrigatorios(caso_gh, caso):
    dados, rodar = caso_gh
    retirar = set()
    if caso == "ausente":
        retirar = {"python", "web", "resumo"}
    elif caso == "incompleto":
        retirar = {"web", "resumo"}
    else:
        web = next(check for check in dados["checks"] if check["name"] == "web")
        if caso == "workflow-errado":
            web["workflow"] = "Outro"
        else:
            web["bucket"] = "pending" if caso == "pendente" else "skipping"
    dados["checks"] = [
        check for check in dados["checks"] if check["name"] not in retirar
    ]

    resultado, chamadas = rodar("mesclar-pr.sh", "42")
    assert resultado.returncode == 1, resultado.stderr
    assert "web" in resultado.stderr
    assert not any(args[:2] == ["pr", "merge"] for args in chamadas)


@pytest.fixture
def push_local(tmp_path):
    def git(*args):
        return subprocess.run(  # noqa: S603 — histórico do push criado em um repositório temporário.
            [
                GIT,
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=ef06@example.invalid",
                *args,
            ],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()

    git("init", "-qb", "main")
    shas = []
    for titulo in ("base", "fix: primeiro commit", "fix: segundo commit"):
        git("commit", "-qm", titulo, "--allow-empty")
        shas.append(git("rev-parse", "HEAD"))
    return tmp_path, shas


def _conferir_issues_da_auditoria(chamadas, shas_com_incidente, caso):
    issues = [args for args in chamadas if args[:2] == ["issue", "create"]]
    assert len(issues) == len(shas_com_incidente)
    for args, sha in zip(issues, shas_com_incidente, strict=True):
        assert args[args.index("--label") + 1] == "merge-sem-gate"
        corpo = args[args.index("--body") + 1]
        assert f"https://github.com/exemplo/ef06/commit/{sha}" in corpo
        if caso not in {"sem-pr", "varios"}:
            assert "https://github.com/exemplo/ef06/pull/42" in corpo


@pytest.mark.parametrize(
    "caso",
    [
        "verde",
        "vermelho",
        "pendente",
        "tardio",
        "ci-ausente",
        "sem-label",
        "sem-pr",
        "api-indisponivel",
        "varios",
    ],
)
def test_auditoria_sinaliza_push_sem_gates(caso_gh, push_local, caso):
    dados, rodar = caso_gh
    repo, (base, primeiro, segundo) = push_local
    merged_at = "2026-12-09T12:01:00Z"
    associado = {
        "number": 42,
        "base": {"ref": "main"},
        "merged_at": merged_at,
        "merge_commit_sha": segundo,
    }
    dados["pr"].update(state="MERGED", mergedAt=merged_at)
    dados["associacoes"] = {primeiro: [[]], segundo: [[associado]]}
    shas_com_incidente = [segundo]
    if caso == "verde":
        shas_com_incidente = []
    if caso == "vermelho":
        dados["checks"][0]["bucket"] = "fail"
    if caso == "pendente":
        dados["checks"][0]["bucket"] = "pending"
    if caso == "tardio":
        dados["checks"][0]["completedAt"] = "2026-12-09T12:02:00Z"
    if caso == "ci-ausente":
        dados["checks"] = [check for check in dados["checks"] if check["name"] != "web"]
    if caso == "sem-label":
        dados["arquivos"] = [[{"filename": "docs/adr/0006.md"}]]
    if caso == "sem-pr":
        dados["associacoes"][segundo] = [[{**associado, "merge_commit_sha": primeiro}]]
    if caso == "api-indisponivel":
        dados["erro_checks"] = 4
        shas_com_incidente = []
    if caso == "varios":
        shas_com_incidente = [primeiro]

    antes = base if caso == "varios" else primeiro
    resultado, chamadas = rodar("auditar-merge.sh", antes, segundo, cwd=repo)
    assert resultado.returncode == (
        2 if caso == "api-indisponivel" else int(bool(shas_com_incidente))
    ), resultado.stderr
    _conferir_issues_da_auditoria(chamadas, shas_com_incidente, caso)
    assert not any(args[:2] == ["pr", "merge"] for args in chamadas)
