"""Policy Gate (#151): quais endereços IP são da internet pública (`endereco_publico`)."""

import ipaddress

import pytest
from politica_sintetica import PUBLICO

from raio_x.pistas.politica import endereco_publico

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
