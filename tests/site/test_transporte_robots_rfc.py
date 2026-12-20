"""robots.txt do transporte (#169): casos da RFC 9309 sobre o analisador copiado dos experimentos."""

import pytest

from raio_x.site.robots import CrawlDelayInvalido, Robots, permite_tudo


@pytest.mark.parametrize(
    ("texto", "caminho", "permitido"),
    [
        (
            "User-agent: *\nDisallow: /a%7Eb",
            "/a~b",
            False,
        ),  # %7E é "~", não reservado: decodifica.
        ("User-agent: *\nDisallow: /a~b", "/a%7eb", False),
        (
            "User-agent: *\nDisallow: /a%2Fb",
            "/a/b",
            True,
        ),  # reservado codificado não vira "/".
        ("User-agent: *\nDisallow: /a%2Fb", "/a%2fb", False),
        (
            "User-agent: *\nDisallow: /p?q=a/b",
            "/p?q=a%2Fb",
            False,
        ),  # reservado na consulta.
        (
            "User-agent: *\nDisallow: /a$b",
            "/a$b",
            False,
        ),  # "$" no meio é um caractere comum.
        ("\ufeffUser-agent: *\nDisallow: /x", "/x", False),  # BOM no começo.
        ("User-agent: *\r\nDisallow: /x\r\n", "/x", False),  # CRLF.
        ("User-agent: *\rDisallow: /x", "/x", False),  # CR sozinho.
        ("Disallow: /x", "/x", True),  # regra antes de qualquer User-agent não vale.
        (
            "User-agent: a\nUser-agent: sift\nDisallow: /x",
            "/x",
            False,
        ),  # grupo com dois agentes.
        ("User-agent: *\nDisallow: /x\nAllow: /x", "/x", True),  # empate libera.
        ("User-agent: *\nDisallow: /*/privado/*", "/a/privado/b", False),
        ("User-agent: *\nDisallow: /", "", False),  # caminho vazio vale "/".
    ],
)
def test_permissao_pela_regra_mais_especifica(
    texto: str, caminho: str, permitido: bool
) -> None:
    assert Robots(texto, "sift").permitido(caminho) is permitido


def test_permite_tudo_e_sem_atraso() -> None:
    robots = permite_tudo("sift")
    assert robots.permitido("/qualquer") and robots.crawl_delay is None


def test_maior_crawl_delay_dos_grupos_aplicaveis_vale() -> None:
    robots = Robots("User-agent: *\nCrawl-delay: 2\nCrawl-delay: 7\n", "sift")
    assert robots.crawl_delay == 7.0


def test_crawl_delay_invalido_levanta_sem_repetir_o_valor() -> None:
    with pytest.raises(CrawlDelayInvalido) as erro:
        Robots("User-agent: *\nCrawl-delay: segredo123\n", "sift")
    assert "segredo123" not in str(erro.value)


def test_so_os_primeiros_500_kib_valem() -> None:
    texto = "User-agent: *\n" + "#" * (500 * 1024) + "\nDisallow: /tarde"
    assert Robots(texto, "sift").permitido("/tarde")
