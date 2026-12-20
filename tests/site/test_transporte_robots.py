"""Transporte do site (#169), critério 1: robots.txt (RFC 9309) e Crawl-delay, sem rede."""

import pytest
from transporte_falso import OUTRO, SITE, Limites, montar, pagina, redirect

import httpx
from raio_x.site.transporte import Motivo

ROBOTS = f"{SITE}/robots.txt"


def robots(texto: str, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status, headers={"content-type": "text/plain"}, content=texto.encode()
    )


def test_robots_que_proibe_o_caminho_impede_a_busca_da_pagina() -> None:
    m = montar(
        {
            ROBOTS: robots("User-agent: *\nDisallow: /privado\n"),
            f"{SITE}/privado/a": pagina(),
        }
    )
    resultado = m.transporte.buscar(f"{SITE}/privado/a")
    assert resultado.motivo is Motivo.ROBOTS_PROIBE
    assert resultado.corpo == b""
    assert m.servidor.urls() == [ROBOTS]  # a página nunca foi pedida.


def test_robots_libera_o_resto_do_site_e_a_pagina_vem() -> None:
    m = montar(
        {
            ROBOTS: robots("User-agent: *\nDisallow: /privado\n"),
            f"{SITE}/contato": pagina(),
        }
    )
    resultado = m.transporte.buscar(f"{SITE}/contato")
    assert resultado.motivo is None and resultado.status == 200
    assert m.servidor.urls() == [ROBOTS, f"{SITE}/contato"]


@pytest.mark.parametrize(
    ("texto", "caminho", "permitido"),
    [
        ("User-agent: *\nDisallow: /", "/", False),
        (
            "User-agent: *\nDisallow:",
            "/qualquer",
            True,
        ),  # Disallow vazio não proíbe nada.
        (
            "User-agent: *\nDisallow: /a\nAllow: /a/b",
            "/a/b",
            True,
        ),  # vence a regra mais longa.
        ("User-agent: *\nDisallow: /a/b\nAllow: /a", "/a/b", False),
        ("User-agent: *\nDisallow: /*.pdf$", "/x/doc.pdf", False),
        ("User-agent: *\nDisallow: /*.pdf$", "/x/doc.pdf?v=1", True),  # âncora do fim.
        (
            "User-agent: sift\nDisallow: /\n\nUser-agent: *\nAllow: /",
            "/",
            False,
        ),  # grupo do agente.
        ("User-agent: outro\nDisallow: /\n\nUser-agent: *\nAllow: /", "/", True),
        (
            "user-agent: *\nDISALLOW: /x # comentário",
            "/x",
            False,
        ),  # caixa e comentário.
        (
            "User-agent: *\nDisallow: /caf%C3%A9",
            "/café",
            False,
        ),  # não ASCII em octetos.
    ],
)
def test_matriz_de_regras_do_robots(texto: str, caminho: str, permitido: bool) -> None:
    m = montar({ROBOTS: robots(texto), f"{SITE}{caminho.split('?')[0]}": pagina()})
    resultado = m.transporte.buscar(f"{SITE}{caminho}")
    assert (resultado.motivo is None) is permitido


def test_robots_e_lido_uma_vez_por_origem() -> None:
    m = montar(
        {
            ROBOTS: robots("User-agent: *\nAllow: /"),
            f"{SITE}/a": pagina(),
            f"{SITE}/b": pagina(),
        }
    )
    m.transporte.buscar(f"{SITE}/a")
    m.transporte.buscar(f"{SITE}/b")
    assert m.servidor.urls().count(ROBOTS) == 1


def test_crawl_delay_maior_que_um_segundo_vale_entre_robots_e_paginas() -> None:
    m = montar(
        {
            ROBOTS: robots("User-agent: *\nCrawl-delay: 5\n"),
            f"{SITE}/a": pagina(),
            f"{SITE}/b": pagina(),
        }
    )
    m.transporte.buscar(f"{SITE}/a")
    m.transporte.buscar(f"{SITE}/b")
    instantes = m.servidor.instantes()
    intervalos = [b - a for a, b in zip(instantes, instantes[1:], strict=False)]
    assert intervalos == [5.0, 5.0]  # robots → /a → /b, nem um segundo a menos.
    assert m.relogio.dormidas == [5.0, 5.0]


def test_crawl_delay_menor_que_um_segundo_nao_acelera_o_ritmo() -> None:
    m = montar(
        {ROBOTS: robots("User-agent: *\nCrawl-delay: 0.2\n"), f"{SITE}/a": pagina()}
    )
    m.transporte.buscar(f"{SITE}/a")
    instantes = m.servidor.instantes()
    assert instantes[1] - instantes[0] == 1.0


