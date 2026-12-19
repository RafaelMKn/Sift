"""Recusa HTTP, termos sem texto e login em 200 no `Coletor` (experiments/scrapers/coleta.py).

Sem rede e sem socket: o transporte é um `httpx.MockTransport`, que responde na memória e deixa
cada teste controlar o corpo (que falha no meio, passa do limite ou vem vazio). Cada teste conta
as requisições recebidas e as chamadas do extrator.
"""

import httpx
import pytest
from scrapers.amostra import Candidato
from scrapers.cache import Cache
from scrapers.coleta import MAX_CORPO, Coletor, Conector, Falha, _destino
from scrapers.limite import LimitadorPorDominio

HTML = "text/html; charset=utf-8"
LIVRE = "<html><body><h1>Termos de uso</h1><p>Use o site à vontade.</p></body></html>"


class CorpoQueFalha(httpx.SyncByteStream):
    def __iter__(self):
        yield b"<html>"
        raise httpx.ReadError("conexão derrubada no meio do corpo")


class CorpoAcimaDoLimite(httpx.SyncByteStream):
    def __iter__(self):
        for _ in range(3):
            yield b"x" * (MAX_CORPO // 2 + 1)


class Site:
    """`rotas`: caminho -> `httpx.Response` (ou função que a cria). O resto é 404."""

    def __init__(self, rotas):
        self.rotas, self.pedidos, self.extracoes = rotas, [], 0

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        caminho = pedido.url.raw_path.decode()
        self.pedidos.append(caminho)
        rota = self.rotas.get(caminho)
        if rota is None:
            return httpx.Response(404, content=b"ausente")
        return rota() if callable(rota) else rota

    def extrator(self, corpo, tipo, url):
        self.extracoes += 1
        return {"nome": ["x"]}


def _resposta(status=200, corpo=LIVRE, tipo=HTML, **cabecalhos):
    return httpx.Response(
        status, headers={"Content-Type": tipo, **cabecalhos}, content=corpo.encode()
    )


def _coletar_duas_vezes(tmp_path, site, url, termos_url=None):
    """Duas rodadas com o mesmo cache em disco (frio e quente), como no benchmark."""
    resultados = []
    for _ in range(2):
        with Coletor(
            Conector(None),
            Cache(tmp_path / "cache"),
            LimitadorPorDominio(dormir=lambda _: None),
            site.extrator,
        ) as coletor:
            coletor.cliente.close()
            coletor.cliente = httpx.Client(
                transport=httpx.MockTransport(site), follow_redirects=False
            )
            resultados.append(
                coletor.coletar(Candidato("outro", url, termos_url), None)
            )
    return resultados


URL = "http://loja.example.com/"


# ------------------------------------------------------------------ achado 3: status antes do corpo
RECUSAS = [
    (401, "exige_login", "http_401"),
    (403, "bloqueio", "http_403"),
    (407, "bloqueio", "http_407"),
    (429, "bloqueio", "http_429"),
    (451, "bloqueio", "http_451"),
]
CORPOS = {
    "leitura_falha": lambda status: httpx.Response(
        status, headers={"Content-Type": HTML}, stream=CorpoQueFalha()
    ),
    "acima_do_limite": lambda status: httpx.Response(
        status, headers={"Content-Type": HTML}, stream=CorpoAcimaDoLimite()
    ),
    "corpo_comum": lambda status: _resposta(status, "<html>negado</html>"),
}


@pytest.mark.parametrize("corpo", CORPOS)
@pytest.mark.parametrize(("status", "motivo", "detalhe"), RECUSAS)
def test_status_de_recusa_decide_mesmo_com_corpo_que_falha_ou_passa_do_limite(
    tmp_path, status, motivo, detalhe, corpo
):
    site = Site({"/": lambda: CORPOS[corpo](status)})
    frio, quente = _coletar_duas_vezes(tmp_path, site, URL)
    for resultado in (frio, quente):
        assert (resultado.status, resultado.motivo, resultado.detalhe) == (
            "nao_testavel",
            motivo,
            detalhe,
        )
        assert resultado.http_status == status
    # A decisão ficou no cache: a rodada quente não pede a página de novo (o robots.txt é sempre
    # buscado de novo) e a extração nunca roda.
    assert site.pedidos.count("/") == 1
    assert site.pedidos.count("/robots.txt") == 2
    assert site.extracoes == 0


def test_401_com_marcador_de_desafio_continua_exige_login(tmp_path):
    site = Site(
        {"/": _resposta(401, "<html><div class='g-recaptcha'>captcha</div></html>")}
    )
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.motivo, resultado.detalhe) == ("exige_login", "http_401")


