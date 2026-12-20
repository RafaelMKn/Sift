"""Policy Gate (#151): avaliar não abre socket nem resolve pelo sistema."""

import socket

import pytest
from politica_sintetica import (
    INTERNO,
    PAGINA,
    PUBLICO,
    ResolvedorFalso,
    decidir,
    gate_dns,
    url,
)

from raio_x.pistas import PistaInvalida
from raio_x.pistas.politica import MotivoNegacao, PolicyGate

M = MotivoNegacao


# ------------------------------------------------------------------- sem rede de fato
def test_avaliar_nao_abre_socket_nem_resolve_pelo_sistema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chamadas: list[object] = []

    def espiar(*args: object, **kwargs: object) -> None:
        chamadas.append(args)
        raise AssertionError("o Policy Gate não deve tocar a rede")

    monkeypatch.setattr(socket, "socket", espiar)
    monkeypatch.setattr(socket, "getaddrinfo", espiar)
    monkeypatch.setattr(socket, "gethostbyname", espiar)
    gate = gate_dns({"interno.example.com": [INTERNO]})
    decidir(gate, url("https://interno.example.com/"))
    decidir(gate, url("https://www.example.com/"))
    decidir(gate, url("https://10.0.0.5/"))
    gate.avaliar_redirect(PAGINA, "https://example.com.br/")
    gate.avaliar_subrecurso(PAGINA, "https://cdn.example.com/a.js")
    assert chamadas == []


def test_o_gate_nao_depende_do_resolvedor_do_sistema_por_padrao() -> None:
    with pytest.raises(TypeError):
        PolicyGate()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        PolicyGate(guardrail_url=lambda _: {})  # type: ignore[call-arg]


def test_endereco_que_nao_e_texto_na_resposta_do_dns_e_resposta_invalida() -> None:
    gate = PolicyGate(
        resolvedor=lambda _: [PUBLICO, 42],  # type: ignore[list-item,return-value]
        guardrail_url=lambda _: {"decisao": "APROVADA"},
    )
    decisao = decidir(gate, url("https://www.example.com/"))
    assert (decisao.aprovada, decisao.motivo) == (False, M.DNS_RESPOSTA_INVALIDA)


def test_ip_publico_na_url_que_o_guardrail_aprova_nao_consulta_o_dns() -> None:
    dns = ResolvedorFalso()
    gate = PolicyGate(resolvedor=dns, guardrail_url=lambda _: {"decisao": "APROVADA"})
    assert decidir(gate, url(f"https://{PUBLICO}/")).aprovada
    assert dns.consultas == []


@pytest.mark.parametrize("resolvedor", [None, "dns", 42])
def test_resolvedor_ou_guardrail_que_nao_sao_chamaveis_sao_recusados(
    resolvedor: object,
) -> None:
    with pytest.raises(PistaInvalida):
        PolicyGate(resolvedor=resolvedor, guardrail_url=lambda _: {})  # type: ignore[arg-type]
    with pytest.raises(PistaInvalida):
        PolicyGate(resolvedor=ResolvedorFalso(), guardrail_url=resolvedor)  # type: ignore[arg-type]
