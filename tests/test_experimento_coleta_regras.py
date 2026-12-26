"""Regras de coleta do benchmark (experiments/scrapers): robots, limite, loopback, entrada.

Só fixtures sintéticas servidas em 127.0.0.1; nenhum host fora de loopback é chamado.
Não depende do extra `experimentos` (o extrator é um falso).
"""

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from scrapers import cli, rede, rodada
from scrapers.amostra import (
    Candidato,
    EntradaInvalida,
    ler_amostra,
    ler_gabarito,
    validar_url,
)
from scrapers.cache import Cache, CacheInvalido, Resposta
from scrapers.coleta import AGENTE, CRAWL_DELAY_MAX_S, pagina_e_desafio
from scrapers.limite import LimitadorPorDominio
from scrapers.robots import CrawlDelayInvalido, Robots
from scrapers.rodada import ConfigRodada, executar_rodada, percentil
from scrapers.sintetico import (
    HTML,
    TEXTO,
    Pagina,
    ServidorSintetico,
    SiteSintetico,
    sites_sinteticos,
)

RAIZ = Path(cli.RAIZ_REPOSITORIO)
# O pytest-socket continua bloqueando qualquer destino que não seja 127.0.0.1.
pytestmark = pytest.mark.allow_hosts(["127.0.0.1"])


# ------------------------------------------------------------------ robots.txt (RFC 9309)
CASOS_ROBOTS = [
    # (id, texto, caminho, permitido)
    ("vazio libera", "", "/qualquer", True),
    ("disallow raiz", "User-agent: *\nDisallow: /", "/x", False),
    ("disallow vazio libera", "User-agent: *\nDisallow:", "/x", True),
    ("prefixo", "User-agent: *\nDisallow: /admin", "/administrador", False),
    (
        "allow mais longo vence",
        "User-agent: *\nDisallow: /a\nAllow: /a/b",
        "/a/b/c",
        True,
    ),
    (
        "disallow mais longo vence",
        "User-agent: *\nDisallow: /a\nAllow: /a/b",
        "/a/c",
        False,
    ),
    ("empate libera", "User-agent: *\nDisallow: /a\nAllow: /a", "/a/x", True),
    (
        "allow antes de disallow mais longo",
        "User-agent: *\nAllow: /\nDisallow: /privado",
        "/privado/x",
        False,
    ),
    ("curinga", "User-agent: *\nDisallow: /*/privado", "/a/privado", False),
    (
        "curinga sem casamento",
        "User-agent: *\nDisallow: /*/privado",
        "/a/publico",
        True,
    ),
    ("fim de linha casa", "User-agent: *\nDisallow: /*.pdf$", "/doc.pdf", False),
    (
        "fim de linha com query libera",
        "User-agent: *\nDisallow: /*.pdf$",
        "/doc.pdf?v=1",
        True,
    ),
    (
        "fim de linha com sufixo libera",
        "User-agent: *\nDisallow: /*.pdf$",
        "/doc.pdfx",
        True,
    ),
    (
        "query entra na comparação",
        "User-agent: *\nDisallow: /busca?",
        "/busca?q=1",
        False,
    ),
    ("sem query libera", "User-agent: *\nDisallow: /busca?", "/busca", True),
    (
        "grupo do agente prevalece",
        f"User-agent: {AGENTE}\nDisallow: /x\n\nUser-agent: *\nDisallow: /",
        "/y",
        True,
    ),
    (
        "grupo do agente bloqueia",
        f"User-agent: {AGENTE}\nDisallow: /x\n\nUser-agent: *\nDisallow: /",
        "/x/1",
        False,
    ),
    ("agente sem caixa", "USER-AGENT: SiftBenchmark\nDISALLOW: /x", "/x", False),
    (
        "varios agentes no grupo",
        "User-agent: outro\nUser-agent: *\nDisallow: /z",
        "/z",
        False,
    ),
    ("outro agente não vale", "User-agent: outro\nDisallow: /", "/x", True),
    (
        "regra antes do grupo é ignorada",
        "Disallow: /\nUser-agent: outro\nDisallow: /",
        "/x",
        True,
    ),
    (
        "BOM, CRLF e comentário",
        "\ufeffUser-agent: *\r\nDisallow: /c # privado\r\n",
        "/c/1",
        False,
    ),
    ("só CR", "User-agent: *\rDisallow: /c\r", "/c", False),
    (
        "percentual de não reservado",
        "User-agent: *\nDisallow: /%7Euser",
        "/~user",
        False,
    ),
    (
        "percentual de reservado em maiúsculas",
        "User-agent: *\nDisallow: /a%2fb",
        "/a%2Fb",
        False,
    ),
    (
        "linha sem dois-pontos é ignorada",
        "User-agent: *\nlixo sem separador\nDisallow: /x",
        "/x",
        False,
    ),
    (
        "diretiva desconhecida é ignorada",
        "User-agent: *\nSitemap: /s.xml\nDisallow: /x",
        "/s.xml",
        True,
    ),
    ("caminho vazio vira raiz", "User-agent: *\nDisallow: /", "", False),
]


@pytest.mark.parametrize(
    ("texto", "caminho", "esperado"),
    [c[1:] for c in CASOS_ROBOTS],
    ids=[c[0] for c in CASOS_ROBOTS],
)
def test_robots_matriz(texto, caminho, esperado):
    assert Robots(texto, AGENTE).permitido(caminho) is esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("User-agent: *\nCrawl-delay: 5", 5.0),
        ("User-agent: *\nCrawl-delay: 1.5", 1.5),
        ("User-agent: *\nCrawl-delay: 0", 0.0),
        ("User-agent: *", None),
        (f"User-agent: {AGENTE}\nCrawl-delay: 3\n\nUser-agent: *\nCrawl-delay: 9", 3.0),
        ("User-agent: outro\nCrawl-delay: 9", None),
        ("User-agent: *\nCrawl-delay: 2\nCrawl-delay: 4", 4.0),
    ],
)
def test_robots_crawl_delay(texto, esperado):
    assert Robots(texto, AGENTE).crawl_delay == esperado


@pytest.mark.parametrize("valor", ["abc", "-1", "nan", "inf", "5 segundos", ""])
def test_robots_crawl_delay_invalido_falha(valor):
    with pytest.raises(CrawlDelayInvalido, match="Crawl-delay inválido"):
        Robots(f"User-agent: *\nCrawl-delay: {valor}", AGENTE)


def test_robots_le_so_os_primeiros_500_kib():
    texto = "User-agent: *\n# " + "x" * 600_000 + "\nDisallow: /tarde\n"
    assert Robots(texto, AGENTE).permitido("/tarde") is True


