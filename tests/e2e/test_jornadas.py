"""Jornadas do usuário no Sift compilado, sem mocks das rotas do produto."""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Page

pytestmark = pytest.mark.e2e


def test_url_avulsa_passa_pela_fila_e_abre_raio_x(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    pagina.goto(app_url)
    expect(pagina.get_by_role("heading", name="Fila de leads")).to_be_visible()
    pagina.get_by_label("URL do lead").fill("https://consulta-sift.example.com/")
    pagina.get_by_role("button", name="Gerar Raio-X").click()

    expect(pagina.get_by_text("Raio-X gerado.", exact=True)).to_be_visible()
    fila = pagina.get_by_role("region", name="Consultas desta sessão")
    consulta = fila.get_by_role("listitem").filter(has_text="consulta-sift.example.com")
    expect(consulta.get_by_text("Concluída", exact=True)).to_be_visible()
    consulta.get_by_role("link", name="Abrir Raio-X").click()

    expect(
        pagina.get_by_role("heading", name="Evidências por dimensão")
    ).to_be_visible()
    expect(
        pagina.get_by_text("Camiseta Aurora por R$ 59,90.", exact=True)
    ).to_be_visible()


def test_csv_processa_lote_e_baixa_exportacao(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    url = "https://lote-sift.example.org/"
    pagina.goto(app_url)
    pagina.get_by_role("tab", name="Planilha CSV").click()
    pagina.get_by_label("Escolher arquivo").set_input_files(
        {
            "name": "lote-e2e.csv",
            "mimeType": "text/csv",
            "buffer": f"id,url\nLOTE-E2E,{url}\n".encode(),
        }
    )
    pagina.get_by_role("button", name="Processar", exact=True).click()

    historico = pagina.get_by_role("region", name="Histórico de lotes")
    lote = historico.get_by_role("listitem").filter(has_text="lote-e2e.csv")
    expect(lote.get_by_text("Concluído", exact=True)).to_be_visible(timeout=15_000)
    expect(lote.get_by_text("Ativo", exact=True)).to_be_visible()
    fila = pagina.get_by_role("table", name="Leads da fila")
    expect(fila.get_by_role("row", name="lote-sift.example.org")).to_be_visible()

    with pagina.expect_download() as evento:
        pagina.get_by_role("link", name="Baixar CSV").click()
    arquivo = evento.value
    assert arquivo.suggested_filename.endswith(".csv")
    with arquivo.path().open(encoding="utf-8-sig", newline="") as baixado:
        linhas = list(csv.DictReader(baixado, delimiter=";"))
    assert [
        (linha["id"], linha["url_bruta"], linha["status"], linha["dimensoes_liberadas"])
        for linha in linhas
    ] == [("LOTE-E2E", url, "parcial", "comercial")]


def test_portfolio_cria_le_edita_e_arquiva_oferta(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    pagina.goto(app_url)
    pagina.get_by_role("link", name="Fit com portfólio").click()
    pagina.get_by_role("button", name="Portfólio", exact=True).click()
    portfolio = pagina.get_by_role("region", name="Portfólio")
    nome = "Oferta E2E - catálogo"
    portfolio.get_by_role("button", name="Nova oferta").click()
    portfolio.get_by_label("Nome", exact=True).fill(nome)
    portfolio.get_by_label("Descrição").fill("Organiza catálogos de lojas.")
    portfolio.get_by_label("Critério 3").fill("Loja tem catálogo público.")
    portfolio.get_by_label("Critério 7").fill("Loja atualiza o catálogo semanalmente.")
    portfolio.get_by_role("button", name="Salvar oferta").click()

    titulo = portfolio.get_by_role("heading", name=nome, exact=True)
    expect(titulo).to_be_visible()
    pagina.reload()
    expect(titulo).to_be_visible()
    portfolio.get_by_role("button", name=f"Editar {nome}").click()
    descricao = portfolio.get_by_label("Descrição")
    expect(descricao).to_have_value("Organiza catálogos de lojas.")
    descricao.fill("Organiza catálogos e tabelas de preço.")
    portfolio.get_by_role("button", name="Salvar oferta").click()
    oferta = portfolio.get_by_role("listitem").filter(
        has=pagina.get_by_role("heading", name=nome, exact=True)
    )
    expect(oferta.get_by_text("Organiza catálogos e tabelas de preço.")).to_be_visible()

    portfolio.get_by_role("button", name=f"Arquivar {nome}").click()
    expect(titulo).to_have_count(0)
    pagina.reload()
    portfolio.get_by_label("Incluir arquivadas").check()
    expect(oferta.get_by_text("Arquivada", exact=True)).to_be_visible()
