"""Conexão do transporte do site: só abre TCP para endereço público, conferido na conexão (#169).

O Policy Gate (`raio_x.pistas.politica`) resolve o nome para decidir, mas não conecta
(`docs/engenharia/pistas.md`, "DNS rebinding"). Este módulo põe a conferência no ponto em que a
conexão nasce: o nome é resolvido UMA vez, todos os endereços devolvidos são conferidos com
`endereco_publico` do Gate e a conexão vai para um endereço já conferido. Não há segunda
resolução entre conferir e conectar. O nome original continua no `Host` e no SNI/validação do
certificado, porque o HTTP e o TLS seguem falando do nome da URL.

Cópia adaptada de `experiments/scrapers/transporte.py` (`src` não importa de `experiments`); a
lista de redes públicas é a do Policy Gate, sem duplicá-la.

O prazo do pedido (`Prazo`) vale em cada etapa que espera a rede: resolução de DNS, conexão (com o
fallback entre endereços), TLS, leitura e escrita. Cada etapa recebe no máximo o tempo que resta,
em vez de um tempo limite fixo por operação.
"""

import ipaddress
import socket
import ssl
import threading
from collections.abc import Callable, Iterable

import httpcore
import httpx

from raio_x.pistas.politica import Endereco, endereco_publico

Resolvedor = Callable[[str, int], list[str]]

# Resoluções de DNS que podem estar em andamento ao mesmo tempo no processo (as que passaram do
# prazo e seguem presas no sistema contam). Esgotado o limite, a conexão é recusada sem criar fio.
MAX_RESOLUCOES_PENDENTES = 4
_PENDENTES = threading.BoundedSemaphore(MAX_RESOLUCOES_PENDENTES)


class DestinoNaoPublico(httpcore.ConnectError):
    """O nome resolveu para (ou a URL é) um endereço fora da internet pública."""


class Prazo:
    """Fim do pedido em curso no relógio injetado; a rede nunca espera além dele.

    `definir(fim)` abre o prazo de um pedido e `definir(None)` o fecha (sem prazo, nada é limitado).
    Uma instância serve a um só fluxo, como o transporte.
    """

    def __init__(self, relogio: Callable[[], float]) -> None:
        self._relogio = relogio
        self._fim: float | None = None

    def definir(self, fim: float | None) -> None:
        self._fim = fim

    def restante(self) -> float | None:
        """Segundos que faltam (pode ser zero ou negativo); `None` sem prazo."""
        return None if self._fim is None else self._fim - self._relogio()

    def limitar(
        self, timeout: float | None, erro: type[httpcore.TimeoutException]
    ) -> float | None:
        """`timeout` do pedido, reduzido ao que resta; prazo esgotado levanta `erro`."""
        restante = self.restante()
        if restante is None:
            return timeout
        if restante <= 0:
            raise erro("prazo do pedido esgotado")
        return restante if timeout is None else min(timeout, restante)


def _endereco(texto: str) -> Endereco | None:
    try:
        return ipaddress.ip_address(texto.strip("[]").split("%", 1)[0])
    except ValueError:
        return None


