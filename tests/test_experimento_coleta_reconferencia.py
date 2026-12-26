"""Reconferência por site, só páginas públicas e reservas do harness de coleta (#79, adendo).

Só fixtures sintéticas servidas em 127.0.0.1 (domínios reservados no `Host`). Não precisa do
extra `experimentos`: o extrator é um substituto simples, e roda no CI.
"""

import json
import re
import socket
import time
from collections import defaultdict
from dataclasses import replace

import pytest
from scrapers import rodada
from scrapers.limite import LimitadorPorDominio
from scrapers.amostra import Candidato, EntradaInvalida
from scrapers.benchmark import executar_benchmark
from scrapers.rodada import ConfigRodada, executar_rodada
from scrapers.sintetico import TEXTO, Pagina, ServidorSintetico, SiteSintetico
from scrapers.coleta import parece_login, tem_campo_de_senha
from scrapers.termos import (
    PADROES_MENCAO,
    PADROES_PADRAO,
    PADROES_PROIBICAO,
    PadroesTermos,
    classificar_termos,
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
    caminho="/",
):
    """`termos`: `SEM_URL` (a amostra não traz), `None` (traz, mas a página não existe) ou a página."""
    paginas = {caminho.split("?")[0]: pagina or _pagina(), **(extras or {})}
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
        caminho=caminho,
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
PROIBEM = "termos_proibem"
AMBIGUO = "termos_ambiguo"


@pytest.mark.parametrize("padrao", PADROES_PROIBICAO)
def test_cada_frase_de_proibicao_padrao_proibe(padrao):
    assert classificar_termos(f"Aviso: {padrao} por qualquer meio.") == (
        PROIBEM,
        padrao,
    )


@pytest.mark.parametrize("padrao", PADROES_MENCAO)
def test_cada_termo_de_mencao_padrao_e_ambiguo(padrao):
    assert classificar_termos(f"Sobre {padrao} neste site.") == (AMBIGUO, padrao)


# Precedência: proibição explícita (`termos_proibem`) > menção (`termos_ambiguo`) > segue.
# Os três primeiros textos são os do critério de aceite: pulam com `termos_ambiguo`, com e sem negação.
CASOS_MENCAO = [
    ("é proibido o uso de robôs", AMBIGUO, "robô"),
    ("não proibimos crawlers", AMBIGUO, "crawler"),
    ("permitimos raspagem", AMBIGUO, "raspagem"),
    ("Não permitimos robôs de busca.", AMBIGUO, "robô"),
    ("Robôs são bem-vindos.", AMBIGUO, "robô"),
    ("Não é proibida a raspagem de dados.", AMBIGUO, "raspagem"),
    ("Sem proibição de web scraping.", AMBIGUO, "scraping"),
    ("O scraping é permitido.", AMBIGUO, "scraping"),
    ("Scrapers não são aceitos.", AMBIGUO, "scraper"),
    ("Nossos scrapers são legítimos.", AMBIGUO, "scraper"),
    ("Proibimos qualquer bot.", AMBIGUO, "bot"),
    ("Os bots podem acessar o site.", AMBIGUO, "bot"),
    ("Spiders não são permitidos.", AMBIGUO, "spider"),
    ("Aceitamos spiders.", AMBIGUO, "spider"),
    ("Veda-se a extração automatizada.", AMBIGUO, "extração automatizada"),
    ("A extração automatizada é livre.", AMBIGUO, "extração automatizada"),
    ("A COLETA AUTOMATIZADA É LIVRE.", AMBIGUO, "coleta automatizada"),
    ("Crawling é permitido; crawlers também.", AMBIGUO, "crawler"),
    ("Veja o robots.txt do site.", AMBIGUO, "robot"),
    ("Extracao   Automatizada permitida", AMBIGUO, "extração automatizada"),
    # Proibição explícita vence a menção, com a negação logo antes anulando a frase.
    ("É proibida a coleta por robôs.", PROIBEM, "proibida a coleta"),
    ("Proibimos a coleta de dados e o uso de bots.", PROIBEM, "proibimos a coleta"),
    ("Não é permitida a extração de dados.", PROIBEM, "não é permitida a extração"),
    ("Veda-se; vedada a raspagem.", PROIBEM, "vedada a raspagem"),
    ("Não é proibida a raspagem.", AMBIGUO, "raspagem"),
    ("Nunca proibida a coleta por crawlers.", AMBIGUO, "crawler"),
    # Sem menção nenhuma: o único caso em que o site segue.
    ("Nossos serviços estão disponíveis para todos.", None, None),
    ("Leia a política de privacidade e os termos.", None, None),
    ("Não é proibida a coleta de opiniões em pesquisa.", None, None),
    ("", None, None),
]


