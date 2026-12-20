"""Transporte do site (#169): o prazo que resta vale em cada etapa que espera a rede.

DNS, conexão, TLS, leitura e escrita nunca esperam mais do que o tempo que sobra à página e à
execução, e o fallback entre endereços gasta do mesmo saldo. Relógio, DNS e socket falsos.
"""

import threading
import time

import httpcore
import pytest
from transporte_falso import SITE, GateSintetico, Relogio, manifesto

from raio_x.site.rede import MAX_RESOLUCOES_PENDENTES, BackendPublico, Prazo
from raio_x.site.transporte import Limites, Motivo, Transporte

A = "93.184.216.34"
B = "93.184.216.35"


class FluxoGravador(httpcore.NetworkStream):
    """Anota o `timeout` que cada operação recebeu e deixa o relógio andar na leitura."""

    def __init__(self, base: "BaseGravadora") -> None:
        self.base = base

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        self.base.leituras.append(timeout)
        return b""

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.base.escritas.append(timeout)

    def close(self) -> None:
        pass

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):  # type: ignore[no-untyped-def]
        self.base.tls.append(timeout)
        return FluxoGravador(self.base)

    def get_extra_info(self, info: str) -> object:
        return None


class BaseGravadora(httpcore.NetworkBackend):
    def __init__(self, relogio: Relogio, gasta: list[float] | None = None) -> None:
        self.relogio = relogio
        self.gasta = list(
            gasta or []
        )  # quanto cada tentativa de conexão gasta antes de falhar.
        self.conexoes: list[tuple[str, float | None]] = []
        self.leituras: list[float | None] = []
        self.escritas: list[float | None] = []
        self.tls: list[float | None] = []

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):  # type: ignore[no-untyped-def]
        self.conexoes.append((host, timeout))
        if self.gasta:
            self.relogio.t += self.gasta.pop(0)
            raise httpcore.ConnectError("recusou")
        return FluxoGravador(self)

    def connect_unix_socket(self, path, timeout=None, socket_options=None):  # type: ignore[no-untyped-def]
        raise AssertionError("sem socket Unix")

    def sleep(self, seconds: float) -> None:
        pass


def backend(relogio: Relogio, enderecos: list[str], gasta: list[float] | None = None):  # type: ignore[no-untyped-def]
    prazo = Prazo(relogio.agora)
    base = BaseGravadora(relogio, gasta)
    return BackendPublico(lambda *_: enderecos, base, prazo), base, prazo


# ------------------------------------------------------------------------------- o prazo
def test_prazo_sem_fim_nao_limita_nada() -> None:
    prazo = Prazo(Relogio().agora)
    assert prazo.restante() is None
    assert prazo.limitar(7.0, httpcore.ReadTimeout) == 7.0
    assert prazo.limitar(None, httpcore.ReadTimeout) is None


def test_prazo_devolve_o_menor_entre_o_pedido_e_o_que_resta() -> None:
    relogio = Relogio()
    prazo = Prazo(relogio.agora)
    prazo.definir(relogio.t + 5)
    assert prazo.limitar(10.0, httpcore.ReadTimeout) == 5.0
    assert prazo.limitar(2.0, httpcore.ReadTimeout) == 2.0
    assert prazo.limitar(None, httpcore.ReadTimeout) == 5.0
    relogio.t += 4
    assert prazo.limitar(10.0, httpcore.ReadTimeout) == pytest.approx(1.0)


def test_prazo_esgotado_levanta_o_erro_pedido_sem_repetir_nada() -> None:
    relogio = Relogio()
    prazo = Prazo(relogio.agora)
    prazo.definir(relogio.t + 1)
    relogio.t += 1
    with pytest.raises(httpcore.WriteTimeout):
        prazo.limitar(10.0, httpcore.WriteTimeout)
    prazo.definir(None)
    assert prazo.limitar(10.0, httpcore.WriteTimeout) == 10.0


# ------------------------------------------------------------------- conexão e fallback
def test_a_conexao_recebe_no_maximo_o_tempo_que_resta() -> None:
    relogio = Relogio()
    rede, base, prazo = backend(relogio, [A])
    prazo.definir(relogio.t + 5)
    rede.connect_tcp("example.com", 443, timeout=10.0)
    assert base.conexoes == [(A, 5.0)]


def test_o_fallback_entre_enderecos_gasta_do_mesmo_saldo() -> None:
    relogio = Relogio()
    rede, base, prazo = backend(relogio, [A, B], gasta=[3.0])
    prazo.definir(relogio.t + 5)
    rede.connect_tcp("example.com", 443, timeout=10.0)
    assert base.conexoes == [(A, 5.0), (B, pytest.approx(2.0))]