def test_crawl_delay_de_outro_agente_nao_vale() -> None:
    m = montar(
        {
            ROBOTS: robots(
                "User-agent: outro\nCrawl-delay: 20\nDisallow: /y\n\n"
                "User-agent: *\nAllow: /"
            ),
            f"{SITE}/a": pagina(),
        }
    )
    m.transporte.buscar(f"{SITE}/a")
    assert m.relogio.dormidas == [1.0]


@pytest.mark.parametrize("valor", ["abc", "-3", "nan", "inf", "1e999"])
def test_crawl_delay_invalido_encerra_o_dominio_sem_buscar(valor: str) -> None:
    m = montar(
        {
            ROBOTS: robots(f"User-agent: *\nCrawl-delay: {valor}\n"),
            f"{SITE}/a": pagina(),
        }
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.CRAWL_DELAY_INVALIDO
    assert m.servidor.urls() == [ROBOTS]
    # A mensagem e o resultado não repetem o texto do robots.txt.
    assert valor not in repr(resultado)
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.DOMINIO_ENCERRADO


def test_crawl_delay_acima_do_teto_encerra_o_dominio() -> None:
    m = montar(
        {ROBOTS: robots("User-agent: *\nCrawl-delay: 31\n"), f"{SITE}/a": pagina()},
        limites=Limites(crawl_delay_max_s=30),
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.CRAWL_DELAY_ACIMA_DO_TETO
    assert m.servidor.urls() == [ROBOTS]


def test_crawl_delay_no_teto_e_aceito() -> None:
    m = montar(
        {ROBOTS: robots("User-agent: *\nCrawl-delay: 30\n"), f"{SITE}/a": pagina()},
        limites=Limites(crawl_delay_max_s=30),
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is None


@pytest.mark.parametrize("status", [404, 410, 400, 418])
def test_robots_ausente_4xx_nao_proibe_nada(status: int) -> None:
    m = montar({ROBOTS: robots("Disallow: /", status), f"{SITE}/a": pagina()})
    assert m.transporte.buscar(f"{SITE}/a").motivo is None


@pytest.mark.parametrize("status", [500, 502, 503])
def test_robots_inacessivel_5xx_e_proibido_e_encerra_o_dominio(status: int) -> None:
    m = montar({ROBOTS: robots("", status), f"{SITE}/a": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.ROBOTS_INACESSIVEL
    assert m.servidor.urls() == [ROBOTS]
    assert m.transporte.buscar(f"{SITE}/b").motivo is Motivo.DOMINIO_ENCERRADO


def test_robots_com_erro_de_rede_e_inacessivel() -> None:
    def cai(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rota")

    m = montar({ROBOTS: cai, f"{SITE}/a": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.ERRO_DE_REDE
    assert m.servidor.urls() == [ROBOTS]


def test_robots_com_redirect_no_mesmo_dominio_e_seguido() -> None:
    novo = "https://www.example.com/robots.txt"
    m = montar(
        {
            ROBOTS: redirect(novo, 301),
            novo: robots("User-agent: *\nDisallow: /a"),
            f"{SITE}/a": pagina(),
        }
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.ROBOTS_PROIBE
    assert m.gate.tipos() == ["avaliar", "subrecurso", "redirect"]


def test_robots_com_redirect_para_outro_dominio_e_negado_pelo_gate() -> None:
    destino = f"{OUTRO}/robots.txt"
    m = montar({ROBOTS: redirect(destino), f"{SITE}/a": pagina()})
    m.gate.negados[destino] = "redirect_para_fora"
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "redirect_para_fora",
    )
    assert destino not in m.servidor.urls()


def test_robots_em_laco_de_redirects_e_inacessivel() -> None:
    m = montar(
        {ROBOTS: redirect(ROBOTS), f"{SITE}/a": pagina()},
        limites=Limites(max_redirects=2),
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.ROBOTS_INACESSIVEL
    assert m.servidor.urls().count(ROBOTS) == 3


def test_robots_acima_de_500_kib_para_com_o_motivo_de_bytes() -> None:
    m = montar({ROBOTS: robots("#" * (500 * 1024 + 1)), f"{SITE}/a": pagina()})
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.LIMITE_BYTES_PAGINA


def test_robots_e_pedido_com_o_agente_declarado() -> None:
    m = montar({f"{SITE}/a": pagina()})
    m.transporte.buscar(f"{SITE}/a")
    assert {c["user-agent"] for c in m.servidor.cabecalhos} == {"Sift/0.1"}


def test_robots_de_cada_origem_e_lido_em_separado() -> None:
    www = "https://www.example.com"
    m = montar(
        {
            f"{www}/robots.txt": robots("User-agent: *\nDisallow: /"),
            f"{SITE}/a": pagina(),
            f"{www}/a": pagina(),
        }
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is None
    assert m.transporte.buscar(f"{www}/a").motivo is Motivo.ROBOTS_PROIBE