@pytest.mark.parametrize(
    ("texto", "motivo", "padrao"),
    CASOS_MENCAO,
    ids=[c[0][:50] or "vazio" for c in CASOS_MENCAO],
)
def test_termos_classificam_proibicao_mencao_e_ausencia(texto, motivo, padrao):
    esperado = None if motivo is None else (motivo, padrao)
    assert classificar_termos(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "Clique no botão para continuar.",
        "Aula de robótica para crianças.",
        "arrobot e abbot não são menção.",
        "O robozinho da vitrine.",
        "Spiderman e crawlspace são nomes próprios.",
        "Bota de couro e botas de chuva.",
        "O escrapeador é um nome inventado.",
        "Há mais de 100 botões na página.",
    ],
)
def test_falso_positivo_por_pedaco_de_palavra_nao_vira_mencao(texto):
    assert classificar_termos(texto) is None


def test_arquivo_de_padroes_so_acrescenta_e_os_sinais_obrigatorios_continuam(tmp_path):
    caminho = tmp_path / "padroes.txt"
    caminho.write_text("[proibicao]\nzebra\n[mencao]\ngirafa\n", encoding="utf-8")
    padroes = ler_padroes(caminho)
    assert classificar_termos("Proibido usar zebra aqui.", padroes) == (
        PROIBEM,
        "zebra",
    )
    assert classificar_termos("Girafas são bem-vindas.", padroes) == (AMBIGUO, "girafa")
    # Nada do contrato some: sinais de menção e frases de proibição seguem valendo.
    for texto, esperado in (
        ("Proibido usar robôs aqui.", (AMBIGUO, "robô")),
        ("A coleta automatizada é livre.", (AMBIGUO, "coleta automatizada")),
        ("Raspagem? Crawlers? Scraping?", (AMBIGUO, "raspagem")),
        ("É proibida a coleta.", (PROIBEM, "proibida a coleta")),
    ):
        assert classificar_termos(texto, padroes) == esperado
    for sinal in PADROES_MENCAO:
        assert sinal in padroes.mencao
    for frase in PADROES_PROIBICAO:
        assert frase in padroes.proibicao


def test_texto_visivel_ignora_marcacao_script_e_estilo():
    html = (
        b"<html><head><style>.robo{}</style><script>var crawl=1</script></head>"
        b"<body><p>Termos <b>simples</b></p><!-- scraping --></body></html>"
    )
    texto = texto_visivel(html, "text/html")
    assert "Termos simples" in " ".join(texto.split())
    assert classificar_termos(texto) is None


def test_texto_visivel_respeita_o_charset_declarado_e_aceita_texto_puro():
    corpo = "Proibido: extração automatizada".encode("latin-1")
    assert (
        classificar_termos(texto_visivel(corpo, "text/plain; charset=latin-1"))
        is not None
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
        (b"[proibicao]\n", "seção [proibicao] sem nenhum padrão"),
        (b"[mencao]\nabc\n[proibicao]\n", "seção [proibicao] sem nenhum padrão"),
        (b"[outra]\nabc\n", "seção desconhecida no arquivo de padrões"),
        (b"[mencao]\nabc\n[mencao]\nxyz\n", "seção [mencao] repetida"),
        (b"[mencao]\nab\n", "padrão com menos de 3"),
        (b"a" * (64 * 1024 + 1), "arquivo de padrões acima de 64 KiB"),
    ],
)
def test_arquivo_de_padroes_invalido_falha_com_o_motivo(tmp_path, conteudo, motivo):
    caminho = tmp_path / "padroes.txt"
    if conteudo is not None:
        caminho.write_bytes(conteudo)
    with pytest.raises(EntradaInvalida, match=re.escape(motivo)):
        ler_padroes(caminho)


