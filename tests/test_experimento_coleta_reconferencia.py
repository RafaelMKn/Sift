"""Reconferência por site, só páginas públicas e reservas do harness de coleta (#79, adendo).

Só fixtures sintéticas servidas em 127.0.0.1 (domínios reservados no `Host`). Não precisa do
extra `experimentos`: o extrator é um substituto simples, e roda no CI.
"""

import json
import socket
from collections import defaultdict
from dataclasses import replace

import pytest
from scrapers.amostra import Candidato, EntradaInvalida
from scrapers.benchmark import executar_benchmark
from scrapers.rodada import ConfigRodada, executar_rodada
from scrapers.sintetico import TEXTO, Pagina, ServidorSintetico, SiteSintetico
from scrapers.termos import (
    PADROES_PADRAO,
    achar_proibicao,
    ler_padroes,
    texto_visivel,
)

pytestmark = pytest.mark.allow_hosts(["127.0.0.1"])

SEM_URL = object()  # a amostra não traz a URL de termos.


def _extrator(corpo, content_type, url):
    return {"nome": ["Falso"]}


def _pagina(texto="<p>Olá</p>", status=200, tipo="text/html; charset=utf-8"):
    return Pagina(
        status, f"<html><head><title>x</title></head><body>{texto}</body></html>", tipo
    )


def _termos(texto):
    return _pagina(f"<h1>Termos de uso</h1><p>{texto}</p>")


def _robots(texto, status=200):
    return Pagina(status, texto, TEXTO)


def _site(
    host,
    perfil="outro",
    papel="titular",
    pagina=None,
    robots=None,
    termos=SEM_URL,
    extras=None,
):
    """`termos`: `SEM_URL` (a amostra não traz), `None` (traz, mas a página não existe) ou a página."""
    paginas = {"/": pagina or _pagina(), **(extras or {})}
    if isinstance(termos, Pagina):
        paginas["/termos"] = termos
    return SiteSintetico(
        perfil,
        host,
        paginas,
        robots,
        {},
        papel=papel,
        termos_na_entrada=termos is not SEM_URL,
    )


def _candidatos(sites, perfil=None):
    return [
        Candidato(s.perfil, s.url, s.termos_url, s.papel)
        for s in sites
        if perfil in (None, s.perfil)
    ]


def _rodar(tmp_path, sites, **opcoes):
    perfil = opcoes.pop("perfil", "outro")
    cache = opcoes.pop("cache", "frio")
    cfg = ConfigRodada(
        perfil,
        opcoes.pop("workers", 16),
        cache,
        _candidatos(sites, perfil),
        None,
        opcoes.pop("porta"),
        opcoes.pop("pasta_cache", tmp_path / "cache"),
        tmp_path / f"saida-{cache}",
        opcoes.pop("limitador", {}),
        opcoes.pop("meta", None),
        opcoes.pop("padroes", PADROES_PADRAO),
    )
    assert not opcoes, opcoes
    return executar_rodada(cfg, extrator=_extrator)


def _com_servidor(tmp_path, sites, **opcoes):
    with ServidorSintetico(sites) as servidor:
        resultado = _rodar(tmp_path, sites, porta=servidor.porta, **opcoes)
    por_url = {s["url"]: s for s in resultado["sites"]}
    return servidor, resultado, por_url


def _pedidos(servidor):
    """host -> caminhos pedidos, na ordem em que o servidor os recebeu."""
    por_host = defaultdict(list)
    for _, host, caminho in sorted(servidor.requisicoes):
        por_host[host].append(caminho)
    return por_host


# ------------------------------------------------------------------ termos: análise do texto (sem rede)
@pytest.mark.parametrize("padrao", PADROES_PADRAO)
def test_cada_padrao_padrao_proibe(padrao):
    assert achar_proibicao(f"Não é permitido usar {padrao} aqui.") == padrao


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("É PROIBIDO O USO DE ROBÔS.", "robô"),
        ("Proibido o uso de robos de busca.", "robô"),
        ("Bots, crawlers e spiders não são bem-vindos.", "spider"),
        ("É vedada a EXTRAÇÃO   AUTOMATIZADA de dados.", "extração automatizada"),
        ("Web scraping é vedado.", "scraping"),
        ("Nossos serviços estão disponíveis para todos.", None),
        ("Leia a política de privacidade e os termos.", None),
        ("", None),
    ],
)
def test_achar_proibicao_ignora_caixa_acento_e_espacos(texto, esperado):
    assert achar_proibicao(texto) == esperado


