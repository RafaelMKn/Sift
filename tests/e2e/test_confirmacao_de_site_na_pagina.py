"""Confirmar e desfazer, na página da empresa, que um site sem CNPJ é dela (#373)."""

from __future__ import annotations

import re
from time import monotonic
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

pytestmark = pytest.mark.e2e

PERGUNTA = "O site não mostra o CNPJ. Este site é desta empresa?"


def _cabe_na_tela(pagina: Page, bloco: Locator):
    """Nem a página nem o bloco têm conteúdo mais largo que o espaço deles."""
    da_pagina = pagina.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    do_bloco = bloco.evaluate("no => no.scrollWidth - no.clientWidth")
    assert max(da_pagina, do_bloco) <= 0, f"sobra de {max(da_pagina, do_bloco)} px"


def _tab_ate(pagina: Page, alvo: Locator):
    for _ in range(8):
        pagina.keyboard.press("Tab")
        if alvo.evaluate("no => no === document.activeElement"):
            return
    pytest.fail("o controle não é alcançado com Tab")


def _reler_ate(pagina: Page, situacao: str):
    """Quem requalifica é o consumidor do servidor, depois da resposta: a página mostra ao reler."""
    from playwright.sync_api import expect

    gates = pagina.get_by_role("region", name="Gates")
    limite = monotonic() + 15
    while True:
        pagina.reload()
        expect(gates.locator("li[data-gate]")).to_have_count(8)
        if gates.get_by_text(f"Situação: {situacao}", exact=True).count():
            return
        assert monotonic() < limite, f"a situação não virou {situacao}"
        pagina.wait_for_timeout(250)


@pytest.mark.parametrize("app_url", [("--confirmacao",)], indirect=True)
def test_confirmar_e_desfazer_o_site_mudam_a_situacao_do_lead(
    pagina: Page, app_url: str
):
    from playwright.sync_api import expect

    enviados: list[str] = []
    pagina.on(
        "request",
        lambda r: r.method == "POST" and enviados.append(urlsplit(r.url).path),
    )
    pagina.set_viewport_size({"width": 375, "height": 812})
    pagina.goto(f"{app_url}/empresas")
    tabela = pagina.get_by_role("table", name="Empresas da base")
    tabela.get_by_role("link").first.focus()
    pagina.keyboard.press("Enter")

    gates = pagina.get_by_role("region", name="Gates")
    identidade = gates.locator('li[data-gate="identidade"]')
    bloco = gates.get_by_role("region", name="Identidade do site")
    aviso = bloco.get_by_role("status")
    expect(gates.get_by_text("Situação: Pendente", exact=True)).to_be_visible()

    # Os três preenchidos pelo teclado liberam o botão.
    pergunta = bloco.get_by_role("group", name=PERGUNTA)
    expect(pergunta).to_contain_text("Cadastro da empresa")
    expect(pergunta).to_contain_text("example.com")
    confirmar = pergunta.get_by_role("button", name="Confirmar site")
    trecho = pergunta.get_by_role("radio", name="Oficina Modelo", exact=True)
    trecho.focus()
    pagina.keyboard.press("Space")
    expect(trecho).to_be_checked()
    _tab_ate(pagina, pergunta.get_by_role("textbox", name="Seu nome"))
    pagina.keyboard.type("Pessoa de Teste")
    expect(confirmar).to_be_disabled()
    _tab_ate(pagina, pergunta.get_by_role("textbox", name="Motivo", exact=True))
    pagina.keyboard.type("O material da empresa cita este site.")
    _cabe_na_tela(pagina, bloco)
    _tab_ate(pagina, confirmar)
    pagina.keyboard.press("Enter")

    expect(aviso).to_contain_text("Confirmação registrada.")
    expect(aviso).to_be_focused()
    registro = bloco.get_by_role(
        "heading", name=re.compile(r"^Site confirmado por Pessoa de Teste em \d")
    )
    expect(registro).to_be_visible()

    _reler_ate(pagina, "Pronta para abordagem")
    expect(identidade.get_by_text("Passou", exact=True)).to_be_visible()
    expect(registro).to_be_visible()
    expect(bloco.locator("blockquote")).to_have_text("Oficina Modelo")
    expect(bloco).to_contain_text("O material da empresa cita este site.")
    expect(pagina.get_by_text(re.compile("CNPJ encontrado", re.I))).to_have_count(0)
    _cabe_na_tela(pagina, bloco)

    # Desfazer pede nome e motivo, e o clique duplo envia uma vez só.
    volta = bloco.get_by_role("group", name="Desfazer a confirmação do site")
    expect(volta).to_contain_text("a empresa deixa de estar pronta")
    desfazer = volta.get_by_role("button", name="Desfazer confirmação")
    expect(desfazer).to_be_disabled()
    volta.get_by_role("textbox", name="Seu nome").fill("Outra Pessoa")
    volta.get_by_role("textbox", name="Motivo", exact=True).fill("Site de outra loja.")
    desfazer.dblclick()
    expect(aviso).to_contain_text("Confirmação desfeita.")

    _reler_ate(pagina, "Pendente")
    expect(identidade.get_by_text("Passou", exact=True)).to_have_count(0)
    expect(pergunta).to_be_visible()
    expect(registro).to_have_count(0)
    assert len(enviados) == 2, enviados
    assert enviados[0] == "/api/confirmacoes-de-site", enviados
    assert enviados[1].startswith("/api/confirmacoes-de-site/"), enviados