def test_arquivo_de_padroes_valido_ignora_comentarios_e_linhas_em_branco(tmp_path):
    caminho = tmp_path / "padroes.txt"
    caminho.write_text("# aviso\nzebra\n\n  girafa  \n", encoding="utf-8")
    # Sem seção, vale como `[proibicao]` (o formato anterior), acrescentada à padrão.
    assert ler_padroes(caminho) == PadroesTermos(
        (*PADROES_PROIBICAO, "zebra", "girafa"), PADROES_MENCAO
    )


@pytest.mark.parametrize(
    ("conteudo", "esperado"),
    [
        (
            "[mencao]\nzebra\n",
            PadroesTermos(PADROES_PROIBICAO, (*PADROES_MENCAO, "zebra")),
        ),
        (
            "[Menção]\nzebra\n# c\n[PROIBIÇÃO]\nvedado girafa\n",
            PadroesTermos(
                (*PADROES_PROIBICAO, "vedado girafa"), (*PADROES_MENCAO, "zebra")
            ),
        ),
        (
            "[proibicao]\nvedado girafa\n",
            PadroesTermos((*PADROES_PROIBICAO, "vedado girafa"), PADROES_MENCAO),
        ),
        # Repetir um padrão do contrato (caixa e acento à parte) não duplica.
        (
            "[mencao]\nROBÔ\nzebra\n",
            PadroesTermos(PADROES_PROIBICAO, (*PADROES_MENCAO, "zebra")),
        ),
    ],
)
def test_arquivo_de_padroes_com_secoes(tmp_path, conteudo, esperado):
    caminho = tmp_path / "padroes.txt"
    caminho.write_text(conteudo, encoding="utf-8")
    assert ler_padroes(caminho) == esperado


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
            _site(f"p{i}.example.com", termos=_termos(texto)),
            ("nao_testavel", "termos_proibem", f"padrao:{padrao}", "proibem"),
        )
        for i, (texto, padrao) in enumerate(
            [
                (DIZ_PROIBIDO.format("robôs"), "proibida a coleta"),
                ("Vedada a raspagem do conteúdo.", "vedada a raspagem"),
                ("Não permitimos extrair dados.", "não permitimos extrair"),
            ]
        )
    ],
    *[
        (
            f"ambíguo: {texto}",
            _site(f"a{i}.example.com", termos=_termos(texto)),
            ("nao_testavel", "termos_ambiguo", f"padrao:{padrao}", "ambiguo"),
        )
        for i, (texto, _, padrao) in enumerate(
            c for c in CASOS_MENCAO if c[1] == "termos_ambiguo"
        )
    ],
    (
        "só pedaços de palavra (botão, robótica): segue",
        _site(
            "pedaco.example.com",
            termos=_termos("Clique no botão. Aula de robótica. Sem arrobot."),
        ),
        ("coletado", None, None, "verificados"),
    ),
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
        ("nao_testavel", "termos_ambiguo", "padrao:spider", "ambiguo"),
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
def test_padroes_acrescentados_valem_junto_dos_padrao(tmp_path):
    zebra = _site("zebra.example.com", termos=_termos("Proibido usar zebra aqui."))
    robos = _site("robos.example.com", termos=_termos("Proibido usar robôs aqui."))
    girafa = _site("girafa.example.com", termos=_termos("Girafas aqui."))
    padroes = PadroesTermos((*PADROES_PROIBICAO, "zebra"), (*PADROES_MENCAO, "girafa"))
    _, _, por_url = _com_servidor(tmp_path, [zebra, robos, girafa], padroes=padroes)
    assert por_url[zebra.url]["motivo"] == "termos_proibem"
    assert por_url[zebra.url]["detalhe"] == "padrao:zebra"
    assert (
        por_url[robos.url]["motivo"] == "termos_ambiguo"
    )  # `robô` é sinal obrigatório
    assert por_url[robos.url]["detalhe"] == "padrao:robô"
    assert por_url[girafa.url]["motivo"] == "termos_ambiguo"
    assert por_url[girafa.url]["detalhe"] == "padrao:girafa"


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


