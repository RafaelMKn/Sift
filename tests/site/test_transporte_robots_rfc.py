"""robots.txt do transporte (#169): casos da RFC 9309 sobre o analisador copiado dos experimentos."""

import random
import re
import signal
import time
from collections.abc import Iterator
from contextlib import contextmanager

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


# ------------------------------------------------ Crawl-delay não muda o agrupamento (RFC 9309)
@pytest.mark.parametrize(
    "com_atraso",
    [
        "User-agent: sift\nCrawl-delay: 5\nUser-agent: outro\nDisallow: /x\n",
        "User-agent: sift\nUser-agent: outro\nCrawl-delay: 5\nDisallow: /x\n",
        "User-agent: sift\nUser-agent: outro\nDisallow: /x\nCrawl-delay: 5\n",
    ],
)
def test_crawl_delay_entre_linhas_de_agente_nao_muda_as_regras_do_grupo(
    com_atraso: str,
) -> None:
    sem_atraso = "User-agent: sift\nUser-agent: outro\nDisallow: /x\n"
    com, sem = Robots(com_atraso, "sift"), Robots(sem_atraso, "sift")
    assert sem.permitido("/x") is False
    assert com.permitido("/x") is sem.permitido("/x")  # o atraso não solta o caminho.
    assert com.permitido("/y") is sem.permitido("/y")
    assert com.crawl_delay == 5.0 and sem.crawl_delay is None


def test_crawl_delay_entre_agentes_vale_para_o_grupo_inteiro() -> None:
    texto = "User-agent: a\nCrawl-delay: 9\nUser-agent: sift\nDisallow: /x\n"
    robots = Robots(texto, "sift")
    assert robots.crawl_delay == 9.0 and robots.permitido("/x") is False
    assert Robots(texto, "a").permitido("/x") is False  # o mesmo grupo para os dois.


def test_sitemap_e_chave_desconhecida_tambem_nao_mudam_o_agrupamento() -> None:
    texto = "User-agent: sift\nSitemap: https://example.com/s.xml\nHost: x\nUser-agent: o\nDisallow: /x\n"
    assert Robots(texto, "sift").permitido("/x") is False


# ----------------------------------------------------- casamento de padrões com custo previsível
@contextmanager
def no_maximo(segundos: int) -> Iterator[None]:
    """Falha o teste (em vez de travar a suíte) se o bloco passar de `segundos`."""

    def estouro(*_: object) -> None:
        raise AssertionError("o casamento do padrão passou do prazo")

    anterior = signal.signal(signal.SIGALRM, estouro)
    signal.alarm(segundos)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, anterior)


@pytest.mark.parametrize(
    "regra",
    [
        "/" + "a*" * 30 + "b",  # retrocesso exponencial/polinomial num motor de regex.
        "/" + "*a" * 40 + "*b$",
        "/*" * 60 + "x$",
    ],
)
def test_padrao_patologico_tem_custo_linear(regra: str) -> None:
    robots = Robots(f"User-agent: *\nDisallow: {regra}\n", "sift")
    alvo = "/" + "a" * 4000
    inicio = time.perf_counter()
    with no_maximo(10):
        assert robots.permitido(alvo) is True  # não casa, e acaba depressa.
    assert time.perf_counter() - inicio < 2.0


def test_muitas_regras_longas_tambem_acabam_depressa() -> None:
    regras = "".join(f"Disallow: /{'a*' * 25}{i}b\n" for i in range(300))
    robots = Robots("User-agent: *\n" + regras, "sift")
    with no_maximo(10):
        assert robots.permitido("/" + "a" * 2000) is True


def _referencia(regra: str, alvo: str) -> bool:
    """O casamento por regex que o módulo usava: serve de oráculo em entradas pequenas."""
    ancorado = regra.endswith("$")
    corpo = regra[:-1] if ancorado else regra
    expressao = ".*".join(re.escape(parte) for parte in corpo.split("*"))
    return re.match(expressao + ("$" if ancorado else ""), alvo, re.DOTALL) is not None


def test_o_comparador_novo_decide_como_o_antigo_em_entradas_pequenas() -> None:
    sorteio = random.Random(169)  # noqa: S311 — semente fixa para o teste repetir.
    for _ in range(3000):
        regra = "".join(sorteio.choices("ab/*", k=sorteio.randint(1, 9)))
        regra += sorteio.choice(["", "", "$"])
        alvo = "/" + "".join(sorteio.choices("ab/", k=sorteio.randint(0, 9)))
        robots = Robots(f"User-agent: *\nDisallow: {regra}\n", "sift")
        assert robots.permitido(alvo) is (not _referencia(regra, alvo)), (regra, alvo)


@pytest.mark.parametrize(
    ("texto", "alvo", "permitido"),
    [
        ("Disallow: /a*b*c", "/a1b2c3", False),
        ("Disallow: /a*b*c$", "/a1b2c3", True),  # âncora: o fim não é "c".
        ("Disallow: /a*b*c$", "/a1b2c", False),
        ("Disallow: /*b$", "/b", False),  # o curinga casa vazio e o "b" é o fim.
        ("Disallow: /ab$", "/abc", True),
        ("Disallow: /ab$", "/ab", False),
        ("Disallow: *x", "/x", False),  # o curinga inicial casa o "/".
    ],
)
def test_curingas_e_ancora_do_comparador(
    texto: str, alvo: str, permitido: bool
) -> None:
    assert Robots(f"User-agent: *\n{texto}\n", "sift").permitido(alvo) is permitido


def test_especificidade_e_empate_seguem_valendo_com_curingas() -> None:
    texto = "User-agent: *\nDisallow: /a*\nAllow: /a*b\n"
    robots = Robots(texto, "sift")
    assert robots.permitido("/axb") is True  # a regra mais longa libera.
    assert robots.permitido("/axc") is False
    empate = Robots("User-agent: *\nDisallow: /a*b\nAllow: /a*b\n", "sift")
    assert empate.permitido("/aXb") is True  # empate libera.
