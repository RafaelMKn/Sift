"""Equivalência de caminhos do robots.txt (RFC 9309 §2.2.2, figura 4), sem rede.

Regra e caminho precisam ser comparados na mesma forma: octetos fora do ASCII em `%XX` (UTF-8,
hexadecimal maiúsculo) e `%XX` de caractere não reservado decodificado.
"""

import pytest
from scrapers.robots import Robots

# Figura 4 da RFC 9309: (caminho como aparece, caminho a comparar). Os dois lados valem o mesmo.
FIGURA_4 = [
    ("/foo/bar?baz=quz", "/foo/bar?baz=quz"),
    ("/foo/bar/\u30c4", "/foo/bar/%E3%83%84"),
    ("/foo/bar/%E3%83%84", "/foo/bar/%E3%83%84"),
    ("/foo/bar/%62%61%7A", "/foo/bar/baz"),
]
# Mais equivalências: acento latino, caixa do hexadecimal, query e regra com curinga e `$`.
OUTRAS = [
    ("/café", "/caf%C3%A9"),
    ("/café", "/caf%c3%a9"),
    ("/caf%c3%a9", "/caf%C3%A9"),
    ("/a/ação", "/a/a%C3%A7%C3%A3o"),
    ("/busca?q=ação", "/busca?q=a%c3%a7%c3%a3o"),
    ("/emoji/\U0001f600", "/emoji/%F0%9F%98%80"),
]


def _bloqueia(regra: str, caminho: str) -> bool:
    return not Robots(f"User-agent: *\nDisallow: {regra}\n", "x").permitido(caminho)


@pytest.mark.parametrize(("a", "b"), FIGURA_4 + OUTRAS)
def test_regra_proibe_o_caminho_equivalente_nas_duas_direcoes(a, b):
    assert _bloqueia(a, a)
    assert _bloqueia(a, b)  # regra numa forma, caminho na outra.
    assert _bloqueia(b, a)  # e o inverso.


@pytest.mark.parametrize(("a", "b"), FIGURA_4 + OUTRAS)
def test_regra_allow_equivalente_libera_nas_duas_direcoes(a, b):
    texto = f"User-agent: *\nDisallow: /\nAllow: {a}\n"
    robots = Robots(texto, "x")
    assert robots.permitido(a)
    assert robots.permitido(b)


@pytest.mark.parametrize(
    ("regra", "caminho", "bloqueado"),
    [
        ("/*é$", "/x/caf%C3%A9", True),
        ("/*%C3%A9$", "/x/café", True),
        ("/café$", "/caf%C3%A9/", False),
        ("/café$", "/caf%C3%A9", True),
        ("/caf%C3%A9/*", "/café/livro", True),
        ("/cafe", "/café", False),  # sem acento é outro caminho.
        ("/caf%C3%A9", "/caf%C3%A8", False),  # outro octeto.
        ("/caf%2F", "/caf/", False),  # `%2F` é reservado e não vira `/`.
    ],
)
def test_curingas_e_ancora_valem_depois_da_normalizacao(regra, caminho, bloqueado):
    assert _bloqueia(regra, caminho) is bloqueado


@pytest.mark.parametrize("proibe_com_acento", [True, False])
def test_regra_mais_longa_vence_mesmo_com_formas_diferentes(proibe_com_acento):
    # O comprimento da regra conta na forma normalizada: `é` e `%C3%A9` pesam igual.
    proibe = "/café/" if proibe_com_acento else "/caf%C3%A9/"
    libera = "/caf%C3%A9/pub" if proibe_com_acento else "/café/pub"
    robots = Robots(f"User-agent: *\nDisallow: {proibe}\nAllow: {libera}\n", "x")
    assert robots.permitido("/café/pub/x")
    assert robots.permitido("/caf%C3%A9/pub")
    assert not robots.permitido("/café/privado")
    assert not robots.permitido("/caf%c3%a9/privado")