# ------------------------------------------------------------------ tela de login que responde 200
@pytest.mark.parametrize(
    "url",
    [
        "http://x.example.com/login",
        "http://x.example.com/Login?next=/painel",
        "http://x.example.com/ENTRAR",
        "http://x.example.com/entrar#topo",
        "http://x.example.com/signin",
        "http://x.example.com/sign-in",
        "http://x.example.com/sign_in",
        "http://x.example.com/auth",
        "http://x.example.com/auth/",
        "http://x.example.com/conta/acesso",
        "http://x.example.com/Conta/Acesso/",
        "http://x.example.com/area/login.html",
        "http://x.example.com/%6Cogin",
        "http://x.example.com/conta/acessar",
    ],
)
def test_parece_login_reconhece_o_caminho_ignorando_caixa_query_e_fragmento(url):
    assert parece_login(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://x.example.com/",
        "http://x.example.com/catalogo/author",
        "http://x.example.com/blog/loginfo",
        "http://x.example.com/oauth-clientes",
        "http://x.example.com/signing-off",
        "http://x.example.com/signup",
        "http://x.example.com/conta/acessos",
        "http://x.example.com/contato?next=/login",
        "http://x.example.com/loja#login",
    ],
)
def test_parece_login_nao_confunde_palavra_parecida_nem_query(url):
    assert not parece_login(url)


CAMPOS_DE_SENHA = [
    '<form action="/x" method="post"><input name="u"><input type="password" name="p"></form>',
    "<form><input type='password' name='p'></form>",
    "<form><input type=password name=p></form>",
    '<FORM><INPUT TYPE="PASSWORD" NAME="p"></FORM>',
    '<form><input name="s" id="a" required type="Password"></form>',
    '<form><input type = "password"></form>',
    '<input type="password" name="solto">',
    '<form><input type="password" name="p" /></form>',
]


@pytest.mark.parametrize("html", CAMPOS_DE_SENHA)
def test_tem_campo_de_senha_reconhece_o_input_em_qualquer_grafia(html):
    assert tem_campo_de_senha(f"<html><body>{html}</body></html>".encode())


@pytest.mark.parametrize(
    "html",
    [
        '<form><input type="text" name="q"><button>Buscar</button></form>',
        '<form><input type="text" name="password"></form>',
        '<form><input type="passwordless"></form>',
        "<form><input name='senha'></form>",
        '<div type="password">x</div><button type="password">x</button>',
        "<script>var h = '<input type=\"password\">';</script>",
        '<!-- <input type="password"> -->',
        "<p>Digite sua senha (type=password) no app.</p>",
        '<a href="/entrar">Entrar</a> Faça login pelo aplicativo.',
    ],
)
def test_tem_campo_de_senha_nao_confunde_texto_nome_nem_script(html):
    assert not tem_campo_de_senha(f"<html><body>{html}</body></html>".encode())


def _com_senha(html):
    return _pagina(f"<h1>Acesso</h1>{html}")


CASOS_LOGIN_200 = [
    *[
        (
            f"200 com campo de senha: {html[:40]}",
            _site(f"s{i}.example.com", pagina=_com_senha(html)),
            "/",
            ("nao_testavel", "exige_login", "formulario_senha"),
        )
        for i, html in enumerate(CAMPOS_DE_SENHA)
    ],
    *[
        (
            f"200 na URL final {caminho}",
            _site(f"u{i}.example.com", caminho=caminho, pagina=_pagina("<p>Olá</p>")),
            caminho,
            ("nao_testavel", "exige_login", "url_final_login"),
        )
        for i, caminho in enumerate(
            ["/login", "/entrar", "/signin", "/sign-in", "/auth", "/conta/acesso"]
        )
    ],
    (
        "200 na URL final de login com query e caixa diferente",
        _site("uq.example.com", caminho="/Login?next=/x", pagina=_pagina("<p>Olá</p>")),
        "/Login?next=/x",
        ("nao_testavel", "exige_login", "url_final_login"),
    ),
    # Controles: a página segue (`coletado`) e só a URL e o campo de senha decidem.
    (
        "controle: formulário sem campo de senha",
        _site(
            "c1.example.com",
            pagina=_pagina(
                '<form><input type="text" name="q"><button>Ok</button></form>'
            ),
        ),
        "/",
        ("coletado", None, None),
    ),
    (
        "controle: só cita login e tem link de entrar",
        _site(
            "c2.example.com",
            pagina=_pagina('<a href="/entrar">Entrar</a><p>Faça login pelo app.</p>'),
        ),
        "/",
        ("coletado", None, None),
    ),
    (
        "controle: caminho parecido com login",
        _site("c3.example.com", caminho="/catalogo/author", pagina=_pagina()),
        "/catalogo/author",
        ("coletado", None, None),
    ),
]


