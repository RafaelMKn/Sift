"""Equivalência de caminhos do robots.txt (RFC 9309 §2.2.2, figura 4), sem rede.

Regra e caminho precisam ser comparados na mesma forma: octetos fora do ASCII em `%XX` (UTF-8,
hexadecimal maiúsculo), `%XX` de caractere não reservado decodificado e caractere reservado
literal igual à sua forma `%XX` (o `/` do caminho, o `?` que abre a consulta e o `&` e o `=` da
consulta são delimitadores e ficam como estão).
"""

import pytest
from scrapers.robots import Robots

# Figura 4 da RFC 9309: (caminho como aparece, caminho a comparar). Os dois lados valem o mesmo.
FIGURA_4 = [
    ("/foo/bar?baz=quz", "/foo/bar?baz=quz"),
    ("/foo/bar?baz=https://foo.bar", "/foo/bar?baz=https%3A%2F%2Ffoo.bar"),
    ("/foo/bar/\u30c4", "/foo/bar/%E3%83%84"),
    ("/foo/bar/%E3%83%84", "/foo/bar/%E3%83%84"),
    ("/foo/bar/%62%61%7A", "/foo/bar/baz"),
]
# Mais equivalências: acento latino, caixa do hexadecimal, query e regra com curinga e `$`.
OUTRAS = [
    ("/foo/bar?baz=https://foo.bar", "/foo/bar?baz=https%3a%2f%2ffoo.bar"),
    ("/foo/bar?baz=https%3A%2f%2Ffoo.bar", "/foo/bar?baz=https%3a%2F%2ffoo.bar"),
    ("/p?u=a:b@c,d;e+f!g(h)i'j", "/p?u=a%3Ab%40c%2Cd%3Be%2Bf%21g%28h%29i%27j"),
    ("/p?x=[1]&y=a?b", "/p?x=%5B1%5D&y=a%3Fb"),
    ("/a:b/c@d", "/a%3Ab/c%40d"),
    ("/a,b;c+d", "/a%2Cb%3Bc%2Bd"),
    ("/a=b&c", "/a%3Db%26c"),  # fora da consulta, `=` e `&` são reservados comuns.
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


# ----------------------------------------------------- caracteres reservados (figura 4, linha 2)
# Estes pares NÃO são equivalentes: o delimitador de segmento e os separadores da consulta ficam
# literais, e a forma `%XX` de um reservado nunca vira o literal.
DIFERENTES = [
    ("/foo/bar/baz", "/foo%2Fbar/baz"),  # `/` do caminho não vira `%2F`.
    ("/a/b", "/a%2Fb"),
    ("/p?a=b&c=d", "/p?a%3Db%26c=d"),  # `=` e `&` da consulta são delimitadores.
    ("/p?a=b", "/p%3Fa=b"),  # `?` que abre a consulta não é `%3F`.
    ("/p?a=b", "/p?a%3Db"),
    ("/p?a=1/2", "/p?a=1%252F2"),  # `%25` continua `%25`: não se decodifica duas vezes.
]


@pytest.mark.parametrize(("a", "b"), DIFERENTES)
def test_formas_que_nao_sao_equivalentes_nao_se_casam(a, b):
    assert _bloqueia(a, a)
    assert not _bloqueia(a, b)
    assert not _bloqueia(b, a)


def test_disallow_literal_bloqueia_a_url_codificada_e_o_inverso():
    literal = "/foo/bar?baz=https://foo.bar"
    codificada = "/foo/bar?baz=https%3A%2F%2Ffoo.bar"
    for regra, caminho in ((literal, codificada), (codificada, literal)):
        robots = Robots(f"User-agent: *\nDisallow: {regra}\n", "x")
        assert not robots.permitido(caminho)
        assert robots.permitido("/foo/bar?baz=outro")


def test_disallow_com_curinga_na_consulta_bloqueia_a_url_codificada():
    robots = Robots("User-agent: *\nDisallow: /p?u=http*://x$\n", "x")
    assert not robots.permitido("/p?u=https%3A%2F%2Fx")
    assert not robots.permitido("/p?u=https://x")
    assert robots.permitido("/p?u=https%3A%2F%2Fx%2Fy")  # a âncora `$` vale.


def test_allow_mais_longo_em_forma_diferente_continua_vencendo():
    robots = Robots(
        "User-agent: *\nDisallow: /foo/bar?baz=\nAllow: /foo/bar?baz=https://foo.bar\n",
        "x",
    )
    assert robots.permitido("/foo/bar?baz=https%3A%2F%2Ffoo.bar")
    assert robots.permitido("/foo/bar?baz=https://foo.bar")
    assert not robots.permitido("/foo/bar?baz=https%3A%2F%2Fbaz.bar")


@pytest.mark.parametrize(
    ("regra", "caminho", "bloqueado"),
    [
        ("/a*b", "/a%2Ab", True),  # o `*` da regra é curinga e casa qualquer coisa.
        ("/a%2Ab", "/a*b", True),  # `%2A` da regra casa o `*` literal do caminho.
        ("/a%2Ab", "/axb", False),  # e não é curinga.
        ("/a%24", "/a$", True),
        ("/a$", "/a$", False),  # `$` no fim da regra é âncora, não o caractere.
        ("/a$", "/a", True),
        ("/a$b", "/a%24b", True),  # `$` no meio é o caractere literal.
    ],
)
def test_curinga_e_ancora_da_regra_nao_se_confundem_com_o_caractere(
    regra, caminho, bloqueado
):
    assert _bloqueia(regra, caminho) is bloqueado


def test_percent_literal_e_a_forma_25_nao_se_confundem():
    assert not _bloqueia("/100%$", "/100%25")  # `%25` fica `%25`; não vira `%`.
    assert _bloqueia("/100%$", "/100%")
    assert _bloqueia("/100%25$", "/100%25")
