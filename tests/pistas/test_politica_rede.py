"""Policy Gate (#151): proteção de rede, sem rede. O DNS e o guardrail de URL são os do teste.

Nenhum teste abre socket: o resolvedor é uma tabela em memória (`politica_sintetica`) e o
pytest-socket bloqueia o resto. Cada recusa de antes do DNS prova também que o resolvedor não
foi consultado.
"""

import ipaddress

import pytest
from politica_sintetica import (
    INTERNO,
    PUBLICO,
    ResolvedorFalso,
    acao_de,
    decidir,
    manifesto,
    montar_gate,
    semente,
    url,
)

from raio_x.pistas import Node
from raio_x.pistas.politica import MotivoNegacao, PolicyGate, endereco_publico

M = MotivoNegacao

RECUSADOS = [
    "127.0.0.1", "127.1.2.3", "10.0.0.1", "10.255.255.254", "172.16.0.1", "172.31.255.255",
    "192.168.1.1", "169.254.169.254", "0.0.0.0", "0.1.2.3", "100.64.0.1",  # noqa: S104
    "100.127.255.255", "192.0.0.1", "192.0.2.1", "198.18.0.1", "198.51.100.1",
    "203.0.113.1", "224.0.0.1", "239.255.255.250", "240.0.0.1", "255.255.255.255",
    "::", "::1", "::2", "fe80::1", "fc00::1", "fd12:3456::1", "fec0::1", "ff02::1",
    "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "::ffff:0.0.0.0",
    "::ffff:100.64.0.1", "::7f00:1", "2001:db8::1", "2001:0:4136:e378:8000:63bf:3fff:fdd2",
    "2002:7f00:1::1", "2002:0a00:1::1", "64:ff9b::7f00:1", "100::1",
]  # fmt: skip
ACEITOS = [
    PUBLICO, "8.8.8.8", "1.1.1.1", "172.32.0.1", "100.128.0.1", "2606:4700:4700::1111",
    "2a00:1450:4001::200e", "::ffff:8.8.8.8", "2002:0808:0808::1",
]  # fmt: skip


@pytest.mark.parametrize("texto", RECUSADOS)
def test_endereco_fora_da_internet_publica_e_recusado(texto: str) -> None:
    assert endereco_publico(ipaddress.ip_address(texto)) is False


@pytest.mark.parametrize("texto", ACEITOS)
def test_endereco_unicast_global_e_aceito(texto: str) -> None:
    assert endereco_publico(ipaddress.ip_address(texto)) is True


# --------------------------------------------------------------------------- aprovadas
@pytest.mark.parametrize(
    ("recurso", "consultado"),
    [
        (Node("dominio", "example.com"), "example.com"),
        (url("https://www.example.com/contato?pagina=2"), "www.example.com"),
        (url("http://example.com/"), "example.com"),
        (url("https://example.com:443/x"), "example.com"),
        (url("https://www.Example.com./x"), "www.example.com"),
        (url("https://loja.example.com.br/"), "loja.example.com.br"),
    ],
)
def test_url_publica_e_aprovada_e_o_nome_e_resolvido_uma_vez(
    recurso: Node, consultado: str
) -> None:
    dns = ResolvedorFalso()
    decisao = decidir(montar_gate(dns), recurso)
    assert (decisao.aprovada, decisao.motivo) == (True, "")
    assert dns.consultas == [consultado]


def test_perfil_e_cnpj_nao_tem_rede_para_proteger() -> None:
    dns = ResolvedorFalso()
    gate = montar_gate(dns)
    alvo = manifesto(accepts=("perfil_plataforma",))
    pista = semente(Node("perfil_plataforma", "plataforma/exemplo"))
    assert gate.avaliar(acao_de(pista, alvo), alvo, pista).aprovada
    assert dns.consultas == []


# ------------------------------------------------------- recusadas antes do DNS
@pytest.mark.parametrize(
    "endereco",
    [
        "https://10.0.0.5/admin",
        "https://127.0.0.1/",
        "https://169.254.169.254/",
        "https://192.168.0.10/",
        "https://172.16.0.1/",
        "https://100.64.0.1/",
        "https://0.0.0.0/",
        "https://localhost/",
        "https://intranet/",
        "https://app.internal/",
        "https://app.local/",
        "https://printer.lan/",
        "https://router.home.arpa/",
        "https://2130706433/",
        "https://0x7f.0.0.1/",
        "https://127.1/",
        "https://0177.0.0.1/",
    ],
)
def test_host_privado_ou_reservado_nao_vira_action_nem_consulta_o_dns(
    endereco: str,
) -> None:
    dns = ResolvedorFalso()
    decisao = decidir(montar_gate(dns), url(endereco))
    assert (decisao.aprovada, decisao.motivo) == (False, M.HOST_PRIVADO)
    assert dns.consultas == []


@pytest.mark.parametrize(
    ("endereco", "motivo"),
    [
        # A normalização da URL perde os colchetes do IPv6, e a URL deixa de ser legível.
        ("https://[::1]/", M.URL_INVALIDA),
        # IP escrito na URL, mesmo público: o guardrail barra.
        ("https://93.184.216.34/", M.URL_BLOQUEADA),
        ("https://example.com:8443/", M.URL_BLOQUEADA),
        ("https://example.test/", M.URL_BLOQUEADA),
        ("https://seguro.example.com.br/", M.URL_EXIGE_REVISAO),
    ],
)
def test_recusas_do_guardrail_de_url_e_da_leitura_da_url(
    endereco: str, motivo: M
) -> None:
    dns = ResolvedorFalso()
    decisao = decidir(montar_gate(dns), url(endereco))
    assert (decisao.aprovada, decisao.motivo) == (False, motivo)
    assert dns.consultas == []


@pytest.mark.parametrize("resposta", [{"decisao": "OUTRA"}, {}, None, "APROVADA"])
def test_guardrail_que_nao_aprova_de_forma_clara_nega_por_seguranca(
    resposta: object,
) -> None:
    gate = PolicyGate(resolvedor=ResolvedorFalso(), guardrail_url=lambda _: resposta)  # type: ignore[arg-type,return-value]
    decisao = decidir(gate, url("https://www.example.com/"))
    assert (decisao.aprovada, decisao.motivo) == (False, M.URL_BLOQUEADA)


def test_a_rede_vale_mesmo_quando_o_guardrail_aprova_tudo() -> None:
    dns = ResolvedorFalso({"interno.example.com": [INTERNO]})
    gate = PolicyGate(resolvedor=dns, guardrail_url=lambda _: {"decisao": "APROVADA"})
    decisao = decidir(gate, url("https://interno.example.com/"))
    assert decisao.motivo == M.DNS_INTERNO