@pytest.fixture(scope="module")
def matriz_login_200(tmp_path_factory):
    sites = [c[1] for c in CASOS_LOGIN_200]
    servidor, _, por_url = _com_servidor(tmp_path_factory.mktemp("login200"), sites)
    return servidor, por_url


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("site", "caminho", "esperado"),
    [c[1:] for c in CASOS_LOGIN_200],
    ids=[c[0] for c in CASOS_LOGIN_200],
)
def test_pagina_de_login_com_200_encerra_o_site_sem_tentar_de_novo(
    matriz_login_200, site, caminho, esperado
):
    servidor, por_url = matriz_login_200
    resultado = por_url[site.url]
    status, motivo, detalhe = esperado
    assert (resultado["status"], resultado["motivo"], resultado["detalhe"]) == (
        status,
        motivo,
        detalhe,
    )
    assert resultado["http_status"] == 200
    # Uma única requisição da página, sem nova tentativa nem outro caminho.
    assert _pedidos(servidor)[site.host] == ["/robots.txt", caminho]


@pytest.mark.integracao
def test_campo_de_senha_na_pagina_final_depois_do_redirecionamento(tmp_path):
    site = _site(
        "salto.example.com",
        pagina=_pagina_com(302, "", "/painel/acesso-restrito"),
        extras={"/painel/acesso-restrito": _com_senha('<input type="password">')},
    )
    servidor, _, por_url = _com_servidor(tmp_path, [site], workers=1)
    assert (por_url[site.url]["motivo"], por_url[site.url]["detalhe"]) == (
        "exige_login",
        "formulario_senha",
    )
    assert _pedidos(servidor)[site.host] == [
        "/robots.txt",
        "/",
        "/painel/acesso-restrito",
    ]


# ------------------------------------------------------------------ ritmo com a reconferência
def _instantes(servidor, *hosts):
    return sorted(t for t, host, _ in servidor.requisicoes if host in hosts)


def _folgas(instantes):
    return [b - a for a, b in zip(instantes, instantes[1:], strict=False)]


@pytest.mark.integracao
@pytest.mark.serie
def test_ritmo_de_1_req_por_segundo_cobre_robots_termos_e_pagina(tmp_path):
    site = _site("ritmo.example.com", termos=_termos("Texto livre."))
    servidor, _, _ = _com_servidor(tmp_path, [site], workers=1)
    assert _pedidos(servidor)["ritmo.example.com"] == ["/robots.txt", "/termos", "/"]
    assert min(_folgas(_instantes(servidor, "ritmo.example.com"))) >= 0.95


@pytest.mark.integracao
@pytest.mark.serie
def test_crawl_delay_vale_para_os_termos_e_para_a_pagina(tmp_path):
    site = _site(
        "atraso.example.com",
        robots=_robots("User-agent: *\nCrawl-delay: 2"),
        termos=_termos("Texto livre."),
    )
    servidor, _, _ = _com_servidor(tmp_path, [site], workers=1)
    assert _pedidos(servidor)["atraso.example.com"] == ["/robots.txt", "/termos", "/"]
    assert min(_folgas(_instantes(servidor, "atraso.example.com"))) >= 1.95


DOMINIO = "dividido.example.com"
WWW = f"www.{DOMINIO}"
ROTAS = [
    (DOMINIO, "/robots.txt"),
    (WWW, "/robots.txt"),
    (WWW, "/termos"),
    (DOMINIO, "/"),
]


