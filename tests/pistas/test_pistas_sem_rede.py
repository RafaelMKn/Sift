"""Prova de ausência de rede e de fronteiras do pacote de pistas (#150)."""

import ast
import socket
from pathlib import Path

import pytest
from pytest_socket import SocketBlockedError

from raio_x.pistas import Roteador

from pistas_sinteticas import ALVO, SITE, AvaliadorSintetico, roteiro_site_cnpj_rfb

PACOTE = Path(__file__).resolve().parents[2] / "src" / "raio_x" / "pistas"
PROIBIDOS = {
    "socket",
    "ssl",
    "http",
    "urllib",
    "httpx",
    "requests",
    "subprocess",
    "sqlite3",
}
PERMITIDOS_DE_RAIO_X = {"raio_x.erros", "raio_x.empresas"}
# `urllib.parse` só lê texto de URL, sem abrir conexão (o Policy Gate, #151, a usa).
PERMITIDOS_DA_BIBLIOTECA_PADRAO = {"urllib.parse"}


def test_o_ambiente_de_teste_bloqueia_a_rede() -> None:
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


def test_a_investigacao_inteira_roda_sem_abrir_um_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    abertos: list[object] = []

    def espiar(*args: object, **kwargs: object) -> None:
        abertos.append(args)
        raise AssertionError("o roteador não deve abrir socket")

    monkeypatch.setattr(socket, "socket", espiar)
    monkeypatch.setattr(socket, "getaddrinfo", espiar)
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=list(roteiro_site_cnpj_rfb()),
        avaliador=AvaliadorSintetico(),
        limite_de_acoes=10,
    )
    assert roteador.executar([SITE]).acoes
    assert abertos == []


def _importados(arquivo: Path) -> set[str]:
    nomes: set[str] = set()
    for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            nomes.update(alias.name for alias in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            nomes.add(no.module)
    return nomes


def test_o_pacote_nao_importa_rede_nem_modulos_de_coleta_ou_guardrails() -> None:
    arquivos = sorted(PACOTE.glob("*.py"))
    assert arquivos
    for arquivo in arquivos:
        for nome in _importados(arquivo):
            if nome not in PERMITIDOS_DA_BIBLIOTECA_PADRAO:
                assert nome.split(".")[0] not in PROIBIDOS, (arquivo.name, nome)
            if nome.startswith("raio_x.") and not nome.startswith("raio_x.pistas"):
                assert nome in PERMITIDOS_DE_RAIO_X, (arquivo.name, nome)