# ------------------------------------------------------------------ hosts e guarda de rede
@pytest.mark.parametrize(
    ("host", "esperado"),
    [
        ("example.com", True),
        ("www.example.com", True),
        ("a.b.example.org", True),
        ("loja.example.net", True),
        ("x.test", True),
        ("x.invalid", True),
        ("y.example", True),
        ("EXAMPLE.COM", True),
        ("example.com.", True),
        ("example.com.br", False),
        ("notexample.com", False),
        ("example.co", False),
        ("test", False),
        ("com", False),
        ("192.0.2.10", False),
        ("localhost", False),
        ("loja-sintetica.local", False),
        ("exampleXcom", False),
    ],
)
def test_host_reservado(host, esperado):
    assert rede.host_reservado(host) is esperado


@pytest.mark.parametrize(
    ("destino", "esperado"),
    [
        ("127.0.0.1", True),
        ("127.1.2.3", True),
        ("::1", True),
        ("[::1]", True),
        ("localhost", True),
        ("192.0.2.1", False),
        ("10.0.0.1", False),
        ("2001:db8::1", False),
        ("0.0.0.0", False),  # noqa: S104 — caso negativo: não é loopback.
        ("128.0.0.1", False),
        ("loja.example.com", False),
        ("", False),
        (None, False),
        (5, False),
    ],
)
def test_eh_loopback(destino, esperado):
    assert rede.eh_loopback(destino) is esperado


def test_guarda_recusa_conexao_e_resolucao_fora_de_loopback(tmp_path):
    registro = tmp_path / "conexoes.jsonl"
    rede.instalar_guarda(registro)
    try:
        # O pytest-socket levantaria SocketBlockedError: a guarda precisa agir antes dele.
        with pytest.raises(rede.ConexaoForaDeLoopback, match="192.0.2.1"):
            socket.create_connection(("192.0.2.1", 80), timeout=1)
        with pytest.raises(rede.ConexaoForaDeLoopback, match="loja.example.com"):
            socket.getaddrinfo("loja.example.com", 80)
        # connect direto, sem passar pela resolução de nomes
        with socket.socket(socket.AF_INET) as direto:
            with pytest.raises(
                rede.ConexaoForaDeLoopback, match="destino fora de loopback"
            ):
                direto.connect(("192.0.2.2", 80))
            with pytest.raises(
                rede.ConexaoForaDeLoopback, match="destino fora de loopback"
            ):
                direto.connect_ex(("192.0.2.3", 80))
        with (
            socket.socket(socket.AF_INET6) as direto6,
            pytest.raises(rede.ConexaoForaDeLoopback, match="destino fora de loopback"),
        ):
            direto6.connect(("2001:db8::1", 80, 0, 0))
        with pytest.raises(RuntimeError, match="já instalada"):
            rede.instalar_guarda(registro)
    finally:
        rede.remover_guarda()
    linhas = [json.loads(linha) for linha in registro.read_text().splitlines()]
    assert {(item["destino"], item["permitido"]) for item in linhas} == {
        ("192.0.2.1", False),
        ("loja.example.com", False),
        ("192.0.2.2", False),
        ("192.0.2.3", False),
        ("2001:db8::1", False),
    }
    # Depois de remover, quem bloqueia volta a ser o pytest-socket, não a guarda.
    with pytest.raises(Exception) as erro:  # noqa: B017, PT011
        socket.create_connection(("192.0.2.1", 80), timeout=1)
    assert not isinstance(erro.value, rede.ConexaoForaDeLoopback)


# ------------------------------------------------------------------ entrada: amostra e gabarito
def _csv(tmp_path, texto):
    caminho = tmp_path / "amostra.csv"
    caminho.write_text(texto, encoding="utf-8")
    return caminho


CABECALHO = "perfil,url,termos_url,papel\n"


def _linha(perfil="saas", url="http://a.example.com/", termos="", papel="titular"):
    return f"{perfil},{url},{termos},{papel}\n"


CASOS_AMOSTRA_INVALIDA = [
    (
        "sem cabeçalho",
        _linha("ecommerce"),
        True,
        "cabeçalho 'perfil,url,termos_url,papel'",
    ),
    (
        "cabeçalho antigo de 2 colunas",
        "perfil,url\nsaas,http://a.example.com/\n",
        True,
        "cabeçalho 'perfil,url,termos_url,papel'",
    ),
    (
        "cabeçalho trocado",
        "url,perfil,termos_url,papel\n" + _linha(),
        True,
        "cabeçalho 'perfil,url,termos_url,papel'",
    ),
    ("só cabeçalho", CABECALHO, True, "sem candidatos"),
    ("vazio", "", True, "cabeçalho 'perfil,url,termos_url,papel'"),
    (
        "coluna a mais",
        CABECALHO + "saas,http://a.example.com/,,titular,x\n",
        True,
        "linha 2: esperadas 4 colunas",
    ),
    (
        "colunas faltando: só o perfil",
        CABECALHO + "saas\n",
        True,
        "linha 2: esperadas 4 colunas",
    ),
    (
        "colunas faltando: sem o papel",
        CABECALHO + "saas,http://a.example.com/,\n",
        True,
        "linha 2: esperadas 4 colunas",
    ),
    (
        "perfil inválido",
        CABECALHO + _linha("gastronomia"),
        True,
        "linha 2: perfil inválido",
    ),
    (
        "perfil em maiúsculas",
        CABECALHO + _linha("SaaS"),
        True,
        "perfil inválido",
    ),
    (
        "papel desconhecido",
        CABECALHO + _linha(papel="suplente"),
        True,
        "linha 2: papel inválido 'suplente'",
    ),
    (
        "papel vazio",
        CABECALHO + _linha(papel=""),
        True,
        "linha 2: papel inválido ''",
    ),
    (
        "papel em maiúsculas",
        CABECALHO + _linha(papel="Titular"),
        True,
        "papel inválido",
    ),
    (
        "perfil só com reservas",
        CABECALHO + _linha(papel="reserva"),
        True,
        "perfil 'saas' só tem reservas",
    ),
    (
        "esquema ftp",
        CABECALHO + _linha(url="ftp://a.example.com/"),
        True,
        "http(s) com host",
    ),
    ("sem host", CABECALHO + _linha(url="http:///x"), True, "http(s) com host"),
    ("sem esquema", CABECALHO + _linha(url="a.example.com"), True, "http(s) com host"),
    (
        "IPv4 literal",
        CABECALHO + _linha(url="http://192.0.2.10/"),
        True,
        "nome de domínio, não IP",
    ),
    (
        "IPv6 literal",
        CABECALHO + _linha(url="http://[2001:db8::1]/"),
        True,
        "nome de domínio, não IP",
    ),
    (
        "loopback literal",
        CABECALHO + _linha(url="http://127.0.0.1/"),
        False,
        "nome de domínio, não IP",
    ),
    (
        "nome simples",
        CABECALHO + _linha(url="http://servidor/"),
        True,
        "nome de domínio, não IP",
    ),
    (
        "credenciais",
        CABECALHO + _linha(url="http://u:s@a.example.com/"),
        True,
        "credenciais",
    ),
    (
        "porta inválida",
        CABECALHO + _linha(url="http://a.example.com:99999/"),
        True,
        "porta inválida",
    ),
    (
        "não reservado no loopback",
        CABECALHO + _linha(url="http://loja-sintetica.local/"),
        True,
        "só domínios reservados",
    ),
    (
        "URL repetida",
        CABECALHO + _linha() + _linha(),
        True,
        "linha 3: URL repetida",
    ),
    (
        "termos_url com esquema ftp",
        CABECALHO + _linha(termos="ftp://a.example.com/termos"),
        True,
        "linha 2: URL precisa ser http(s) com host",
    ),
    (
        "termos_url com IP",
        CABECALHO + _linha(termos="http://192.0.2.10/termos"),
        True,
        "linha 2: host precisa ser um nome de domínio",
    ),
    (
        "termos_url não reservada no loopback",
        CABECALHO + _linha(termos="http://loja-sintetica.local/termos"),
        True,
        "linha 2: no modo loopback só domínios reservados",
    ),
]