@pytest.mark.parametrize("status", [403, 429, 451])
def test_status_de_bloqueio_com_marcador_de_desafio_segue_bloqueio(tmp_path, status):
    site = Site({"/": _resposta(status, "<html>Just a moment...</html>")})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.motivo, resultado.detalhe) == ("bloqueio", "desafio")


def test_corpo_que_falha_num_status_que_nao_e_de_recusa_continua_falha_tecnica(
    tmp_path,
):
    site = Site({"/": lambda: CORPOS["leitura_falha"](200)})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.status, resultado.motivo) == ("falha", "erro_de_rede_ReadError")
    assert site.extracoes == 0


def test_robots_com_status_de_recusa_e_corpo_que_falha_segue_o_status(tmp_path):
    site = Site({"/robots.txt": lambda: CORPOS["leitura_falha"](401), "/": _resposta()})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.motivo, resultado.detalhe) == ("exige_login", "robots_http_401")
    assert "/" not in site.pedidos


# ------------------------------------------------------------------ achado 4: termos sem texto
SEM_TEXTO = {
    "204": httpx.Response(204),
    "200_vazio": _resposta(200, ""),
    "200_so_espacos": _resposta(200, " \n\t "),
    "200_so_marcacao": _resposta(200, "<html><body><script>x()</script></body></html>"),
    "200_texto_puro_vazio": _resposta(200, "  ", "text/plain"),
}


@pytest.mark.parametrize("nome", SEM_TEXTO)
def test_termos_de_sucesso_sem_texto_sao_bloqueados_e_a_coleta_para(tmp_path, nome):
    site = Site({"/termos": SEM_TEXTO[nome], "/": _resposta()})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL, URL + "termos")
    assert (resultado.status, resultado.motivo) == ("nao_testavel", "termos_bloqueados")
    assert resultado.detalhe == "termos_sem_texto"
    assert resultado.termos == "bloqueados"
    assert "/" not in site.pedidos  # a página nem é pedida.
    assert site.extracoes == 0


@pytest.mark.parametrize("status", [404, 410])
def test_termos_ausentes_continuam_nao_localizados_e_a_coleta_segue(tmp_path, status):
    site = Site({"/termos": _resposta(status, ""), "/": _resposta()})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL, URL + "termos")
    assert (resultado.status, resultado.termos) == ("coletado", "nao_localizados")
    assert site.extracoes == 2  # uma por rodada (fria e quente).


def test_sem_url_de_termos_a_coleta_segue_como_nao_localizados(tmp_path):
    site = Site({"/": _resposta()})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.status, resultado.termos) == ("coletado", "nao_localizados")


def test_termos_com_texto_legivel_sem_mencao_ficam_verificados(tmp_path):
    site = Site({"/termos": _resposta(), "/": _resposta()})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL, URL + "termos")
    assert (resultado.status, resultado.termos) == ("coletado", "verificados")
    assert site.extracoes == 2


# ------------------------------------------------------------------ achado 7: login em 200 não extrai
SENHA = "<html><form><input name=u><input TYPE='Password' name=s></form></html>"


