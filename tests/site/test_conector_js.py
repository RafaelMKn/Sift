"""Página que depende de JavaScript fica marcada, sem navegador (#171)."""

import sys

import pytest
from site_conector import ambiente, html, menu, site_completo
from transporte_falso import pagina

from raio_x.coleta import coletar_linha
from raio_x.site.texto import ler_pagina

BASE = "https://example.com.br"
URL = f"{BASE}/"
MARCA = "renderizacao_necessaria"

SPA = (
    "<!doctype html><html><head><title>Clínica Teste</title></head><body>"
    '<div id="root"></div><script src="/static/app.js"></script></body></html>'
).encode()
SPA_COM_AVISO = html(
    "<noscript>Você precisa habilitar o JavaScript para executar este aplicativo.</noscript>"
    '<div id="__next"></div><script>window.__boot()</script>',
    "App",
)


def item() -> dict[str, object]:
    return {
        "id": 1,
        "url_bruta": URL,
        "url_limpa": URL,
        "decisao": "APROVADA",
        "motivos": "",
        "tipo": "site",
    }


def sem_navegador(monkeypatch: pytest.MonkeyPatch) -> None:
    for modulo in ("crawl4ai", "playwright", "playwright.sync_api", "selenium"):
        monkeypatch.setitem(sys.modules, modulo, None)  # importar passa a falhar.


def test_pagina_montada_por_script_fica_marcada(monkeypatch):
    sem_navegador(monkeypatch)
    amb = ambiente(
        {
            f"{BASE}/": pagina(SPA),
            **{k: v for k, v in site_completo(BASE).items() if k != f"{BASE}/"},
        }
    )

    resposta = amb.buscador()(URL)

    assert resposta["renderizacao_necessaria"] is True
    assert resposta["evidencia_loja"] is False
    assert resposta["erro"].startswith(MARCA)
    assert resposta["status"] == 200


def test_pagina_marcada_nao_segue_para_as_prioritarias_nem_baixa_o_script(monkeypatch):
    sem_navegador(monkeypatch)
    rotas = {**site_completo(BASE), f"{BASE}/": pagina(SPA)}
    amb = ambiente(rotas)

    amb.buscador()(URL)

    assert amb.servidor.urls() == [
        f"{BASE}/robots.txt",
        URL,
    ]  # nem /sobre nem /static/app.js.


def test_aviso_de_noscript_tambem_marca(monkeypatch):
    sem_navegador(monkeypatch)
    amb = ambiente({URL: pagina(SPA_COM_AVISO)})

    assert amb.buscador()(URL)["renderizacao_necessaria"] is True


def test_a_coleta_registra_inconclusiva_com_a_pendencia(monkeypatch):
    sem_navegador(monkeypatch)
    amb = ambiente({URL: pagina(SPA)})

    registro = coletar_linha(item(), amb.buscador())

    assert registro["status_coleta"] == "inconclusiva"
    assert registro["pendencia"].startswith(MARCA)
    assert (
        registro["evidencia"] is None
    )  # sem evidência: nada a analisar sem renderizar.


def test_pagina_estatica_curta_sem_script_nao_e_marcada():
    amb = ambiente({URL: pagina(html("<h1>Em breve</h1><p>Voltamos logo.</p>"))})

    resposta = amb.buscador()(URL)

    assert resposta["renderizacao_necessaria"] is False
    assert not resposta["erro"].startswith(MARCA)


def test_pagina_rica_com_script_de_analytics_nao_e_marcada():
    corpo = (
        "<h1>Clínica Teste</h1>"
        + menu(BASE)
        + "<p>"
        + "Atendimento humanizado. " * 30
        + "</p>"
    )
    texto = html(corpo + '<script src="https://example.net/analytics.js"></script>')
    amb = ambiente({**site_completo(BASE), URL: pagina(texto)})

    resposta = amb.buscador()(URL)

    assert resposta["renderizacao_necessaria"] is False
    assert resposta["evidencia_loja"] is True


def test_json_ld_nao_conta_como_script_ativo():
    ld = '<script type="application/ld+json">{"@type": "Organization"}</script>'
    lida = ler_pagina(URL, f"<html><head>{ld}</head><body><p>Breve.</p></body></html>")

    assert lida.precisa_renderizar is False


def test_bloqueio_nao_e_contornado_com_renderizacao(monkeypatch):
    import httpx

    sem_navegador(monkeypatch)
    amb = ambiente(
        {URL: httpx.Response(403, headers={"content-type": "text/html"}, content=b"no")}
    )

    registro = coletar_linha(item(), amb.buscador())

    assert registro["status_coleta"] == "inconclusiva"
    assert (
        amb.servidor.urls().count(URL) == 1
    )  # uma tentativa, sem repetir por outro caminho.