def resolver_sistema(host: str, porta: int) -> list[str]:
    """Resolução do sistema: todos os endereços do nome, sem repetição, na ordem devolvida."""
    infos = socket.getaddrinfo(host, porta, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _resolver_no_prazo(
    resolvedor: Resolvedor, host: str, porta: int, restante: float
) -> list[str]:
    """Espera a resolução por no máximo `restante` segundos.

    A resolução do sistema (`getaddrinfo`) bloqueia e não se interrompe: ela roda num fio à parte
    e, passado o prazo, a busca segue sem esperá-la. Esse fio continua contando no limite
    compartilhado `MAX_RESOLUCOES_PENDENTES` até o sistema responder, então uma sequência de
    nomes que travam não acumula fios: a resolução que passar do limite é recusada, sem fio novo.
    O fio é `daemon`: um nome preso não segura o encerramento do processo.
    """
    if not _PENDENTES.acquire(blocking=False):
        raise httpcore.ConnectTimeout("resoluções de DNS pendentes demais")
    pronto = threading.Event()
    resultado: list[list[str] | BaseException] = []

    def trabalho() -> None:
        try:
            resultado.append(resolvedor(host, porta))
        except BaseException as erro:  # noqa: BLE001 — repassado a quem espera.
            resultado.append(erro)
        finally:
            _PENDENTES.release()
            pronto.set()

    try:
        threading.Thread(target=trabalho, name="sift-dns", daemon=True).start()
    except BaseException:
        _PENDENTES.release()
        raise
    if not pronto.wait(restante):
        raise httpcore.ConnectTimeout("resolução de DNS passou do prazo")
    if isinstance(resultado[0], BaseException):
        raise resultado[0]
    return resultado[0]


class _FluxoComPrazo(httpcore.NetworkStream):
    """Fluxo de rede cujas operações nunca esperam além do prazo do pedido."""

    def __init__(self, base: httpcore.NetworkStream, prazo: Prazo) -> None:
        self._base = base
        self._prazo = prazo

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._base.read(
            max_bytes, self._prazo.limitar(timeout, httpcore.ReadTimeout)
        )

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._base.write(buffer, self._prazo.limitar(timeout, httpcore.WriteTimeout))

    def close(self) -> None:
        self._base.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        seguro = self._base.start_tls(
            ssl_context,
            server_hostname,
            self._prazo.limitar(timeout, httpcore.ConnectTimeout),
        )
        return _FluxoComPrazo(seguro, self._prazo)

    def get_extra_info(self, info: str) -> object:
        return self._base.get_extra_info(info)


class BackendPublico(httpcore.NetworkBackend):
    """Abre a conexão TCP só depois de conferir todos os endereços do nome."""

    def __init__(
        self,
        resolvedor: Resolvedor = resolver_sistema,
        base: httpcore.NetworkBackend | None = None,
        prazo: Prazo | None = None,
    ) -> None:
        self._resolvedor = resolvedor
        self._base = base or httpcore.SyncBackend()
        self._prazo = prazo

    def _resolver(self, host: str, porta: int) -> list[str]:
        restante = (
            None
            if self._prazo is None
            else self._prazo.limitar(None, httpcore.ConnectTimeout)
        )
        if restante is None:
            return self._resolvedor(host, porta)
        return _resolver_no_prazo(self._resolvedor, host, porta, restante)

    def enderecos_publicos(self, host: str, porta: int) -> list[str]:
        """Resolve uma vez; recusa o nome inteiro se UM endereço não for público."""
        literal = _endereco(host)
        if literal is not None:
            brutos = [str(literal)]
        else:
            try:
                brutos = self._resolver(host, porta)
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
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        erro: Exception | None = None
        for endereco in self.enderecos_publicos(host, port):
            # Cada tentativa gasta do mesmo saldo: sem ele, o fallback não tenta outro endereço.
            limite = self._limitar(timeout)
            try:
                fluxo = self._base.connect_tcp(
                    endereco,
                    port,
                    timeout=limite,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as falha:
                erro = falha
            else:
                return self._com_prazo(fluxo)
        raise erro or httpcore.ConnectError("sem conexão")

    def _limitar(self, timeout: float | None) -> float | None:
        if self._prazo is None:
            return timeout
        return self._prazo.limitar(timeout, httpcore.ConnectTimeout)

    def _com_prazo(self, fluxo: httpcore.NetworkStream) -> httpcore.NetworkStream:
        return fluxo if self._prazo is None else _FluxoComPrazo(fluxo, self._prazo)

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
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


def cliente_publico(
    timeout_s: float,
    resolvedor: Resolvedor | None = None,
    rede: httpcore.NetworkBackend | None = None,
    prazo: Prazo | None = None,
) -> httpx.Client:
    """Cliente do modo externo: sem redirect automático, sem ambiente e só endereço público.

    `resolvedor` e `rede` só trocam o DNS e o socket, para os testes não tocarem a rede. `prazo`,
    quando dado, limita cada etapa de rede ao tempo que resta ao pedido.
    """
    backend = BackendPublico(resolvedor or resolver_sistema, rede, prazo)
    return httpx.Client(
        timeout=httpx.Timeout(timeout_s),
        follow_redirects=False,
        trust_env=False,
        transport=TransportePublico(backend),
    )
