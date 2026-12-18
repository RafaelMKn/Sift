"""Conversão do resultado do Crawl4AI no formato que a coleta usa.

Caso real (rodada de 05/12/2026): marcaroupa-exemplo.com.br -> www.marcaroupa-exemplo.com.br. O Crawl4AI
devolve status_code=301 (primeira resposta) e redirected_status_code=200 (página final).
A coleta precisa olhar o status final, senão 25 de 100 lojas viram inconclusivas.
"""

from types import SimpleNamespace

from raio_x.coleta import resposta_crawl4ai

TEXTO = "Camiseta básica R$ 59,90. Frete grátis acima de R$ 199. " * 20


def resultado(
    status_code,
    redirected_url=None,
    redirected_status_code=None,
    texto=TEXTO,
    success=True,
):
    return SimpleNamespace(
        status_code=status_code,
        redirected_url=redirected_url,
        redirected_status_code=redirected_status_code,
        markdown=SimpleNamespace(fit_markdown=texto, raw_markdown=texto),
        success=success,
        error_message="",
    )


def test_redirecionamento_301_usa_o_status_final_da_pagina():
    r = resposta_crawl4ai(
        resultado(301, "https://www.marcaroupa-exemplo.com.br/", 200),
        "https://marcaroupa-exemplo.com.br/",
    )
    assert r["status"] == 200
    assert r["url_final"] == "https://www.marcaroupa-exemplo.com.br/"
    assert r["evidencia_loja"] is True


def test_redirecionamento_guarda_o_status_inicial_para_rastreio():
    r = resposta_crawl4ai(
        resultado(302, "https://site.lojatech-exemplo.com.br/", 200),
        "https://www.lojatech-exemplo.com.br/",
    )
    assert r["status_inicial"] == 302


def test_sem_redirecionamento_mantem_o_status_original():
    r = resposta_crawl4ai(resultado(200), "https://loja.com.br/")
    assert r["status"] == 200
    assert r["url_final"] == "https://loja.com.br/"
    assert "status_inicial" not in r


def test_redirecionamento_para_pagina_404_continua_404():
    r = resposta_crawl4ai(
        resultado(301, "https://www.loja.com.br/x", 404), "https://loja.com.br/x"
    )
    assert r["status"] == 404
    assert r["evidencia_loja"] is False


def test_pagina_de_bloqueio_nao_e_evidencia_mesmo_com_200():
    r = resposta_crawl4ai(
        resultado(200, texto="Access Denied. Reference #18. " * 30),
        "https://loja.com.br/",
    )
    assert r["evidencia_loja"] is False