def test_achar_proibicao_usa_os_padroes_configurados_no_lugar_dos_padrao():
    assert achar_proibicao("Proibido usar zebra aqui.", ("zebra",)) == "zebra"
    assert achar_proibicao("Proibido usar robôs aqui.", ("zebra",)) is None


def test_texto_visivel_ignora_marcacao_script_e_estilo():
    html = (
        b"<html><head><style>.robo{}</style><script>var crawl=1</script></head>"
        b"<body><p>Termos <b>simples</b></p><!-- scraping --></body></html>"
    )
    texto = texto_visivel(html, "text/html")
    assert "Termos simples" in " ".join(texto.split())
    assert achar_proibicao(texto) is None


def test_texto_visivel_respeita_o_charset_declarado_e_aceita_texto_puro():
    corpo = "Proibido: extração automatizada".encode("latin-1")
    assert (
        achar_proibicao(texto_visivel(corpo, "text/plain; charset=latin-1")) is not None
    )
    assert texto_visivel(b"abc", "text/plain; charset=desconhecido") == "abc"


@pytest.mark.parametrize(
    ("conteudo", "motivo"),
    [
        (None, "arquivo de padrões não encontrado"),
        (b"", "arquivo de padrões sem nenhum padrão"),
        ("# só comentário\n\n".encode(), "arquivo de padrões sem nenhum padrão"),
        (b"ab\n", "padrão com menos de 3"),
        (("x" * 81 + "\n").encode(), "padrão com menos de 3 ou mais de 80"),
        (b"\xff\xfe\n", "arquivo de padrões não é UTF-8"),
        (b"abc\n" * 101, "mais de 100 padrões"),
        (b"a" * (64 * 1024 + 1), "arquivo de padrões acima de 64 KiB"),
    ],
)
def test_arquivo_de_padroes_invalido_falha_com_o_motivo(tmp_path, conteudo, motivo):
    caminho = tmp_path / "padroes.txt"
    if conteudo is not None:
        caminho.write_bytes(conteudo)
    with pytest.raises(EntradaInvalida, match=motivo):
        ler_padroes(caminho)


def test_arquivo_de_padroes_valido_ignora_comentarios_e_linhas_em_branco(tmp_path):
    caminho = tmp_path / "padroes.txt"
    caminho.write_text("# aviso\nzebra\n\n  girafa  \n", encoding="utf-8")
    assert ler_padroes(caminho) == ("zebra", "girafa")


# ------------------------------------------------------------------ reconferência do robots.txt
CASOS_ROBOTS = [
    (
        "robots 500",
        _site("r500.example.com", robots=_robots("", 500)),
        ("nao_testavel", "robots_proibe", "robots_http_500"),
    ),
    (
        "robots 503",
        _site("r503.example.com", robots=_robots("", 503)),
        ("nao_testavel", "robots_proibe", "robots_http_503"),
    ),
    (
        "robots 599",
        _site("r599.example.com", robots=_robots("", 599)),
        ("nao_testavel", "robots_proibe", "robots_http_599"),
    ),
    (
        "robots com erro de rede (conexão derrubada)",
        _site("rrede.example.com", robots=Pagina(status=0)),
        ("nao_testavel", "robots_proibe", None),
    ),
    (
        "robots proíbe a raiz",
        _site("rproibe.example.com", robots=_robots("User-agent: *\nDisallow: /")),
        ("nao_testavel", "robots_proibe", "robots_disallow"),
    ),
    (
        "robots 404 libera",
        _site("r404.example.com", robots=_robots("", 404)),
        ("coletado", None, None),
    ),
    (
        "robots 200 libera",
        _site("r200.example.com", robots=_robots("User-agent: *\nDisallow: /x")),
        ("coletado", None, None),
    ),
]


@pytest.fixture(scope="module")
def matriz_robots(tmp_path_factory):
    sites = [c[1] for c in CASOS_ROBOTS]
    servidor, _, por_url = _com_servidor(tmp_path_factory.mktemp("robots"), sites)
    return servidor, por_url


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("site", "esperado"),
    [c[1:] for c in CASOS_ROBOTS],
    ids=[c[0] for c in CASOS_ROBOTS],
)
def test_robots_5xx_ou_erro_de_rede_conta_como_proibido(matriz_robots, site, esperado):
    servidor, por_url = matriz_robots
    resultado = por_url[site.url]
    status, motivo, detalhe = esperado
    assert (resultado["status"], resultado["motivo"]) == (status, motivo)
    if detalhe:
        assert resultado["detalhe"] == detalhe
    pedidos = _pedidos(servidor)[site.host]
    if status == "nao_testavel":
        assert resultado["detalhe"].startswith("robots_")
        assert pedidos == ["/robots.txt"], "o conteúdo não pode ser pedido"
    else:
        assert pedidos == ["/robots.txt", "/"]