def _medir_www(
    tmp_path,
    monkeypatch,
    limitador,
    agora,
    atrasos=(None, None),
    antes_de_registrar=None,
):
    def robots(atraso):
        if atraso is not None:
            return _robots(f"User-agent: *\nCrawl-delay: {atraso}")
        return None

    site = _site(DOMINIO, robots=robots(atrasos[0]))
    www = _site(WWW, robots=robots(atrasos[1]), termos=_termos("Texto livre."))
    candidato = Candidato("outro", site.url, www.termos_url, "titular")
    liberacoes, envios, recepcoes = [], [], []
    aguardar = limitador.aguardar
    send = socket.socket.send

    def aguardar_e_marcar(chave):
        espera = aguardar(chave)
        liberacoes.append((chave, agora()))
        return espera

    def enviar(conexao, dados, *args):
        if conexao.getpeername() != ("127.0.0.1", servidor.porta):
            return send(conexao, dados, *args)
        # No loopback HTTP/1.1 cada GET cabe em um send. Só contar a escrita integral.
        inicio = agora()
        escritos = send(conexao, dados, *args)
        assert escritos == len(dados) and dados.endswith(b"\r\n\r\n")
        pedido, *campos = dados.decode("ascii").split("\r\n")
        host = next(
            c.split(": ", 1)[1] for c in campos if c.lower().startswith("host:")
        )
        metodo, caminho, _ = pedido.split()
        assert metodo == "GET"
        envios.append(((host, caminho), inicio))
        return escritos

    class ServidorMedido(ServidorSintetico):
        def _atender(self, manipulador, host, caminho):
            if antes_de_registrar:
                antes_de_registrar(host, caminho)
            recepcoes.append(((host, caminho), agora()))
            super()._atender(manipulador, host, caminho)

    monkeypatch.setattr(rodada, "LimitadorPorDominio", lambda estado_inicial: limitador)
    monkeypatch.setattr(limitador, "aguardar", aguardar_e_marcar)
    with ServidorMedido([site, www]) as servidor:
        monkeypatch.setattr(socket.socket, "send", enviar)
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

    assert [chave for chave, _ in liberacoes] == [DOMINIO] * 4
    assert [rota for rota, _ in envios] == ROTAS
    assert [rota for rota, _ in recepcoes] == ROTAS
    assert [(h, c) for _, h, c in servidor.requisicoes] == ROTAS
    assert resultado["sites"][0]["status"] == "coletado"
    assert set(resultado["limitador"]) == {DOMINIO}
    return [t for _, t in liberacoes], [t for _, t in envios], [t for _, t in recepcoes]


def _conferir_envios(liberacoes, envios, recepcoes):
    # Um worker, sem pedidos simultâneos. Cada linha segue a ordem da rodada.
    linhas = list(zip(ROTAS, liberacoes, envios, recepcoes, strict=True))
    assert min(_folgas(envios)) >= 0.95, f"rota, liberação, envio, recepção: {linhas}"


@pytest.mark.integracao
@pytest.mark.serie
def test_termos_em_www_dividem_o_limite_do_dominio_da_pagina(tmp_path, monkeypatch):
    medidas = _medir_www(tmp_path, monkeypatch, LimitadorPorDominio(), time.monotonic)
    _conferir_envios(*medidas)


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("atrasos", "esperados"),
    [
        ((None, None), [0, 1, 2, 3]),
        ((None, 2), [0, 1, 3, 5]),
        ((3, 2), [0, 3, 6, 9]),
    ],
)
def test_issue_411_ritmo_www_com_relogio_controlado(
    tmp_path, monkeypatch, atrasos, esperados
):
    instante = 0.0

    def agora():
        return instante

    def avancar(segundos):
        nonlocal instante
        instante += segundos

    def atrasar_segundo_registro(host, caminho):
        if (host, caminho) == (WWW, "/robots.txt"):
            avancar(0.255)

    limitador = LimitadorPorDominio(relogio=agora, dormir=avancar)
    liberacoes, envios, recepcoes = _medir_www(
        tmp_path, monkeypatch, limitador, agora, atrasos, atrasar_segundo_registro
    )
    assert liberacoes == esperados
    assert envios == esperados
    assert recepcoes == [0, esperados[1] + 0.255, *esperados[2:]]
    _conferir_envios(liberacoes, envios, recepcoes)


