"""Canário 23: teste unitário que tenta resolver um nome (rede bloqueada)."""

import socket


def test_canario_23_abre_socket():
    assert socket.getaddrinfo("example.com", 80)