@pytest.mark.integracao
def test_robots_e_buscado_de_novo_a_cada_rodada_mesmo_com_cache_quente(tmp_path):
    site = _site("troca.example.com", robots=_robots("User-agent: *\nDisallow: /nada"))
    with ServidorSintetico([site]) as servidor:
        porta = servidor.porta
        frio = _rodar(tmp_path, [site], porta=porta, workers=1)
        assert frio["sites"][0]["status"] == "coletado"
        servidor.trocar_site(replace(site, robots=_robots("", 503)))
        quente = _rodar(tmp_path, [site], porta=porta, workers=1, cache="quente")
    # O corpo da página estava no cache, mas o robots.txt novo manda: nada é lido do cache.
    assert (quente["sites"][0]["status"], quente["sites"][0]["motivo"]) == (
        "nao_testavel",
        "robots_proibe",
    )
    assert quente["sites"][0]["bytes_cache"] == 0
    assert _pedidos(servidor)["troca.example.com"] == [
        "/robots.txt",
        "/",
        "/robots.txt",
    ]


# ------------------------------------------------------------------ reconferência dos termos
DIZ_PROIBIDO = "É proibida a coleta por {}."
CASOS_TERMOS = [
    *[
        (
            f"proíbe: {padrao}",
            _site(f"p{i}.example.com", termos=_termos(DIZ_PROIBIDO.format(padrao))),
            ("nao_testavel", "termos_proibem", f"padrao:{padrao}", "proibem"),
        )
        for i, padrao in enumerate(PADROES_PADRAO)
    ],
    (
        "palavra só dentro de script não conta",
        _site(
            "script.example.com",
            termos=_pagina(
                "<script>var robo = 1; // crawl</script><p>Termos livres.</p>"
            ),
        ),
        ("coletado", None, None, "verificados"),
    ),
    (
        "termos sem proibição",
        _site("livre.example.com", termos=_termos("O conteúdo do site é público.")),
        ("coletado", None, None, "verificados"),
    ),
    (
        "termos em texto puro com proibição",
        _site(
            "puro.example.com",
            termos=Pagina(200, "Proibido o uso de spiders.", TEXTO),
        ),
        ("nao_testavel", "termos_proibem", "padrao:spider", "proibem"),
    ),
    (
        "termos 404: o site segue, marcado",
        _site("t404.example.com", termos=None),
        ("coletado", None, None, "nao_localizados"),
    ),
    (
        "termos 410: o site segue, marcado",
        _site("t410.example.com", termos=Pagina(status=410)),
        ("coletado", None, None, "nao_localizados"),
    ),
    (
        "sem URL de termos: o site segue, marcado",
        _site("semurl.example.com"),
        ("coletado", None, None, "nao_localizados"),
    ),
    *[
        (
            f"termos {codigo}",
            _site(
                f"t{codigo}.example.com", termos=Pagina(status=codigo, corpo="<p>x</p>")
            ),
            (
                "nao_testavel",
                "termos_bloqueados",
                f"termos_http_{codigo}",
                "bloqueados",
            ),
        )
        for codigo in (401, 403, 429, 451, 500, 503)
    ],
    (
        "termos atrás de captcha",
        _site(
            "tcaptcha.example.com",
            termos=_pagina("<div class='g-recaptcha'></div>captcha"),
        ),
        ("nao_testavel", "termos_bloqueados", "termos_desafio", "bloqueados"),
    ),
    (
        "termos em PDF",
        _site(
            "tpdf.example.com",
            termos=Pagina(200, "%PDF-1.4", "application/pdf"),
        ),
        ("nao_testavel", "termos_bloqueados", "termos_conteudo_ilegivel", "bloqueados"),
    ),
    (
        "termos redirecionam para login",
        _site("tlogin.example.com", termos=Pagina(302, location="/login")),
        ("nao_testavel", "termos_bloqueados", "termos_login", "bloqueados"),
    ),
    (
        "termos redirecionam para outro host",
        _site(
            "tfora.example.com",
            termos=Pagina(302, location="http://outro.example.org/termos"),
        ),
        (
            "nao_testavel",
            "termos_bloqueados",
            "termos_redirecionamento_externo",
            "bloqueados",
        ),
    ),
    (
        "termos em laço de redirecionamentos",
        _site("tlaco.example.com", termos=Pagina(302, location="/termos")),
        (
            "nao_testavel",
            "termos_bloqueados",
            "termos_redirecionamentos_demais",
            "bloqueados",
        ),
    ),
    (
        "termos redirecionam no mesmo host para outra página",
        _site(
            "tmesmo.example.com",
            termos=Pagina(302, location="/termos-de-uso"),
            extras={"/termos-de-uso": _termos("Texto livre.")},
        ),
        ("coletado", None, None, "verificados"),
    ),
    (
        "termos com a conexão derrubada",
        _site("trede.example.com", termos=Pagina(status=0)),
        ("nao_testavel", "termos_bloqueados", None, "bloqueados"),
    ),
    (
        "o robots.txt proíbe a página de termos",
        _site(
            "trobots.example.com",
            robots=_robots("User-agent: *\nDisallow: /termos"),
            termos=_termos("Texto livre."),
        ),
        ("nao_testavel", "termos_bloqueados", "termos_robots_disallow", "bloqueados"),
    ),
]


