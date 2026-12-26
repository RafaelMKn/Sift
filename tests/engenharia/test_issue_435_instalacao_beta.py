"""Instalação do Beta (#435): `.env` da versão instalada, lote do staging, licença e espera do smoke.

Só dados sintéticos e rede em loopback. Todo subprocesso recebe ambiente próprio (`montar_ambiente`).
"""

import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tomllib
from itertools import count
from pathlib import Path

import pytest
from ambiente_implantacao import montar_ambiente
from fastapi.testclient import TestClient
from test_staging_local import (
    ATUALIZAR,
    BASH,
    RAIZ,
    STAGING,
    _rodar,
    repo_origem,  # noqa: F401 — fixture
    staging,  # noqa: F401 — fixture
)

from raio_x.cli import ligar_execucao_web
from raio_x.web.app import criar_app

pytestmark = pytest.mark.allow_hosts(["127.0.0.1", "localhost"])
IMPLANTAR = RAIZ / "scripts" / "implantar.sh"
CHAVE = "ficticia-435-chave-sintetica"
AVISO = "provedor de IA ativo não confirmado"
INVALIDA = "SIFT_SMOKE_ESPERA_S inválida"


# ------------------------------------------------------------------------------------------ .env


def _instalacao(tmp_path: Path, instalada: bool) -> tuple[Path, dict[str, str]]:
    """Raiz com `.env` sintético e uma pasta de versão com o `subir.sh` real; uv e npm são falsos."""
    versao = tmp_path / "raiz" / "v9.9.9"
    shutil.copytree(
        RAIZ / "src" / "raio_x",
        versao / "src" / "raio_x",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    for nome in ("subir.sh", ".env.example"):
        shutil.copy2(RAIZ / nome, versao / nome)
    (versao / "web").mkdir()
    (versao / "web" / "package-lock.json").write_text("{}", encoding="utf-8")
    if instalada:
        (versao / ".implantacao").write_text("tag=v9.9.9\n", encoding="utf-8")
    python = versao / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(
        '#!/bin/sh\n[ "$1" = -m ] && exit 0\n'
        f'PYTHONPATH="{versao / "src"}" exec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    falsos = tmp_path / "falsos"
    falsos.mkdir()
    for programa in (python, falsos / "uv", falsos / "npm"):
        if programa != python:
            programa.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        programa.chmod(0o755)
    env = montar_ambiente(tmp_path, SAIDA=str(tmp_path / "raiz" / "saida"))
    env["PATH"] = f"{falsos}:{env['PATH']}"
    return versao, env


def _subir(versao: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    resultado = subprocess.run(  # noqa: S603 — script versionado, copiado para tmp_path.
        [BASH, str(versao / "subir.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    return resultado


def test_issue_435_versao_instalada_nao_cria_env_e_a_chave_da_raiz_vale(tmp_path):
    versao, env = _instalacao(tmp_path, instalada=True)
    raiz = versao.parent / ".env"
    raiz.write_text(f"ANTHROPIC_API_KEY={CHAVE}\n", encoding="utf-8")

    for _ in range(2):  # repetição
        resultado = _subir(versao, env)
        assert not (versao / ".env").exists()
        assert AVISO not in resultado.stderr
        assert CHAVE not in resultado.stdout + resultado.stderr
    assert raiz.read_text(encoding="utf-8") == f"ANTHROPIC_API_KEY={CHAVE}\n"


def test_issue_435_versao_instalada_sem_env_na_raiz_avisa_e_nao_cria(tmp_path):
    versao, env = _instalacao(tmp_path, instalada=True)

    resultado = _subir(versao, env)

    assert not (versao / ".env").exists()
    assert AVISO in resultado.stderr


def test_issue_435_env_que_ja_existe_na_versao_nao_e_tocado(tmp_path):
    versao, env = _instalacao(tmp_path, instalada=True)
    (versao / ".env").write_text("# do operador\n", encoding="utf-8")

    _subir(versao, env)

    assert (versao / ".env").read_text(encoding="utf-8") == "# do operador\n"


def test_issue_435_clone_sem_env_continua_criando(tmp_path):
    versao, env = _instalacao(tmp_path, instalada=False)
    exemplo = (versao / ".env.example").read_bytes()

    _subir(versao, env)
    assert (versao / ".env").read_bytes() == exemplo

    (versao / ".env").write_text("# editado\n", encoding="utf-8")
    _subir(versao, env)
    assert (versao / ".env").read_text(encoding="utf-8") == "# editado\n"


def test_issue_435_subir_ps1_nao_cria_env_em_versao_instalada():
    """Leitura do texto: o PowerShell não roda neste servidor."""
    fonte = (RAIZ / "subir.ps1").read_text(encoding="utf-8-sig")

    assert re.search(
        r'if \(Test-Path "\.implantacao"\) \{[^{}]*\} elseif '
        r'\(-not \(Test-Path "\.env"\)\) \{[^{}]*Copy-Item "\.env\.example" "\.env"',
        fonte,
    )
    assert fonte.count('Copy-Item ".env.example"') == 1


# ------------------------------------------------------------------------------- lote do staging


def _app(saida: Path) -> TestClient:
    app = criar_app(saida, execucao=ligar_execucao_web(saida))
    return TestClient(app, base_url="http://127.0.0.1")


def _lotes_na_aplicacao(saida: Path) -> list:
    with _app(saida) as cliente:
        resposta = cliente.get("/api/lotes")
    assert resposta.status_code == 200
    return resposta.json()["lotes"]


def _enviar_lote(env: dict[str, str]) -> None:
    for args in (("subir",), ("lote", "1"), ("parar",)):
        resultado = _rodar(STAGING, env, *args)
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr


@pytest.mark.parametrize("banco_existente", [True, False], ids=["com-banco", "vazia"])
def test_issue_435_lote_do_staging_aparece_na_aplicacao(staging, banco_existente):  # noqa: F811
    saida = staging["raiz"] / "saida"
    if banco_existente:
        saida.mkdir(parents=True)
        assert _lotes_na_aplicacao(saida) == []
        assert (saida / "banco").is_dir()

    _enviar_lote(staging["env"])
    primeiros = _lotes_na_aplicacao(saida)
    assert len(primeiros) == 1

    _enviar_lote(staging["env"])  # repetição: o anterior continua
    depois = _lotes_na_aplicacao(saida)
    assert len(depois) == 2
    assert primeiros[0]["lote_id"] in {lote["lote_id"] for lote in depois}


def test_issue_435_banco_ilegivel_recusa_o_staging_e_preserva_os_dados(staging):  # noqa: F811
    saida = staging["raiz"] / "saida"
    saida.mkdir(parents=True)
    _lotes_na_aplicacao(saida)
    bancos = [p for p in (saida / "banco").iterdir() if p.is_file()]
    assert bancos
    for arquivo in bancos:
        arquivo.write_bytes(b"isto nao e um banco SQLite " * 64)
    antes = {p: p.read_bytes() for p in saida.rglob("*.json")}

    resultado = _rodar(STAGING, {**staging["env"], "STAGING_ESPERA_S": "60"}, "subir")

    assert resultado.returncode != 0
    registro = "".join(
        p.read_text(encoding="utf-8") for p in (staging["raiz"] / "logs").iterdir()
    )
    assert "Servidor recusado:" in registro + resultado.stdout + resultado.stderr
    assert {p: p.read_bytes() for p in antes} == antes


# --------------------------------------------------------------------------------------- licença


def test_issue_435_pacotes_declaram_agpl_3_0_only():
    projeto = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    pacote = json.loads((RAIZ / "web" / "package.json").read_text(encoding="utf-8"))
    trava = json.loads((RAIZ / "web" / "package-lock.json").read_text(encoding="utf-8"))

    assert projeto["project"]["license"] == "AGPL-3.0-only"
    assert pacote["license"] == "AGPL-3.0-only"
    assert trava["packages"][""]["license"] == "AGPL-3.0-only"


# ------------------------------------------------------------------------------- espera do smoke


def _harness():
    spec = importlib.util.spec_from_file_location(
        "harness_e2e_435", RAIZ / "tests" / "e2e" / "conftest.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _aguardar(monkeypatch, tmp_path, responde_em, limite, agora: list | None = None):
    """`_aguardar_app` com relógio e servidor falsos: cada volta vale 1 s, sem espera real."""
    harness = _harness()
    agora = [] if agora is None else agora
    agora[:] = [0]
    if limite is None:
        monkeypatch.delenv("SIFT_SMOKE_ESPERA_S", raising=False)
    else:
        monkeypatch.setenv("SIFT_SMOKE_ESPERA_S", limite)

    class Conexao:
        def __init__(self, *_a, **_k):
            pass

        def request(self, *_a):
            if agora[0] < responde_em:
                raise OSError("ainda não")

        def getresponse(self):
            return type("Resposta", (), {"status": 200})

        def close(self):
            pass

    voltas = count(1)
    monkeypatch.setattr(harness, "monotonic", lambda: agora[0])
    monkeypatch.setattr(harness, "sleep", lambda _s: agora.__setitem__(0, next(voltas)))
    monkeypatch.setattr(harness, "HTTPConnection", Conexao)
    (tmp_path / "porta-app").write_text("18001", encoding="utf-8")
    (tmp_path / "uvicorn.log").write_text("", encoding="utf-8")
    processo = type("Processo", (), {"poll": lambda self: None})()
    return harness._aguardar_app(processo, tmp_path), agora


@pytest.mark.parametrize(("responde_em", "limite"), [(45, None), (45, "60"), (0, "1")])
def test_issue_435_smoke_passa_quando_o_servidor_responde_no_limite(
    monkeypatch, tmp_path, responde_em, limite
):
    url, agora = _aguardar(monkeypatch, tmp_path, responde_em, limite)

    assert url == "http://127.0.0.1:18001"
    assert agora[0] == responde_em, "a espera termina assim que o servidor responde"


@pytest.mark.parametrize(("limite", "segundos"), [("40", 40), (None, 180)])
def test_issue_435_smoke_falha_no_limite_configurado(
    monkeypatch, tmp_path, limite, segundos
):
    agora: list[float] = []
    with pytest.raises(pytest.fail.Exception, match="não ficou pronto"):
        _aguardar(monkeypatch, tmp_path, float("inf"), limite, agora)
    assert agora == [segundos]


INVALIDOS = ["", "0", "3601", "-1", "1.5", "abc", " 60", "60s", "10000"]


@pytest.mark.parametrize("valor", INVALIDOS)
@pytest.mark.parametrize("script", [IMPLANTAR, ATUALIZAR], ids=["implantar", "staging"])
def test_issue_435_espera_invalida_e_recusada_antes_de_qualquer_efeito(
    tmp_path, script, valor
):
    raiz = tmp_path / "sift-local"
    env = montar_ambiente(
        tmp_path, SIFT_LOCAL_ROOT=str(raiz), SIFT_SMOKE_ESPERA_S=valor
    )

    resultado = _rodar(script, env, "v0.0.0")

    assert resultado.returncode != 0
    assert INVALIDA in resultado.stderr
    assert not raiz.exists()


@pytest.mark.parametrize("valor", INVALIDOS)
def test_issue_435_harness_recusa_espera_invalida(monkeypatch, valor):
    monkeypatch.setenv("SIFT_SMOKE_ESPERA_S", valor)
    with pytest.raises(pytest.fail.Exception, match=INVALIDA):
        _harness()._espera_do_app()


@pytest.mark.parametrize("valor", ["1", "3600", "08"])
def test_issue_435_limites_validos_sao_aceitos(monkeypatch, tmp_path, valor):
    env = montar_ambiente(
        tmp_path,
        SIFT_LOCAL_ROOT=str(tmp_path / "sift-local"),
        SIFT_REPO=str(tmp_path / "nao-existe"),
        SIFT_SMOKE_ESPERA_S=valor,
    )

    resultado = _rodar(IMPLANTAR, env, "v0.0.0")

    assert resultado.returncode != 0, "para na tag, depois da validação"
    assert INVALIDA not in resultado.stderr
    monkeypatch.setenv("SIFT_SMOKE_ESPERA_S", valor)
    assert _harness()._espera_do_app() == int(valor)


@pytest.mark.parametrize(("informada", "recebida"), [(None, "180"), ("045", "45")])
def test_issue_435_espera_chega_ao_smoke_pela_atualizacao_do_staging(
    tmp_path,
    repo_origem,  # noqa: F811
    informada,
    recebida,
):
    env = montar_ambiente(
        tmp_path,
        SIFT_LOCAL_ROOT=str(tmp_path / "sift-staging"),
        SIFT_STAGING_FONTE=str(repo_origem),
        STAGING_PY=sys.executable,
        SIFT_PY=sys.executable,
        STAGING_NICE="0",
        STAGING_ESPERA_S="300",
        PREPARAR_CMD="true",
        SMOKE_CMD=f'test "$SIFT_SMOKE_ESPERA_S" = {recebida}',
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        env["PORTA"] = str(sock.getsockname()[1])
    if informada is not None:
        env["SIFT_SMOKE_ESPERA_S"] = informada
    try:
        resultado = _rodar(ATUALIZAR, env, "main")
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    finally:
        _rodar(STAGING, env, "parar")


@pytest.mark.parametrize(
    "script", ["subir.sh", "scripts/implantar.sh", "scripts/staging-atualizar.sh"]
)
def test_issue_435_script_de_chamada_direta_continua_executavel(script):
    assert os.access(RAIZ / script, os.X_OK), f"{script} perdeu o modo 100755"
