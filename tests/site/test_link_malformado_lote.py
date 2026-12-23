"""Lote pelo caminho real do conector, com um site de link ou `Location` malformado (#274)."""

import pytest
from transporte_falso import montar, pagina, redirect

from raio_x.coleta import coletar
from raio_x.pipeline import coletar_csv
from raio_x.site.conector import ler_site, resposta_do_site

RUIM = "https://www.example-ruim.com.br/"
BOM = "https://www.example-bom.com.br/"
FRASE = "<p>Loja sintética: adicionar ao carrinho, R$ 10,00, frete e parcelamento.</p>"
CORPO = FRASE * 20


def _html(miolo: str):
    return pagina(f"<html><body>{miolo}</body></html>".encode())


def _site(rotas):
    """`buscar` real (conector e transporte), com rede e Gate sintéticos, um transporte por pedido."""
    pedidos: list[str] = []

    def buscar(url: str) -> dict:
        m = montar(rotas)
        try:
            return resposta_do_site(ler_site(m.transporte, url))
        finally:
            pedidos.extend(m.servidor.urls())

    return buscar, pedidos


def _rotas(primeira_resposta):
    return {RUIM: primeira_resposta, BOM: _html(CORPO)}


@pytest.mark.parametrize("ordem", [(RUIM, BOM), (BOM, RUIM)])
def test_issue_274_lote_com_link_malformado_entrega_os_dois(ordem):
    ruim = _html(f'<a href="https://[::1/x">Rotulo</a>{CORPO}')
    buscar, _ = _site(_rotas(ruim))

    lote = coletar(ordem, buscar)

    assert [r["url_bruta"] for r in lote] == list(ordem)
    for registro in lote:
        assert registro["pendencia"] != "erro_inesperado_no_site"
        assert registro["status_coleta"] == "ok"
        assert "adicionar ao carrinho" in registro["evidencia"]["markdown"]


def test_issue_274_lote_da_cli_com_link_malformado_entrega_os_dois(tmp_path):
    ruim = _html(f'<a href="//[x/y">Rotulo</a>{CORPO}')
    buscar, _ = _site(_rotas(ruim))
    planilha = tmp_path / "lote.csv"
    planilha.write_text(f"url_bruta\n{RUIM}\n{BOM}\n", encoding="utf-8")

    lote = coletar_csv(planilha, tmp_path / "saida", buscar)

    assert [r["status_coleta"] for r in lote] == ["ok", "ok"]


@pytest.mark.parametrize("ordem", [(RUIM, BOM), (BOM, RUIM)])
def test_issue_274_lote_com_location_malformado_falha_so_aquele_site(ordem):
    buscar, pedidos = _site(_rotas(redirect(b"https://xn--/")))

    lote = {r["url_bruta"]: r for r in coletar(ordem, buscar)}

    assert lote[RUIM]["status_coleta"] == "inconclusiva"
    assert lote[RUIM]["pendencia"] == "redirect_invalido"
    assert lote[BOM]["status_coleta"] == "ok"
    assert not any("xn--" in url for url in pedidos)