@pytest.fixture(scope="module")
def matriz_termos(tmp_path_factory):
    sites = [c[1] for c in CASOS_TERMOS]
    servidor, _, por_url = _com_servidor(tmp_path_factory.mktemp("termos"), sites)
    return servidor, por_url


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("site", "esperado"),
    [c[1:] for c in CASOS_TERMOS],
    ids=[c[0] for c in CASOS_TERMOS],
)
def test_termos_decidem_antes_de_qualquer_conteudo(matriz_termos, site, esperado):
    servidor, por_url = matriz_termos
    status, motivo, detalhe, termos = esperado
    resultado = por_url[site.url]
    assert (resultado["status"], resultado["motivo"], resultado["termos"]) == (
        status,
        motivo,
        termos,
    )
    if detalhe:
        assert resultado["detalhe"] == detalhe
    elif motivo:
        assert resultado["detalhe"].startswith("termos_")
    pedidos = _pedidos(servidor)[site.host]
    assert pedidos[0] == "/robots.txt"
    if status == "nao_testavel":
        assert "/" not in pedidos, "o conteúdo do site foi pedido apesar dos termos"
    elif site.termos_na_entrada:
        # A ordem é robots.txt, termos e só então o conteúdo.
        assert pedidos.index("/termos") < pedidos.index("/")
    else:
        assert pedidos == ["/robots.txt", "/"]


@pytest.mark.integracao
def test_padroes_configurados_substituem_os_padrao(tmp_path):
    zebra = _site("zebra.example.com", termos=_termos("Proibido usar zebra aqui."))
    robos = _site("robos.example.com", termos=_termos("Proibido usar robôs aqui."))
    _, _, por_url = _com_servidor(tmp_path, [zebra, robos], padroes=("zebra",))
    assert por_url[zebra.url]["motivo"] == "termos_proibem"
    assert por_url[zebra.url]["detalhe"] == "padrao:zebra"
    assert por_url[robos.url]["status"] == "coletado"


@pytest.mark.integracao
def test_termos_nunca_vao_para_o_cache_em_disco(tmp_path):
    site = _site("cache.example.com", termos=_termos("Texto livre."))
    _com_servidor(tmp_path, [site], workers=1)
    assert len(list((tmp_path / "cache").glob("*.corpo"))) == 1  # só a página


# ------------------------------------------------------------------ só páginas públicas
def _pagina_com(status=200, corpo="<html><body>x</body></html>", location=None):
    return Pagina(status, corpo, "text/html; charset=utf-8", location)


CASOS_PUBLICO = [
    ("401", _pagina_com(401), ("exige_login", "http_401")),
    ("403", _pagina_com(403), ("bloqueio", "http_403")),
    ("407", _pagina_com(407), ("bloqueio", "http_407")),
    ("429", _pagina_com(429), ("bloqueio", "http_429")),
    ("451", _pagina_com(451), ("bloqueio", "http_451")),
    (
        "captcha na página pequena",
        _pagina_com(corpo="<html><div class='g-recaptcha'></div>captcha</html>"),
        ("bloqueio", "desafio"),
    ),
    (
        "desafio com 503",
        _pagina_com(503, "<html>Just a moment...</html>"),
        ("bloqueio", "desafio"),
    ),
    (
        "desafio com 403",
        _pagina_com(403, "<html><div class='cf-challenge'></div></html>"),
        ("bloqueio", "desafio"),
    ),
    (
        "redireciona para /login",
        _pagina_com(302, "", "/login"),
        ("exige_login", "redirecionamento_login"),
    ),
    (
        "redireciona para /entrar?next=",
        _pagina_com(302, "", "/entrar?next=/"),
        ("exige_login", "redirecionamento_login"),
    ),
    (
        "redireciona para /conta/acessar",
        _pagina_com(302, "", "/conta/acessar"),
        ("exige_login", "redirecionamento_login"),
    ),
    (
        "redireciona para /area/login.html",
        _pagina_com(302, "", "/area/login.html"),
        ("exige_login", "redirecionamento_login"),
    ),
    (
        "redireciona para o login de outro host",
        _pagina_com(302, "", "http://sso.example.org/auth/"),
        ("exige_login", "redirecionamento_login"),
    ),
]


