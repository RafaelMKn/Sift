"""Texto da página em markdown, links e sinais de JavaScript (#171)."""

import pytest

from raio_x.site.texto import TextoInvalido, ler_pagina

URL = "https://example.com/inicio"


def pagina(corpo: str, cabeca: str = "<title>Clínica Teste</title>") -> str:
    return f"<html><head>{cabeca}</head><body>{corpo}</body></html>"


def test_titulos_listas_e_paragrafos_viram_markdown():
    lida = ler_pagina(
        URL,
        pagina(
            "<h1>Quem somos</h1><p>Texto um.</p><h2>Áreas</h2><ul><li>A</li><li>B</li></ul>"
        ),
    )

    assert lida.markdown == "# Quem somos\n\nTexto um.\n\n## Áreas\n\n- A\n- B"
    assert lida.titulo == "Clínica Teste"


def test_titulo_da_pagina_e_prefixado_quando_nao_ha_h1():
    lida = ler_pagina(URL, pagina("<p>Só um parágrafo.</p>"))

    assert lida.markdown.splitlines()[0] == "# Clínica Teste"


def test_links_ficam_no_texto_e_na_lista_com_destino_absoluto():
    corpo = '<p><a href="/sobre">Quem somos</a> e <a href="mailto:a@clinica.example">e-mail</a></p>'
    lida = ler_pagina(URL, pagina(corpo))

    assert "[Quem somos](https://example.com/sobre)" in lida.markdown
    assert "[e-mail](mailto:a@clinica.example)" in lida.markdown
    assert [link.url for link in lida.links][0] == "https://example.com/sobre"


def test_javascript_e_estilo_nao_entram_no_texto():
    corpo = (
        "<p>Visível.</p><script>var segredo = 1;</script><style>p{color:red}</style>"
    )
    lida = ler_pagina(URL, pagina(corpo))

    assert "segredo" not in lida.markdown and "color" not in lida.markdown
    assert "Visível." in lida.markdown


def test_destino_perigoso_nao_vira_link():
    lida = ler_pagina(URL, pagina('<p><a href="javascript:alert(1)">clique</a></p>'))

    assert not lida.links and "javascript:" not in lida.markdown


@pytest.mark.parametrize("url", ["", "   "])
def test_url_invalida(url):
    with pytest.raises(TextoInvalido):
        ler_pagina(url, pagina("<p>x</p>"))


def test_html_vazio_e_invalido():
    with pytest.raises(TextoInvalido):
        ler_pagina(URL, "")


def test_sem_body_ainda_le():
    assert "Olá" in ler_pagina(URL, "<html><title>T</title><p>Olá</p></html>").markdown
