"""A conta e o resultado de cada critério na ficha da empresa, a 375 e 1280 px (#589)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from test_jornada_completa import (
    JORNADA,
    LARGURAS,
    _abrir_dossie,
    _ate_a_investigacao,
    _nada_passa_da_largura,
    _nomes,
    _suporte,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page

pytestmark = pytest.mark.e2e

SEM_NOTA = "sem nota · o site não responde a nenhum critério"
# Oferta, linha da conta e quantos critérios atendem, não atendem e ficam sem informação.
OFERTAS = (
    (
        "Automação de processos (n8n)",
        "Pontuado · nota 6 de 10 · atende 6 de 10 critérios",
        (6, 4, 0),
    ),
    (
        "Agentes de IA sob medida",
        "Pontuado · nota 4 de 10 · atende 4 de 10 critérios, 6 sem informação",
        (4, 0, 6),
    ),
    (
        "Integrações CRM/ERP",
        "Pontuado · nota 0 de 10 · atende 0 de 10 critérios, 7 sem informação",
        (0, 3, 7),
    ),
    ("Produção de vídeo em motion", f"Sem dados · {SEM_NOTA}", (0, 0, 10)),
)
SITUACOES = ("Atende", "Não atende", "Sem informação")


@pytest.mark.parametrize("app_url", [("--criterios",)], indirect=True)
@pytest.mark.parametrize("largura", [375, 1280])
def test_issue_589_ficha_mostra_a_conta_e_cada_criterio(
    pagina: Page, app_url: str, largura: int
):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": largura, "height": 900})
    pagina.goto(f"{app_url}/empresas")
    tabela = pagina.get_by_role("table", name="Empresas da base")
    tabela.get_by_role("link", name="Dossiê com Critérios").click()
    regiao = pagina.get_by_role("region", name="Oportunidades e briefing")
    for oferta, conta, quantos in OFERTAS:
        expect(regiao.get_by_text(conta, exact=True)).to_be_visible()
        lista = regiao.get_by_role(
            "list", name=f"Resultado por critério de {oferta} · Empresa"
        )
        expect(lista.get_by_role("listitem")).to_have_count(10)
        for situacao, esperados in zip(SITUACOES, quantos, strict=True):
            expect(lista.get_by_text(situacao, exact=True)).to_have_count(esperados)
        # Só o critério com resposta traz o trecho e o endereço da página.
        atende, nao_atende, _ = quantos
        expect(lista.locator("blockquote")).to_have_count(atende + nao_atende)
        expect(lista.get_by_role("link")).to_have_count(atende + nao_atende)
    sobras = pagina.evaluate(
        """() => [document.documentElement, ...document.querySelectorAll("ol.criterios")]
            .map((no) => no.scrollWidth - no.clientWidth)"""
    )
    assert max(sobras) <= 0, f"sobra de {max(sobras)} px"


@pytest.mark.parametrize("app_url", JORNADA, indirect=True)
@pytest.mark.parametrize("largura", LARGURAS)
def test_issue_589_analisar_e_abrir_a_empresa_mostra_a_prova_de_cada_criterio(
    pagina: Page, app_url: str, largura: int
):
    """A análise roda pela tela, com a IA simulada; nada é gravado direto no banco."""
    from playwright.sync_api import expect

    s = _suporte()
    pagina.set_viewport_size({"width": largura, "height": 812})
    _ate_a_investigacao(pagina, app_url)
    _abrir_dossie(pagina, app_url, _nomes(s)[s.BOA])

    regiao = pagina.get_by_role("region", name="Oportunidades e briefing")
    conta = "Pontuado · nota 10 de 10 · atende 2 de 2 critérios"
    expect(regiao.get_by_text(conta, exact=True)).to_be_visible()
    lista = regiao.get_by_role(
        "list", name=f"Resultado por critério de {s.OFERTA.nome} · Unidade 1"
    )
    itens = lista.get_by_role("listitem")
    # Os dois critérios cadastrados, na ordem da oferta.
    expect(itens).to_have_count(2)
    endereco = f"https://{s.DOMINIO[s.BOA]}/"
    for item, criterio in zip(itens.all(), ("Equipe", "Pedidos"), strict=True):
        expect(item.get_by_text(criterio, exact=True)).to_be_visible()
        expect(item.get_by_text("Atende", exact=True)).to_be_visible()
        expect(item.locator("blockquote")).to_have_text(s.TRECHO)
        expect(item.get_by_role("link")).to_have_attribute("href", endereco)
    _nada_passa_da_largura(pagina)