@pytest.fixture(scope="module")
def matriz_publico(tmp_path_factory):
    sites = [
        _site(f"pub{i}.example.com", pagina=c[1]) for i, c in enumerate(CASOS_PUBLICO)
    ]
    servidor, _, por_url = _com_servidor(tmp_path_factory.mktemp("publico"), sites)
    return servidor, sites, por_url


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("indice", "esperado"),
    [(i, c[2]) for i, c in enumerate(CASOS_PUBLICO)],
    ids=[c[0] for c in CASOS_PUBLICO],
)
def test_pagina_nao_publica_encerra_o_site_sem_tentar_de_novo(
    matriz_publico, indice, esperado
):
    servidor, sites, por_url = matriz_publico
    site = sites[indice]
    resultado = por_url[site.url]
    assert (resultado["status"], resultado["motivo"], resultado["detalhe"]) == (
        "nao_testavel",
        *esperado,
    )
    # Uma única requisição da página: nenhuma nova tentativa, nenhum caminho alternativo.
    assert _pedidos(servidor)[site.host] == ["/robots.txt", "/"]


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("destino", "caminhos"),
    [
        ("/catalogo/author", ["/robots.txt", "/", "/catalogo/author"]),
        ("/blog/loginfo", ["/robots.txt", "/", "/blog/loginfo"]),
        ("/oauth-clientes", ["/robots.txt", "/", "/oauth-clientes"]),
    ],
)
def test_redirecionamento_que_so_lembra_login_nao_e_login(tmp_path, destino, caminhos):
    site = _site(
        "falso.example.com",
        pagina=_pagina_com(302, "", destino),
        extras={destino: _pagina()},
    )
    servidor, _, por_url = _com_servidor(tmp_path, [site], workers=1)
    assert por_url[site.url]["status"] == "coletado"
    assert _pedidos(servidor)[site.host] == caminhos


# ------------------------------------------------------------------ ritmo com a reconferência
def _instantes(servidor, *hosts):
    return sorted(t for t, host, _ in servidor.requisicoes if host in hosts)


def _folgas(instantes):
    return [b - a for a, b in zip(instantes, instantes[1:], strict=False)]


@pytest.mark.integracao
def test_ritmo_de_1_req_por_segundo_cobre_robots_termos_e_pagina(tmp_path):
    site = _site("ritmo.example.com", termos=_termos("Texto livre."))
    servidor, _, _ = _com_servidor(tmp_path, [site], workers=1)
    assert _pedidos(servidor)["ritmo.example.com"] == ["/robots.txt", "/termos", "/"]
    assert min(_folgas(_instantes(servidor, "ritmo.example.com"))) >= 0.95


@pytest.mark.integracao
def test_crawl_delay_vale_para_os_termos_e_para_a_pagina(tmp_path):
    site = _site(
        "atraso.example.com",
        robots=_robots("User-agent: *\nCrawl-delay: 2"),
        termos=_termos("Texto livre."),
    )
    servidor, _, _ = _com_servidor(tmp_path, [site], workers=1)
    assert _pedidos(servidor)["atraso.example.com"] == ["/robots.txt", "/termos", "/"]
    assert min(_folgas(_instantes(servidor, "atraso.example.com"))) >= 1.95


@pytest.mark.integracao
def test_termos_em_www_dividem_o_limite_do_dominio_da_pagina(tmp_path):
    site = _site("dividido.example.com")
    www = _site("www.dividido.example.com", termos=_termos("Texto livre."))
    candidato = Candidato(
        "outro", site.url, "http://www.dividido.example.com/termos", "titular"
    )
    with ServidorSintetico([site, www]) as servidor:
        cfg = ConfigRodada(
            "outro",
            1,
            "frio",
            [candidato],
            None,
            servidor.porta,
            tmp_path / "cache",
            tmp_path / "saida",
            {},
        )
        resultado = executar_rodada(cfg, extrator=_extrator)
    assert resultado["sites"][0]["status"] == "coletado"
    # robots.txt de cada origem, termos em www e a página: quatro requisições, um só limite.
    instantes = _instantes(servidor, "dividido.example.com", "www.dividido.example.com")
    assert len(instantes) == 4
    assert min(_folgas(instantes)) >= 0.95
    assert set(resultado["limitador"]) == {"dividido.example.com"}