def test_sem_saldo_o_fallback_nao_tenta_outro_endereco() -> None:
    relogio = Relogio()
    rede, base, prazo = backend(relogio, [A, B], gasta=[6.0])
    prazo.definir(relogio.t + 5)
    with pytest.raises(httpcore.ConnectTimeout):
        rede.connect_tcp("example.com", 443, timeout=10.0)
    assert base.conexoes == [(A, 5.0)]  # o segundo endereço nem foi tentado.


# ----------------------------------------------------------------- leitura, escrita e TLS
def test_leitura_escrita_e_tls_recebem_no_maximo_o_tempo_que_resta() -> None:
    relogio = Relogio()
    rede, base, prazo = backend(relogio, [A])
    prazo.definir(relogio.t + 5)
    fluxo = rede.connect_tcp("example.com", 443, timeout=10.0)
    relogio.t += 2
    fluxo.read(100, timeout=10.0)
    fluxo.write(b"x", timeout=None)
    seguro = fluxo.start_tls(None, "example.com", timeout=10.0)  # type: ignore[arg-type]
    relogio.t += 2
    seguro.read(100, timeout=10.0)  # o fluxo TLS também é limitado.
    assert base.leituras == [pytest.approx(3.0), pytest.approx(1.0)]
    assert base.escritas == [pytest.approx(3.0)] and base.tls == [pytest.approx(3.0)]


def test_depois_do_prazo_a_leitura_nem_chama_a_rede() -> None:
    relogio = Relogio()
    rede, base, prazo = backend(relogio, [A])
    prazo.definir(relogio.t + 5)
    fluxo = rede.connect_tcp("example.com", 443, timeout=10.0)
    relogio.t += 5
    with pytest.raises(httpcore.ReadTimeout):
        fluxo.read(100, timeout=10.0)
    with pytest.raises(httpcore.WriteTimeout):
        fluxo.write(b"x", timeout=10.0)
    assert base.leituras == [] and base.escritas == []


# --------------------------------------------------------------------------------- DNS
def test_dns_que_demora_alem_do_prazo_nao_segura_a_busca() -> None:
    solto = threading.Event()
    base = BaseGravadora(Relogio())
    prazo = Prazo(time.monotonic)

    def trava(host: str, porta: int) -> list[str]:
        solto.wait(
            10
        )  # a resolução do sistema não é interrompível; o prazo vale mesmo assim.
        return [A]

    rede = BackendPublico(trava, base, prazo)
    prazo.definir(time.monotonic() + 0.05)
    try:
        with pytest.raises(httpcore.ConnectTimeout):
            rede.connect_tcp("example.com", 443, timeout=10.0)
    finally:
        solto.set()
    assert base.conexoes == []


def test_dns_com_prazo_ja_esgotado_nem_chama_o_resolvedor() -> None:
    relogio = Relogio()
    chamadas: list[str] = []
    prazo = Prazo(relogio.agora)
    rede = BackendPublico(
        lambda host, porta: chamadas.append(host) or [A], BaseGravadora(relogio), prazo
    )
    prazo.definir(relogio.t - 1)
    with pytest.raises(httpcore.ConnectTimeout):
        rede.connect_tcp("example.com", 443)
    assert chamadas == []


def test_erro_de_dns_continua_sendo_nome_nao_resolvido_com_prazo() -> None:
    relogio = Relogio()
    prazo = Prazo(relogio.agora)

    def falha(host: str, porta: int) -> list[str]:
        raise TimeoutError(
            "o resolvedor do sistema esgotou"
        )  # um OSError, não o prazo.

    rede = BackendPublico(falha, BaseGravadora(relogio), prazo)
    prazo.definir(relogio.t + 5)
    with pytest.raises(httpcore.ConnectError, match="nome não resolvido"):
        rede.connect_tcp("example.com", 443)


def test_sem_prazo_o_dns_roda_no_proprio_fluxo() -> None:
    fios: list[threading.Thread] = []

    def resolve(host: str, porta: int) -> list[str]:
        fios.append(threading.current_thread())
        return [A]

    relogio = Relogio()
    BackendPublico(resolve, BaseGravadora(relogio), Prazo(relogio.agora)).connect_tcp(
        "example.com", 443
    )
    assert fios == [threading.current_thread()]


# ------------------------------------------------------- resoluções pendentes têm limite (L-075)
def _fios_de_dns() -> list[threading.Thread]:
    return [f for f in threading.enumerate() if f.name == "sift-dns"]


def _esperar_os_fios_de_dns() -> None:
    for fio in _fios_de_dns():
        fio.join(timeout=5)
    assert _fios_de_dns() == []