@pytest.mark.parametrize(
    ("texto", "loopback", "motivo"),
    [c[1:] for c in CASOS_AMOSTRA_INVALIDA],
    ids=[c[0] for c in CASOS_AMOSTRA_INVALIDA],
)
def test_amostra_invalida_falha_com_motivo(tmp_path, texto, loopback, motivo):
    with pytest.raises(EntradaInvalida, match=re.escape(motivo)):
        ler_amostra(_csv(tmp_path, texto), loopback)


def test_amostra_ausente_e_nao_utf8(tmp_path):
    with pytest.raises(EntradaInvalida, match="amostra não encontrada"):
        ler_amostra(tmp_path / "nao-existe.csv", True)
    binario = tmp_path / "b.csv"
    binario.write_bytes(
        CABECALHO.encode() + b"saas,http://a.example.com/\xff,,titular\n"
    )
    with pytest.raises(EntradaInvalida, match="amostra ilegível"):
        ler_amostra(binario, True)


def test_amostra_valida_aceita_todos_os_perfis_e_linhas_em_branco(tmp_path):
    texto = (
        CABECALHO
        + _linha("ecommerce", "http://a.example.com/")
        + "\n"
        + _linha("b2b_servicos", "https://b.example.org/p?q=1")
        + _linha("clinica", "http://c.example.net/")
        + _linha("saas", "http://d.test/")
        + _linha("outro", "http://e.invalid/")
    )
    candidatos = ler_amostra(_csv(tmp_path, texto), True)
    assert [c.perfil for c in candidatos] == [
        "ecommerce",
        "b2b_servicos",
        "clinica",
        "saas",
        "outro",
    ]


def test_amostra_termos_url_ausente_e_permitida_e_a_ordem_do_arquivo_vale(tmp_path):
    texto = (
        CABECALHO
        + _linha("saas", "http://t1.example.com/", "http://t1.example.com/termos")
        + _linha("saas", "http://r1.example.com/", "", "reserva")
        + _linha("saas", "http://t2.example.com/")
        + _linha(
            "saas", "http://r2.example.com/", "https://r2.example.com/tos", "reserva"
        )
    )
    candidatos = ler_amostra(_csv(tmp_path, texto), True)
    assert [(c.url, c.termos_url, c.papel) for c in candidatos] == [
        ("http://t1.example.com/", "http://t1.example.com/termos", "titular"),
        ("http://r1.example.com/", None, "reserva"),
        ("http://t2.example.com/", None, "titular"),
        ("http://r2.example.com/", "https://r2.example.com/tos", "reserva"),
    ]


def test_amostra_externa_aceita_dominio_nao_reservado_mas_nao_ip():
    validar_url("https://loja-sintetica.local/", loopback=False)
    with pytest.raises(EntradaInvalida, match="nome de domínio, não IP"):
        validar_url("http://192.0.2.10/", loopback=False)


@pytest.fixture
def candidatos_validos(tmp_path):
    texto = CABECALHO + _linha(url="http://a.example.com/")
    texto += _linha(url="http://b.example.com/")
    return ler_amostra(_csv(tmp_path, texto), True)


A, B = "http://a.example.com/", "http://b.example.com/"
CASOS_GABARITO_INVALIDO = [
    ("arquivo ausente", None, "gabarito não encontrado"),
    ("JSON inválido", "{", "gabarito ilegível"),
    ("não é objeto", "[]", "objeto URL -> campos"),
    ("faltam URLs", json.dumps({A: {}}), "sem entrada para 1 URL"),
    (
        "URL a mais",
        json.dumps({A: {}, B: {}, "http://c.example.com/": {}}),
        "1 URL(s) fora da amostra",
    ),
    ("entrada não é objeto", json.dumps({A: [], B: {}}), "objeto campo -> valores"),
    (
        "campo desconhecido",
        json.dumps({A: {"cnpj": ["x"]}, B: {}}),
        "campo desconhecido 'cnpj'",
    ),
    ("valor vazio", json.dumps({A: {"nome": [""]}, B: {}}), "textos não vazios"),
    ("valor não texto", json.dumps({A: {"nome": [1]}, B: {}}), "textos não vazios"),
    ("lista vazia", json.dumps({A: {"nome": []}, B: {}}), "textos não vazios"),
]


@pytest.mark.parametrize(
    ("texto", "motivo"),
    [c[1:] for c in CASOS_GABARITO_INVALIDO],
    ids=[c[0] for c in CASOS_GABARITO_INVALIDO],
)
def test_gabarito_invalido_falha_com_motivo(
    tmp_path, candidatos_validos, texto, motivo
):
    caminho = tmp_path / "gabarito.json"
    if texto is not None:
        caminho.write_text(texto, encoding="utf-8")
    with pytest.raises(EntradaInvalida, match=re.escape(motivo)):
        ler_gabarito(caminho, candidatos_validos)


def test_gabarito_valido_normaliza_valores(tmp_path, candidatos_validos):
    caminho = tmp_path / "gabarito.json"
    caminho.write_text(
        json.dumps({A: {"nome": "  Loja   Alfa "}, B: {}}), encoding="utf-8"
    )
    assert ler_gabarito(caminho, candidatos_validos) == {
        A: {"nome": ["Loja Alfa"]},
        B: {},
    }


# ------------------------------------------------------------------ limite por domínio (relógio falso)
class RelogioFalso:
    def __init__(self, agora=1000.0):
        self.agora = agora

    def __call__(self):
        return self.agora

    def dormir(self, segundos):
        self.agora += segundos


def _limitador(relogio, **kwargs):
    return LimitadorPorDominio(relogio=relogio, dormir=relogio.dormir, **kwargs)


def test_limite_primeira_requisicao_nao_espera_e_a_segunda_espera_o_resto_de_1s():
    relogio = RelogioFalso()
    limitador = _limitador(relogio)
    assert limitador.aguardar("a.example.com") == 0
    relogio.agora += 0.25
    assert limitador.aguardar("a.example.com") == pytest.approx(0.75)


