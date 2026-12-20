"""Transporte do site (#169), critério 6 e DNS rebinding: nenhum socket nos testes e conexão só
para endereço público conferido. DNS e socket falsos; a suíte roda com sockets bloqueados."""

import socket

import httpcore
import pytest
from pytest_socket import SocketBlockedError
from transporte_falso import SITE, GateSintetico, Relogio, manifesto

from raio_x.pistas.politica import endereco_publico
from raio_x.site.rede import BackendPublico, DestinoNaoPublico, resolver_sistema
from raio_x.site.transporte import Motivo, Transporte

PUBLICO = "93.184.216.34"


class FluxoFalso(httpcore.NetworkStream):
    """Entende um GET HTTP/1.1 (linha e `Host`) e devolve a resposta combinada."""

    def __init__(self, rede: "RedeFalsa", endereco: str) -> None:
        self.rede, self.endereco = rede, endereco
        self.pendente = b""

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        if not buffer:  # o httpcore escreve um corpo vazio depois dos cabeçalhos.
            return
        linhas = buffer.decode("latin-1").split("\r\n")
        host = next(
            (
                x.split(":", 1)[1].strip()
                for x in linhas
                if x.lower().startswith("host:")
            ),
            "",
        )
        self.rede.pedidos.append((self.endereco, host, linhas[0].split(" ")[1]))
        corpo = b"<html>ola</html>"
        cabecalho = (
            b"HTTP/1.1 200 OK\r\ncontent-type: text/html\r\ncontent-length: %d\r\n\r\n"
        )
        self.pendente = cabecalho % len(corpo) + corpo

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        dados, self.pendente = self.pendente[:max_bytes], self.pendente[max_bytes:]
        return dados

    def close(self) -> None:
        pass

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):  # type: ignore[no-untyped-def]
        self.rede.sni.append(server_hostname)
        return self

    def get_extra_info(self, info: str) -> object:
        return None


class RedeFalsa(httpcore.NetworkBackend):
    def __init__(self) -> None:
        self.conexoes: list[tuple[str, int]] = []
        self.pedidos: list[tuple[str, str, str]] = []
        self.sni: list[str | None] = []

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):  # type: ignore[no-untyped-def]
        self.conexoes.append((host, port))
        return FluxoFalso(self, host)

    def connect_unix_socket(self, path, timeout=None, socket_options=None):  # type: ignore[no-untyped-def]
        raise AssertionError("socket Unix não deveria ser aberto")

    def sleep(self, seconds: float) -> None:
        pass


def transporte_com(
    dns: dict[str, list[str]], rede: RedeFalsa
) -> tuple[Transporte, list[str]]:
    consultas: list[str] = []

    def resolver(host: str, porta: int) -> list[str]:
        consultas.append(host)
        if host not in dns:
            raise OSError("nome não resolvido")
        return dns[host]

    relogio = Relogio()
    transporte = Transporte(
        GateSintetico(),
        manifesto(),
        relogio=relogio.agora,
        dormir=relogio.dormir,
        resolvedor=resolver,
        rede=rede,
    )
    return transporte, consultas


# --------------------------------------------------------------------------- critério 6
@pytest.mark.filterwarnings("ignore::UserWarning")
def test_a_suite_roda_com_sockets_bloqueados() -> None:
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


def test_cliente_proprio_com_rede_falsa_busca_sem_abrir_socket() -> None:
    rede = RedeFalsa()
    transporte, _ = transporte_com({"example.com": [PUBLICO]}, rede)
    with transporte:
        resultado = transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.corpo) == (None, b"<html>ola</html>")
    assert len(rede.pedidos) == 2  # robots.txt e a página.


# ----------------------------------------------------------------------- DNS rebinding
def test_conecta_no_endereco_conferido_e_fala_o_nome_do_site_no_host_e_no_sni() -> None:
    rede = RedeFalsa()
    transporte, consultas = transporte_com({"example.com": [PUBLICO]}, rede)
    with transporte:
        transporte.buscar(f"{SITE}/a")
    assert {c[0] for c in rede.conexoes} == {
        PUBLICO
    }  # nunca o nome: sem segunda resolução.
    assert {p[1] for p in rede.pedidos} == {"example.com"}
    assert set(rede.sni) == {"example.com"}
    assert consultas and set(consultas) == {"example.com"}