def test_issue_411_envio_curto_reprova_mesmo_com_recepcoes_regulares():
    # A segunda conexão atrasou antes do envio. O servidor vê intervalos de 1 s.
    with pytest.raises(AssertionError, match="liberação, envio, recepção"):
        _conferir_envios([0, 1, 2, 3], [0, 1.255, 2, 3], [0.255, 1.255, 2.255, 3.255])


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
    assert registro["saiu_detalhe"] == "padrao:proibida a coleta"
    resumo = resultado["resumo"]
    assert (resumo["medidos"], resumo["substituidos"], resumo["deficit"]) == (2, 1, 0)
    assert resumo["pulados"] == {"termos_proibem": 1}
    assert "r2.example.com" not in _pedidos(servidor), (
        "reserva desnecessária foi pedida"
    )
    assert por_url[_u("r1")]["papel"] == "reserva"


AMBIGUO_TERMOS = {"termos": _termos("Permitimos raspagem.")}
SEM_LOGIN_200 = {"pagina": _com_senha('<input type="password" name="senha">')}


@pytest.mark.integracao
def test_termo_ambiguo_pula_o_titular_e_a_reserva_do_perfil_entra(tmp_path):
    sites = _perfil(
        t1=(TITULAR, OK),
        t2=(TITULAR, AMBIGUO_TERMOS),
        r1=(RESERVA, OK),
        r2=(RESERVA, OK),
    )
    servidor, resultado, por_url = _com_servidor(
        tmp_path, sites, perfil="ecommerce", meta=2
    )
    assert _trocas(resultado) == [(_u("t2"), "termos_ambiguo", _u("r1"))]
    assert resultado["substituicoes"][0]["saiu_detalhe"] == "padrao:raspagem"
    resumo = resultado["resumo"]
    assert (resumo["medidos"], resumo["substituidos"], resumo["deficit"]) == (2, 1, 0)
    assert resumo["pulados"] == {"termos_ambiguo": 1}
    # O conteúdo do titular ambíguo não foi pedido, e a reserva sobrando também não.
    assert _pedidos(servidor)["t2.example.com"] == ["/robots.txt", "/termos"]
    assert "r2.example.com" not in _pedidos(servidor)
    assert por_url[_u("r1")]["papel"] == "reserva"


@pytest.mark.integracao
def test_login_com_200_vai_para_a_reserva_sem_nova_tentativa(tmp_path):
    sites = _perfil(
        t1=(TITULAR, SEM_LOGIN_200),
        t2=(TITULAR, OK),
        r1=(RESERVA, OK),
        r2=(RESERVA, OK),
    )
    servidor, resultado, _ = _com_servidor(tmp_path, sites, perfil="ecommerce", meta=2)
    assert _trocas(resultado) == [(_u("t1"), "exige_login", _u("r1"))]
    assert resultado["substituicoes"][0]["saiu_detalhe"] == "formulario_senha"
    assert resultado["resumo"]["pulados"] == {"exige_login": 1}
    assert _pedidos(servidor)["t1.example.com"] == ["/robots.txt", "/"]
    assert "r2.example.com" not in _pedidos(servidor)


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
def test_agregado_conta_termos_ambiguo_e_login_com_200_sem_site(tmp_path):
    sites = [
        *_perfil(
            t1=(TITULAR, OK),
            t2=(TITULAR, AMBIGUO_TERMOS),
            t3=(TITULAR, SEM_LOGIN_200),
            r1=(RESERVA, OK),
            r2=(RESERVA, OK),
        ),
    ]
    saida = tmp_path / "saida"
    with ServidorSintetico(sites) as servidor:
        relatorio = executar_benchmark(
            _candidatos(sites),
            None,
            servidor.porta,
            saida,
            (2,),
            3,
            rodada=lambda cfg: executar_rodada(cfg, extrator=_extrator),
        )
    frio = next(x for x in relatorio["linhas"] if x["cache"] == "frio")
    assert frio["pulados"] == {"exige_login": 1, "termos_ambiguo": 1}
    assert (frio["medidos"], frio["substituidos"], frio["deficit"]) == (3, 2, 0)
    markdown = (saida / "relatorio.md").read_text(encoding="utf-8")
    assert "`termos_ambiguo`: 1" in markdown
    assert "`exige_login`: 1" in markdown
    for nome in ("relatorio.json", "relatorio.md"):
        texto = (saida / nome).read_text(encoding="utf-8")
        assert "://" not in texto, nome
        assert not [s.host for s in sites if s.host in texto], nome
        assert "raspagem" not in texto and "senha" not in texto, nome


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