@pytest.mark.parametrize(
    ("atraso", "decorrido", "espera"),
    [
        (None, 0.0, 1.0),
        (None, 1.0, 0.0),
        (None, 5.0, 0.0),
        (0.2, 0.0, 1.0),  # o piso é 1 req/s mesmo com Crawl-delay menor
        (3.0, 0.0, 3.0),
        (3.0, 1.0, 2.0),
        (3.0, 3.0, 0.0),
        (1.5, 0.5, 1.0),
    ],
)
def test_limite_usa_o_maior_entre_1s_e_o_crawl_delay(atraso, decorrido, espera):
    relogio = RelogioFalso()
    limitador = _limitador(relogio)
    limitador.aguardar("a.example.com")
    limitador.registrar_atraso("a.example.com", atraso)
    relogio.agora += decorrido
    assert limitador.aguardar("a.example.com") == pytest.approx(espera)


def test_limite_dominios_sao_independentes():
    relogio = RelogioFalso()
    limitador = _limitador(relogio)
    limitador.aguardar("a.example.com")
    assert limitador.aguardar("b.example.com") == 0


def test_limite_relogio_que_volta_nao_espera_mais_que_o_intervalo():
    relogio = RelogioFalso()
    limitador = _limitador(relogio)
    limitador.aguardar("a.example.com")
    relogio.agora -= 3600
    assert limitador.aguardar("a.example.com") == pytest.approx(1.0)


def test_limite_estado_segue_de_uma_rodada_para_a_proxima():
    relogio = RelogioFalso()
    primeira = _limitador(relogio)
    primeira.aguardar("a.example.com")
    primeira.registrar_atraso("a.example.com", 4.0)
    relogio.agora += 0.5
    segunda = _limitador(relogio, estado_inicial=primeira.estado())
    assert segunda.aguardar("a.example.com") == pytest.approx(3.5)