# ------------------------------------------------------------------ reservas
def _perfil(**papeis):
    """Sites do perfil `ecommerce`: nome do argumento = host, valor = (papel, ajustes)."""
    return [
        _site(f"{nome}.example.com", "ecommerce", papel, **ajustes)
        for nome, (papel, ajustes) in papeis.items()
    ]


TITULAR, RESERVA = "titular", "reserva"
PROIBE_TERMOS = {"termos": _termos("É proibida a coleta por robôs.")}
SEM_LOGIN = {"pagina": _pagina_com(401)}
DESAFIO = {"pagina": _pagina_com(200, "<html>captcha</html>")}
ROBOTS_NEGA = {"robots": _robots("User-agent: *\nDisallow: /")}
OK = {}


def _trocas(resultado):
    return [
        (t["saiu_url"], t["saiu_motivo"], t["entrou_url"])
        for t in resultado["substituicoes"]
    ]


def _u(nome):
    return f"http://{nome}.example.com/"


@pytest.mark.integracao
def test_titular_pulado_e_substituido_pela_proxima_reserva_do_perfil(tmp_path):
    sites = _perfil(
        t1=(TITULAR, OK),
        t2=(TITULAR, PROIBE_TERMOS),
        r1=(RESERVA, OK),
        r2=(RESERVA, OK),
    )
    servidor, resultado, por_url = _com_servidor(
        tmp_path, sites, perfil="ecommerce", meta=2
    )
    assert _trocas(resultado) == [(_u("t2"), "termos_proibem", _u("r1"))]
    registro = resultado["substituicoes"][0]
    assert registro["saiu_papel"] == "titular"
    assert registro["saiu_detalhe"] == "padrao:robô"
    resumo = resultado["resumo"]
    assert (resumo["medidos"], resumo["substituidos"], resumo["deficit"]) == (2, 1, 0)
    assert resumo["pulados"] == {"termos_proibem": 1}
    assert "r2.example.com" not in _pedidos(servidor), (
        "reserva desnecessária foi pedida"
    )
    assert por_url[_u("r1")]["papel"] == "reserva"


@pytest.mark.integracao
def test_reserva_que_tambem_cai_deixa_entrar_a_seguinte(tmp_path):
    sites = _perfil(
        t1=(TITULAR, SEM_LOGIN),
        r1=(RESERVA, DESAFIO),
        r2=(RESERVA, OK),
        r3=(RESERVA, OK),
    )
    servidor, resultado, _ = _com_servidor(tmp_path, sites, perfil="ecommerce")
    assert _trocas(resultado) == [
        (_u("t1"), "exige_login", _u("r1")),
        (_u("r1"), "bloqueio", _u("r2")),
    ]
    assert resultado["substituicoes"][1]["saiu_papel"] == "reserva"
    resumo = resultado["resumo"]
    assert (resumo["medidos"], resumo["substituidos"], resumo["deficit"]) == (1, 2, 0)
    assert resumo["reservas_usadas"] == 2
    assert resumo["pulados"] == {"bloqueio": 1, "exige_login": 1}
    assert "r3.example.com" not in _pedidos(servidor)


@pytest.mark.integracao
def test_meta_nao_atingida_mostra_o_deficit_e_usa_todas_as_reservas(tmp_path):
    sites = _perfil(
        t1=(TITULAR, ROBOTS_NEGA),
        t2=(TITULAR, OK),
        r1=(RESERVA, SEM_LOGIN),
        r2=(RESERVA, PROIBE_TERMOS),
    )
    servidor, resultado, _ = _com_servidor(tmp_path, sites, perfil="ecommerce", meta=2)
    resumo = resultado["resumo"]
    assert (resumo["medidos"], resumo["meta"], resumo["deficit"]) == (1, 2, 1)
    assert (resumo["substituidos"], resumo["reservas_usadas"]) == (2, 2)
    assert resumo["pulados"] == {
        "exige_login": 1,
        "robots_proibe": 1,
        "termos_proibem": 1,
    }
    assert {"r1.example.com", "r2.example.com"} <= set(_pedidos(servidor))


