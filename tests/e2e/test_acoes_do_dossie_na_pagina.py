"""Atualizar e Reanalisar no dossiê, pelo teclado e a 375 px (#492)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest
from test_confirmacao_de_site_na_pagina import _cabe_na_tela, _tab_ate

if TYPE_CHECKING:
    from playwright.sync_api import Page

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("app_url", [("--confirmacao",)], indirect=True)
def test_cada_acao_so_pede_depois_de_confirmada(pagina: Page, app_url: str):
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

    bloco = pagina.get_by_role("region", name="Atualizar ou reanalisar")
    reanalisar = bloco.get_by_role("button", name="Reanalisar")
    expect(reanalisar).to_have_accessible_description(
        "Refaz a análise só com o que já está guardado: não usa a rede."
    )
    reanalise = bloco.get_by_role("region", name="Reanalisar uma prospecção")

    # Antes de pedir, diz o alcance e que não usa a rede; cancelar não pede nada.
    reanalisar.focus()
    pagina.keyboard.press("Enter")
    expect(reanalise.get_by_role("heading")).to_be_focused()
    expect(reanalise).to_contain_text(
        "Vale para a prospecção inteira: 3 empresas, não só esta. Não usa a rede."
    )
    expect(reanalise).to_contain_text("Tokens de IA:")
    _cabe_na_tela(pagina, bloco)
    _tab_ate(pagina, reanalise.get_by_role("button", name="Cancelar"))
    pagina.keyboard.press("Enter")
    expect(reanalise).to_have_count(0)
    expect(reanalisar).to_be_focused()
    assert enviados == []

    pagina.keyboard.press("Enter")
    confirmar_reanalise = reanalise.get_by_role("button", name="Confirmar reanálise")
    expect(confirmar_reanalise).to_be_visible()  # só depois de ler o limite
    _tab_ate(pagina, confirmar_reanalise)
    pagina.keyboard.press("Enter")
    recarregar = reanalise.get_by_role("button", name="Carregar o dossiê de novo")
    expect(recarregar).to_be_focused()
    expect(reanalise.get_by_role("status")).to_have_text(
        re.compile("Reanálise pedida|Nada a reanalisar|Já em andamento")
    )
    _cabe_na_tela(pagina, bloco)
    pagina.keyboard.press("Enter")
    expect(reanalise).to_have_count(0)
    expect(reanalisar).to_be_focused()

    # Atualizar é outra ação, com a própria confirmação e os limites de uma empresa.
    atualizar = bloco.get_by_role("button", name="Atualizar", exact=True)
    expect(atualizar).to_have_accessible_description(
        "Busca as fontes de novo: usa a rede."
    )
    atualizacao = bloco.get_by_role("region", name="Atualizar uma investigação")
    atualizar.focus()
    pagina.keyboard.press("Enter")
    expect(atualizacao.get_by_role("heading")).to_be_focused()
    expect(atualizacao).to_contain_text("Investigação 1 ·")
    expect(atualizacao).to_contain_text("Usa a rede: busca as fontes de novo.")
    expect(atualizacao.get_by_role("listitem")).to_contain_text(
        ["Ações: até", "Dados: até", "Tokens de IA:"]
    )
    _cabe_na_tela(pagina, bloco)
    _tab_ate(pagina, atualizacao.get_by_role("button", name="Cancelar"))
    pagina.keyboard.press("Enter")
    expect(atualizacao).to_have_count(0)
    expect(atualizar).to_be_focused()
    assert [r.rsplit("/", 1)[-1] for r in enviados] == ["reanalise"], enviados

    # Confirmada, a atualização é pedida uma vez e a tela leva à execução dela.
    pagina.keyboard.press("Enter")
    confirmar = atualizacao.get_by_role("button", name="Confirmar atualização")
    expect(confirmar).to_be_visible()  # só depois de ler o limite
    _tab_ate(pagina, confirmar)
    with pagina.expect_response(lambda r: r.url.endswith("/atualizacao")) as resposta:
        confirmar.dblclick()
    acompanhar = atualizacao.get_by_role("link", name="Acompanhar a atualização")
    expect(acompanhar).to_be_focused()
    expect(atualizacao.get_by_role("status")).to_have_text("Atualização pedida.")
    _cabe_na_tela(pagina, bloco)
    nova = resposta.value.json()["investigation_run_id"]
    pagina.keyboard.press("Enter")
    expect(pagina).to_have_url(re.compile(rf"/investigacao/{re.escape(nova)}$"))
    assert [r.rsplit("/", 1)[-1] for r in enviados] == [
        "reanalise",
        "atualizacao",
    ], enviados