def test_limite_threads_no_mesmo_dominio_ficam_a_1s_uma_da_outra():
    relogio = RelogioFalso()
    limitador = _limitador(relogio)
    inicios = []

    def requisitar():
        limitador.aguardar("a.example.com")
        inicios.append(relogio.agora)

    threads = [threading.Thread(target=requisitar) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    inicios.sort()
    assert len(inicios) == 5
    assert all(b - a >= 1.0 - 1e-9 for a, b in zip(inicios, inicios[1:], strict=False))


# ------------------------------------------------------------------ cache e métricas auxiliares
def test_cache_ida_e_volta_e_entrada_corrompida(tmp_path):
    cache = Cache(tmp_path / "cache")
    assert cache.obter("http://a.example.com/") is None
    resposta = Resposta(200, None, "text/html", b"corpo")
    cache.gravar("http://a.example.com/", resposta)
    assert cache.obter("http://a.example.com/") == resposta
    assert cache.bytes_em_disco() > len(b"corpo")
    for arquivo in (tmp_path / "cache").glob("*.json"):
        arquivo.write_text("{", encoding="utf-8")
    with pytest.raises(CacheInvalido, match="ilegível"):
        cache.obter("http://a.example.com/")


@pytest.mark.parametrize(
    ("valores", "p", "esperado"),
    [
        ([], 0.5, None),
        ([3], 0.95, 3),
        ([1, 2, 3, 4], 0.5, 2),
        ([1, 2, 3, 4], 0.95, 4),
        ([4, 1, 3, 2, 5], 0.5, 3),
        (list(range(1, 101)), 0.95, 95),
    ],
)
def test_percentil_posto_mais_proximo(valores, p, esperado):
    assert percentil(valores, p) == esperado


@pytest.mark.parametrize(
    ("status", "tipo", "corpo", "esperado"),
    [
        (200, HTML, b"<html>captcha</html>", True),
        (200, HTML, b"<div class='cf-turnstile'></div>", True),
        (200, HTML, b"<title>Just a moment...</title>", True),
        (403, HTML, b"<div class='g-recaptcha'>" + b"x" * 40_000, True),
        (
            200,
            HTML,
            b"<form><div class='g-recaptcha'></div></form>" + b"x" * 40_000,
            False,
        ),
        (200, HTML, b"<html>pagina comum</html>", False),
        (403, HTML, b"<html>negado</html>", False),
        (200, "application/json", b'{"captcha": true}', False),
    ],
)
def test_pagina_e_desafio(status, tipo, corpo, esperado):
    assert pagina_e_desafio(Resposta(status, None, tipo, corpo)) is esperado


# ------------------------------------------------------------------ regra de coleta contra o servidor em loopback
def _extrator_falso(corpo, content_type, url):
    return {"nome": ["Falso"]}


def _site(host, pagina=None, robots=None, extras=None):
    pagina = pagina or Pagina(corpo="<html><head><title>x</title></head></html>")
    paginas = {c: pagina for c in ("/", "/a", "/b", "/c")}
    paginas.update(extras or {})
    paginas["/regras.txt"] = Pagina(200, "", TEXTO)
    paginas["/privado/x"] = Pagina(corpo="<html></html>")
    return SiteSintetico("outro", host, paginas, robots)


def _rodar(
    tmp_path,
    sites,
    urls=None,
    workers=8,
    cache="frio",
    pasta_cache=None,
    limitador=None,
    classe_servidor=ServidorSintetico,
):
    termos = {s.url: s.termos_url for s in sites}
    candidatos = [
        Candidato("outro", u, termos.get(u)) for u in (urls or [s.url for s in sites])
    ]
    with classe_servidor(sites) as servidor:
        cfg = ConfigRodada(
            "outro",
            workers,
            cache,
            candidatos,
            None,
            servidor.porta,
            pasta_cache or tmp_path / "cache",
            tmp_path / f"saida-{cache}",
            limitador or {},
        )
        resultado = executar_rodada(cfg, extrator=_extrator_falso)
    return servidor, resultado, {s["url"]: s for s in resultado["sites"]}


def _robots(texto, status=200):
    return Pagina(status, texto, TEXTO)


CASOS_RESULTADO = [
    # (id, site, status, motivo)
    ("coleta normal", _site("ok.example.com"), "coletado", None),
    (
        "robots 404 libera",
        _site("r404.example.com", robots=_robots("", 404)),
        "coletado",
        None,
    ),
    (
        "robots 410 libera",
        _site("r410.example.com", robots=_robots("", 410)),
        "coletado",
        None,
    ),
    (
        "robots 200 libera a página",
        _site("rok.example.com", robots=_robots("User-agent: *\nDisallow: /privado")),
        "coletado",
        None,
    ),
    (
        "robots proíbe a raiz",
        _site("proibe.example.com", robots=_robots("User-agent: *\nDisallow: /")),
        "nao_testavel",
        "robots_proibe",
    ),
    (
        "robots 401",
        _site("r401.example.com", robots=_robots("", 401)),
        "nao_testavel",
        "exige_login",
    ),
    (
        "robots 403",
        _site("r403.example.com", robots=_robots("", 403)),
        "nao_testavel",
        "bloqueio",
    ),
    (
        "robots 429",
        _site("r429.example.com", robots=_robots("", 429)),
        "nao_testavel",
        "bloqueio",
    ),
    (
        "robots 500",
        _site("r500.example.com", robots=_robots("", 500)),
        "nao_testavel",
        "robots_proibe",
    ),
    (
        "robots 503",
        _site("r503.example.com", robots=_robots("", 503)),
        "nao_testavel",
        "robots_proibe",
    ),
    (
        "robots 301 sem Location",
        _site("r301.example.com", robots=Pagina(301)),
        "nao_testavel",
        "robots_proibe",
    ),
    (
        "robots redireciona para o mesmo host",
        _site("rred.example.com", robots=Pagina(302, location="/regras.txt")),
        "coletado",
        None,
    ),
    (
        "robots redireciona para outro host",
        _site(
            "rfora.example.com",
            robots=Pagina(302, location="http://outro.example.org/robots.txt"),
        ),
        "nao_testavel",
        "robots_proibe",
    ),
    (
        "crawl-delay inválido",
        _site("cdinv.example.com", robots=_robots("User-agent: *\nCrawl-delay: abc")),
        "nao_testavel",
        "crawl_delay_invalido",
    ),
    (
        "crawl-delay acima do limite",
        _site(
            "cdalto.example.com",
            robots=_robots(f"User-agent: *\nCrawl-delay: {CRAWL_DELAY_MAX_S + 1}"),
        ),
        "nao_testavel",
        "crawl_delay_acima_do_limite",
    ),
    (
        "captcha em página pequena",
        _site("captcha.example.com", Pagina(corpo="<html>captcha</html>")),
        "nao_testavel",
        "bloqueio",
    ),
    (
        "desafio com 403",
        _site(
            "d403.example.com",
            Pagina(403, "<html><div class='cf-challenge'></div></html>"),
        ),
        "nao_testavel",
        "bloqueio",
    ),
    (
        "desafio com 503",
        _site("d503.example.com", Pagina(503, "<html>Just a moment...</html>")),
        "nao_testavel",
        "bloqueio",
    ),
    (
        "recaptcha em formulário de página grande não bloqueia",
        _site(
            "form.example.com",
            Pagina(corpo="<form class='g-recaptcha'></form>" + "<p>x</p>" * 5000),
        ),
        "coletado",
        None,
    ),
    (
        "401",
        _site("p401.example.com", Pagina(401, "<html>login</html>")),
        "nao_testavel",
        "exige_login",
    ),
    (
        "403",
        _site("p403.example.com", Pagina(403, "<html>negado</html>")),
        "nao_testavel",
        "bloqueio",
    ),
    (
        "429",
        _site("p429.example.com", Pagina(429, "<html>calma</html>")),
        "nao_testavel",
        "bloqueio",
    ),
    (
        "404 é falha técnica",
        _site("p404.example.com", Pagina(404, "<html>x</html>")),
        "falha",
        "http_404",
    ),
    (
        "503 sem marcador é falha técnica",
        _site("p503.example.com", Pagina(503, "<html>fora do ar</html>")),
        "falha",
        "http_503",
    ),
    (
        "301 sem Location é falha",
        _site("p301.example.com", Pagina(301)),
        "falha",
        "http_301",
    ),
    (
        "conteúdo não HTML",
        _site("json.example.com", Pagina(200, "{}", "application/json")),
        "falha",
        "conteudo_nao_html",
    ),
    (
        "redireciona no mesmo host",
        _site(
            "mesmo.example.com",
            Pagina(302, location="/a"),
            extras={"/a": Pagina(corpo="<html></html>")},
        ),
        "coletado",
        None,
    ),
    (
        "redireciona para outro host",
        _site("sai.example.com", Pagina(302, location="http://destino.example.org/")),
        "nao_testavel",
        "redirecionamento_externo",
    ),
    (
        "redireciona para IPv4 fora de loopback",
        _site("saiip.example.com", Pagina(302, location="http://192.0.2.50/x")),
        "nao_testavel",
        "redirecionamento_externo",
    ),
    (
        "redireciona para IPv6 de documentação",
        _site("saiip6.example.com", Pagina(302, location="http://[2001:db8::1]/")),
        "nao_testavel",
        "redirecionamento_externo",
    ),
    (
        "redireciona para loopback literal",
        _site("sailo.example.com", Pagina(302, location="http://127.0.0.1:1/x")),
        "nao_testavel",
        "redirecionamento_externo",
    ),
    (
        "redireciona com esquema relativo",
        _site("esqrel.example.com", Pagina(302, location="//outro.example.org/")),
        "nao_testavel",
        "redirecionamento_externo",
    ),
    (
        "redireciona para esquema ftp",
        _site("ftp.example.com", Pagina(302, location="ftp://ftp.example.com/")),
        "nao_testavel",
        "redirecionamento_externo",
    ),
    (
        "redireciona para caminho proibido",
        _site(
            "rpro.example.com",
            Pagina(302, location="/privado/x"),
            robots=_robots("User-agent: *\nDisallow: /privado"),
        ),
        "nao_testavel",
        "robots_proibe",
    ),
    (
        "laço de redirecionamentos",
        _site("laco.example.com", Pagina(302, location="/")),
        "falha",
        "redirecionamentos_demais",
    ),
]


@pytest.fixture(scope="module")
def matriz(tmp_path_factory):
    """Uma única rodada com todos os casos (cada site é um domínio próprio)."""
    sites = [c[1] for c in CASOS_RESULTADO]
    _, _, por_url = _rodar(tmp_path_factory.mktemp("matriz"), sites)
    return por_url


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("site", "status", "motivo"),
    [c[1:] for c in CASOS_RESULTADO],
    ids=[c[0] for c in CASOS_RESULTADO],
)
def test_regra_de_coleta_marca_o_candidato_com_o_motivo(matriz, site, status, motivo):
    resultado = matriz[site.url]
    assert (resultado["status"], resultado["motivo"]) == (status, motivo)


@pytest.mark.integracao
def test_robots_proibido_nao_pede_a_pagina_nem_o_caminho_proibido(tmp_path):
    proibido = _site(
        "proibido.example.com", robots=_robots("User-agent: *\nDisallow: /")
    )
    parcial = _site(
        "parcial.example.com",
        robots=_robots("User-agent: *\nDisallow: /b\nAllow: /b/livre"),
    )
    urls = [
        proibido.url,
        "http://parcial.example.com/a",
        "http://parcial.example.com/b",
    ]
    servidor, _, por_url = _rodar(tmp_path, [proibido, parcial], urls=urls)
    pedidos = {(host, caminho) for _, host, caminho in servidor.requisicoes}
    assert pedidos == {
        ("proibido.example.com", "/robots.txt"),
        ("parcial.example.com", "/robots.txt"),
        ("parcial.example.com", "/a"),
    }
    assert por_url["http://parcial.example.com/b"]["motivo"] == "robots_proibe"
    assert por_url["http://parcial.example.com/a"]["status"] == "coletado"


