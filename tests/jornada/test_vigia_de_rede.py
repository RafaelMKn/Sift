"""O vigia de rede da jornada pega cada jeito de sair da máquina que ele promete (#56)."""

import os
import socket
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import jornada_completa_suporte as suporte
import pytest

pytestmark = [pytest.mark.integracao, pytest.mark.enable_socket]

# Endereço reservado para documentação: não há ninguém do outro lado.
FORA = ("192.0.2.1", 9)


@pytest.fixture
def vigiado(tmp_path: Path) -> Iterator[suporte.Mundo]:
    # A pasta vale como catálogo já pronto: nada de publicar um para olhar a rede.
    with suporte.mundo(tmp_path, tmp_path) as fora:
        yield fora


def _udp(acao: Callable[[socket.socket], Any]) -> Callable[[], Any]:
    def rodar() -> Any:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            return acao(s)

    return rodar


def _tcp(nome: str) -> Callable[[], Any]:
    def rodar() -> Any:
        with socket.socket() as s:
            s.setblocking(False)
            return getattr(s, nome)(FORA)

    return rodar


SAIDAS: dict[str, tuple[Callable[[], Any], Any]] = {
    "connect": (_tcp("connect"), FORA),
    "connect_ex": (_tcp("connect_ex"), FORA),
    "udp_sendto": (_udp(lambda s: s.sendto(b"x", FORA)), FORA),
    "udp_sendto_com_flags": (_udp(lambda s: s.sendto(b"x", 0, FORA)), FORA),
    "udp_sendmsg": (_udp(lambda s: s.sendmsg([b"x"], [], 0, FORA)), FORA),
    "udp_conectado": (_udp(lambda s: s.connect(FORA)), FORA),
    "getaddrinfo": (lambda: socket.getaddrinfo(suporte.FORA, 443), suporte.FORA),
    "gethostbyname": (lambda: socket.gethostbyname(suporte.FORA), suporte.FORA),
    "gethostbyname_ex": (lambda: socket.gethostbyname_ex(suporte.FORA), suporte.FORA),
}
# Se o vigia falhar, o processo criado não faz nada.
NADA = [sys.executable, "-c", ""]
PROCESSOS: dict[str, tuple[Callable[[], Any], str]] = {
    "subprocess": (lambda: subprocess.run(NADA, check=False), "__init__"),  # noqa: S603
    "popen": (lambda: os.popen("true"), "__init__"),  # noqa: S605, S607
    "system": (lambda: os.system("true"), "system"),  # noqa: S605, S607
    "fork": (lambda: os.fork() or os._exit(0), "fork"),
    "forkpty": (lambda: os.forkpty()[0] or os._exit(0), "forkpty"),
    "posix_spawn": (
        lambda: os.posix_spawn(NADA[0], NADA, os.environ),
        "posix_spawn",
    ),
    "posix_spawnp": (
        lambda: os.posix_spawnp(NADA[0], NADA, os.environ),
        "posix_spawnp",
    ),
}


@pytest.mark.parametrize("saida", SAIDAS)
def test_issue_56_vigia_anota_e_barra_a_saida_de_rede(
    saida: str, vigiado: suporte.Mundo
):
    acao, anotado = SAIDAS[saida]

    with pytest.raises(OSError, match="externo|externa"):
        acao()

    assert vigiado.externas == [anotado]


@pytest.mark.parametrize("jeito", PROCESSOS)
def test_issue_56_vigia_anota_e_barra_processo_filho(
    jeito: str, vigiado: suporte.Mundo
):
    acao, gancho = PROCESSOS[jeito]

    with pytest.raises(OSError, match="processo filho"):
        acao()

    assert vigiado.externas == [("processo", gancho)]


def test_issue_56_vigia_deixa_passar_o_proprio_servidor(vigiado: suporte.Mundo):
    endereco = ("127.0.0.1", vigiado.site.porta)
    with socket.socket() as s:
        assert s.connect_ex(endereco) == 0
    assert socket.gethostbyname("localhost") == "127.0.0.1"
    assert vigiado.externas == []
