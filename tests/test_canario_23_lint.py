"""Canário 23: captura ampla de Exception sem justificativa (BLE001)."""


def test_canario_23_captura_ampla():
    try:
        valor = 1 + 1
    except Exception as erro:
        valor = erro
    assert valor == 2