def _medir_envios(
    tmp_path,
    monkeypatch,
    sites,
    agora,
    relogio=None,
    antes_de_registrar=None,
    **rodada_kwargs,
):
    """Uma rodada com o limitador real, anotando liberação, envio e registro de cada pedido.

    O envio é o instante da escrita no socket do cliente: o registro do servidor depende de
    quando a thread dele é agendada e não mede o ritmo do coletor. `relogio` troca o relógio
    e a espera do limitador; sem ele, valem os reais.
    """
    liberacoes, envios, registros = [], [], []
    porta = None
    send = socket.socket.send

    class ServidorMedido(ServidorSintetico):
        def __init__(self, sites):
            nonlocal porta
            super().__init__(sites)
            porta = self.porta

        def _atender(self, manipulador, host, caminho):
            if antes_de_registrar:
                antes_de_registrar(host, caminho)
            registros.append(agora())
            super()._atender(manipulador, host, caminho)

    def criar_limitador(estado_inicial):
        relogios = {"relogio": relogio, "dormir": relogio.dormir} if relogio else {}
        limitador = LimitadorPorDominio(estado_inicial=estado_inicial, **relogios)
        aguardar = limitador.aguardar

        def aguardar_e_marcar(chave):
            espera = aguardar(chave)
            liberacoes.append(agora())
            return espera

        limitador.aguardar = aguardar_e_marcar
        return limitador

    def enviar(conexao, dados, *args):
        if conexao.getpeername() != ("127.0.0.1", porta):
            return send(conexao, dados, *args)
        instante = agora()
        escritos = send(conexao, dados, *args)
        # No loopback cada GET cabe em um send; uma escrita partida invalida a medida.
        assert escritos == len(dados) and dados.endswith(b"\r\n\r\n")
        envios.append(instante)
        return escritos

    with monkeypatch.context() as troca:
        troca.setattr(rodada, "LimitadorPorDominio", criar_limitador)
        troca.setattr(socket.socket, "send", enviar)
        servidor, resultado, por_url = _rodar(
            tmp_path, sites, classe_servidor=ServidorMedido, **rodada_kwargs
        )
    # Sem um envio e uma liberação por pedido recebido, o espião não mediu a rodada.
    assert len(liberacoes) == len(envios) == len(servidor.requisicoes)
    return resultado, por_url, sorted(liberacoes), sorted(envios), sorted(registros)


def _conferir_ritmo(minimo, liberacoes, envios, registros):
    intervalos = [b - a for a, b in zip(envios, envios[1:], strict=False)]
    assert intervalos and min(intervalos) >= minimo, (
        f"liberação: {liberacoes}; envio: {envios}; registro: {registros}"
    )


@pytest.mark.integracao
@pytest.mark.serie
def test_limite_de_1_req_por_segundo_no_servidor(tmp_path, monkeypatch):
    site = _site("limite.example.com")
    urls = [f"http://limite.example.com{c}" for c in ("/", "/a", "/b")]
    _, por_url, *medidas = _medir_envios(
        tmp_path, monkeypatch, [site], time.monotonic, urls=urls, workers=3
    )
    assert len(medidas[1]) == 4  # robots.txt + 3 páginas
    _conferir_ritmo(0.95, *medidas)
    assert sum(r["espera_s"] for r in por_url.values()) > 1.5


def _site_com_atraso():
    site = _site("atraso.example.com", robots=_robots("User-agent: *\nCrawl-delay: 2"))
    return site, ["http://atraso.example.com/", "http://atraso.example.com/a"]


@pytest.mark.integracao
@pytest.mark.serie
def test_crawl_delay_maior_que_1s_vale_e_o_estado_segue_na_proxima_rodada(
    tmp_path, monkeypatch
):
    site, urls = _site_com_atraso()
    primeira, _, *medidas = _medir_envios(
        tmp_path, monkeypatch, [site], time.monotonic, urls=urls, workers=2
    )
    envios = medidas[1]
    assert len(envios) == 3
    _conferir_ritmo(1.95, *medidas)
    assert primeira["limitador"]["atraso.example.com"]["atraso"] == 2.0
    # Outra rodada, cache novo: o robots.txt é pedido de novo e respeita o atraso da anterior.
    _, _, liberacoes2, envios2, registros2 = _medir_envios(
        tmp_path,
        monkeypatch,
        [site],
        time.monotonic,
        urls=urls[:1],
        workers=1,
        pasta_cache=tmp_path / "cache2",
        limitador=primeira["limitador"],
    )
    _conferir_ritmo(1.95, liberacoes2, [envios[-1], *envios2], registros2)


def _rodadas_com_relogio_falso(tmp_path, monkeypatch, relogio, antes_de_registrar=None):
    """Duas rodadas seguidas, cada uma com o seu cache; um worker, para instantes exatos."""
    site, urls = _site_com_atraso()
    inicio = relogio.agora
    estado, medidas = None, []
    for numero, alvos in enumerate((urls, urls[:1]), start=1):
        resultado, _, *instantes = _medir_envios(
            tmp_path,
            monkeypatch,
            [site],
            relogio,
            relogio=relogio,
            antes_de_registrar=antes_de_registrar,
            urls=alvos,
            workers=1,
            pasta_cache=tmp_path / f"cache{numero}",
            limitador=estado,
        )
        estado = resultado["limitador"]
        medidas.append([[t - inicio for t in lista] for lista in instantes])
    return medidas


@pytest.mark.integracao
def test_issue_421_crawl_delay_com_relogio_controlado(tmp_path, monkeypatch):
    primeira, segunda = _rodadas_com_relogio_falso(
        tmp_path, monkeypatch, RelogioFalso()
    )
    assert primeira == [[0, 2, 4]] * 3  # liberação, envio e registro
    assert segunda == [[6, 8]] * 3


@pytest.mark.integracao
def test_issue_421_atraso_so_no_registro_nao_reprova_o_envio(tmp_path, monkeypatch):
    relogio = RelogioFalso()

    def atrasar_primeira_pagina(host, caminho):
        if caminho == "/":
            relogio.agora += 0.255

    primeira, _ = _rodadas_com_relogio_falso(
        tmp_path, monkeypatch, relogio, atrasar_primeira_pagina
    )
    liberacoes, envios, registros = primeira
    assert liberacoes == envios == [0, 2, 4]
    assert registros == pytest.approx([0, 2.255, 4])  # 1,745 s entre registros
    _conferir_ritmo(1.95, *primeira)


@pytest.mark.integracao
def test_issue_421_liberacao_antecipada_reprova(tmp_path, monkeypatch):
    class RelogioAdiantado(RelogioFalso):
        def dormir(self, segundos):
            super().dormir(segundos - 0.255)

    primeira, _ = _rodadas_com_relogio_falso(tmp_path, monkeypatch, RelogioAdiantado())
    assert primeira[0] == pytest.approx([0, 1.745, 3.49])
    with pytest.raises(AssertionError, match="liberação"):
        _conferir_ritmo(1.95, *primeira)


