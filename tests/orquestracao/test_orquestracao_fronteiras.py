"""Fronteiras do pacote: sem IA, sem rede, sem relógio, e o contrato do import-linter (#196)."""

import ast
import os
import socket
import subprocess
import sys
from pathlib import Path
from shutil import copyfile, copytree, ignore_patterns

import pytest
from orquestracao_sinteticas import SITE, leitor_site, montar
from pytest_socket import SocketBlockedError

RAIZ = Path(__file__).resolve().parents[2]
PACOTE = RAIZ / "src" / "raio_x" / "orquestracao"
# Rede, processo, banco, relógio e sorteio: nada disso entra no pacote.
PROIBIDOS = {
    "socket",
    "ssl",
    "http",
    "urllib",
    "httpx",
    "requests",
    "subprocess",
    "sqlite3",
    "time",
    "datetime",
    "random",
    "secrets",
    "asyncio",
    "sched",
}
PERMITIDOS_DE_RAIO_X = {"raio_x.erros", "raio_x.pistas"}


def importados(arquivo: Path) -> set[str]:
    nomes: set[str] = set()
    for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            nomes.update(alias.name for alias in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            nomes.add(no.module)
    return nomes


def test_o_ambiente_de_teste_bloqueia_a_rede() -> None:
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


def test_a_investigacao_inteira_roda_sem_abrir_um_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    abertos: list[object] = []

    def espiar(*args: object, **kwargs: object) -> None:
        abertos.append(args)
        raise AssertionError("o orquestrador não deve abrir socket")

    monkeypatch.setattr(socket, "socket", espiar)
    monkeypatch.setattr(socket, "getaddrinfo", espiar)
    retrato = montar([leitor_site()]).executar([SITE])
    assert retrato.passos
    assert abertos == []


def test_o_pacote_so_importa_erros_e_pistas_e_nenhum_modulo_de_rede_ou_relogio() -> (
    None
):
    arquivos = sorted(PACOTE.glob("*.py"))
    assert len(arquivos) >= 9
    for arquivo in arquivos:
        for nome in importados(arquivo):
            assert nome.split(".")[0] not in PROIBIDOS, (arquivo.name, nome)
            if nome.startswith("raio_x.") and not nome.startswith(
                "raio_x.orquestracao"
            ):
                assert nome in PERMITIDOS_DE_RAIO_X, (arquivo.name, nome)


def test_o_pacote_nao_usa_ia_nem_guardrails() -> None:
    texto = "\n".join(a.read_text(encoding="utf-8") for a in PACOTE.glob("*.py"))
    for proibido in (
        "provedores_ia",
        "guardrails_",
        "anthropic",
        "sleep(",
        "time.time",
    ):
        assert proibido not in texto, proibido


def test_o_tempo_nao_vem_de_relogio_mas_do_medidor_injetado() -> None:
    chamadas = [
        no.func
        for arquivo in PACOTE.glob("*.py")
        for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8")))
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute)
    ]
    nomes = {f.attr for f in chamadas}
    assert not nomes & {
        "time",
        "monotonic",
        "perf_counter",
        "sleep",
        "now",
        "random",
        "choice",
    }


def test_o_arquivo_de_calibracao_esta_versionado_no_pacote() -> None:
    assert (PACOTE / "calibracao.json").is_file()


# ---------------------------------------------------------------- import-linter
def lint(pasta: Path, contrato: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — executável da venv, config local e argumentos fixos.
        [
            str(Path(sys.executable).with_name("lint-imports")),
            "--no-cache",
            "--contract",
            contrato,
            ".importlinter",
        ],
        cwd=pasta,
        env={**os.environ, "PYTHONPATH": str(pasta)},
        capture_output=True,
        text=True,
        check=False,
    )


def test_o_contrato_barra_ia_guardrails_rede_e_banco_no_pacote(tmp_path: Path) -> None:
    copyfile(RAIZ / ".importlinter", tmp_path / ".importlinter")
    pacote = copytree(
        RAIZ / "src" / "raio_x",
        tmp_path / "raio_x",
        ignore=ignore_patterns("__pycache__"),
    )
    ok = lint(tmp_path, "orquestracao-isolada")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "1 kept, 0 broken" in ok.stdout

    # Um import de cada módulo proibido, em módulos diferentes do pacote, falha o contrato.
    proibidos = {
        "orcamento.py": "raio_x.provedores_ia",
        "gates.py": "raio_x.guardrails_url",
        "parada.py": "raio_x.db",
        "lacunas.py": "raio_x.coleta",
    }
    for modulo, alvo in proibidos.items():
        with (pacote / "orquestracao" / modulo).open("a", encoding="utf-8") as arquivo:
            arquivo.write(f"\nimport {alvo}\n")
    falha = lint(tmp_path, "orquestracao-isolada")
    assert falha.returncode == 1, falha.stdout + falha.stderr
    for modulo, alvo in proibidos.items():
        assert f"raio_x.orquestracao.{modulo[:-3]} -> {alvo}" in falha.stdout