def test_resolucoes_presas_nao_acumulam_fios_alem_do_limite() -> None:
    solto = threading.Event()
    chamadas: list[str] = []

    def trava(host: str, porta: int) -> list[str]:
        chamadas.append(host)
        solto.wait(10)
        return [A]

    relogio = Relogio()
    prazo = Prazo(time.monotonic)
    rede = BackendPublico(trava, BaseGravadora(relogio), prazo)
    try:
        for _ in range(MAX_RESOLUCOES_PENDENTES):
            prazo.definir(time.monotonic() + 0.02)
            with pytest.raises(httpcore.ConnectTimeout):
                rede.connect_tcp("example.com", 443, timeout=10.0)
        assert len(_fios_de_dns()) == MAX_RESOLUCOES_PENDENTES
        # Uma a mais: recusada de imediato, sem criar fio nem chamar o resolvedor.
        prazo.definir(time.monotonic() + 5.0)
        inicio = time.monotonic()
        with pytest.raises(httpcore.ConnectTimeout, match="pendentes"):
            rede.connect_tcp("example.com", 443, timeout=10.0)
        assert time.monotonic() - inicio < 1.0
        assert len(chamadas) == MAX_RESOLUCOES_PENDENTES
        assert len(_fios_de_dns()) == MAX_RESOLUCOES_PENDENTES
    finally:
        solto.set()
        _esperar_os_fios_de_dns()


def test_o_limite_de_resolucoes_e_liberado_quando_o_fio_termina() -> None:
    solto = threading.Event()
    prazo = Prazo(time.monotonic)

    def trava(host: str, porta: int) -> list[str]:
        solto.wait(10)
        return [A]

    rede = BackendPublico(trava, BaseGravadora(Relogio()), prazo)
    try:
        for _ in range(MAX_RESOLUCOES_PENDENTES):
            prazo.definir(time.monotonic() + 0.02)
            with pytest.raises(httpcore.ConnectTimeout):
                rede.connect_tcp("example.com", 443, timeout=10.0)
    finally:
        solto.set()
        _esperar_os_fios_de_dns()
    # Os fios terminaram: o limite voltou inteiro e uma resolução normal passa.
    base = BaseGravadora(Relogio())
    prazo.definir(time.monotonic() + 5.0)
    BackendPublico(lambda *_: [A], base, prazo).connect_tcp("example.com", 443)
    assert base.conexoes == [(A, pytest.approx(5.0, abs=1.0))]


def test_fio_que_nao_consegue_nascer_devolve_a_vaga_do_limite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prazo = Prazo(time.monotonic)
    rede = BackendPublico(lambda *_: [A], BaseGravadora(Relogio()), prazo)
    with monkeypatch.context() as ctx:

        def sem_fio(self: threading.Thread) -> None:
            raise RuntimeError("can't start new thread")

        ctx.setattr(threading.Thread, "start", sem_fio)
        for _ in range(MAX_RESOLUCOES_PENDENTES + 1):
            prazo.definir(time.monotonic() + 5.0)
            with pytest.raises(RuntimeError, match="start new thread"):
                rede.connect_tcp("example.com", 443)
    prazo.definir(time.monotonic() + 5.0)  # a vaga voltou: a resolução normal passa.
    rede.connect_tcp("example.com", 443)


def test_o_fio_de_dns_nao_segura_o_encerramento_do_processo() -> None:
    solto = threading.Event()
    prazo = Prazo(time.monotonic)
    rede = BackendPublico(
        lambda *_: solto.wait(10) and [A], BaseGravadora(Relogio()), prazo
    )
    prazo.definir(time.monotonic() + 0.02)
    try:
        with pytest.raises(httpcore.ConnectTimeout):
            rede.connect_tcp("example.com", 443, timeout=10.0)
        assert [f.daemon for f in _fios_de_dns()] == [True]
    finally:
        solto.set()
        _esperar_os_fios_de_dns()


# ------------------------------------------------------------------- ligado ao transporte
def test_o_dns_gasta_do_prazo_da_execucao_antes_de_conectar() -> None:
    relogio = Relogio()
    base = BaseGravadora(relogio)

    def resolve(host: str, porta: int) -> list[str]:
        relogio.t += 2.0  # a resolução levou 2 s dos 2,5 s que a execução tem.
        return [A]

    transporte = Transporte(
        GateSintetico(),
        manifesto(),
        limites=Limites(tempo_por_pagina_s=10.0, tempo_por_execucao_s=2.5),
        relogio=relogio.agora,
        dormir=relogio.dormir,
        resolvedor=resolve,
        rede=base,
    )
    with transporte:
        transporte.buscar(f"{SITE}/a")
    assert base.conexoes and base.conexoes[0][1] == pytest.approx(0.5)


def test_prazo_esgotado_no_dns_do_transporte_conta_o_motivo_da_execucao() -> None:
    relogio = Relogio()
    base = BaseGravadora(relogio)

    def resolve(host: str, porta: int) -> list[str]:
        relogio.t += 3.0
        return [A]

    transporte = Transporte(
        GateSintetico(),
        manifesto(),
        limites=Limites(tempo_por_pagina_s=10.0, tempo_por_execucao_s=2.5),
        relogio=relogio.agora,
        dormir=relogio.dormir,
        resolvedor=resolve,
        rede=base,
    )
    with transporte:
        resultado = transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert base.conexoes == []  # sem saldo, a conexão nem foi aberta.