def test_issue_421_envio_curto_reprova_mesmo_com_registros_regulares():
    # O segundo pedido saiu antes da hora; o servidor o registrou tarde e viu 2 s.
    with pytest.raises(AssertionError, match="envio"):
        _conferir_ritmo(1.95, [0, 1.745, 4], [0, 1.745, 4], [0, 2, 4])


@pytest.mark.integracao
def test_cache_quente_nao_baixa_pagina_mas_reconfere_o_robots_e_repete_o_resultado(
    tmp_path,
):
    sites = [
        _site("a.example.com"),
        _site("b.example.com", robots=_robots("User-agent: *\nDisallow: /")),
        _site("c.example.com", Pagina(403, "<html>negado</html>")),
    ]
    frio_servidor, frio, _ = _rodar(tmp_path, sites, workers=3)
    quente_servidor, quente, _ = _rodar(tmp_path, sites, workers=3, cache="quente")
    assert (
        len(frio_servidor.requisicoes) == 5
    )  # 3 robots.txt + 2 páginas (b é proibido)
    assert frio["resumo"]["bytes_rede"] > 0
    # A rodada quente lê as páginas do cache, mas busca o robots.txt de novo (reconferência).
    assert sorted(c for _, _, c in quente_servidor.requisicoes) == ["/robots.txt"] * 3
    assert quente["resumo"]["requisicoes"] == 3
    assert quente["resumo"]["bytes_cache"] > 0
    saida = [(s["status"], s["motivo"]) for s in frio["sites"]]
    assert [(s["status"], s["motivo"]) for s in quente["sites"]] == saida


@pytest.mark.integracao
def test_so_loopback_e_chamado_e_o_host_logico_vai_no_cabecalho(tmp_path, monkeypatch):
    destinos = []
    original = socket.socket.connect

    def espiar(self, endereco):
        destinos.append(endereco)
        return original(self, endereco)

    monkeypatch.setattr(socket.socket, "connect", espiar)
    sites = [
        _site("ok.example.com"),
        _site("sai.example.com", Pagina(302, location="http://192.0.2.50/x")),
    ]
    servidor, resultado, por_url = _rodar(tmp_path, sites, workers=2)
    assert destinos, "nenhuma conexão observada: o espião não está medindo nada"
    assert {endereco[0] for endereco in destinos} == {"127.0.0.1"}
    assert {host for _, host, _ in servidor.requisicoes} == {
        "ok.example.com",
        "sai.example.com",
    }
    assert por_url["http://sai.example.com/"]["motivo"] == "redirecionamento_externo"
    registro = [
        json.loads(linha)
        for linha in (tmp_path / "saida-frio" / "conexoes.jsonl")
        .read_text()
        .splitlines()
    ]
    assert registro
    assert all(
        item["permitido"] and item["destino"] == "127.0.0.1" for item in registro
    )
    assert "192.0.2.50" not in json.dumps(registro)
    assert resultado["resumo"]["falhas"] == 0


@pytest.mark.integracao
def test_sites_sinteticos_produzem_o_resultado_esperado(tmp_path):
    sites = sites_sinteticos()
    _, _, por_url = _rodar(tmp_path, sites, workers=8)
    obtido = {
        s.host: (por_url[s.url]["status"], por_url[s.url]["motivo"]) for s in sites
    }
    assert obtido == {s.host: s.esperado for s in sites}


def test_sites_sinteticos_so_usam_dominios_reservados():
    sites = sites_sinteticos()
    assert sites
    assert all(rede.host_reservado(s.host) for s in sites)
    assert len({s.host for s in sites}) == len(sites)
    destinos = {p.location for s in sites for p in s.paginas.values() if p.location}
    assert all(rede.host_reservado(rede.host_da_url(d)) for d in destinos)


