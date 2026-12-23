"""Link e `Location` malformados não derrubam a leitura (#274). Só dados sintéticos, sem rede."""

import pytest
from transporte_falso import montar, pagina, redirect

from raio_x.site.extracao import extrair
from raio_x.site.texto import ler_pagina
from raio_x.site.transporte import Motivo

BASE = "https://loja.example/"
# Colchete sem fechamento (absoluto e relativo ao esquema) e netloc que muda sob NFKC.
LINKS_RUINS = ("https://[::1/x", "//[x/y", "http://a\u2100b.example/")


def _pagina(miolo: str) -> str:
    return (
        "<html><head><title>Loja Sintética</title></head><body>"
        '<p>Antes.</p><a href="/sobre">Sobre</a>'
        f"{miolo}"
        '<a href="/contato">Contato</a><p>Depois.</p></body></html>'
    )


@pytest.mark.parametrize("ruim", LINKS_RUINS)
@pytest.mark.parametrize("posicao", ["antes", "meio", "depois"])
def test_issue_274_link_malformado_nao_muda_o_resto_da_pagina(ruim, posicao):
    """A referência é a mesma página com a âncora sem `href`: o rótulo fica como texto."""

    def montar_html(ancora: str) -> str:
        html = _pagina(ancora if posicao == "meio" else "")
        if posicao == "antes":
            return html.replace("<p>Antes.</p>", f"{ancora}<p>Antes.</p>")
        if posicao == "depois":
            return html.replace("<p>Depois.</p>", f"<p>Depois.</p>{ancora}")
        return html

    com = montar_html(f'<a href="{ruim}">Rotulo</a>')
    sem = montar_html("<a>Rotulo</a>")

    lida, referencia = ler_pagina(BASE, com), ler_pagina(BASE, sem)

    assert lida.markdown == referencia.markdown
    assert lida.links == referencia.links
    assert [link.url for link in lida.links] == [f"{BASE}sobre", f"{BASE}contato"]
    assert extrair(BASE, com).links_institucionais == (
        extrair(BASE, sem).links_institucionais
    )


# Cada um falha num ponto diferente: no nosso `urljoin`, no `httpx` como `RemoteProtocolError`,
# como `InvalidURL` e como `IDNAError` (`UnicodeError`).
LOCATIONS_RUINS = (
    "//[x/y",
    "https://[::1/x",
    "http://a\u2100b.example/",
    "mailto:[",
    "https://xn--/",
)


@pytest.mark.parametrize("location", LOCATIONS_RUINS)
def test_issue_274_location_malformado_e_falha_sem_seguir_o_destino(location):
    m = montar({BASE: redirect(location.encode())})

    buscada = m.transporte.buscar(BASE)

    assert buscada.motivo in (Motivo.REDIRECT_INVALIDO, Motivo.ERRO_DE_REDE)
    assert buscada.corpo == b""
    assert m.servidor.urls() == [f"{BASE}robots.txt", BASE]


@pytest.mark.parametrize("location", LOCATIONS_RUINS)
def test_issue_274_location_malformado_no_robots_nao_libera_a_pagina(location):
    m = montar({f"{BASE}robots.txt": redirect(location.encode()), BASE: pagina()})

    buscada = m.transporte.buscar(BASE)

    assert buscada.motivo is not None
    assert m.servidor.urls() == [f"{BASE}robots.txt"]


@pytest.mark.parametrize(
    "href",
    [
        "ftp://arquivos.example/x",
        "ws://canal.example/x",
        "file://servidor.example/etc/x",
        "gopher://antigo.example/x",
    ],
)
def test_issue_278_link_de_outro_esquema_nao_vira_link(href):
    lida = ler_pagina(BASE, f'<p><a href="{href}">Rotulo</a></p>')

    assert not lida.links and href not in lida.markdown
    assert "Rotulo" in lida.markdown


@pytest.mark.parametrize("esquema", ["http", "https"])
def test_issue_278_link_http_e_https_continua_valendo(esquema):
    href = f"{esquema}://outra.example/x"

    lida = ler_pagina(BASE, f'<p><a href="{href}">Rotulo</a></p>')

    assert [link.url for link in lida.links] == [href]
