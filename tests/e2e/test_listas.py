"""Listas, entrega e bloqueio de contato no Sift compilado, com o banco real (#462)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

pytestmark = pytest.mark.e2e


def _criar_oferta(pagina: Page) -> None:
    # Pela própria página: o `pagina.request` passaria pelo proxy bloqueado do harness.
    status = pagina.evaluate(
        """async (corpo) => (await fetch("/api/portfolio", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(corpo),
        })).status""",
        {
            "nome": "Oferta E2E - listas",
            "descricao": "Organiza catálogos de lojas.",
            "criterio_3": "Loja tem catálogo público.",
            "criterio_7": "Loja atualiza o catálogo semanalmente.",
        },
    )
    assert status in (200, 201), status


def _nada_passa_da_largura(pagina: Page) -> None:
    sobra = pagina.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert sobra <= 0


def _secao(pagina: Page, titulo: str) -> Locator:
    return pagina.get_by_role("region", name=titulo, exact=True)


@pytest.mark.parametrize("largura", [375, 1280])
def test_lista_inclui_entrega_retira_bloqueia_e_desfaz(
    pagina: Page, app_url: str, largura: int
):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": largura, "height": 812})
    pagina.goto(app_url)
    _criar_oferta(pagina)

    # Criar a lista.
    pagina.goto(f"{app_url}/listas")
    pagina.get_by_label("Nome da lista").fill("Lojas de dezembro")
    pagina.get_by_role("button", name="Criar lista").dblclick()
    titulo = pagina.get_by_role("heading", name="Lojas de dezembro", level=1)
    expect(titulo).to_be_visible()
    endereco = pagina.url
    pagina.goto(f"{app_url}/listas")
    expect(pagina.get_by_role("link", name="Lojas de dezembro")).to_have_count(1)
    pagina.goto(endereco)
    _nada_passa_da_largura(pagina)

    # Incluir pela tela Empresas (seleção).
    pagina.goto(f"{app_url}/empresas")
    pagina.get_by_role("button", name="Selecionar para uma lista").click()
    pagina.get_by_label("Selecionar Oficina Sintética").check()
    pagina.get_by_role("button", name="Incluir em uma lista").click()
    dialogo = pagina.get_by_role("dialog", name="Incluir em uma lista")
    expect(dialogo).to_be_visible()
    caixa = dialogo.bounding_box()
    assert caixa and abs(caixa["x"] * 2 + caixa["width"] - largura) <= 16, caixa
    assert abs(caixa["y"] * 2 + caixa["height"] - 812) <= 16, caixa
    dialogo.get_by_role("button", name="Incluir na lista").click()
    expect(dialogo).to_be_hidden()
    expect(pagina.get_by_text("1 empresa incluída em")).to_be_visible()
    _nada_passa_da_largura(pagina)

    # Incluir uma unidade pela página da empresa.
    pagina.get_by_role("link", name="Padaria Sintética Aurora").click()
    pagina.get_by_role("button", name="Incluir em uma lista").click()
    dialogo = pagina.get_by_role("dialog", name="Incluir em uma lista")
    dialogo.get_by_label("Unidade 1").check()
    dialogo.get_by_role("button", name="Incluir na lista").click()
    expect(dialogo).to_be_hidden()
    expect(pagina.get_by_text("1 inclusão feita em")).to_be_visible()
    _nada_passa_da_largura(pagina)

    pagina.goto(endereco)
    pesquisa = _secao(pagina, "Lista de pesquisa")
    expect(pesquisa.get_by_role("listitem")).to_have_count(2)
    # O servidor de teste não liga a qualificação, como o `raio-x web` hoje.
    expect(_secao(pagina, "Prontos para abordar")).to_contain_text(
        "A qualificação ainda não está ligada neste Sift."
    )
    _nada_passa_da_largura(pagina)

    # Registrar entrega.
    pesquisa.get_by_role("button", name="Registrar entrega:").first.click()
    dialogo = pagina.get_by_role("dialog", name="Registrar entrega")
    dialogo.get_by_role("button", name="Registrar entrega").click()
    expect(dialogo).to_be_hidden()
    expect(pesquisa.get_by_text("Entregue", exact=True)).to_be_visible()

    # Retirar com motivo.
    pesquisa.get_by_role("button", name="Retirar:").first.click()
    dialogo = pagina.get_by_role("dialog", name="Retirar da lista")
    expect(dialogo).to_contain_text("A empresa continua na base")
    dialogo.get_by_label("Motivo da retirada").select_option("correcao")
    dialogo.get_by_role("button", name="Retirar da lista").click()
    expect(dialogo).to_be_hidden()
    expect(pesquisa.get_by_role("listitem")).to_have_count(1)
    historico = _secao(pagina, "Histórico")
    expect(historico.get_by_role("listitem")).to_have_count(3)
    expect(historico).to_contain_text("Saiu")

    # Bloquear um Lead da lista e um domínio; desfazer o domínio.
    pesquisa.get_by_role("button", name="Bloquear:").click()
    dialogo = pagina.get_by_role("dialog", name="Bloquear contato")
    dialogo.get_by_role("button", name="Bloquear contato").click()
    expect(dialogo).to_be_hidden()
    expect(pesquisa.get_by_text("Bloqueado", exact=True)).to_be_visible()
    expect(pesquisa.get_by_role("button", name="Registrar entrega:")).to_have_count(0)
    _nada_passa_da_largura(pagina)

    pagina.goto(f"{app_url}/listas")
    bloqueios = _secao(pagina, "Bloqueios de contato")
    expect(bloqueios.get_by_role("listitem")).to_have_count(1)
    pagina.get_by_label("Contato a bloquear").fill("loja.example.com")
    pagina.get_by_role("button", name="Bloquear…").click()
    dialogo = pagina.get_by_role("dialog", name="Bloquear domínio")
    dialogo.get_by_role("button", name="Bloquear contato").click()
    expect(dialogo).to_be_hidden()
    expect(bloqueios.get_by_role("listitem")).to_have_count(2)
    _nada_passa_da_largura(pagina)

    bloqueios.get_by_role("button", name="Desfazer o bloqueio de Domínio").click()
    dialogo = pagina.get_by_role("dialog", name="Desfazer bloqueio")
    dialogo.get_by_role("button", name="Desfazer bloqueio").click()
    expect(dialogo).to_be_hidden()
    expect(bloqueios.get_by_text("Desfeito", exact=True)).to_be_visible()
    _nada_passa_da_largura(pagina)


def test_entrega_recusada_diz_o_lead_bloqueado(pagina: Page, app_url: str):
    """Bloqueio feito por fora, com a lista já aberta, como em outra aba (#482)."""
    from playwright.sync_api import expect

    pagina.goto(app_url)
    _criar_oferta(pagina)
    pagina.goto(f"{app_url}/listas")
    pagina.get_by_label("Nome da lista").fill("Lojas bloqueadas")
    pagina.get_by_role("button", name="Criar lista").click()
    expect(
        pagina.get_by_role("heading", name="Lojas bloqueadas", level=1)
    ).to_be_visible()
    endereco = pagina.url

    pagina.goto(f"{app_url}/empresas")
    pagina.get_by_role("button", name="Selecionar para uma lista").click()
    pagina.get_by_label("Selecionar Oficina Sintética").check()
    pagina.get_by_role("button", name="Incluir em uma lista").click()
    dialogo = pagina.get_by_role("dialog", name="Incluir em uma lista")
    # Só há uma lista neste banco: o diálogo já a traz escolhida.
    expect(dialogo.get_by_role("combobox")).to_contain_text("Lojas bloqueadas")
    dialogo.get_by_role("button", name="Incluir na lista").click()
    expect(dialogo).to_be_hidden()

    pagina.goto(endereco)
    pesquisa = _secao(pagina, "Lista de pesquisa")
    entregar = pesquisa.get_by_role("button", name="Registrar entrega:")
    expect(entregar).to_have_count(1)
    status = pagina.evaluate(
        """async (list_id) => {
            const lista = await (await fetch(`/api/listas/${list_id}/pesquisa`)).json();
            const { alvo_tipo, alvo_id } = lista.itens[0];
            return (await fetch("/api/bloqueios", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(
                    {tipo: alvo_tipo, valor: alvo_id, motivo: "pedido_do_contato"}),
            })).status;
        }""",
        endereco.rsplit("/", 1)[1],
    )
    assert status == 200, status

    entregar.focus()
    pagina.keyboard.press("Enter")
    dialogo = pagina.get_by_role("dialog", name="Registrar entrega")
    dialogo.get_by_role("button", name="Registrar entrega").focus()
    pagina.keyboard.press("Enter")
    expect(dialogo.get_by_role("alert")).to_contain_text(
        "A entrega não foi registrada. Bloqueado: Oficina Sintética"
    )
    pagina.keyboard.press("Escape")
    expect(dialogo).to_be_hidden()
    expect(pesquisa.get_by_text("Bloqueado", exact=True)).to_be_visible()
    expect(entregar).to_have_count(0)
    expect(pesquisa.get_by_text("Entregue", exact=True)).to_have_count(0)