@pytest.mark.parametrize(
    ("url", "pagina", "detalhe"),
    [
        (URL, SENHA, "formulario_senha"),
        (URL + "area/login", "<html><p>Entrar</p></html>", "url_final_login"),
        (URL + "entrar?next=/x", "<html><p>Entrar</p></html>", "url_final_login"),
    ],
)
def test_login_com_200_encerra_antes_da_extracao(tmp_path, url, pagina, detalhe):
    caminho = "/" + url.split("/", 3)[3] if url != URL else "/"
    site = Site({caminho: _resposta(200, pagina)})
    frio, quente = _coletar_duas_vezes(tmp_path, site, url)
    for resultado in (frio, quente):
        assert (resultado.status, resultado.motivo, resultado.detalhe) == (
            "nao_testavel",
            "exige_login",
            detalhe,
        )
    assert site.extracoes == 0
    assert (
        site.pedidos.count(caminho) == 1
    )  # sem nova tentativa (a 2ª rodada vem do cache).


# ------------------------------------------------------------------ achado 7 (rodada 3): login vale em qualquer tipo
CAPTCHA = "<div class='g-recaptcha'>captcha</div>"


def _sem_tipo(corpo="Entrar"):
    return httpx.Response(200, content=corpo.encode())


TIPOS_DECLARADOS = {
    "sem_tipo": lambda corpo: _sem_tipo(corpo),
    "json": lambda corpo: _resposta(200, corpo, "application/json"),
    "texto_puro": lambda corpo: _resposta(200, corpo, "text/plain"),
}


@pytest.mark.parametrize("tipo", TIPOS_DECLARADOS)
@pytest.mark.parametrize("caminho", ["/login", "/area/login", "/entrar?next=/x"])
def test_url_final_de_login_com_200_vale_em_qualquer_tipo_declarado(
    tmp_path, tipo, caminho
):
    site = Site({caminho: TIPOS_DECLARADOS[tipo]("Entrar")})
    frio, quente = _coletar_duas_vezes(
        tmp_path, site, "http://loja.example.com" + caminho
    )
    for resultado in (frio, quente):
        assert (resultado.status, resultado.motivo, resultado.detalhe) == (
            "nao_testavel",
            "exige_login",
            "url_final_login",
        )
    assert site.extracoes == 0
    assert site.pedidos.count(caminho) == 1


def test_redirecionamento_para_login_continua_exige_login_sem_tipo(tmp_path):
    site = Site(
        {"/": _resposta(302, "", Location="/login"), "/login": _sem_tipo("Entrar")}
    )
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.motivo, resultado.detalhe) == (
        "exige_login",
        "redirecionamento_login",
    )
    assert site.extracoes == 0


@pytest.mark.parametrize(
    ("caminho", "pagina"),
    [("/login", "<html>Entrar</html>"), ("/conta", SENHA)],
)
def test_login_com_marcador_de_desafio_segue_exige_login_e_nao_bloqueio(
    tmp_path, caminho, pagina
):
    corpo = pagina.replace("</html>", CAPTCHA + "</html>")
    site = Site({caminho: _resposta(200, corpo)})
    (resultado, _) = _coletar_duas_vezes(
        tmp_path, site, "http://loja.example.com" + caminho
    )
    assert (resultado.status, resultado.motivo) == ("nao_testavel", "exige_login")
    assert resultado.detalhe in {"url_final_login", "formulario_senha"}
    assert site.extracoes == 0


def test_pagina_de_desafio_sem_sinal_de_login_continua_bloqueio(tmp_path):
    site = Site({"/": _resposta(200, "<html>" + CAPTCHA + "</html>")})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.motivo, resultado.detalhe) == ("bloqueio", "desafio")


def test_json_fora_de_login_continua_falha_de_conteudo(tmp_path):
    site = Site({"/": _resposta(200, "{}", "application/json")})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.status, resultado.motivo) == ("falha", "conteudo_nao_html")


