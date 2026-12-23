"""Staging local (#8). Scripts exercitados por subprocess, em raiz temporária e porta efêmera.

Nada toca `~/.local/share/sift-staging`: toda execução usa SIFT_LOCAL_ROOT ou um HOME em tmp_path. O preparo
pesado do implantar.sh (uv, npm, Chromium) entra por PREPARAR_CMD e SMOKE_CMD, como no EF.17.
A "versão implantada" dos testes NÃO traz scripts/staging-servidor.py: como a main de hoje, ela é
servida pelo servidor do diretório de scripts.
"""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from http.client import HTTPConnection
from pathlib import Path

import pytest
from ambiente_implantacao import Operador, copias_do_operador

RAIZ = Path(__file__).resolve().parents[2]
SCRIPTS = RAIZ / "scripts"
STAGING = SCRIPTS / "staging.sh"
ATUALIZAR = SCRIPTS / "staging-atualizar.sh"
SERVIDOR = SCRIPTS / "staging-servidor.py"
VERIFICAR = SCRIPTS / "staging-verificar.py"
GIT = shutil.which("git") or "git"
BASH = shutil.which("bash") or "bash"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "Teste",
    "GIT_AUTHOR_EMAIL": "teste@example.invalid",
    "GIT_COMMITTER_NAME": "Teste",
    "GIT_COMMITTER_EMAIL": "teste@example.invalid",
}
ARQUIVOS_DA_VERSAO = (
    "src/raio_x",
    "scripts/staging-lote-exemplo.csv",
    "tests/e2e/sites",
    "data/portfolio_padrao.csv",
)
pytestmark = pytest.mark.allow_hosts(["127.0.0.1", "localhost"])


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 — git local num repositório temporário.
        [GIT, "-C", str(repo), *args],
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _porta_livre() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _rodar(
    script: Path, env: dict, *args: str, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — executa o script versionado em raiz temporária.
        [BASH, str(script), *args],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


def _get(porta: int, caminho: str) -> dict:
    conexao = HTTPConnection("127.0.0.1", porta, timeout=5)
    try:
        conexao.request("GET", caminho)
        return json.loads(conexao.getresponse().read())
    finally:
        conexao.close()


def _extrair_versao(destino: Path) -> None:
    """Materializa uma 'versão implantada' mínima: o que o servidor de staging lê em disco."""
    for caminho in ARQUIVOS_DA_VERSAO:
        origem = RAIZ / caminho
        alvo = destino / caminho
        alvo.parent.mkdir(parents=True, exist_ok=True)
        if origem.is_dir():
            shutil.copytree(origem, alvo, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(origem, alvo)
    (destino / "web" / "dist" / "assets").mkdir(parents=True)
    (destino / "web" / "dist" / "assets" / "vazio.txt").write_text(
        "", encoding="utf-8"
    )  # git ignora pasta vazia
    (destino / "web" / "dist" / "index.html").write_text(
        "<!doctype html>", encoding="utf-8"
    )


@pytest.fixture
def staging(tmp_path):
    raiz = tmp_path / "sift-staging"
    versao = raiz / "v0.0.0-stg.teste"
    _extrair_versao(versao)
    (versao / ".implantacao").write_text(
        "tag=v0.0.0-stg.teste\ncommit=abc\n", encoding="utf-8"
    )
    (raiz / "atual").symlink_to(versao.name)
    porta = _porta_livre()
    env = {
        **os.environ,
        "SIFT_LOCAL_ROOT": str(raiz),
        "PORTA": str(porta),
        "STAGING_PY": sys.executable,
        "STAGING_NICE": "0",
        "STAGING_ESPERA_S": "300",
        "HOME": str(tmp_path),
    }
    yield {"raiz": raiz, "porta": porta, "env": env}
    _rodar(STAGING, env, "parar")


def test_subir_escuta_so_em_loopback_roda_lote_e_para(staging):
    env, porta = staging["env"], staging["porta"]

    subida = _rodar(STAGING, env, "subir")
    assert subida.returncode == 0, subida.stdout + subida.stderr
    assert _get(porta, "/staging/versao") == {
        "tag": "v0.0.0-stg.teste",
        "commit": "abc",
        "ia": "simulada",
        "escuta": "127.0.0.1",
    }
    escuta = _rodar(STAGING, env, "escuta")
    assert escuta.returncode == 0, escuta.stdout + escuta.stderr
    assert "LISTEN do PID" in escuta.stdout and f"127.0.0.1:{porta}" in escuta.stdout
    lote = _rodar(STAGING, env, "lote", "1")
    assert lote.returncode == 0, lote.stdout + lote.stderr
    fila = _get(porta, "/api/fila")
    assert fila["resumo"]["total"] == 2
    assert _get(porta, "/api/status")["ia"]["configurado"] is True
    assert "Já no ar" in _rodar(STAGING, env, "subir").stdout

    parada = _rodar(STAGING, env, "parar")
    assert parada.returncode == 0, parada.stdout + parada.stderr
    assert _rodar(STAGING, env, "status").returncode == 3
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", porta), timeout=1)


@pytest.fixture(params=["exportadas", "ausentes"])
def operador(request, tmp_path_factory, monkeypatch) -> Operador:
    """Terminal com e sem as variáveis do runbook. Peça antes de `staging`, que lê o terminal."""
    pasta = tmp_path_factory.mktemp("operador")
    return Operador(pasta, monkeypatch, exportar=request.param == "exportadas")


def test_issue_363_staging_nao_toca_a_pasta_do_terminal(operador, staging, tmp_path):
    for args in (("subir",), ("lote", "1"), ("parar",)):
        resultado = _rodar(STAGING, staging["env"], *args)
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr

    assert operador.retrato() == operador.antes, "a pasta do operador mudou"
    assert copias_do_operador(tmp_path) == [], "dados do operador na pasta do teste"
    assert list((staging["raiz"] / "saida" / "lotes").glob("*/entrada.csv"))


def test_subir_recusa_porta_ocupada_e_porta_invalida(staging):
    with socket.socket() as ocupada:
        ocupada.bind(("127.0.0.1", 0))
        ocupada.listen()
        env = {**staging["env"], "PORTA": str(ocupada.getsockname()[1])}
        resultado = _rodar(STAGING, env, "subir")
    assert resultado.returncode != 0
    assert "em uso" in resultado.stderr

    invalida = _rodar(STAGING, {**staging["env"], "PORTA": "80"}, "status")
    assert invalida.returncode != 0
    assert "PORTA inválida" in invalida.stderr


def test_servidor_recusa_chave_real_e_cli_local(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
    base = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")} | {
        "PYTHONPATH": str(RAIZ / "src")
    }
    casos = (
        ("OPENAI_API_KEY", "sk-real-marcador", "OPENAI_API_KEY não é fictícia"),
        ("SIFT_ALLOW_LOCAL_CLI", "1", "SIFT_ALLOW_LOCAL_CLI=1 é proibido"),
    )
    for nome, valor, mensagem in casos:
        resultado = subprocess.run(  # noqa: S603 — entrypoint versionado, saída em tmp_path.
            [
                sys.executable,
                str(SERVIDOR),
                "--saida",
                str(tmp_path / "s"),
                "--porta",
                "1",
                "--dist",
                str(dist),
            ],
            env={**base, nome: valor},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert resultado.returncode == 1, resultado.stdout + resultado.stderr
        assert mensagem in resultado.stderr
        assert "sk-real-marcador" not in resultado.stdout + resultado.stderr
    assert not (tmp_path / "s").exists(), "a recusa vem antes de qualquer escrita"


def test_servidor_bloqueia_saida_externa_e_coleta_fora_do_mapa():
    codigo = (
        "import importlib.util, socket, sys\n"
        f"sys.path.insert(0, {str(RAIZ / 'src')!r})\n"
        f"spec = importlib.util.spec_from_file_location('stg', {str(SERVIDOR)!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "m.bloquear_saida_externa()\n"
        "for alvo in (('93.184.216.34', 80), ('exemplo.invalid', 80)):\n"
        "    try:\n"
        "        socket.create_connection(alvo, timeout=1)\n"
        "    except OSError as e:\n"
        "        assert 'bloqueada' in str(e), e\n"
        "    else:\n"
        "        raise SystemExit('conexão externa não foi bloqueada')\n"
        "try:\n"
        "    m.buscar_sintetico('https://www.example-real.com.br/')\n"
        "except ValueError:\n"
        "    print('ok')\n"
    )
    resultado = subprocess.run(  # noqa: S603 — interpretador atual, código fixo deste teste.
        [sys.executable, "-c", codigo],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert resultado.stdout.strip() == "ok"


def test_verificar_falha_quando_escuta_fora_de_loopback():
    with socket.socket() as sock:
        sock.bind(("0.0.0.0", 0))  # noqa: S104 — o teste precisa de um socket aberto de propósito.
        sock.listen()
        porta = sock.getsockname()[1]
        resultado = subprocess.run(  # noqa: S603 — script versionado, PID deste processo.
            [
                sys.executable,
                str(VERIFICAR),
                "escuta",
                "--pid",
                str(os.getpid()),
                "--porta",
                str(porta),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    assert resultado.returncode == 1
    assert f"0.0.0.0:{porta}" in resultado.stdout
    assert "FALHA" in resultado.stdout


@pytest.fixture
def repo_origem(tmp_path):
    """Repositório sintético com os arquivos que o staging executa, sem rede e sem GitHub."""
    destino = tmp_path / "origem"
    destino.mkdir()
    _extrair_versao(destino)
    _git(destino, "init", "--quiet", "-b", "main")
    _git(destino, "add", "--all", "--force")
    _git(destino, "commit", "--quiet", "-m", "base")
    return destino


def test_atualizar_implanta_ref_e_reverter_volta_a_versao_anterior(
    tmp_path, repo_origem
):
    raiz = tmp_path / "sift-staging"
    porta = _porta_livre()
    env = {
        **os.environ,
        "SIFT_LOCAL_ROOT": str(raiz),
        "SIFT_STAGING_FONTE": str(repo_origem),
        "PORTA": str(porta),
        "STAGING_PY": sys.executable,
        "SIFT_PY": sys.executable,
        "STAGING_NICE": "0",
        "STAGING_ESPERA_S": "300",
        "PREPARAR_CMD": "true",
        "SMOKE_CMD": "test -f src/raio_x/web/app.py",
        "HOME": str(tmp_path),
    }
    try:
        primeira = _rodar(ATUALIZAR, env, "main")
        assert primeira.returncode == 0, primeira.stdout + primeira.stderr
        commit_a = _git(repo_origem, "rev-parse", "HEAD")
        tag_a = f"v0.0.0-stg.{commit_a[:12]}"
        assert _get(porta, "/staging/versao")["tag"] == tag_a
        assert _get(porta, "/staging/versao")["arvore"] == _git(
            repo_origem, "rev-parse", "HEAD^{tree}"
        )
        assert (raiz / "atual").resolve() == (raiz / tag_a).resolve()

        repetida = _rodar(ATUALIZAR, env, "main")
        assert repetida.returncode == 0
        assert "Nada a fazer" in repetida.stdout

        (repo_origem / "NOVIDADE").write_text("v2\n", encoding="utf-8")
        _git(repo_origem, "add", "NOVIDADE")
        _git(repo_origem, "commit", "--quiet", "-m", "novidade")
        tag_b = f"v0.0.0-stg.{_git(repo_origem, 'rev-parse', 'HEAD')[:12]}"
        segunda = _rodar(ATUALIZAR, env, "main")
        assert segunda.returncode == 0, segunda.stdout + segunda.stderr
        assert _get(porta, "/staging/versao")["tag"] == tag_b

        volta = _rodar(STAGING, env, "reverter")
        assert volta.returncode == 0, volta.stdout + volta.stderr
        assert _get(porta, "/staging/versao")["tag"] == tag_a
        assert (raiz / "atual").resolve() == (raiz / tag_a).resolve()
        assert (
            _git(raiz / "fonte.git", "tag", "--list", "v0.0.0-stg.*").count("\n") == 1
        )
    finally:
        _rodar(STAGING, env, "parar")


def test_atualizar_com_smoke_que_falha_mantem_a_versao_no_ar(tmp_path, repo_origem):
    raiz = tmp_path / "sift-staging"
    porta = _porta_livre()
    env = {
        **os.environ,
        "SIFT_LOCAL_ROOT": str(raiz),
        "SIFT_STAGING_FONTE": str(repo_origem),
        "PORTA": str(porta),
        "STAGING_PY": sys.executable,
        "SIFT_PY": sys.executable,
        "STAGING_NICE": "0",
        "STAGING_ESPERA_S": "300",
        "PREPARAR_CMD": "true",
        "SMOKE_CMD": "test -f src/raio_x/web/app.py",
        "HOME": str(tmp_path),
    }
    try:
        inicial = _rodar(ATUALIZAR, env, "main")
        assert inicial.returncode == 0, inicial.stdout + inicial.stderr
        tag_a = _get(porta, "/staging/versao")["tag"]
        (repo_origem / "NOVIDADE").write_text("v2\n", encoding="utf-8")
        _git(repo_origem, "add", "NOVIDADE")
        _git(repo_origem, "commit", "--quiet", "-m", "novidade")

        falha = _rodar(ATUALIZAR, {**env, "SMOKE_CMD": "false"}, "main")

        assert falha.returncode != 0
        assert _get(porta, "/staging/versao")["tag"] == tag_a
        assert (raiz / "atual").resolve() == (raiz / tag_a).resolve()
    finally:
        _rodar(STAGING, env, "parar")


@pytest.mark.parametrize("ref", ["-x", "main;id", "a b"])
def test_atualizar_recusa_ref_invalido(tmp_path, ref):
    env = {**os.environ, "SIFT_LOCAL_ROOT": str(tmp_path / "r"), "HOME": str(tmp_path)}

    resultado = _rodar(ATUALIZAR, env, ref)

    assert resultado.returncode != 0
    assert "inválido" in resultado.stderr or "Uso" in resultado.stderr


@pytest.fixture
def fluxo(tmp_path, repo_origem):
    """Atualizar/reverter com fonte sintética e a raiz PADRÃO (sem SIFT_LOCAL_ROOT no ambiente)."""
    raiz = tmp_path / ".local" / "share" / "sift-staging"
    env = {
        **{
            k: v for k, v in os.environ.items() if k not in {"SIFT_LOCAL_ROOT", "SAIDA"}
        },
        "SIFT_STAGING_FONTE": str(repo_origem),
        "PORTA": str(_porta_livre()),
        "STAGING_PY": sys.executable,
        "SIFT_PY": sys.executable,
        "STAGING_NICE": "0",
        "STAGING_ESPERA_S": "300",
        "PREPARAR_CMD": "true",
        "SMOKE_CMD": "test -f src/raio_x/web/app.py",
        "HOME": str(tmp_path),
    }
    yield {"raiz": raiz, "porta": int(env["PORTA"]), "env": env, "origem": repo_origem}
    _rodar(STAGING, env, "parar")


def _novo_commit(repo: Path, nome: str = "NOVIDADE") -> str:
    (repo / nome).write_text("v2\n", encoding="utf-8")
    _git(repo, "add", nome)
    _git(repo, "commit", "--quiet", "-m", nome)
    return f"v0.0.0-stg.{_git(repo, 'rev-parse', 'HEAD')[:12]}"


def _pid(raiz: Path) -> str:
    return (raiz / "run" / "staging.pid").read_text(encoding="utf-8").strip()


def test_reverter_recusado_nao_derruba_o_servico_no_ar(fluxo):
    env, porta, raiz = fluxo["env"], fluxo["porta"], fluxo["raiz"]
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    tag = _get(porta, "/staging/versao")["tag"]
    pid = _pid(raiz)

    # Primeira implantação: não há versão anterior, então a reversão é recusada.
    recusada = _rodar(STAGING, env, "reverter")

    assert recusada.returncode != 0
    assert "não há versão anterior" in recusada.stderr
    assert _rodar(STAGING, env, "status").returncode == 0
    assert _get(porta, "/staging/versao")["tag"] == tag
    assert _pid(raiz) == pid, "a recusa não deve nem reiniciar o serviço"


def test_reverter_que_falha_na_restauracao_religa_a_versao_atual(fluxo):
    env, porta, raiz = fluxo["env"], fluxo["porta"], fluxo["raiz"]
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    _novo_commit(fluxo["origem"])
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    tag_b = _get(porta, "/staging/versao")["tag"]
    backup = Path((raiz / "estado" / "backup").read_text(encoding="utf-8").strip())
    backup.write_bytes(
        b"isto nao e um backup"
    )  # a conferência prévia passa, a restauração não

    falha = _rodar(STAGING, env, "reverter")

    assert falha.returncode != 0
    assert "religando a versão atual" in falha.stderr
    assert _rodar(STAGING, env, "status").returncode == 0
    assert _get(porta, "/staging/versao")["tag"] == tag_b
    assert (raiz / "atual").resolve() == (raiz / tag_b).resolve()


def test_versao_nova_que_nao_sobe_volta_sozinha_para_a_anterior(fluxo):
    env, porta, raiz = fluxo["env"], fluxo["porta"], fluxo["raiz"]
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    tag_a = _get(porta, "/staging/versao")["tag"]
    origem = fluxo["origem"]
    _git(origem, "rm", "--quiet", "--force", "web/dist/index.html")
    _git(origem, "commit", "--quiet", "-m", "quebra o front")

    falha = _rodar(ATUALIZAR, env, "main")

    assert falha.returncode != 0
    assert "Voltando automaticamente" in falha.stderr
    assert _rodar(STAGING, env, "status").returncode == 0
    assert _get(porta, "/staging/versao")["tag"] == tag_a
    assert (raiz / "atual").resolve() == (raiz / tag_a).resolve()


def test_implantacao_nao_herda_o_ambiente_do_operador(fluxo, tmp_path):
    env = fluxo["env"]
    visto = tmp_path / "ambiente-do-preparo.txt"
    env |= {
        "SIFT_MARCADOR_PRIVADO": "marcador-que-nao-pode-passar",
        "GITHUB_TOKEN": "marcador-token",
        "PREPARAR_CMD": f"env > {visto}",
    }

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    ambiente = visto.read_text(encoding="utf-8")
    assert "PATH=" in ambiente and "SIFT_REPO=" in ambiente
    assert "marcador-que-nao-pode-passar" not in ambiente
    assert "marcador-token" not in ambiente
    assert "OPENAI_API_KEY=ficticia-staging" in ambiente


# Marcador sintético: não é chave, não chama provedor nenhum.
MARCADOR_SINTETICO = "marcador-sintetico-nao-e-chave"
VARIAVEIS_RESERVADAS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_BASE_URL",
    "SIFT_ALLOW_LOCAL_CLI",
    "SIFT_PRECOS_IA_ARQUIVO",
    "SIFT_REPO",
    "PYTHON_DOTENV_DISABLED",
    "PYTHONPATH",
    "LANG",
    "DATABASE_URL",
)


@pytest.mark.parametrize("nome", VARIAVEIS_RESERVADAS)
def test_lista_extra_nao_substitui_ia_nem_configuracao(fluxo, tmp_path, nome):
    env, raiz = fluxo["env"], fluxo["raiz"]
    visto = tmp_path / "ambiente-do-preparo.txt"
    env |= {
        nome: MARCADOR_SINTETICO,
        "STAGING_DEPLOY_ENV": nome,
        "PREPARAR_CMD": f"env > {visto}",
    }

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert f"STAGING_DEPLOY_ENV: '{nome}' é reservada" in resultado.stderr
    assert "O serviço não foi tocado." in resultado.stderr
    assert MARCADOR_SINTETICO not in resultado.stdout + resultado.stderr
    assert not visto.exists(), "o preparo não pode rodar"
    assert not raiz.exists(), "a recusa vem antes de criar qualquer coisa"


def test_lista_extra_recusada_mantem_o_servico_no_ar(fluxo, tmp_path):
    env, porta, raiz = fluxo["env"], fluxo["porta"], fluxo["raiz"]
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    tag, pid = _get(porta, "/staging/versao")["tag"], _pid(raiz)
    _novo_commit(fluxo["origem"])

    recusada = _rodar(
        ATUALIZAR,
        env
        | {
            "OPENAI_API_KEY": MARCADOR_SINTETICO,
            "STAGING_DEPLOY_ENV": "OPENAI_API_KEY",
        },
        "main",
    )

    assert recusada.returncode == 1
    assert "é reservada" in recusada.stderr
    assert _get(porta, "/staging/versao")["tag"] == tag
    assert _pid(raiz) == pid
    assert (raiz / "atual").resolve() == (raiz / tag).resolve()


def test_lista_extra_so_repassa_nomes_permitidos(fluxo, tmp_path):
    env = fluxo["env"]
    visto = tmp_path / "ambiente-do-preparo.txt"

    fora = _rodar(ATUALIZAR, env | {"STAGING_DEPLOY_ENV": "MINHA_VARIAVEL"}, "main")
    assert fora.returncode == 1
    assert "'MINHA_VARIAVEL' está fora da lista permitida" in fora.stderr

    aceita = _rodar(
        ATUALIZAR,
        env
        | {
            "STAGING_DEPLOY_ENV": "TZ",
            "TZ": "UTC",
            "LANG": "xx_XX.marcador",
            "PREPARAR_CMD": f"env > {visto}",
        },
        "main",
    )
    assert aceita.returncode == 0, aceita.stdout + aceita.stderr
    ambiente = visto.read_text(encoding="utf-8").splitlines()
    assert "TZ=UTC" in ambiente
    # Os valores fixos vêm por último e vencem o que o operador tiver no ambiente.
    assert "LANG=C.UTF-8" in ambiente and "xx_XX.marcador" not in "\n".join(ambiente)
    assert "OPENAI_API_KEY=ficticia-staging" in ambiente
    assert "SIFT_ALLOW_LOCAL_CLI=0" in ambiente
    assert "PYTHON_DOTENV_DISABLED=1" in ambiente


def test_atribuicao_na_lista_extra_nao_imprime_o_valor(fluxo):
    env, raiz = fluxo["env"], fluxo["raiz"]
    env["STAGING_DEPLOY_ENV"] = f"OPENAI_API_KEY={MARCADOR_SINTETICO}"

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 1
    assert "item inválido na posição 1" in resultado.stderr
    assert "O serviço não foi tocado." in resultado.stderr
    assert MARCADOR_SINTETICO not in resultado.stdout + resultado.stderr
    assert "OPENAI_API_KEY" not in resultado.stdout + resultado.stderr
    assert not raiz.exists()


def test_curinga_na_lista_extra_nao_e_expandido(fluxo, tmp_path):
    env, raiz = fluxo["env"], fluxo["raiz"]
    cwd = tmp_path / "diretorio-de-trabalho"
    cwd.mkdir()
    for nome in ("ARQUIVO_SINTETICO_A", "ARQUIVO_SINTETICO_B"):
        (cwd / nome).write_text("x", encoding="utf-8")
    env["STAGING_DEPLOY_ENV"] = "*"

    resultado = _rodar(ATUALIZAR, env, "main", cwd=cwd)

    assert resultado.returncode == 1
    assert "item inválido na posição 1" in resultado.stderr
    saida = resultado.stdout + resultado.stderr
    assert "ARQUIVO_SINTETICO" not in saida
    assert not raiz.exists()


@pytest.mark.parametrize(
    ("valor", "posicao"),
    [
        ("a b", 1),  # separado em dois nomes válidos: recusados pela lista permitida
        ("TZ,$(x)", 2),
        ("TZ UV_CACHE_DIR *", 3),
        ("UV_X,,TZ", 2),
        ("TZ\nUV_X", 1),
        ("=valor", 1),
        ("1ABC", 1),
    ],
)
def test_forma_invalida_na_lista_extra_e_recusada_sem_eco(fluxo, valor, posicao):
    env, raiz = fluxo["env"], fluxo["raiz"]
    env["STAGING_DEPLOY_ENV"] = valor

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "O serviço não foi tocado." in resultado.stderr
    assert not raiz.exists()
    if valor == "a b":
        assert "'a' está fora da lista permitida" in resultado.stderr
        return
    assert f"item inválido na posição {posicao}" in resultado.stderr
    assert "valor" not in resultado.stdout + resultado.stderr
    assert "1ABC" not in resultado.stdout + resultado.stderr


@pytest.mark.parametrize("valor", ["$(touch SENTINELA)", "`touch SENTINELA`"])
def test_substituicao_de_comando_na_lista_extra_nao_executa(fluxo, tmp_path, valor):
    env = fluxo["env"]
    cwd = tmp_path / "diretorio-de-trabalho"
    cwd.mkdir()
    env["STAGING_DEPLOY_ENV"] = valor

    resultado = _rodar(ATUALIZAR, env, "main", cwd=cwd)

    assert resultado.returncode == 1
    assert "item inválido na posição 1" in resultado.stderr
    assert "SENTINELA" not in resultado.stdout + resultado.stderr
    assert not (cwd / "SENTINELA").exists(), "o comando não pode ter rodado"
    assert not list(tmp_path.rglob("SENTINELA"))


def test_lista_extra_com_virgula_e_espaco_repassa_so_nomes_permitidos(fluxo, tmp_path):
    env = fluxo["env"]
    visto = tmp_path / "ambiente-do-preparo.txt"
    env |= {
        "STAGING_DEPLOY_ENV": "TZ, UV_NO_PROGRESS CI",
        "TZ": "UTC",
        "UV_NO_PROGRESS": "1",
        "CI": "true",
        "PREPARAR_CMD": f"env > {visto}",
    }

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    ambiente = visto.read_text(encoding="utf-8").splitlines()
    assert {"TZ=UTC", "UV_NO_PROGRESS=1", "CI=true"} <= set(ambiente)


def test_origem_com_senha_nunca_e_impressa_nem_gravada(fluxo):
    env, raiz = fluxo["env"], fluxo["raiz"]
    env["SIFT_STAGING_FONTE"] = (
        f"http://usuario:segredo-da-url@127.0.0.1:{_porta_livre()}/Sift.git"
    )

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode != 0
    assert "o serviço não foi tocado" in resultado.stderr
    assert "segredo-da-url" not in resultado.stdout + resultado.stderr
    for arquivo in raiz.rglob("*"):
        if arquivo.is_file() and arquivo.stat().st_size < 1_000_000:
            assert b"segredo-da-url" not in arquivo.read_bytes(), arquivo


# Marcador sintético de credencial: não é segredo de ninguém. Onde ele aparecer, vazou.
SEGREDO = "marcador-credencial-sintetica"
ORIGEM_FIXA = "fixture.example.invalid"
HTTPS_FIXA = f"https://{ORIGEM_FIXA}"


def _lido(raiz: Path) -> str:
    """Tudo o que ficou em disco na raiz do staging, para procurar o marcador."""
    return "\n".join(
        arquivo.read_text(encoding="utf-8", errors="replace")
        for arquivo in raiz.rglob("*")
        if arquivo.is_file()
        and not arquivo.is_symlink()
        and arquivo.stat().st_size < 1_000_000
        and not {".venv", "src", "web", "tests", "data", "scripts"} & set(arquivo.parts)
    )


def _reescrever_origem(env: dict, url: str, destino: Path) -> None:
    """Faz o git trocar `url` pelo repositório local: a busca funciona, o script só vê a URL.

    A regra vai no ambiente do subprocesso (GIT_CONFIG_COUNT), não em ~/.gitconfig: o teste passa
    também com HOME vazio e GIT_CONFIG_GLOBAL=/dev/null.
    """
    env["GIT_CONFIG_COUNT"] = "1"
    env["GIT_CONFIG_KEY_0"] = f"url.{destino}.insteadOf"
    env["GIT_CONFIG_VALUE_0"] = url


@pytest.mark.parametrize(
    ("url", "publico"),
    [
        (f"https://{ORIGEM_FIXA}/repo.git?access_token={SEGREDO}", HTTPS_FIXA),
        (f"https://{ORIGEM_FIXA}/repo.git?x=1#{SEGREDO}", HTTPS_FIXA),
        (f"https://usuario:{SEGREDO}@{ORIGEM_FIXA}/repo.git", HTTPS_FIXA),
        (f"https://{ORIGEM_FIXA}:8443/repo.git?sig={SEGREDO}", f"{HTTPS_FIXA}:8443"),
        (f"https://{ORIGEM_FIXA}/{SEGREDO}/repo.git", HTTPS_FIXA),
        (f"https://{ORIGEM_FIXA}?token={SEGREDO}", HTTPS_FIXA),
        (f"ssh://git:{SEGREDO}@{ORIGEM_FIXA}/repo.git", f"ssh://{ORIGEM_FIXA}"),
        (f"usuario@{ORIGEM_FIXA}:{SEGREDO}/repo.git", f"ssh://{ORIGEM_FIXA}"),
    ],
)
def test_issue_8_origem_com_parametros_na_url_nao_vai_ao_terminal_nem_ao_log(
    fluxo, tmp_path, url, publico
):
    env, raiz = fluxo["env"], fluxo["raiz"]
    env["SIFT_STAGING_FONTE"] = url
    _reescrever_origem(env, url, fluxo["origem"])

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert SEGREDO not in resultado.stdout + resultado.stderr
    registro = (raiz / "logs" / "atualizacoes.log").read_text(encoding="utf-8")
    assert f"fonte={publico}" in registro, registro
    assert "Buscando main em " + publico in resultado.stdout
    assert SEGREDO not in _lido(raiz), "nem o log, nem o espelho, nem o FETCH_HEAD"
    assert not (raiz / "fonte.git" / "FETCH_HEAD").exists()


@pytest.mark.parametrize(
    "url",
    [
        f"http://127.0.0.1:{{porta}}/Sift.git?token={SEGREDO}",
        f"http://usuario:{SEGREDO}@127.0.0.1:{{porta}}/{SEGREDO}/Sift.git?k={SEGREDO}",
    ],
)
def test_issue_8_busca_que_falha_nao_repete_a_url_nem_a_saida_do_git(fluxo, url):
    env, raiz = fluxo["env"], fluxo["raiz"]
    porta = _porta_livre()
    env["SIFT_STAGING_FONTE"] = url.format(porta=porta)

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 1
    assert (
        f"não consegui buscar 'main' em http://127.0.0.1:{porta};" in resultado.stderr
    )
    assert "o serviço não foi tocado" in resultado.stderr
    assert SEGREDO not in resultado.stdout + resultado.stderr
    assert SEGREDO not in _lido(raiz)


@pytest.mark.parametrize(
    "fonte",
    [
        f"--upload-pack=touch SENTINELA-{SEGREDO}",
        f"-c core.x={SEGREDO}",
        f"ext::sh -c 'touch SENTINELA-{SEGREDO}'",
        f"https://{ORIGEM_FIXA}/repo.git\nsegunda-linha-{SEGREDO}",
        f"https://{ORIGEM_FIXA}/a b?{SEGREDO}",
    ],
)
def test_issue_8_fonte_com_forma_perigosa_e_recusada_sem_eco(fluxo, tmp_path, fonte):
    env, raiz = fluxo["env"], fluxo["raiz"]
    env["SIFT_STAGING_FONTE"] = fonte
    cwd = tmp_path / "diretorio-de-trabalho"
    cwd.mkdir()

    resultado = _rodar(ATUALIZAR, env, "main", cwd=cwd)

    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "SIFT_STAGING_FONTE: origem recusada" in resultado.stderr
    assert "O serviço não foi tocado." in resultado.stderr
    assert SEGREDO not in resultado.stdout + resultado.stderr
    assert not raiz.exists()
    assert not list(tmp_path.rglob("SENTINELA*")), "nada pode ter executado"


def test_issue_8_ref_invalido_nao_e_repetido_na_mensagem(tmp_path):
    env = {**os.environ, "SIFT_LOCAL_ROOT": str(tmp_path / "r"), "HOME": str(tmp_path)}

    resultado = _rodar(ATUALIZAR, env, f"main;{SEGREDO}")

    assert resultado.returncode == 1
    assert "ref inválido" in resultado.stderr
    assert SEGREDO not in resultado.stdout + resultado.stderr


@pytest.mark.parametrize(
    ("nome", "valor"),
    [
        ("http_proxy", f"http://usuario:{SEGREDO}@proxy.example.invalid:3128"),
        ("HTTPS_PROXY", f"https://proxy.example.invalid:3128/?senha={SEGREDO}"),
        ("https_proxy", f"usuario:{SEGREDO}@proxy.example.invalid:3128"),
        ("HTTP_PROXY", f"http://proxy.example.invalid:3128/{SEGREDO}"),
        ("HTTP_PROXY", f"proxy.example.invalid:3128\n{SEGREDO}"),
        ("no_proxy", f"localhost,usuario:{SEGREDO}@interno.example.invalid"),
    ],
)
def test_issue_8_proxy_com_credencial_ou_formato_invalido_e_recusado_sem_eco(
    fluxo, tmp_path, nome, valor
):
    env, raiz = fluxo["env"], fluxo["raiz"]
    visto = tmp_path / "ambiente-do-preparo.txt"
    env |= {nome: valor, "PREPARAR_CMD": f"env > {visto}"}

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert f"'{nome}': valor recusado" in resultado.stderr
    assert "O serviço não foi tocado." in resultado.stderr
    assert SEGREDO not in resultado.stdout + resultado.stderr
    assert not visto.exists(), "o preparo não pode rodar"
    assert not raiz.exists()


def test_issue_8_proxy_recusado_mantem_o_servico_no_ar(fluxo):
    env, porta, raiz = fluxo["env"], fluxo["porta"], fluxo["raiz"]
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    tag, pid = _get(porta, "/staging/versao")["tag"], _pid(raiz)
    _novo_commit(fluxo["origem"])

    recusada = _rodar(
        ATUALIZAR,
        env | {"https_proxy": f"http://u:{SEGREDO}@p.example.invalid"},
        "main",
    )

    assert recusada.returncode == 1
    assert SEGREDO not in recusada.stdout + recusada.stderr
    assert _get(porta, "/staging/versao")["tag"] == tag
    assert _pid(raiz) == pid


def test_issue_8_proxy_sem_credencial_e_repassado_ao_preparo(fluxo, tmp_path):
    env = fluxo["env"]
    visto = tmp_path / "ambiente-do-preparo.txt"
    env |= {
        "http_proxy": "http://proxy.example.invalid:3128",
        "HTTPS_PROXY": "proxy.example.invalid:3128",
        "no_proxy": "localhost,127.0.0.1,.example.invalid",
        "PREPARAR_CMD": f"env > {visto}",
    }

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    ambiente = visto.read_text(encoding="utf-8").splitlines()
    assert "http_proxy=http://proxy.example.invalid:3128" in ambiente
    assert "HTTPS_PROXY=proxy.example.invalid:3128" in ambiente
    assert "no_proxy=localhost,127.0.0.1,.example.invalid" in ambiente


@pytest.mark.parametrize(
    ("nome", "valor"),
    [
        ("UV_INDEX_URL", f"https://usuario:{SEGREDO}@indice.example.invalid/simple"),
        ("PIP_INDEX_URL", f"https://indice.example.invalid/simple?token={SEGREDO}"),
        ("npm_config_registry", f"https://registro.example.invalid/#{SEGREDO}"),
        ("PIP_PROXY", f"http://usuario:{SEGREDO}@proxy.example.invalid:3128"),
    ],
)
def test_issue_8_variavel_extra_permitida_com_credencial_na_url_e_recusada(
    fluxo, tmp_path, nome, valor
):
    env, raiz = fluxo["env"], fluxo["raiz"]
    visto = tmp_path / "ambiente-do-preparo.txt"
    env |= {nome: valor, "STAGING_DEPLOY_ENV": nome, "PREPARAR_CMD": f"env > {visto}"}

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert f"'{nome}': valor recusado" in resultado.stderr
    assert SEGREDO not in resultado.stdout + resultado.stderr
    assert not visto.exists()
    assert not raiz.exists()


def test_issue_8_variavel_extra_permitida_com_url_limpa_e_repassada(fluxo, tmp_path):
    env = fluxo["env"]
    visto = tmp_path / "ambiente-do-preparo.txt"
    env |= {
        "UV_INDEX_URL": "https://indice.example.invalid/simple",
        "STAGING_DEPLOY_ENV": "UV_INDEX_URL",
        "PREPARAR_CMD": f"env > {visto}",
    }

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    ambiente = visto.read_text(encoding="utf-8").splitlines()
    assert "UV_INDEX_URL=https://indice.example.invalid/simple" in ambiente


def test_issue_8_porta_invalida_nao_e_repetida_na_mensagem(staging):
    resultado = _rodar(STAGING, {**staging["env"], "PORTA": f"x{SEGREDO}"}, "status")

    assert resultado.returncode == 1
    assert "PORTA inválida" in resultado.stderr
    assert SEGREDO not in resultado.stdout + resultado.stderr


def _servidor_lento(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Interpretador que, armado, avisa e demora antes de subir: marca o instante 'depois da troca'."""
    armado, subindo = tmp_path / "armado", tmp_path / "subindo"
    envoltorio = tmp_path / "py-lento.sh"
    envoltorio.write_text(
        "#!/bin/sh\n"
        f'if [ -e "{armado}" ]; then rm -f "{armado}"; : > "{subindo}"; sleep 4; fi\n'
        f'exec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    envoltorio.chmod(0o755)
    return envoltorio, armado, subindo


def _interromper_depois_da_troca(fluxo, tmp_path, sinal, *, sem_backup=False):
    """Deixa a versão A no ar, atualiza para B e envia `sinal` quando `atual` já aponta para B."""
    env, raiz = fluxo["env"], fluxo["raiz"]
    envoltorio, armado, subindo = _servidor_lento(tmp_path)
    env["STAGING_PY"] = str(envoltorio)
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    tag_a = _get(fluxo["porta"], "/staging/versao")["tag"]
    tag_b = _novo_commit(fluxo["origem"])
    armado.write_text("", encoding="utf-8")
    processo = subprocess.Popen(  # noqa: S603 — script versionado, raiz temporária.
        [BASH, str(ATUALIZAR), "main"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),  # noqa: PLW1509
    )
    limite = time.monotonic() + 300
    while not subindo.exists() and time.monotonic() < limite:
        time.sleep(0.2)
    assert subindo.exists(), "a atualização não chegou a subir a versão nova"
    assert (raiz / "atual").resolve() == (raiz / tag_b).resolve(), "troca já feita"
    if sem_backup:
        Path((raiz / "estado" / "backup").read_text(encoding="utf-8").strip()).unlink()
    processo.send_signal(sinal)
    saida, erro = processo.communicate(timeout=600)
    return tag_a, tag_b, processo.returncode, saida, erro


@pytest.mark.parametrize(
    ("sinal", "codigo"), [(signal.SIGTERM, 143), (signal.SIGINT, 130)]
)
def test_issue_8_interrupcao_depois_da_troca_de_atual_volta_para_a_versao_anterior(
    fluxo, tmp_path, sinal, codigo
):
    env, porta, raiz = fluxo["env"], fluxo["porta"], fluxo["raiz"]

    tag_a, tag_b, rc, saida, erro = _interromper_depois_da_troca(fluxo, tmp_path, sinal)

    assert rc == codigo, saida + erro
    assert "depois de trocar" in erro and "voltando para a versão anterior" in erro
    assert _rodar(STAGING, env, "status").returncode == 0
    assert _get(porta, "/staging/versao")["tag"] == tag_a, "versão servida"
    assert (raiz / "atual").resolve() == (raiz / tag_a).resolve()
    assert (raiz / tag_a).is_dir() and (raiz / tag_b).is_dir()


def test_issue_8_interrupcao_depois_da_troca_com_reversao_recusada_nao_deixa_o_servico_parado(
    fluxo, tmp_path
):
    env, porta = fluxo["env"], fluxo["porta"]

    _, tag_b, rc, saida, erro = _interromper_depois_da_troca(
        fluxo, tmp_path, signal.SIGTERM, sem_backup=True
    )

    assert rc == 143, saida + erro
    assert "reversão recusada" in erro
    assert "backup" in erro
    assert 'a versão em "atual" não foi validada' in erro
    assert _rodar(STAGING, env, "status").returncode == 0
    assert _get(porta, "/staging/versao")["tag"] == tag_b


def test_issue_8_interrupcao_antes_da_troca_religa_a_versao_anterior_sem_reverter(
    fluxo, tmp_path
):
    env, porta, raiz = fluxo["env"], fluxo["porta"], fluxo["raiz"]
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    tag_a = _get(porta, "/staging/versao")["tag"]
    _novo_commit(fluxo["origem"])
    marcador = tmp_path / "preparando"
    processo = subprocess.Popen(  # noqa: S603 — script versionado, raiz temporária.
        [BASH, str(ATUALIZAR), "main"],
        env=env | {"PREPARAR_CMD": f"touch {marcador}; sleep 3; false"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    limite = time.monotonic() + 300
    while not marcador.exists() and time.monotonic() < limite:
        time.sleep(0.2)
    assert marcador.exists()
    processo.send_signal(signal.SIGTERM)
    saida, erro = processo.communicate(timeout=600)

    assert processo.returncode == 143, saida + erro
    assert _rodar(STAGING, env, "status").returncode == 0
    assert _get(porta, "/staging/versao")["tag"] == tag_a
    assert (raiz / "atual").resolve() == (raiz / tag_a).resolve()
    assert "voltando para a versão anterior" not in erro


# --- Rodada 3 do QA: interrupção antes da promoção, FETCH_HEAD e porta com zero à esquerda ---


def _git_real(*args: str) -> str:
    return subprocess.run(  # noqa: S603 — git local num repositório temporário.
        [GIT, *args],
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _estado(raiz: Path) -> dict[str, str]:
    pasta = raiz / "estado"
    return {
        arquivo.name: arquivo.read_text(encoding="utf-8").strip()
        for arquivo in sorted(pasta.iterdir())
        if arquivo.is_file()
    }


def test_issue_8_interrupcao_entre_o_registro_e_a_troca_de_atual_mantem_a_reversao(
    fluxo, tmp_path
):
    """Ctrl-C depois de gravar o registro da candidata e antes de trocar 'atual' não perde a reversão."""
    env, porta, raiz = fluxo["env"], fluxo["porta"], fluxo["raiz"]
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    tag_1 = _get(porta, "/staging/versao")["tag"]
    tag_2 = _novo_commit(fluxo["origem"], "SEGUNDA")
    assert _rodar(ATUALIZAR, env, "main").returncode == 0
    assert _get(porta, "/staging/versao")["tag"] == tag_2
    registro_antes = _estado(raiz)
    assert registro_antes["implantada"] == tag_2
    assert registro_antes["anterior"] == tag_1

    # 'ln' de mentira: ao criar o link temporário de 'atual' (a promoção), avisa e espera.
    ln_real = shutil.which("ln") or "ln"
    atalhos = tmp_path / "atalhos"
    atalhos.mkdir()
    armado, pausado = tmp_path / "armado-ln", tmp_path / "pausado-ln"
    (atalhos / "ln").write_text(
        "#!/bin/sh\n"
        'case "$*" in *.atual.novo*)\n'
        f'  if [ -e "{armado}" ]; then rm -f "{armado}"; : > "{pausado}"; sleep 60; fi ;;\n'
        "esac\n"
        f'exec "{ln_real}" "$@"\n',
        encoding="utf-8",
    )
    (atalhos / "ln").chmod(0o755)
    tag_3 = _novo_commit(fluxo["origem"], "TERCEIRA")
    armado.write_text("", encoding="utf-8")
    processo = subprocess.Popen(  # noqa: S603 — script versionado, raiz temporária.
        [BASH, str(ATUALIZAR), "main"],
        env={**env, "PATH": f"{atalhos}{os.pathsep}{env['PATH']}"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,  # grupo próprio: o sinal vai a todos, como o Ctrl-C do terminal
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),  # noqa: PLW1509
    )
    limite = time.monotonic() + 300
    while not pausado.exists() and time.monotonic() < limite:
        time.sleep(0.2)
    assert pausado.exists(), "a atualização não chegou à promoção de 'atual'"
    assert (raiz / "atual").resolve() == (raiz / tag_2).resolve(), (
        "troca ainda não feita"
    )
    os.killpg(processo.pid, signal.SIGINT)
    saida, erro = processo.communicate(timeout=600)

    assert processo.returncode == 130, saida + erro
    assert (raiz / "atual").resolve() == (raiz / tag_2).resolve()
    assert _get(porta, "/staging/versao")["tag"] == tag_2, "serviço na versão anterior"
    assert _estado(raiz) == registro_antes, "o registro de implantação não pode avançar"
    assert not list((raiz / "estado").glob(".*.novo")), (
        "sem arquivo temporário de registro"
    )
    assert (
        not (raiz / ".atual.novo").exists() and not (raiz / ".atual.novo").is_symlink()
    )
    assert (raiz / tag_3).exists() is False, (
        "candidata interrompida não fica como versão"
    )

    revertido = _rodar(STAGING, env, "reverter")

    assert revertido.returncode == 0, revertido.stdout + revertido.stderr
    assert "registro desatualizado" not in revertido.stderr
    assert (raiz / "atual").resolve() == (raiz / tag_1).resolve()
    assert _get(porta, "/staging/versao")["tag"] == tag_1, (
        "voltou de fato à versão anterior"
    )


def _procurar_marcador(pasta: Path, marcador: bytes) -> list[Path]:
    """Todo arquivo sob `pasta` (inclusive objetos e config do Git) que contenha o marcador."""
    return [
        arquivo
        for arquivo in pasta.rglob("*")
        if arquivo.is_file() and marcador in arquivo.read_bytes()
    ]


def test_issue_8_falha_intermediaria_depois_da_busca_nao_deixa_a_origem_no_espelho(
    fluxo,
):
    """O Git não grava a origem em FETCH_HEAD nem em outro lugar do espelho, nem se o script morrer."""
    env, raiz = fluxo["env"], fluxo["raiz"]
    url = f"https://{ORIGEM_FIXA}/repo.git?access_token={SEGREDO}"
    env["SIFT_STAGING_FONTE"] = url
    _reescrever_origem(env, url, fluxo["origem"])
    espelho = raiz / "fonte.git"
    espelho.parent.mkdir(parents=True)
    _git_real("init", "--quiet", "--bare", str(espelho))
    commit = _git(fluxo["origem"], "rev-parse", "HEAD")
    # Trava de referência da tag local: a busca funciona e o 'git tag' seguinte falha (set -e).
    trava = espelho / "refs" / "tags" / f"v0.0.0-stg.{commit[:12]}.lock"
    trava.parent.mkdir(parents=True, exist_ok=True)
    trava.write_text("", encoding="utf-8")

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode != 0, resultado.stdout + resultado.stderr
    assert "Buscando main em https://" + ORIGEM_FIXA in resultado.stdout
    assert SEGREDO not in resultado.stdout + resultado.stderr
    assert not (espelho / "FETCH_HEAD").exists()
    assert _procurar_marcador(espelho, SEGREDO.encode()) == []
    assert _procurar_marcador(espelho, ORIGEM_FIXA.encode()) == []
    assert not (raiz / "atual").exists(), "nada foi implantado"


def test_issue_8_busca_bem_sucedida_nao_deixa_ref_temporaria_nem_origem_no_espelho(
    fluxo,
):
    env, raiz = fluxo["env"], fluxo["raiz"]
    url = f"https://usuario:{SEGREDO}@{ORIGEM_FIXA}/repo.git"
    env["SIFT_STAGING_FONTE"] = url
    _reescrever_origem(env, url, fluxo["origem"])

    resultado = _rodar(ATUALIZAR, env, "main")

    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    espelho = raiz / "fonte.git"
    assert _procurar_marcador(espelho, SEGREDO.encode()) == []
    assert _procurar_marcador(espelho, ORIGEM_FIXA.encode()) == []
    refs = _git_real("-C", str(espelho), "for-each-ref", "--format=%(refname)")
    assert refs.splitlines() == [
        f"refs/tags/{_git_real('-C', str(espelho), 'tag', '--list')}"
    ], "só a tag local; nenhuma ref temporária de busca"


@pytest.mark.parametrize("porta", ["00080", "0099999", "99999999999999999999", "00"])
def test_issue_8_porta_com_zero_a_esquerda_ou_fora_da_faixa_e_recusada_sem_eco(
    staging, porta
):
    resultado = _rodar(STAGING, {**staging["env"], "PORTA": porta}, "status")

    assert resultado.returncode == 1
    assert "PORTA inválida (use um número de 1024 a 65535)" in resultado.stderr
    assert porta not in resultado.stdout + resultado.stderr
    assert "base" not in resultado.stderr, "nenhum diagnóstico aritmético do Bash"


def test_issue_8_porta_com_zero_a_esquerda_vale_como_decimal(staging):
    """`08080` é a porta 8080 (decimal), não um erro de base octal que repete o valor."""
    resultado = _rodar(STAGING, {**staging["env"], "PORTA": "08080"}, "status")

    assert "08080" not in resultado.stdout + resultado.stderr
    assert "PORTA inválida" not in resultado.stderr
    assert "base" not in resultado.stderr
    assert resultado.returncode == 3, (
        "serviço parado: 'status' respondeu, a porta foi aceita"
    )
    assert "Parado" in resultado.stdout
