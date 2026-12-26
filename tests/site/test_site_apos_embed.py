"""Regressões da limpeza comum ao texto e à extração do site (#362)."""

import lxml.html
import pytest

from raio_x.site import extracao
from raio_x.site.texto import ler_pagina
from raio_x.verificacao_evidencia import _textos_pagina, trecho_na_pagina

URL = "https://example.com/"
CNPJ = "CNPJ 90.000.001/0001-29"
TELEFONE = "Telefone (21) 3333-4444"
EMBED = '<embed src="/a.pdf">'


def _pagina(marca: str) -> str:
    return (
        f"<html><body><h1>Loja</h1>{marca}<p>{CNPJ}</p><p>{TELEFONE}</p></body></html>"
    )


@pytest.fixture(
    params=[
        pytest.param("", id="controle"),
        pytest.param(EMBED, id="aberto"),
        pytest.param('<embed src="/a.pdf"/>', id="autofechado"),
        pytest.param(f"{EMBED}</embed>", id="fechado"),
        pytest.param(f"<div>{EMBED}</div>", id="div"),
        pytest.param(EMBED * 2, id="seguidos"),
        pytest.param("<embed>", id="sem-src"),
        pytest.param('<EMBED SRC="" title="oculto@example.com">', id="src-vazio"),
    ]
)
def html(request):
    return _pagina(request.param)


def test_issue_362_texto_apos_embed(html):
    pagina = ler_pagina(URL, html)
    assert pagina.markdown == f"# Loja\n\n{CNPJ}\n\n{TELEFONE}"
    assert pagina.links == ()


def _conferir_extracao(html: str) -> None:
    dados = extracao.extrair(URL, html)
    assert [c.valor for c in dados.cnpjs] == ["90000001000129"]
    assert [c.valor for c in dados.telefones] == ["552133334444"]
    assert dados.emails == ()


def test_issue_362_extracao_apos_embed(html):
    _conferir_extracao(html)


def test_issue_362_remove_marca_e_atributos_sem_perder_o_texto():
    arvore = lxml.html.document_fromstring('<p>A<embed href="/b" src="/a.pdf">B</p>')
    extracao.limpar_arvore(arvore)
    assert lxml.html.tostring(arvore.find(".//p"), encoding="unicode") == "<p>AB</p>"


@pytest.mark.parametrize(
    "marca", [EMBED, "<embed>", '<embed src="mailto:oculto@example.com">']
)
def test_issue_362_embed_no_paragrafo(marca):
    html = f"<p>Antes {marca}{CNPJ}</p><p>{TELEFONE}</p>"
    pagina = ler_pagina(URL, html)
    assert pagina.markdown == f"Antes {CNPJ}\n\n{TELEFONE}"
    _conferir_extracao(html)


@pytest.mark.parametrize(
    "tag", ["svg", "math", "template", "noscript", "object", "applet"]
)
def test_issue_362_descarta_elemento_inteiro(tag):
    html = _pagina(f"<{tag}>interno@example.com {EMBED}oculto@example.com</{tag}>")
    assert ler_pagina(URL, html).markdown == f"# Loja\n\n{CNPJ}\n\n{TELEFONE}"
    _conferir_extracao(html)


@pytest.mark.parametrize("tag", ["source", "track", "input", "img", "wbr", "param"])
def test_issue_362_preserva_texto_apos_elemento_vazio(tag):
    html = _pagina(f"<{tag}>")
    assert ler_pagina(URL, html).markdown == f"# Loja\n\n{CNPJ}\n\n{TELEFONE}"
    _conferir_extracao(html)


def test_issue_362_trecho_apos_embed_encontrado_na_pagina():
    html = _pagina(EMBED)
    pagina = ler_pagina(URL, html)
    (campo,) = extracao.extrair(URL, html).cnpjs
    assert campo.origem.trecho == CNPJ
    assert campo.origem.recorte == "90.000.001/0001-29"
    assert trecho_na_pagina(campo.origem.trecho, _textos_pagina(pagina.markdown))
