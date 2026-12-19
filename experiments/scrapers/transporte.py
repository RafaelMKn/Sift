"""Transporte da coleta externa: só abre conexão com endereço público, validado na conexão.

A URL da amostra só garante a grafia do host. O que decide a que máquina o coletor chega é o
endereço que o nome resolve (e o de cada redirecionamento, de robots.txt e de termos). Este
módulo põe a validação no ponto em que a conexão nasce: o nome é resolvido UMA vez, todos os
endereços devolvidos são conferidos e a conexão vai para um endereço já conferido. Não há segunda
resolução entre conferir e conectar (nada de DNS rebinding). O nome original continua no `Host` e
no SNI/validação do certificado, porque o HTTP e o TLS seguem falando do nome da URL.

Sem exceção: nenhum endereço de loopback, rede privada, link-local, compartilhado (CGNAT),
multicast, reservado, não especificado ou de documentação passa. O modo sintético (loopback)
não usa este transporte; ele tem a própria guarda (`rede.py`).
"""

import ipaddress
import socket
from collections.abc import Callable, Iterable

import httpcore
import httpx

Endereco = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolvedor = Callable[[str, int], list[str]]

# Redes que `ipaddress` não trata como não globais (ou trata de forma que muda entre versões do
# Python) e que não pertencem à internet pública.
_REDES_NEGADAS = tuple(
    ipaddress.ip_network(rede)
    for rede in (
        "0.0.0.0/8",  # "esta rede".
        "100.64.0.0/10",  # compartilhado (CGNAT).
        "192.0.0.0/24",  # protocolo IETF.
        "192.88.99.0/24",  # relé 6to4 (obsoleto).
        "198.18.0.0/15",  # teste de desempenho.
        "240.0.0.0/4",  # reservado.
    )
)
_UNICAST_GLOBAL_V6 = ipaddress.ip_network("2000::/3")
_TEREDO = ipaddress.ip_network("2001::/32")
_SEIS_PARA_QUATRO = ipaddress.ip_network("2002::/16")


class DestinoNaoPublico(httpcore.ConnectError):
    """O nome resolveu para (ou a URL é) um endereço fora da internet pública."""


def endereco_publico(endereco: Endereco) -> bool:
    """`True` só para unicast global da internet (IPv4 e IPv6, inclusive IPv4 mapeado em IPv6)."""
    if isinstance(endereco, ipaddress.IPv6Address):
        if endereco.ipv4_mapped is not None:  # ::ffff:a.b.c.d vale o IPv4 que carrega.
            return endereco_publico(endereco.ipv4_mapped)
        if endereco not in _UNICAST_GLOBAL_V6 or endereco in _TEREDO:
            return False
        if (
            endereco in _SEIS_PARA_QUATRO
        ):  # 2002:AABB:CCDD::/48 carrega o IPv4 AABB:CCDD.
            return endereco_publico(
                ipaddress.IPv4Address((int(endereco) >> 80) & 0xFFFFFFFF)
            )
    elif any(endereco in rede for rede in _REDES_NEGADAS):
        return False
    return not (
        endereco.is_multicast
        or endereco.is_reserved
        or endereco.is_loopback
        or endereco.is_link_local
        or endereco.is_unspecified
        or endereco.is_private
        or not endereco.is_global
    )


def _endereco(texto: str) -> Endereco | None:
    try:
        return ipaddress.ip_address(texto.strip("[]").split("%", 1)[0])
    except ValueError:
        return None


def resolver_sistema(host: str, porta: int) -> list[str]:
    """Resolução do sistema: todos os endereços do nome, sem repetição, na ordem devolvida."""
    infos = socket.getaddrinfo(host, porta, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


class BackendPublico(httpcore.NetworkBackend):
    """Abre a conexão TCP só depois de conferir todos os endereços do nome."""

    def __init__(
        self,
        resolvedor: Resolvedor = resolver_sistema,
        base: httpcore.NetworkBackend | None = None,
    ) -> None:
        self._resolvedor = resolvedor
        self._base = base or httpcore.SyncBackend()

    def enderecos_publicos(self, host: str, porta: int) -> list[str]:
        """Resolve uma vez; recusa o nome inteiro se UM endereço não for público."""
        literal = _endereco(host)
        if literal is not None:
            brutos = [str(literal)]
        else:
            try:
                brutos = self._resolvedor(host, porta)
            except OSError as erro:
                raise httpcore.ConnectError("nome não resolvido") from erro
        enderecos = [_endereco(bruto) for bruto in brutos]
        if not enderecos:
            raise httpcore.ConnectError("nome sem endereço")
        if any(e is None or not endereco_publico(e) for e in enderecos):
            raise DestinoNaoPublico("destino fora da internet pública")
        return [str(e) for e in enderecos]

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[tuple] | None = None,
    ):  # type: ignore[no-untyped-def]
        erro: Exception | None = None
        for endereco in self.enderecos_publicos(host, port):
            try:
                return self._base.connect_tcp(
                    endereco,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as falha:
                erro = falha
        raise erro or httpcore.ConnectError("sem conexão")

    def connect_unix_socket(self, *_: object, **__: object):  # type: ignore[no-untyped-def]
        raise httpcore.ConnectError("socket Unix não é aceito")

    def sleep(self, seconds: float) -> None:
        self._base.sleep(seconds)


class TransportePublico(httpx.HTTPTransport):
    """`httpx.HTTPTransport` cujo pool de conexões usa o `BackendPublico`.

    Sem proxy, sem HTTP/2 e sem variáveis de ambiente. O pool padrão do httpx é trocado por um
    com o mesmo ajuste e o backend que confere os endereços.
    """

    def __init__(self, backend: BackendPublico) -> None:
        super().__init__(trust_env=False)
        limites = httpx.Limits()
        self._pool.close()
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=limites.max_connections,
            max_keepalive_connections=limites.max_keepalive_connections,
            keepalive_expiry=limites.keepalive_expiry,
            http1=True,
            http2=False,
            network_backend=backend,
        )
