"""Cada página lida leva o próprio estado e a própria origem (#171, rodada 2).

Marca de renderização por página (a #172 usa) e evidência consumida pela análise com o texto
só da página que ela indica como fonte.
"""

from site_conector import ambiente, site_completo
from transporte_falso import pagina

from raio_x.coleta import coletar_linha

MARCA = "renderizacao_necessaria"
SPA = (
    b"<!doctype html><html><head><title>Contato</title></head><body>"
    b'<div id="root"></div><script src="/static/contato.js"></script></body></html>'
)


def item(url: str) -> dict[str, object]:
    return {
        "id": 1,
        "url_bruta": url,
        "url_limpa": url,
        "decisao": "APROVADA",
        "motivos": "",
        "tipo": "site",
    }


def com_contato_em_js() -> dict:
    return {
        **site_completo("https://example.com.br"),
        "https://example.com.br/contato": pagina(SPA),
    }


def test_pagina_prioritaria_dependente_de_js_leva_a_propria_marca():
    base = "https://example.com.br"
    resposta = ambiente(com_contato_em_js()).buscador()(f"{base}/")

    por_url = {p["url"]: p for p in resposta["paginas"]}
    assert resposta["renderizacao_necessaria"] is False  # a inicial é estática.
    assert por_url[f"{base}/contato"]["renderizacao_necessaria"] is True
    assert por_url[f"{base}/contato"]["erro"].startswith(MARCA)
    assert all(
        por_url[f"{base}/{c}"]["renderizacao_necessaria"] is False
        for c in ("sobre", "servicos", "agendamento")
    )
    assert por_url[f"{base}/"]["renderizacao_necessaria"] is False


def test_a_marca_da_secundaria_nao_baixa_o_script_nem_chama_navegador():
    base = "https://example.com.br"
    amb = ambiente(com_contato_em_js())
    amb.buscador()(f"{base}/")
    assert f"{base}/static/contato.js" not in amb.servidor.urls()


def test_a_evidencia_da_analise_leva_so_o_texto_da_pagina_indicada_como_fonte():
    base = "https://example.com.br"
    amb = ambiente(site_completo(base))

    registro = coletar_linha(item(f"{base}/"), amb.buscador())

    assert registro["evidencia"]["fonte"] == f"{base}/"
    assert (
        "Fisioterapia" not in registro["evidencia"]["markdown"]
    )  # só existe em /servicos.
    assert "Fonte:" not in registro["evidencia"]["markdown"]


def test_o_trecho_de_outra_pagina_fica_ligado_a_url_dela():
    base = "https://example.com.br"
    resposta = ambiente(site_completo(base)).buscador()(f"{base}/")

    por_url = {p["url"]: p for p in resposta["paginas"]}
    assert "Fisioterapia" in por_url[f"{base}/servicos"]["markdown"]
    assert not any(
        "Fisioterapia" in p["markdown"]
        for u, p in por_url.items()
        if u != f"{base}/servicos"
    )


def test_a_pagina_pedida_diretamente_e_a_fonte_dela_mesma():
    base = "https://example.com.br"
    amb = ambiente(site_completo(base))

    registro = coletar_linha(item(f"{base}/servicos"), amb.buscador())

    assert registro["evidencia"]["fonte"] == f"{base}/servicos"
    assert "Fisioterapia" in registro["evidencia"]["markdown"]