@pytest.mark.integracao
def test_reservas_entram_na_ordem_do_arquivo_mesmo_com_workers_em_paralelo(tmp_path):
    sites = _perfil(
        t1=(TITULAR, SEM_LOGIN),
        t2=(TITULAR, SEM_LOGIN),
        t3=(TITULAR, SEM_LOGIN),
        r1=(RESERVA, OK),
        r2=(RESERVA, SEM_LOGIN),
        r3=(RESERVA, OK),
        r4=(RESERVA, OK),
        r5=(RESERVA, OK),
    )
    servidor, resultado, _ = _com_servidor(
        tmp_path, sites, perfil="ecommerce", workers=4
    )
    assert _trocas(resultado) == [
        (_u("t1"), "exige_login", _u("r1")),
        (_u("t2"), "exige_login", _u("r2")),
        (_u("t3"), "exige_login", _u("r3")),
        (_u("r2"), "exige_login", _u("r4")),
    ]
    assert resultado["resumo"]["medidos"] == 3
    assert "r5.example.com" not in _pedidos(servidor)


@pytest.mark.integracao
def test_falha_tecnica_conta_como_medido_e_nao_chama_reserva(tmp_path):
    sites = _perfil(t1=(TITULAR, {"pagina": _pagina_com(404)}), r1=(RESERVA, OK))
    servidor, resultado, por_url = _com_servidor(tmp_path, sites, perfil="ecommerce")
    assert por_url[_u("t1")]["status"] == "falha"
    resumo = resultado["resumo"]
    assert (resumo["medidos"], resumo["falhas"], resumo["substituidos"]) == (1, 1, 0)
    assert resultado["substituicoes"] == []
    assert "r1.example.com" not in _pedidos(servidor)


@pytest.mark.integracao
def test_titulares_alem_da_meta_sao_todos_medidos_e_a_reserva_nao_entra(tmp_path):
    sites = _perfil(
        t1=(TITULAR, OK), t2=(TITULAR, OK), t3=(TITULAR, OK), r1=(RESERVA, OK)
    )
    servidor, resultado, _ = _com_servidor(tmp_path, sites, perfil="ecommerce", meta=2)
    assert (resultado["resumo"]["medidos"], resultado["resumo"]["deficit"]) == (3, 0)
    assert "r1.example.com" not in _pedidos(servidor)


@pytest.mark.integracao
def test_meta_acima_dos_titulares_chama_reserva_sem_substituir_ninguem(tmp_path):
    sites = _perfil(t1=(TITULAR, OK), r1=(RESERVA, OK), r2=(RESERVA, OK))
    _, resultado, _ = _com_servidor(tmp_path, sites, perfil="ecommerce", meta=2)
    assert _trocas(resultado) == [(None, None, _u("r1"))]
    resumo = resultado["resumo"]
    assert (resumo["medidos"], resumo["substituidos"], resumo["reservas_usadas"]) == (
        2,
        0,
        1,
    )


@pytest.mark.integracao
def test_sem_meta_a_meta_e_o_numero_de_titulares(tmp_path):
    sites = _perfil(t1=(TITULAR, OK), t2=(TITULAR, SEM_LOGIN), r1=(RESERVA, OK))
    _, resultado, _ = _com_servidor(tmp_path, sites, perfil="ecommerce")
    assert resultado["resumo"]["meta"] == 2
    assert _trocas(resultado) == [(_u("t2"), "exige_login", _u("r1"))]


# ------------------------------------------------------------------ relatório agregado e saída por site
@pytest.fixture(scope="module")
def benchmark(tmp_path_factory):
    """Dois perfis, cada um com as próprias reservas, pelo orquestrador (rodadas no processo)."""
    sites = [
        *_perfil(
            t1=(TITULAR, OK),
            t2=(TITULAR, PROIBE_TERMOS),
            r1=(RESERVA, OK),
            r2=(RESERVA, OK),
        ),
        *[
            replace(s, perfil="saas")
            for s in _perfil(
                s0=(TITULAR, OK),
                s1=(TITULAR, SEM_LOGIN),
                s2=(RESERVA, DESAFIO),
                s3=(RESERVA, SEM_LOGIN),
            )
        ],
        *[
            replace(s, perfil="clinica")
            for s in _perfil(c1=(TITULAR, ROBOTS_NEGA), c2=(RESERVA, OK))
        ],
    ]
    saida = tmp_path_factory.mktemp("benchmark") / "saida"
    with ServidorSintetico(sites) as servidor:
        relatorio = executar_benchmark(
            _candidatos(sites),
            None,
            servidor.porta,
            saida,
            (4,),
            2,
            rodada=lambda cfg: executar_rodada(cfg, extrator=_extrator),
        )
    return sites, saida, relatorio, servidor


