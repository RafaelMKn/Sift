"""Classificação de hosts e guarda de rede do modo loopback."""

import ipaddress
import json
import socket
import threading
from pathlib import Path
from urllib.parse import urlsplit

DOMINIOS_RESERVADOS = ("example.com", "example.org", "example.net")
TLDS_RESERVADOS = ("test", "invalid", "example")
_trava = threading.Lock()
_original: dict[str, object] = {}


class ConexaoForaDeLoopback(OSError):
    """A guarda recusou uma conexão ou resolução de nome fora de loopback."""


def host_reservado(host: str) -> bool:
    """example.com/.org/.net (e subdomínios) ou TLD .test/.invalid/.example."""
    host = host.lower().rstrip(".")
    if host.split(".")[-1] in TLDS_RESERVADOS and "." in host:
        return True
    return any(host == d or host.endswith("." + d) for d in DOMINIOS_RESERVADOS)


def eh_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def eh_loopback(host: object) -> bool:
    """Só 127.0.0.0/8, ::1 e o nome `localhost`."""
    if not isinstance(host, str):
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def host_da_url(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _registrar(caminho: Path | None, destino: object, permitido: bool) -> None:
    if caminho is None:
        return
    linha = json.dumps({"destino": str(destino), "permitido": permitido})
    with _trava, caminho.open("a", encoding="utf-8") as arquivo:
        arquivo.write(linha + "\n")


def _destino(endereco: object) -> object:
    if isinstance(endereco, tuple) and endereco:
        return endereco[0]
    return endereco


def instalar_guarda(registro: Path | None = None) -> None:
    """Recusa connect/getaddrinfo para qualquer destino fora de loopback.

    Sockets Unix passam (comunicação local entre processos). Cada tentativa vai
    para o `registro` (JSON Lines), inclusive as recusadas.
    """
    if _original:
        raise RuntimeError("guarda de rede já instalada")
    _original["connect"] = socket.socket.connect
    _original["connect_ex"] = socket.socket.connect_ex
    _original["getaddrinfo"] = socket.getaddrinfo

    def conferir(endereco: object) -> None:
        if isinstance(endereco, (str, bytes)):  # AF_UNIX
            return
        destino = _destino(endereco)
        permitido = eh_loopback(destino)
        _registrar(registro, destino, permitido)
        if not permitido:
            raise ConexaoForaDeLoopback(f"destino fora de loopback: {destino!r}")

    def connect(self, endereco):
        conferir(endereco)
        return _original["connect"](self, endereco)  # type: ignore[operator]

    def connect_ex(self, endereco):
        conferir(endereco)
        return _original["connect_ex"](self, endereco)  # type: ignore[operator]

    def getaddrinfo(host, *args, **kwargs):
        if host is not None and not eh_loopback(host):
            _registrar(registro, host, False)
            raise ConexaoForaDeLoopback(f"resolução fora de loopback: {host!r}")
        return _original["getaddrinfo"](host, *args, **kwargs)  # type: ignore[operator]

    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo = getaddrinfo  # type: ignore[assignment]


def remover_guarda() -> None:
    if not _original:
        return
    socket.socket.connect = _original.pop("connect")  # type: ignore[method-assign]
    socket.socket.connect_ex = _original.pop("connect_ex")  # type: ignore[method-assign]
    socket.getaddrinfo = _original.pop("getaddrinfo")  # type: ignore[assignment]
