"""EF.17: implantar.sh e reverter.sh, por subprocess, sobre raiz temporária e tags locais.

Nenhum teste toca `~/.local/share/sift-local` nem a pasta que o terminal aponta: toda execução usa
SIFT_LOCAL_ROOT em tmp_path, um ambiente que não herda o do terminal (`montar_ambiente`) e um
repositório sintético mínimo (src/raio_x), com as tags criadas aqui. Preparo e smoke pesados
(uv sync, npm, Chromium) entram por PREPARAR_CMD e SMOKE_CMD.
"""

import ast
import hashlib
import io
import re
import shutil
import socket
import subprocess
import sys
import tarfile
from http.client import HTTPConnection
from pathlib import Path
from time import monotonic, sleep

import pytest
import yaml
from ambiente_implantacao import Operador, copias_do_operador, montar_ambiente

RAIZ = Path(__file__).resolve().parents[2]
IMPLANTAR = RAIZ / "scripts" / "implantar.sh"
REVERTER = RAIZ / "scripts" / "reverter.sh"
GIT = shutil.which("git") or "git"
BASH = shutil.which("bash") or "bash"
LIMITE_REPO_SINTETICO = 20 * 2**20
CAMINHOS_SINTETICOS = ("src/raio_x",)
GIT_ENV = {
    "GIT_AUTHOR_NAME": "Teste",
    "GIT_AUTHOR_EMAIL": "teste@example.invalid",
    "GIT_COMMITTER_NAME": "Teste",
    "GIT_COMMITTER_EMAIL": "teste@example.invalid",
}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 — git local num clone temporário.
        [GIT, "-C", str(repo), *args],
        env=montar_ambiente(repo.parent, **GIT_ENV),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.fixture(scope="module")
def repo(tmp_path_factory) -> Path:
    """Repositório sintético mínimo com v1.0.0 e v1.1.0; cada tag grava o próprio nome em VERSAO.

    Leva só o que as implantações executam de fato (src/raio_x: backup, restauração e app),
    extraído de `git archive HEAD`; clonar a árvore inteira custava centenas de MB por cópia.
    """
    destino = tmp_path_factory.mktemp("sintetico") / "sift"
    destino.mkdir()
    arquivo = subprocess.run(  # noqa: S603 — git local, caminho fixo do próprio repositório.
        [
            GIT,
            "-C",
            str(RAIZ),
            "archive",
            "--format=tar",
            "HEAD",
            "--",
            *CAMINHOS_SINTETICOS,
        ],
        env=montar_ambiente(destino.parent),
        capture_output=True,
        check=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(arquivo)) as tar:
        tar.extractall(destino, filter="data")
    _git(destino, "init", "--quiet")
    _git(destino, "add", "--all")
    _git(destino, "commit", "--quiet", "-m", "base sintética")
    for tag in ("v1.0.0", "v1.1.0"):
        (destino / "VERSAO").write_text(tag + "\n", encoding="utf-8")
        _git(destino, "add", "VERSAO")
        _git(destino, "commit", "--quiet", "-m", f"release {tag}")
        _git(destino, "tag", tag)
    return destino


@pytest.fixture
def ambiente(tmp_path, repo):
    raiz = tmp_path / "sift-local"
    saida = raiz / "saida"
    (saida / "lotes").mkdir(parents=True)
    (saida / "lotes" / "historico.json").write_text(
        '{"versao_esquema": 1, "ativo": null, "lotes": []}\n', encoding="utf-8"
    )
    (saida / "resultado.json").write_text("[]\n", encoding="utf-8")
    return {
        "raiz": raiz,
        "saida": saida,
        "repo": repo,
        "env": montar_ambiente(
            tmp_path,
            SIFT_LOCAL_ROOT=str(raiz),
            SIFT_REPO=str(repo),
            SIFT_PY=sys.executable,
            PREPARAR_CMD="true",
            SMOKE_CMD="test -f VERSAO",
        ),
    }