@pytest.mark.parametrize(
    "respostas",
    [
        ["10.0.0.7"],
        ["127.0.0.1"],
        ["169.254.169.254"],
        ["::1"],
        ["fe80::1"],
        ["::ffff:10.0.0.7"],
        ["100.64.0.1"],
        [PUBLICO, "10.0.0.7"],  # um endereço interno recusa o nome todo.
        ["não é um endereço"],
    ],
)
def test_nome_que_resolve_para_endereco_interno_nao_conecta_e_encerra_o_dominio(
    respostas: list[str],
) -> None:
    rede = RedeFalsa()
    transporte, _ = transporte_com({"example.com": respostas}, rede)
    with transporte:
        resultado = transporte.buscar(f"{SITE}/a")
        assert resultado.motivo is Motivo.DESTINO_NAO_PUBLICO
        assert rede.conexoes == []
        assert transporte.buscar(f"{SITE}/b").motivo is Motivo.DOMINIO_ENCERRADO


def test_nome_que_nao_resolve_e_erro_de_rede_sem_conectar() -> None:
    rede = RedeFalsa()
    transporte, _ = transporte_com({}, rede)
    with transporte:
        assert transporte.buscar(f"{SITE}/a").motivo is Motivo.ERRO_DE_REDE
    assert rede.conexoes == []


# ------------------------------------------------------------------------------ backend
def backend(dns: dict[str, list[str]]) -> tuple[BackendPublico, RedeFalsa]:
    rede = RedeFalsa()
    return BackendPublico(lambda host, _porta: dns[host], rede), rede


def test_backend_conecta_ao_primeiro_endereco_publico_e_tenta_o_proximo_se_falhar() -> (
    None
):
    class Falha(RedeFalsa):
        def connect_tcp(
            self, host, port, timeout=None, local_address=None, socket_options=None
        ):  # type: ignore[no-untyped-def]
            if host == "93.184.216.34":
                raise httpcore.ConnectError("recusou")
            return super().connect_tcp(host, port)

    rede = Falha()
    base = BackendPublico(lambda *_: ["93.184.216.34", "93.184.216.35"], rede)
    base.connect_tcp("example.com", 443)
    assert rede.conexoes == [("93.184.216.35", 443)]


def test_backend_com_todos_os_enderecos_recusando_levanta_o_ultimo_erro() -> None:
    class Falha(RedeFalsa):
        def connect_tcp(
            self, host, port, timeout=None, local_address=None, socket_options=None
        ):  # type: ignore[no-untyped-def]
            raise httpcore.ConnectTimeout("lento")

    with pytest.raises(httpcore.ConnectTimeout):
        BackendPublico(lambda *_: [PUBLICO], Falha()).connect_tcp("example.com", 443)


def test_backend_aceita_ip_publico_literal_e_recusa_o_interno() -> None:
    base, rede = backend({})
    base.connect_tcp(PUBLICO, 80)
    assert rede.conexoes == [(PUBLICO, 80)]
    with pytest.raises(DestinoNaoPublico):
        base.connect_tcp("10.0.0.7", 80)
    with pytest.raises(DestinoNaoPublico):
        base.connect_tcp("[::1]", 80)


def test_backend_sem_endereco_e_socket_unix_sao_recusados() -> None:
    base, _ = backend({"example.com": []})
    with pytest.raises(httpcore.ConnectError, match="sem endereço"):
        base.connect_tcp("example.com", 443)
    with pytest.raises(httpcore.ConnectError, match="Unix"):
        base.connect_unix_socket("/tmp/x")  # noqa: S108 — nenhum socket é aberto: a chamada é recusada.


def test_backend_repassa_a_espera_ao_backend_de_base() -> None:
    esperas: list[float] = []

    class Base(RedeFalsa):
        def sleep(self, seconds: float) -> None:
            esperas.append(seconds)

    BackendPublico(lambda *_: [PUBLICO], Base()).sleep(2.0)
    assert esperas == [2.0]


def test_o_endereco_publico_usado_e_o_do_policy_gate() -> None:
    # Um só critério de "endereço público" no código: o do Gate (sem lista duplicada).
    import raio_x.site.rede as rede

    assert rede.endereco_publico is endereco_publico


def test_resolvedor_do_sistema_junta_os_enderecos_sem_repetir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    infos = [
        (2, 1, 6, "", (PUBLICO, 80)),
        (2, 1, 6, "", (PUBLICO, 80)),
        (2, 1, 6, "", ("93.184.216.35", 80)),
    ]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: infos)
    assert resolver_sistema("example.com", 80) == [PUBLICO, "93.184.216.35"]