# ------------------------------------------------------------------ achado 7 (rodada 4): só o tipo de mídia conta
TIPOS_NAO_HTML_COM_PARAMETRO = [
    'text/plain; name="manual.html"',
    "text/plain; charset=utf-8; filename=manual.html",
    'application/json; profile="https://exemplo.example/html"',
    "application/octet-stream;name=login.html",
]
TIPOS_HTML = [
    "TEXT/HTML; charset=utf-8",
    "text/html",
    " text/html ;charset=utf-8",
    "application/xhtml+xml",
    "Application/XHTML+XML; charset=utf-8",
]


@pytest.mark.parametrize("tipo", TIPOS_NAO_HTML_COM_PARAMETRO)
def test_parametro_que_cita_html_nao_habilita_o_sinal_de_senha(tmp_path, tipo):
    site = Site({"/": _resposta(200, SENHA, tipo)})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.status, resultado.motivo) == ("falha", "conteudo_nao_html")
    assert resultado.detalhe is None
    assert site.extracoes == 0


@pytest.mark.parametrize("tipo", TIPOS_NAO_HTML_COM_PARAMETRO)
def test_parametro_que_cita_html_nao_tira_a_url_final_de_login(tmp_path, tipo):
    site = Site({"/login": _resposta(200, SENHA, tipo)})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL + "login")
    assert (resultado.motivo, resultado.detalhe) == ("exige_login", "url_final_login")


@pytest.mark.parametrize("tipo", TIPOS_HTML)
def test_tipo_html_em_qualquer_caixa_ou_xhtml_habilita_o_sinal_de_senha(tmp_path, tipo):
    site = Site({"/": _resposta(200, SENHA, tipo)})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert (resultado.status, resultado.motivo, resultado.detalhe) == (
        "nao_testavel",
        "exige_login",
        "formulario_senha",
    )
    assert site.extracoes == 0


@pytest.mark.parametrize("tipo", TIPOS_HTML)
def test_pagina_publica_em_tipo_html_continua_sendo_extraida(tmp_path, tipo):
    site = Site({"/": _resposta(200, "<html><body>Catálogo</body></html>", tipo)})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert resultado.status == "coletado"


def test_pagina_publica_continua_sendo_extraida(tmp_path):
    site = Site({"/": _resposta(200, "<html><body>Catálogo aberto</body></html>")})
    (resultado, _) = _coletar_duas_vezes(tmp_path, site, URL)
    assert resultado.status == "coletado"
    assert site.extracoes == 2


# ------------------------------------------------------------------ Location malformado não derruba a rodada
LOCATIONS_MALFORMADOS = ["http://[::1", "http://[::1]:porta/", "//[x/"]


@pytest.mark.parametrize("location", LOCATIONS_MALFORMADOS)
def test_destino_de_redirecionamento_malformado_e_falha_tecnica(location):
    with pytest.raises(Falha) as erro:
        _destino("http://loja.example.com/", location)
    assert erro.value.motivo == "redirecionamento_invalido"


@pytest.mark.parametrize("location", LOCATIONS_MALFORMADOS)
def test_location_malformado_encerra_o_site_sem_excecao(tmp_path, location):
    paginas = Site({"/": _resposta(302, "", Location=location)})
    (resultado, _) = _coletar_duas_vezes(tmp_path, paginas, URL)
    assert resultado.status == "falha"
    robots = Site({"/robots.txt": _resposta(301, "", Location=location)})
    (resultado, _) = _coletar_duas_vezes(tmp_path, robots, URL)
    assert resultado.motivo == "robots_proibe"
    termos = Site({"/termos": _resposta(302, "", Location=location), "/": _resposta()})
    (resultado, _) = _coletar_duas_vezes(tmp_path, termos, URL, URL + "termos")
    assert resultado.motivo == "termos_bloqueados"
    for site in (paginas, robots, termos):
        assert site.extracoes == 0