@pytest.mark.integracao
def test_relatorio_conta_medidos_pulados_por_motivo_e_substituidos_por_perfil(
    benchmark,
):
    _, _, relatorio, _ = benchmark
    frias = {x["perfil"]: x for x in relatorio["linhas"] if x["cache"] == "frio"}
    chaves = ("meta", "medidos", "substituidos", "deficit", "pulados")
    assert {p: tuple(x[c] for c in chaves) for p, x in frias.items()} == {
        "ecommerce": (2, 2, 1, 0, {"termos_proibem": 1}),
        "saas": (2, 1, 2, 1, {"bloqueio": 1, "exige_login": 2}),
        "clinica": (2, 1, 1, 1, {"robots_proibe": 1}),
    }
    assert relatorio["meta_por_perfil"] == 2


@pytest.mark.integracao
def test_reserva_de_um_perfil_nao_entra_em_outro(benchmark):
    sites, saida, _, servidor = benchmark
    registros = [
        json.loads(linha)
        for linha in (saida / "por-site.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    perfil_de = {s.url: s.perfil for s in sites}
    # A reserva `r2` do ecommerce estava livre quando saas e clinica ficaram com déficit.
    assert "r2.example.com" not in _pedidos(servidor)
    trocas = [r for r in registros if r["registro"] == "substituicao"]
    assert trocas
    for troca in trocas:
        assert perfil_de[troca["entrou_url"]] == troca["perfil"]
        if troca["saiu_url"]:
            assert perfil_de[troca["saiu_url"]] == troca["perfil"]


@pytest.mark.integracao
def test_substituicao_fica_na_saida_por_site_e_o_agregado_nao_traz_url_nem_nome(
    benchmark,
):
    sites, saida, _, _ = benchmark
    por_site = (saida / "por-site.jsonl").read_text(encoding="utf-8")
    registros = [json.loads(linha) for linha in por_site.splitlines()]
    trocas = [r for r in registros if r["registro"] == "substituicao"]
    assert {"registro", "perfil", "saiu_url", "saiu_motivo", "entrou_url"} <= set(
        trocas[0]
    )
    assert (_u("t2"), "termos_proibem", _u("r1")) in {
        (t["saiu_url"], t["saiu_motivo"], t["entrou_url"]) for t in trocas
    }
    hosts = [s.host for s in sites]
    for nome in ("relatorio.json", "relatorio.md"):
        texto = (saida / nome).read_text(encoding="utf-8")
        assert "://" not in texto, nome
        assert not [h for h in hosts if h in texto], nome
    markdown = (saida / "relatorio.md").read_text(encoding="utf-8")
    assert "- saas: `bloqueio`: 1, `exige_login`: 2" in markdown
    assert "Déficit" in markdown


@pytest.mark.integracao
def test_site_sem_pagina_de_termos_e_contado_no_agregado(tmp_path):
    sites = _perfil(t1=(TITULAR, {"termos": None}), t2=(TITULAR, OK))
    _, resultado, _ = _com_servidor(tmp_path, sites, perfil="ecommerce")
    assert (
        resultado["resumo"]["termos_nao_localizados"] == 2
    )  # sem página (404) e sem URL


# ------------------------------------------------------------------ só loopback, também no robots e nos termos
@pytest.mark.integracao
def test_robots_e_termos_so_falam_com_loopback_e_nao_seguem_destino_externo(
    tmp_path, monkeypatch
):
    destinos = []
    original = socket.socket.connect

    def espiar(self, endereco):
        destinos.append(endereco)
        return original(self, endereco)

    monkeypatch.setattr(socket.socket, "connect", espiar)
    sites = [
        _site("ok.example.com", termos=_termos("Texto livre.")),
        _site(
            "tsai.example.com",
            termos=Pagina(302, location="http://192.0.2.50/termos"),
        ),
        _site(
            "rsai.example.com",
            robots=Pagina(302, location="http://192.0.2.51/robots.txt"),
        ),
    ]
    servidor, resultado, por_url = _com_servidor(tmp_path, sites)
    assert destinos, "nenhuma conexão observada: o espião não está medindo nada"
    assert {endereco[0] for endereco in destinos} == {"127.0.0.1"}
    assert por_url[sites[1].url]["detalhe"] == "termos_redirecionamento_externo"
    assert por_url[sites[2].url]["detalhe"] == "robots_redirecionamento_externo"
    assert {host for _, host, _ in servidor.requisicoes} == {
        "ok.example.com",
        "tsai.example.com",
        "rsai.example.com",
    }
    registro = (tmp_path / "saida-frio" / "conexoes.jsonl").read_text()
    assert "192.0.2.5" not in registro
    assert all(json.loads(linha)["permitido"] for linha in registro.splitlines())
    assert resultado["resumo"]["falhas"] == 0
