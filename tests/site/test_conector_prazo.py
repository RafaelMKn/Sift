"""O Policy Gate do conector resolve o DNS sob o prazo da execução (#171, revisão do PR #179).

A autorização não espera a resolução além do tempo que resta à execução: o transporte termina pelo
motivo de prazo, sem esperar o DNS. O resolvedor sintético lento fica preso até o fim do teste.
"""

import threading
import time
from collections.abc import Iterator

import pytest
from site_conector import PUBLICO, SITE, aprova_tudo
from transporte_falso import Relogio, pagina

from raio_x.pistas import Action, Clue, Node, PolicyGate
from raio_x.site.conector import ResolvedorNoPrazo, abrir_transporte
from raio_x.site.manifesto import MANIFESTO
from raio_x.site.rede import MAX_RESOLUCOES_PENDENTES
from raio_x.site.transporte import Limites, Motivo

NO = Node("url_canonica", f"{SITE}/")


def _fios_de_dns() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "sift-dns"]


@pytest.fixture
def solto() -> Iterator[threading.Event]:
    """Libera os resolvedores presos e espera os fios acabarem, para não vazar entre testes."""
    evento = threading.Event()
    yield evento
    evento.set()
    for fio in _fios_de_dns():
        fio.join(5)


def test_resolvedor_lento_na_autorizacao_termina_pelo_prazo_da_execucao(solto):
    relogio = Relogio()
    terminou = threading.Event()

    def lento(host: str, porta: int = 443) -> list[str]:
        relogio.t += 10  # a resolução gasta o prazo inteiro e fica presa.
        solto.wait(20)
        terminou.set()
        return [PUBLICO]

    transporte = abrir_transporte(
        Limites(tempo_por_execucao_s=0.05),
        cliente=_cliente_que_nao_deve_ser_chamado(),
        relogio=relogio.agora,
        dormir=relogio.dormir,
        resolvedor_dns=lento,
        guardrail_url=aprova_tudo,
    )

    inicio = time.monotonic()
    resultado = transporte.buscar(f"{SITE}/")

    assert resultado.motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert transporte.resumo().parada is Motivo.LIMITE_TEMPO_EXECUCAO
    assert not terminou.is_set()  # voltou sem esperar a resolução, que segue pendente.
    assert time.monotonic() - inicio < 10
    assert len(_fios_de_dns()) == 1


def _cliente_que_nao_deve_ser_chamado():
    import httpx

    def recusa(_pedido: httpx.Request) -> httpx.Response:
        raise AssertionError("a execução parou antes de qualquer pedido")

    return httpx.Client(transport=httpx.MockTransport(recusa))


def test_o_gate_nega_por_dns_dentro_do_prazo_sem_esperar_a_resolucao(solto):
    chamadas: list[str] = []

    def lento(host: str, porta: int = 443) -> list[str]:
        chamadas.append(host)
        solto.wait(20)
        return [PUBLICO]

    gate = PolicyGate(
        resolvedor=ResolvedorNoPrazo(lambda: 0.05, lento), guardrail_url=aprova_tudo
    )
    inicio = time.monotonic()
    decisao = gate.avaliar(
        Action("buscar_pagina", NO, "completo", MANIFESTO.nome),
        MANIFESTO,
        Clue(NO, "completo"),
    )

    assert (decisao.aprovada, decisao.motivo) == (False, "dns_nao_resolveu")
    assert time.monotonic() - inicio < 10
    assert chamadas == ["example.com"]


def test_prazo_ja_esgotado_nem_chama_o_resolvedor():
    chamadas: list[str] = []
    resolvedor = ResolvedorNoPrazo(
        lambda: 0.0, lambda h, p: chamadas.append(h) or [PUBLICO]
    )

    with pytest.raises(OSError, match="prazo"):
        resolvedor("example.com")

    assert chamadas == [] and _fios_de_dns() == []


def test_dentro_do_prazo_o_nome_resolve():
    assert ResolvedorNoPrazo(lambda: 5.0, lambda h, p: [PUBLICO])("example.com") == [
        PUBLICO
    ]


def test_erro_do_resolvedor_chega_ao_gate_como_oserror():
    def falha(host: str, porta: int) -> list[str]:
        raise OSError("sem nome")

    with pytest.raises(OSError, match="sem nome"):
        ResolvedorNoPrazo(lambda: 5.0, falha)("example.com")


def test_o_limite_de_resolucoes_pendentes_e_o_mesmo_do_transporte(solto):
    chamadas: list[str] = []

    def trava(host: str, porta: int) -> list[str]:
        chamadas.append(host)
        solto.wait(20)
        return [PUBLICO]

    resolvedor = ResolvedorNoPrazo(lambda: 0.02, trava)
    for _ in range(MAX_RESOLUCOES_PENDENTES):
        with pytest.raises(OSError, match="prazo"):
            resolvedor("example.com")
    assert len(_fios_de_dns()) == MAX_RESOLUCOES_PENDENTES

    inicio = time.monotonic()
    with pytest.raises(OSError, match="prazo"):  # sem fio novo: recusada na hora.
        ResolvedorNoPrazo(lambda: 5.0, trava)("example.com")
    assert time.monotonic() - inicio < 1.0
    assert len(chamadas) == MAX_RESOLUCOES_PENDENTES


def test_resolvedor_e_prazo_precisam_ser_chamaveis():
    with pytest.raises(TypeError):
        ResolvedorNoPrazo("nao", lambda h, p: [])  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ResolvedorNoPrazo(lambda: 1.0, "nao")  # type: ignore[arg-type]


def test_sem_pedido_a_pagina_so_sai_depois_do_gate_aprovar(solto):
    relogio = Relogio()
    pedidos: list[str] = []

    import httpx

    def servidor(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(str(pedido.url))
        return pagina(b"<html><body>ok</body></html>")

    transporte = abrir_transporte(
        Limites(),
        cliente=httpx.Client(transport=httpx.MockTransport(servidor)),
        relogio=relogio.agora,
        dormir=relogio.dormir,
        resolvedor_dns=lambda h, p=443: [PUBLICO],
        guardrail_url=aprova_tudo,
    )
    assert transporte.buscar(f"{SITE}/").status == 200
    assert pedidos[-1] == f"{SITE}/"
    assert 0 < transporte.restante_da_execucao() <= 300.0