def _rodar(script: Path, env: dict, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — executa o script versionado em raiz temporária.
        [BASH, str(script), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _hash_pasta(pasta: Path) -> str:
    """SHA-256 independente do código do Sift: caminho relativo + bytes de cada arquivo."""
    resumo = hashlib.sha256()
    for arquivo in sorted(p for p in pasta.rglob("*") if p.is_file()):
        resumo.update(str(arquivo.relative_to(pasta)).encode() + b"\0")
        resumo.update(arquivo.read_bytes() + b"\0")
    return resumo.hexdigest()


def _versao_atual(raiz: Path) -> str:
    return (raiz / "atual" / "VERSAO").read_text(encoding="utf-8").strip()


def test_repositorio_sintetico_e_minimo(repo):
    """Guarda de custo: cada implantação extrai o repositório da fixture (tar + backup)."""
    total = sum(p.stat().st_size for p in repo.rglob("*") if p.is_file())

    assert total < LIMITE_REPO_SINTETICO, f"fixture com {total / 2**20:.0f} MiB"


def test_implanta_tag_com_backup_smoke_e_symlink(ambiente):
    resultado = _rodar(IMPLANTAR, ambiente["env"], "v1.0.0")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    raiz = ambiente["raiz"]
    assert (raiz / "atual").is_symlink()
    assert (raiz / "atual").resolve() == (raiz / "v1.0.0").resolve()
    assert _versao_atual(raiz) == "v1.0.0"
    backups = list((raiz / "backups").glob("*.tar.gz"))
    assert len(backups) == 1


def test_smoke_com_falha_aborta_a_troca_do_symlink(ambiente):
    env = ambiente["env"]
    raiz = ambiente["raiz"]
    assert _rodar(IMPLANTAR, env, "v1.0.0").returncode == 0

    resultado = _rodar(
        IMPLANTAR, {**env, "SMOKE_CMD": "echo smoke-quebrado >&2; exit 7"}, "v1.1.0"
    )

    assert resultado.returncode != 0
    assert "smoke" in (resultado.stdout + resultado.stderr).lower()
    assert _versao_atual(raiz) == "v1.0.0"
    assert not (raiz / "v1.1.0").exists()
    # Uma nova tentativa com smoke saudável não é barrada pela tentativa que falhou.
    assert _rodar(IMPLANTAR, env, "v1.1.0").returncode == 0
    assert _versao_atual(raiz) == "v1.1.0"


def _subir_app(raiz: Path, saida: Path) -> tuple[subprocess.Popen, int]:
    """Sobe o app a partir de `atual/` (código da versão implantada) numa porta livre."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
    env = montar_ambiente(raiz.parent, PYTHONPATH=str(raiz / "atual" / "src"))
    processo = subprocess.Popen(  # noqa: S603 — app local em loopback, sem credenciais.
        [
            sys.executable,
            "-m",
            "raio_x",
            "web",
            "--saida",
            str(saida),
            "--porta",
            str(porta),
        ],
        cwd=raiz / "atual",
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    limite = monotonic() + 30
    while monotonic() < limite and processo.poll() is None:
        conexao = HTTPConnection("127.0.0.1", porta, timeout=0.5)
        try:
            conexao.request("GET", "/api/status")
            if conexao.getresponse().status == 200:
                return processo, porta
        except OSError:
            pass  # processo ainda subindo
        finally:
            conexao.close()
        sleep(0.1)
    processo.terminate()
    pytest.fail("app da versão implantada não respondeu em /api/status")


@pytest.mark.allow_hosts(["127.0.0.1", "localhost"])  # app local em porta efêmera
def test_implanta_n_depois_n_mais_1_e_reverter_volta_versao_e_dados(ambiente):
    env = ambiente["env"]
    raiz = ambiente["raiz"]
    saida = ambiente["saida"]

    assert _rodar(IMPLANTAR, env, "v1.0.0").returncode == 0
    (saida / "lotes" / "lote-n.json").write_text(
        '{"lote": "feito em N"}\n', encoding="utf-8"
    )
    hash_antes_de_n1 = _hash_pasta(saida)

    assert _rodar(IMPLANTAR, env, "v1.1.0").returncode == 0
    assert _versao_atual(raiz) == "v1.1.0"
    # A versão N+1 escreve dados que a N não conhece.
    (saida / "resultado.json").write_text('[{"formato": "novo"}]\n', encoding="utf-8")
    (saida / "lotes" / "so-da-n1.json").write_text("{}\n", encoding="utf-8")
    assert _hash_pasta(saida) != hash_antes_de_n1

    resultado = _rodar(REVERTER, env)

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert _versao_atual(raiz) == "v1.0.0"
    assert _hash_pasta(saida) == hash_antes_de_n1
    # Os dados restaurados são os do backup feito antes da N+1 (conferido no próprio arquivo).
    backups = sorted((raiz / "backups").glob("*v1.1.0*.tar.gz"))
    assert len(backups) == 1
    extraido = ambiente["raiz"].parent / "extraido"
    with tarfile.open(backups[0]) as tar:
        tar.extractall(extraido, filter="data")
    assert _hash_pasta(extraido / "dados") == _hash_pasta(saida)
    # Nada foi apagado: os dados da N+1 ficaram ao lado, preservados.
    assert list(raiz.glob("saida.anterior-*/lotes/so-da-n1.json"))
    # E a versão N responde de verdade, lendo os dados restaurados.
    processo, porta = _subir_app(raiz, saida)
    try:
        conexao = HTTPConnection("127.0.0.1", porta, timeout=5)
        conexao.request("GET", "/api/status")
        resposta = conexao.getresponse()
        assert resposta.status == 200
        assert str(saida) in resposta.read().decode()
    finally:
        processo.terminate()
        processo.wait(timeout=10)


@pytest.fixture(params=["exportadas", "ausentes"])
def operador(request, tmp_path_factory, monkeypatch) -> Operador:
    """Terminal com e sem as variáveis do runbook. Peça antes de `ambiente`, que lê o terminal."""
    pasta = tmp_path_factory.mktemp("operador")
    return Operador(pasta, monkeypatch, exportar=request.param == "exportadas")


def test_issue_363_implantar_e_reverter_nao_tocam_a_pasta_do_terminal(
    operador, ambiente, tmp_path
):
    visto = tmp_path / "smoke.txt"
    env = {
        **ambiente["env"],
        "SMOKE_CMD": f'printf "%s\\n" "$SIFT_LOCAL_ROOT" "$SAIDA" "$PORTA" > {visto}',
    }

    for script, *args in ((IMPLANTAR, "v1.0.0"), (IMPLANTAR, "v1.1.0"), (REVERTER,)):
        resultado = _rodar(script, env, *args)
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    assert operador.retrato() == operador.antes, "a pasta do operador mudou"
    assert copias_do_operador(tmp_path) == [], "dados do operador na pasta do teste"
    assert visto.read_text(encoding="utf-8").splitlines() == [
        str(ambiente["raiz"]),
        str(ambiente["saida"]),
        "8000",
    ]


def test_issue_363_ambiente_dos_scripts_so_traz_o_path_do_terminal(
    monkeypatch, tmp_path
):
    for nome in ("PATH", "SAIDA", "SIFT_REPO", "STAGING_PY", "PREPARAR_CMD", "LANG"):
        monkeypatch.setenv(nome, "valor-do-terminal")

    assert montar_ambiente(tmp_path, PORTA="18001") == {
        "PATH": "valor-do-terminal",
        "HOME": str(tmp_path),
        "LANG": "C.UTF-8",
        "PORTA": "18001",
    }


@pytest.mark.parametrize("arquivo", [Path(__file__).name, "test_staging_local.py"])
def test_issue_363_todo_subprocesso_declara_o_ambiente(arquivo):
    """Um `os.environ` ou um subprocesso sem `env` devolveria o ambiente do terminal aos scripts."""
    fonte = Path(__file__).with_name(arquivo).read_text(encoding="utf-8")
    nos = list(ast.walk(ast.parse(fonte)))
    chamadas = [
        no
        for no in nos
        if isinstance(no, ast.Call)
        and isinstance(no.func, ast.Attribute)
        and isinstance(no.func.value, ast.Name)
        and no.func.value.id == "subprocess"
        and no.func.attr in {"run", "Popen"}
    ]
    sem_env = [
        no.lineno for no in chamadas if "env" not in {k.arg for k in no.keywords}
    ]
    herdados = [
        no.lineno
        for no in nos
        if isinstance(no, ast.Attribute) and ast.unparse(no) == "os.environ"
    ]

    assert chamadas
    assert sorted(sem_env + herdados) == [], f"linhas de {arquivo}"


def test_reverter_sem_versao_anterior_falha_sem_mexer_em_nada(ambiente):
    env = ambiente["env"]
    raiz = ambiente["raiz"]
    assert _rodar(IMPLANTAR, env, "v1.0.0").returncode == 0
    hash_dados = _hash_pasta(ambiente["saida"])

    resultado = _rodar(REVERTER, env)

    assert resultado.returncode != 0
    assert "anterior" in (resultado.stdout + resultado.stderr).lower()
    assert _versao_atual(raiz) == "v1.0.0"
    assert _hash_pasta(ambiente["saida"]) == hash_dados


@pytest.mark.parametrize(
    "tag", ["1.0.0", "v1.0", "latest", "v1.0.0; touch pwned", "v9.9.9"]
)
def test_tag_invalida_ou_inexistente_e_recusada(ambiente, tag):
    resultado = _rodar(IMPLANTAR, ambiente["env"], tag)

    assert resultado.returncode != 0
    assert not (ambiente["raiz"] / "atual").exists()
    assert not (ambiente["raiz"] / tag).exists()


def test_staging_usa_raiz_saida_e_porta_proprias_sem_tocar_a_producao(
    ambiente, tmp_path
):
    env = ambiente["env"]
    raiz = ambiente["raiz"]
    assert _rodar(IMPLANTAR, env, "v1.0.0").returncode == 0
    hash_producao = _hash_pasta(ambiente["saida"])

    raiz_staging = tmp_path / "sift-staging"
    saida_staging = raiz_staging / "saida"
    saida_staging.parent.mkdir()
    shutil.copytree(ambiente["saida"], saida_staging)
    registro = tmp_path / "smoke.env"
    staging = {
        **env,
        "SIFT_LOCAL_ROOT": str(raiz_staging),
        "SAIDA": str(saida_staging),
        "PORTA": "18001",
        "SMOKE_CMD": f'echo "$PORTA $SAIDA" > {registro}',
    }

    resultado = _rodar(IMPLANTAR, staging, "v1.1.0")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert registro.read_text(encoding="utf-8").split() == ["18001", str(saida_staging)]
    assert _versao_atual(raiz_staging) == "v1.1.0"
    assert _versao_atual(raiz) == "v1.0.0"
    assert _hash_pasta(ambiente["saida"]) == hash_producao
    assert list((raiz_staging / "backups").glob("*.tar.gz"))
    assert len(list((raiz / "backups").glob("*.tar.gz"))) == 1


# ------------------------------------------------------------------ release.yml
def test_release_yml_dispara_por_tag_semver_e_publica_web_dist():
    texto = (RAIZ / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    fluxo = yaml.safe_load(texto)
    gatilho = fluxo.get("on") or fluxo[True]  # PyYAML lê `on` como True

    assert gatilho["push"]["tags"] == ["v*.*.*"]
    assert "branches" not in gatilho["push"]
    assert fluxo["permissions"] == {"contents": "read"}
    assert "gh release create" in texto
    assert "--generate-notes" in texto
    assert re.search(r"web/dist", texto)


@pytest.mark.allow_hosts(["127.0.0.1", "localhost"])
def test_smoke_staging_sobe_app_instalado_e_le_copia_dos_dados(ambiente, tmp_path):
    env = ambiente["env"]
    assert _rodar(IMPLANTAR, env, "v1.0.0").returncode == 0
    producao = ambiente["saida"]
    antes = _hash_pasta(producao)
    staging = tmp_path / "staging"
    saida = staging / "dados"
    shutil.copytree(producao, saida)
    (saida / "marcador.txt").write_text("somente em staging", encoding="utf-8")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        porta = sock.getsockname()[1]
    registro = tmp_path / "smoke.txt"
    smoke = tmp_path / "smoke.py"
    smoke.write_text(
        r"""import os
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path
from time import monotonic, sleep

saida, porta = Path(os.environ["SAIDA"]), int(os.environ["PORTA"])
assert (saida / "marcador.txt").read_text() == "somente em staging"
assert Path("VERSAO").read_text().strip() == "v1.1.0"
env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(Path.cwd() / "src")}
with subprocess.Popen([sys.executable, "-m", "raio_x", "web", "--saida", str(saida), "--porta", str(porta)], env=env) as app:
    try:
        limite = monotonic() + 20
        while app.poll() is None and monotonic() < limite:
            conexao = HTTPConnection("127.0.0.1", porta, timeout=0.5)
            try:
                conexao.request("GET", "/api/status")
                resposta = conexao.getresponse()
                assert resposta.status == 200 and str(saida) in resposta.read().decode()
                Path(os.environ["REGISTRO_SMOKE"]).write_text(f"{porta}\n{saida}")
                break
            except OSError:
                sleep(0.05)
            finally:
                conexao.close()
        else:
            raise RuntimeError("app de staging não respondeu")
    finally:
        if app.poll() is None:
            app.terminate()
        app.wait(timeout=5)
""",
        encoding="utf-8",
    )
    resultado = _rodar(
        IMPLANTAR,
        {
            **env,
            "SIFT_LOCAL_ROOT": str(staging),
            "SAIDA": str(saida),
            "PORTA": str(porta),
            "CAMINHO_SMOKE": str(smoke),
            "REGISTRO_SMOKE": str(registro),
            "SMOKE_CMD": '"$SIFT_PY" "$CAMINHO_SMOKE"',
        },
        "v1.1.0",
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert registro.read_text().splitlines() == [str(porta), str(saida)]
    assert _versao_atual(ambiente["raiz"]) == "v1.0.0"
    assert _versao_atual(staging) == "v1.1.0"
    assert _hash_pasta(producao) == antes
