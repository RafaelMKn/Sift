"""HTML hostil não vaza para os campos e entrada inválida é recusada sem eco (#170)."""

from dataclasses import replace

import pytest
from raio_x.site.extracao import LIMITE_HTML, ExtracaoInvalida, extrair

from site_sintetico import (
    URL_HOSTIL,
    com_pedaco,
    ler,
    textos,
    valores,
)

# Par usuário:segredo montado por partes, sem literal com formato de credencial (L-038).
CREDENCIAL = ":".join(["alguem", "x"])

# Cada marca existe só em script, estilo, comentário, atributo de evento ou atributo comum.
MARCAS = [
    "script@example.org",
    "estilo@example.net",
    "comentario@example.net",
    "onload@example.org",
    "onclick@example.org",
    "onerror@example.org",
    "titulo@example.org",
    "alt@example.org",
    "noscript@example.org",
    "template@example.org",
    "svg@example.org",
    "iframe@example.org",
    "data@example.org",
    "95550",
    "90.000.003",
    "90000003000118",
    "5521955500003",
    "5521955500007",
    "JSONLD-IGNORADO",
    "alert(",
    "<script",
    "<img",
    "onerror=",
]


@pytest.fixture(scope="module")
def dados():
    return extrair(URL_HOSTIL, ler("pagina_hostil.html"))


def test_nada_do_que_o_html_hostil_esconde_chega_aos_campos(dados):
    # Desde a #293 a `description` do nó de organização é lida, e sai só em `declarados`.
    assert [(d.propriedade, d.campo.valor) for d in dados.declarados] == [
        ("description", "JSONLD-IGNORADO")
    ]
    todos = " ".join(textos(replace(dados, declarados=())))
    for marca in MARCAS:
        assert marca not in todos, marca


def test_so_o_conteudo_visivel_e_legitimo_fica(dados):
    assert valores(dados.emails) == ["oficial@padaria.example"]
    assert valores(dados.servicos) == ["Encomenda de bolos"]
    assert dados.cnpjs == ()
    assert dados.telefones == ()
    assert dados.whatsapps == ()
    assert dados.links_institucionais == ()
    assert dados.links_agregadores == ()


def test_json_ld_hostil_so_guarda_valor_sem_marcacao(dados):
    por_rotulo = {c.rotulo: c.valor for c in dados.json_ld}
    assert por_rotulo == {"@type": "Bakery", "Bakery.name": "Padaria Exemplo"}


def test_json_ld_ilegivel_nao_derruba_os_outros_blocos():
    html = com_pedaco(
        '<script type="application/ld+json">{ quebrado </script>'
        '<script type="application/ld+json">{"@type": "Service", "name": "Banho"}</script>'
    )
    dados = extrair(URL_HOSTIL, html)
    assert valores(dados.servicos) == ["Banho"]


def test_json_ld_muito_aninhado_e_limitado():
    fundo = '{"@type": "Service", "name": "Fundo"}'
    for _ in range(40):
        fundo = f'{{"@type": "Thing", "x": {fundo}}}'
    html = com_pedaco(
        f'<script type="application/ld+json">{fundo}</script>'
        '<script type="application/ld+json">{"@type": "Service", "name": "Raso"}</script>'
    )
    assert valores(extrair(URL_HOSTIL, html).servicos) == ["Raso"]


def test_html_muito_aninhado_nao_derruba_a_extracao():
    html = com_pedaco("<div>" * 5000 + "<p>oi@padaria.example</p>" + "</div>" * 5000)
    try:
        dados = extrair(URL_HOSTIL, html)
    except ExtracaoInvalida:
        return
    assert valores(dados.emails) in ([], ["oi@padaria.example"])


@pytest.mark.parametrize(
    "href",
    [
        "javascript:alert(1)",
        "data:text/html,<p>x</p>",
        "mailto:alguem@padaria.example",
        "tel:+552133334444",
        "//outro.example/sobre",  # relativo ao protocolo: vira https, mas de outro host
        f"https://{CREDENCIAL}@padaria.example/sobre",
        "https://padaria.example:99999/sobre",
        "#sobre",
        "",
    ],
)
def test_href_que_nao_e_pagina_do_site_nao_vira_link_institucional(href):
    html = com_pedaco(f'<a href="{href}">Sobre</a>')
    assert extrair(URL_HOSTIL, html).links_institucionais == ()


@pytest.mark.parametrize(
    "url",
    [
        "",
        "padaria.example",
        "ftp://padaria.example/",
        "https://",
        f"https://{CREDENCIAL}@padaria.example/",
        "https://padaria.example:99999/",
        "https://padaria.example/ com espaço",
        "https://padaria.example/\n",
        "https://padaria.example/" + "a" * 3000,
        None,
        b"https://padaria.example/",
    ],
)
def test_url_invalida_e_recusada_sem_repetir_o_valor(url):
    with pytest.raises(ExtracaoInvalida) as erro:
        extrair(url, "<p>oi</p>")
    assert "padaria" not in str(erro.value)
    assert CREDENCIAL not in str(erro.value)


@pytest.mark.parametrize(
    "html",
    ["", "   \n\t", None, b"<p>oi</p>", 123, "a" * (LIMITE_HTML + 1)],
)
def test_html_invalido_e_recusado(html):
    with pytest.raises(ExtracaoInvalida):
        extrair(URL_HOSTIL, html)


def test_a_url_devolvida_nao_leva_fragmento():
    dados = extrair("https://padaria.example/pagina#topo", "<p>oi</p>")
    assert dados.url == "https://padaria.example/pagina"


@pytest.mark.parametrize(
    "corpo",
    [
        '<object data="x">objeto@padaria.example</object>',
        '<embed src="x" title="embed@padaria.example">',
        '<form action="x"><input value="form@padaria.example"></form>',
        "<math><mi>math@padaria.example</mi></math>",
        '<meta name="x" content="meta@padaria.example">',
        '<link rel="x" href="https://padaria.example/sobre">',
        "<?php echo 'php@padaria.example'; ?>",
        '<p style="x:y" title="titulo@padaria.example" data-x="data@padaria.example">oi</p>',
    ],
)
def test_elemento_ou_atributo_removido_nao_vaza(corpo):
    dados = extrair(URL_HOSTIL, com_pedaco(corpo))
    assert dados.emails == ()
    assert dados.links_institucionais == ()