# ------------------------------------------------------------------ CLI real: recusas antes de qualquer efeito
def _cli(tmp_path, *args):
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(RAIZ / "experiments")}
    return subprocess.run(  # noqa: S603 — interpretador do próprio teste, argumentos fixos, sem shell.
        [sys.executable, "-m", "scrapers", *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.fixture
def amostra_ok(tmp_path):
    caminho = tmp_path / "entrada" / "amostra.csv"
    caminho.parent.mkdir()
    caminho.write_text(CABECALHO + _linha(), encoding="utf-8")
    return caminho


@pytest.fixture
def sentinela():
    """Porta em 127.0.0.1 que registra qualquer conexão: as recusas não podem tocá-la."""
    servidor = socket.socket()
    servidor.bind(("127.0.0.1", 0))
    servidor.listen()
    servidor.settimeout(0.5)
    yield servidor
    servidor.close()


def _conexao_recebida(sentinela):
    try:
        sentinela.accept()
    except TimeoutError:
        return False
    return True


RECUSADO = "valor-recusado-xyz"  # não pode aparecer no diagnóstico (L-036).
CASOS_CLI = [
    ({"workers": "0"}, "--workers: inteiros distintos entre 1 e 16"),
    ({"workers": "1,1"}, "--workers: inteiros distintos"),
    ({"workers": "17"}, "--workers: inteiros distintos"),
    ({"workers": "a,b"}, "lista de inteiros"),
    ({"workers": ""}, "lista de inteiros"),
    ({"saida_no_repositorio": True}, "--saida precisa ficar fora do repositório"),
    ({"amostra_no_repositorio": True}, "--amostra precisa ficar fora do repositório"),
    ({"gabarito_no_repositorio": True}, "--gabarito precisa ficar fora do repositório"),
    ({"saida_nao_vazia": True}, "--saida já existe e não está vazia"),
    (
        {"sem_modo": True},
        "exatamente um entre --loopback-porta e --permitir-rede-externa",
    ),
    (
        {"dois_modos": True},
        "exatamente um entre --loopback-porta e --permitir-rede-externa",
    ),
    ({"porta": "70000"}, "--loopback-porta fora de 1..65535"),
    (
        {"amostra_texto": CABECALHO + _linha("gastronomia")},
        "linha 2: perfil inválido",
    ),
    (
        {"amostra_texto": CABECALHO + _linha(url="http://loja-sintetica.local/")},
        "só domínios reservados",
    ),
    (
        {"amostra_texto": CABECALHO + _linha(url="http://192.0.2.10/")},
        "nome de domínio, não IP",
    ),
    ({"amostra_texto": CABECALHO}, "sem candidatos"),
    # URL com autoridade malformada: recusa de entrada (exit 2, linha), nunca traceback, e sem eco.
    (
        {"amostra_texto": CABECALHO + _linha(url="http://[::1")},
        "linha 2: URL malformada",
    ),
    (
        {"amostra_texto": CABECALHO + _linha(url=f"http://[{RECUSADO}/x")},
        "linha 2: URL malformada",
    ),
    (
        {"amostra_texto": CABECALHO + _linha(url=f"http://[{RECUSADO}]/")},
        "linha 2: URL malformada",
    ),
    (
        {"amostra_texto": CABECALHO + _linha(termos=f"http://[{RECUSADO}/t")},
        "linha 2: URL malformada",
    ),
    (
        {"amostra_texto": CABECALHO + _linha("ecommerce") + _linha(url="http://[::1")},
        "linha 3: URL malformada",
    ),
    (
        {"amostra_texto": "perfil,url\nsaas,http://a.example.com/\n"},
        "cabeçalho 'perfil,url,termos_url,papel'",
    ),
    (
        {"amostra_texto": CABECALHO + _linha(papel="suplente")},
        "linha 2: papel inválido 'suplente'",
    ),
    (
        {"amostra_texto": CABECALHO + "saas,http://a.example.com/\n"},
        "esperadas 4 colunas",
    ),
    (
        {"amostra_texto": CABECALHO + _linha(papel="reserva")},
        "perfil 'saas' só tem reservas",
    ),
    ({"meta": "0"}, "--meta fora de 1..1000"),
    ({"meta": "1001"}, "--meta fora de 1..1000"),
    ({"meta": "vinte"}, "--meta precisa ser um inteiro"),
    ({"padroes_texto": "# só comentário\n"}, "arquivo de padrões sem nenhum padrão"),
    ({"padroes_texto": "ab\n"}, "padrão com menos de 3"),
    ({"padroes_texto": "[outra]\nabc\n"}, "seção desconhecida no arquivo de padrões"),
    ({"padroes_texto": "[mencao]\n"}, "seção [mencao] sem nenhum padrão"),
    (
        {"padroes_texto": "[mencao]\nabc\n[mencao]\nxyz\n"},
        "seção [mencao] repetida",
    ),
    ({"padroes_ausente": True}, "arquivo de padrões não encontrado"),
    (
        {"padroes_no_repositorio": True},
        "--padroes-termos precisa ficar fora do repositório",
    ),
    ({"amostra_ausente": True}, "amostra não encontrada"),
    ({"gabarito_texto": "{}"}, "gabarito sem entrada para 1 URL"),
]


def _preparar_arquivos(ajustes, tmp_path, amostra_ok):
    """Cria só o que o caso pede e devolve (amostra, gabarito, saida)."""
    saida = tmp_path / "saida"
    gabarito = tmp_path / "entrada" / "gabarito.json"
    if "amostra_texto" in ajustes:
        amostra_ok.write_text(ajustes["amostra_texto"], encoding="utf-8")
    if "gabarito_texto" in ajustes:
        gabarito.write_text(ajustes["gabarito_texto"], encoding="utf-8")
    if ajustes.get("saida_nao_vazia"):
        saida.mkdir()
        (saida / "anterior.txt").write_bytes(b"nao apagar")
    amostra = amostra_ok
    if ajustes.get("amostra_no_repositorio"):
        amostra = RAIZ / "experiments" / "scrapers" / "README.md"
    if ajustes.get("amostra_ausente"):
        amostra = tmp_path / "nao-existe.csv"
    return amostra, gabarito, saida


def _argumentos_dos_padroes(ajustes, tmp_path):
    if "padroes_texto" in ajustes:
        caminho = tmp_path / "entrada" / "padroes.txt"
        caminho.write_text(ajustes["padroes_texto"], encoding="utf-8")
        return ["--padroes-termos", str(caminho)]
    if ajustes.get("padroes_ausente"):
        return ["--padroes-termos", str(tmp_path / "nao-existe.txt")]
    if ajustes.get("padroes_no_repositorio"):
        return ["--padroes-termos", str(RAIZ / "pyproject.toml")]
    return []


EM_REPOSITORIO = RAIZ / "experiments" / "scrapers" / "saida-recusada"


def _montar_argumentos(ajustes, amostra, gabarito, saida, porta, tmp_path):
    destino = EM_REPOSITORIO if ajustes.get("saida_no_repositorio") else saida
    args = ["rodar", "--amostra", str(amostra), "--saida", str(destino)]
    args += ["--workers", ajustes.get("workers", "1,2,4")]
    if "meta" in ajustes:
        args += ["--meta", ajustes["meta"]]
    args += _argumentos_dos_padroes(ajustes, tmp_path)
    if "gabarito_texto" in ajustes:
        args += ["--gabarito", str(gabarito)]
    if ajustes.get("gabarito_no_repositorio"):
        args += ["--gabarito", str(RAIZ / "pyproject.toml")]
    if not ajustes.get("sem_modo"):
        args += ["--loopback-porta", ajustes.get("porta") or str(porta)]
    if ajustes.get("dois_modos"):
        args += ["--permitir-rede-externa"]
    return args


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("ajustes", "motivo"), CASOS_CLI, ids=[str(sorted(c[0])) for c in CASOS_CLI]
)
def test_cli_recusa_entrada_invalida_com_o_motivo_e_sem_efeito(
    tmp_path, amostra_ok, sentinela, ajustes, motivo
):
    amostra, gabarito, saida = _preparar_arquivos(ajustes, tmp_path, amostra_ok)
    args = _montar_argumentos(
        ajustes, amostra, gabarito, saida, sentinela.getsockname()[1], tmp_path
    )

    processo = _cli(tmp_path, *args)

    assert processo.returncode == 2, processo.stderr
    assert motivo in processo.stderr
    assert "Traceback" not in processo.stderr
    assert RECUSADO not in processo.stderr
    assert processo.stdout == ""
    assert not _conexao_recebida(sentinela)
    assert not EM_REPOSITORIO.exists()
    if ajustes.get("saida_nao_vazia"):
        assert [p.name for p in saida.iterdir()] == ["anterior.txt"]
        assert (saida / "anterior.txt").read_bytes() == b"nao apagar"
    else:
        assert not saida.exists()


@pytest.mark.integracao
@pytest.mark.parametrize(
    ("args", "motivo"),
    [
        ([], "required"),
        (["rodar", "--saida", "x"], "--amostra"),
        (["sintetico"], "--saida"),
        (["inexistente"], "invalid choice"),
    ],
)
def test_cli_uso_incorreto_sai_com_2_e_diz_o_que_falta(tmp_path, args, motivo):
    processo = _cli(tmp_path, *args)
    assert processo.returncode == 2
    assert motivo in processo.stderr


def test_cli_sem_o_extra_experimentos_falha_antes_de_gravar(
    tmp_path, amostra_ok, monkeypatch, capsys
):
    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda nome: None)
    with pytest.raises(EntradaInvalida, match="uv sync --frozen --extra experimentos"):
        cli._conferir_extras()
    saida = tmp_path / "s"
    argumentos = [
        "rodar",
        "--amostra",
        str(amostra_ok),
        "--saida",
        str(saida),
        "--loopback-porta",
        "9",
    ]
    assert cli.main(argumentos) == 2
    assert "dependências ausentes (extruct, lxml)" in capsys.readouterr().err
    assert not saida.exists()
