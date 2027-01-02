"""Jornadas do usuário no Sift compilado, sem mocks das rotas do produto."""

from __future__ import annotations

import csv
import re
from urllib.parse import urlsplit
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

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
    portfolio.get_by_label("Critério 1", exact=True).fill("Loja tem catálogo público.")
    portfolio.get_by_role("button", name="Adicionar critério").click()
    portfolio.get_by_label("Critério 2", exact=True).fill(
        "Loja atualiza o catálogo semanalmente."
    )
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


def test_portfolio_com_dez_criterios_volta_inteiro_e_perde_um(
    pagina: Page, app_url: str
):
    from playwright.sync_api import expect

    pagina.goto(app_url)
    pagina.get_by_role("link", name="Fit com portfólio").click()
    pagina.get_by_role("button", name="Portfólio", exact=True).click()
    portfolio = pagina.get_by_role("region", name="Portfólio")
    nome = "Oferta E2E - dez critérios"
    portfolio.get_by_role("button", name="Nova oferta").click()
    portfolio.get_by_label("Nome", exact=True).fill(nome)
    portfolio.get_by_label("Descrição").fill("Oferta sintética com dez sinais.")
    portfolio.get_by_label("Critério 1", exact=True).fill("Sinal sintético 1")
    adicionar = portfolio.get_by_role("button", name="Adicionar critério")
    for numero in range(2, 11):
        adicionar.press("Enter")
        campo = portfolio.get_by_label(f"Critério {numero}", exact=True)
        expect(campo).to_be_focused()
        campo.fill(f"Sinal sintético {numero}")
    expect(adicionar).to_be_disabled()
    portfolio.get_by_role("button", name="Salvar oferta").click()

    oferta = portfolio.get_by_role("listitem").filter(
        has=pagina.get_by_role("heading", name=nome, exact=True)
    )
    expect(oferta).to_be_visible()
    pagina.reload()
    oferta.get_by_text("Ver todos os critérios").click()
    expect(oferta.get_by_role("listitem")).to_have_count(10)

    portfolio.get_by_role("button", name=f"Editar {nome}").click()
    campos = portfolio.get_by_role("textbox", name=re.compile(r"^Critério \d+$"))
    expect(campos).to_have_count(10)
    portfolio.get_by_role("button", name="Remover critério 5").press("Enter")
    quinto = portfolio.get_by_label("Critério 5", exact=True)
    expect(quinto).to_be_focused()
    expect(quinto).to_have_value("Sinal sintético 6")
    portfolio.get_by_role("button", name="Salvar oferta").click()

    expect(oferta).to_be_visible()
    pagina.reload()
    oferta.get_by_text("Ver todos os critérios").click()
    expect(oferta.get_by_role("listitem")).to_have_count(9)
    expect(oferta.get_by_text("Sinal sintético 5", exact=True)).to_have_count(0)


def _nada_passa_da_largura(pagina: Page):
    """Nem a página nem o cartão da tabela têm conteúdo mais largo que o espaço deles."""
    sobras = pagina.evaluate(
        """() => [document.documentElement, ...document.querySelectorAll(".emp-tabela")]
            .map((no) => no.scrollWidth - no.clientWidth)"""
    )
    assert max(sobras) <= 0, f"sobra de {max(sobras)} px"


def test_base_de_empresas_filtra_e_abre_a_identidade(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    pagina.goto(app_url)
    menu = pagina.get_by_role("navigation", name="Principal")
    menu.get_by_role("link", name="Empresas").click()
    expect(pagina.get_by_role("heading", level=1, name="Empresas")).to_be_visible()
    tabela = pagina.get_by_role("table", name="Empresas da base")
    expect(tabela.get_by_role("row")).to_have_count(8)  # cabeçalho e 7 empresas
    expect(pagina.get_by_text("7 empresas na base.")).to_be_visible()
    for largura in (1280, 1181, 1000):  # tabela, e cartões quando as colunas não cabem
        pagina.set_viewport_size({"width": largura, "height": 900})
        _nada_passa_da_largura(pagina)
    pessoa = tabela.get_by_role("row", name=re.compile("Fulana Exemplo"))
    expect(pessoa.get_by_role("link")).to_have_text("Fulana Exemplo ***.***.***-**")
    expect(pessoa.get_by_text("Restrito", exact=True)).to_be_visible()
    assert "123.456.789-01" not in pagina.content()

    filtros = pagina.get_by_role("form", name="Filtrar empresas")
    filtros.get_by_label("UF").select_option("SP")
    filtros.get_by_role("button", name="Filtrar").click()
    expect(pagina.get_by_text("2 empresas de 7 com esses filtros.")).to_be_visible()
    expect(tabela.get_by_role("row")).to_have_count(3)
    mercado = tabela.get_by_role("row", name=re.compile("Mercado Sintético"))
    expect(mercado.get_by_text("Conflitante", exact=True)).to_be_visible()
    filtros.get_by_label("Nome, apelido ou CNPJ").fill("padaria sintetica")
    filtros.get_by_label("Nome, apelido ou CNPJ").press("Enter")
    expect(pagina.get_by_text("1 empresa de 7 com esses filtros.")).to_be_visible()

    tabela.get_by_role("link", name="Padaria Sintética Aurora").click()
    expect(
        pagina.get_by_role("heading", level=1, name="Padaria Sintética Aurora")
    ).to_be_visible()
    unidades = pagina.get_by_role("region", name="Unidades (2)")
    expect(unidades.get_by_text("15.740.317/0001-31")).to_be_visible()
    contatos = pagina.get_by_role("region", name="Contatos (2)")
    expect(contatos.get_by_text("(11) 5555-0101")).to_be_visible()
    for secao, texto in (
        ("Afirmações por rubrica", "Nenhuma afirmação gravada."),
        ("Oportunidades e briefing", "Nenhuma oportunidade gravada"),
        ("Gates", "Nenhuma qualificação gravada para esta empresa."),
    ):
        expect(pagina.get_by_role("region", name=secao)).to_contain_text(texto)

    pagina.get_by_role("navigation", name="Localização").get_by_role(
        "link", name="Empresas"
    ).click()
    expect(pagina.get_by_text("1 empresa de 7 com esses filtros.")).to_be_visible()
    expect(filtros.get_by_label("UF")).to_have_value("SP")


def test_base_de_empresas_em_375_px_pelo_teclado(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": 375, "height": 812})
    pagina.goto(f"{app_url}/empresas")
    tabela = pagina.get_by_role("table", name="Empresas da base")
    expect(tabela.get_by_role("row")).to_have_count(8)  # os cartões seguem uma tabela
    _nada_passa_da_largura(pagina)

    busca = pagina.get_by_label("Nome, apelido ou CNPJ")
    busca.focus()
    pagina.keyboard.type("oficina")
    pagina.keyboard.press("Enter")
    expect(pagina.get_by_text("1 empresa de 7 com esses filtros.")).to_be_visible()
    expect(busca).to_be_focused()
    oficina = tabela.get_by_role("link", name="Oficina Sintética")
    # Do texto até a empresa: quatro listas, dois botões e o link.
    for _ in range(7):
        pagina.keyboard.press("Tab")
    expect(oficina).to_be_focused()
    pagina.keyboard.press("Enter")
    expect(
        pagina.get_by_role("heading", level=1, name="Oficina Sintética")
    ).to_be_visible()
    identidade = pagina.get_by_role("region", name="Identidade")
    expect(identidade.get_by_text("Desatualizado", exact=True)).to_have_count(3)
    _nada_passa_da_largura(pagina)

    pagina.goto(f"{app_url}/empresas/nao-existe")
    expect(pagina.get_by_role("heading", name="Empresa não encontrada")).to_be_visible()


def _abrir_e_conferir_evidencias(escopo, evidencias: list[dict]) -> None:
    """Abre o que o escopo guarda e confere trecho e endereço, um a um."""
    from playwright.sync_api import expect

    if not evidencias:
        expect(escopo.locator("details")).to_have_count(0)
        return
    escopo.locator("summary").first.click()
    for i, evidencia in enumerate(evidencias):
        item = escopo.locator("details li").nth(i)
        if evidencia["restrita"]:
            expect(item.locator("blockquote, a")).to_have_count(0)
            continue
        expect(item.locator("blockquote")).to_have_text(evidencia["trecho"])
        expect(item.get_by_role("link")).to_have_attribute(
            "href", evidencia["endereco"]
        )
        expect(item.locator("time")).to_be_visible()


@pytest.mark.parametrize("app_url", [("--dossie",)], indirect=True)
def test_dossie_abre_toda_evidencia_sem_pedido_externo(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    pedidos: list[str] = []
    pagina.on("request", lambda pedido: pedidos.append(pedido.url))
    pagina.goto(f"{app_url}/empresas/empresa-dossie")
    afirmacoes = pagina.get_by_role("region", name="Afirmações por rubrica")
    expect(afirmacoes).to_be_visible()
    api = pagina.evaluate(
        "() => fetch('/api/empresas/empresa-dossie/dossie').then((r) => r.json())"
    )

    assert len(api["afirmacoes"]) == 8
    for afirmacao in api["afirmacoes"]:
        item = afirmacoes.locator(f'li[data-claim="{afirmacao["claim_id"]}"]')
        _abrir_e_conferir_evidencias(item, afirmacao["evidencias"])
    (analise,) = api["ofertas"][0]["analises"]
    oportunidades = pagina.get_by_role("region", name="Oportunidades e briefing")
    por_claim = {a["claim_id"]: a["evidencias"] for a in api["afirmacoes"]}
    assert analise["briefing"]["fatos"]
    for fato in analise["briefing"]["fatos"]:
        item = oportunidades.locator(f'li[data-claim="{fato["claim_id"]}"]')
        _abrir_e_conferir_evidencias(item, por_claim[fato["claim_id"]])
    fit = oportunidades.locator("div").filter(
        has=pagina.get_by_role("heading", name="Fit com a oferta")
    )
    _abrir_e_conferir_evidencias(fit.last, analise["fit_evidencias"])

    # Marcação e endereços gravados são só texto; acentos, pontuação e valores ficam.
    briefing = analise["briefing"]
    for texto in (*briefing["hipoteses"], f"Pergunta: {briefing['perguntas'][0]}"):
        expect(oportunidades.get_by_text(texto, exact=True)).to_be_visible()
    assert "R$ 1.200,50 por mês?" in briefing["hipoteses"][0]
    assert briefing["hipoteses"][0].startswith("Hipótese: ")
    expect(pagina.locator("main img, main b")).to_have_count(0)
    expect(
        pagina.locator('a[href*="link.example"], a[href*="solto.example"]')
    ).to_have_count(0)
    # Fora do app, só a fonte do CSS (abortada pelo harness); nada do texto gravado.
    fora = {urlsplit(u).hostname for u in pedidos if not u.startswith(app_url)}
    assert all(host.startswith("fonts.") for host in fora), fora
    assert "5555-0199" not in pagina.content()


@pytest.mark.parametrize("app_url", [("--dossie",)], indirect=True)
def test_dossie_e_lista_com_endereco_longo_a_375_e_1280(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    for largura in (375, 1280):
        pagina.set_viewport_size({"width": largura, "height": 900})
        pagina.goto(f"{app_url}/empresas")
        tabela = pagina.get_by_role("table", name="Empresas da base")
        expect(tabela).to_contain_text("caminhomuitocomprido")
        expect(tabela).to_contain_text("Receita Federal")  # o rótulo curto segue
        _nada_passa_da_largura(pagina)
        tabela.get_by_role("link", name="Dossiê Exemplo").focus()
        pagina.keyboard.press("Enter")
        titulo = pagina.get_by_role("heading", level=1, name="Dossiê Exemplo")
        expect(titulo).to_be_focused()
        expect(pagina).to_have_title("Dossiê Exemplo · Sift")
        regiao = pagina.get_by_role("region", name="Afirmações por rubrica")
        expect(regiao.locator("summary")).to_have_count(7)
        for resumo in regiao.locator("summary").all():
            resumo.focus()
            pagina.keyboard.press("Enter")
        expect(regiao.locator("details[open]")).to_have_count(7)
        _nada_passa_da_largura(pagina)
    # As investigações desta empresa não vieram de uma prospecção: diz por quê, sem botão.
    acoes = pagina.get_by_role("region", name="Atualizar ou reanalisar")
    expect(acoes).to_contain_text(
        "Nenhuma das investigações listadas veio de uma prospecção"
    )
    expect(acoes.get_by_role("button")).to_have_count(0)


@pytest.mark.parametrize(
    ("app_url", "situacao", "icp", "motivo"),
    [
        (
            ("--gates", "aprovado"),
            "Pronta para abordagem",
            "Passou",
            "O requisito foi atendido.",
        ),
        (
            ("--gates", "desconhecido"),
            "Pendente",
            "Pendente",
            "Um critério do ICP ainda não pôde ser avaliado.",
        ),
    ],
    indirect=["app_url"],
)
def test_dossie_mostra_os_oito_gates_com_motivo_a_375_px(
    pagina: Page, app_url: str, situacao: str, icp: str, motivo: str
):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": 375, "height": 812})
    pagina.goto(f"{app_url}/empresas")
    tabela = pagina.get_by_role("table", name="Empresas da base")
    tabela.get_by_role("link").first.focus()
    pagina.keyboard.press("Enter")
    gates = pagina.get_by_role("region", name="Gates")
    expect(gates.locator("li[data-gate]")).to_have_count(8)
    expect(gates.get_by_text(f"Situação: {situacao}", exact=True)).to_be_visible()
    do_icp = gates.locator('li[data-gate="icp"]')
    expect(do_icp.get_by_text(icp, exact=True)).to_be_visible()
    expect(do_icp).to_contain_text(motivo)
    _nada_passa_da_largura(pagina)


def _revisar_plano_de_prospeccao(pagina: Page, app_url: str, manual: bool = False):
    """Do menu até a revisão do plano: UF RJ, meta 10 e orçamento 100 (nada vai ao servidor ainda)."""
    from playwright.sync_api import expect

    pagina.goto(app_url)
    expect(pagina.get_by_role("banner")).to_be_visible()
    menu = pagina.get_by_role("button", name="Abrir navegação")
    if menu.is_visible():
        menu.click()
    pagina.get_by_role("link", name="Prospectar").click()
    expect(pagina.get_by_role("heading", name="Prospectar", exact=True)).to_be_visible()
    pagina.get_by_label(re.compile("^UFs")).fill("RJ")
    pagina.get_by_label(re.compile("^Meta de candidatos")).fill("10")
    pagina.get_by_label(re.compile("^Orçamento")).fill("100")
    if manual:
        pagina.get_by_role("radio", name=re.compile("^Manual")).check()
    pagina.get_by_role("button", name="Revisar plano").click()
    expect(pagina.get_by_role("heading", name="Revisão do plano")).to_be_visible()


def _criar_previa(pagina: Page):
    """Confirma o orçamento, cria a prévia e confere o que o catálogo sintético dá: 8 candidatos."""
    from playwright.sync_api import expect

    criar = pagina.get_by_role("button", name="Criar prévia")
    expect(criar).to_be_disabled()
    pagina.get_by_role("button", name=re.compile("^Confirmar orçamento de 100")).click()
    criar.click()
    expect(pagina.get_by_role("heading", name="Prospecção criada")).to_be_visible()
    expect(pagina.get_by_text("8 de 10 candidatos")).to_be_visible()
    expect(pagina.get_by_text(re.compile("Página 1 de 2"))).to_be_visible()
    expect(pagina.get_by_role("heading", name="Ambíguos (1)")).to_be_visible()


def test_prospeccao_automatica_cria_previa_seleciona_e_duplica(
    pagina: Page, app_url: str
):
    from playwright.sync_api import expect

    _revisar_plano_de_prospeccao(pagina, app_url)
    _criar_previa(pagina)
    tabela = pagina.get_by_role("table", name="Candidatos da prévia")
    expect(tabela.get_by_role("row")).to_have_count(6)  # cabeçalho e 5 candidatos
    pagina.get_by_role("button", name="Próxima página").click()
    expect(pagina.get_by_text(re.compile("Página 2 de 2"))).to_be_visible()
    expect(tabela.get_by_role("row")).to_have_count(4)  # cabeçalho e 3 candidatos
    pagina.get_by_role("button", name="Página anterior").click()
    expect(pagina.get_by_text(re.compile("Página 1 de 2"))).to_be_visible()

    pagina.get_by_role("button", name="Selecionar todos os candidatos").click()
    expect(pagina.get_by_role("heading", name="Seleção feita")).to_be_visible()
    expect(
        pagina.get_by_text(
            "8 execuções na fila, uma para cada candidato selecionado, no modo automático."
        )
    ).to_be_visible()
    execucoes = pagina.get_by_role("table", name="Execuções criadas")
    expect(execucoes.get_by_role("row")).to_have_count(9)  # cabeçalho e 8 execuções

    pagina.get_by_role("button", name="Duplicar prospecção").click()
    pagina.get_by_role(
        "button", name=re.compile("^Confirmar orçamento de 100 registros e duplicar")
    ).click()
    expect(pagina.get_by_role("heading", name="Prospecção criada")).to_be_visible()
    expect(pagina.get_by_text(re.compile("duplicada de"))).to_be_visible()
    expect(pagina.get_by_text("8 de 10 candidatos")).to_be_visible()


def test_prospeccao_manual_seleciona_entre_paginas(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    _revisar_plano_de_prospeccao(pagina, app_url, manual=True)
    _criar_previa(pagina)
    caixas = pagina.get_by_role("table", name="Candidatos da prévia").get_by_role(
        "checkbox"
    )
    expect(
        pagina.get_by_role("button", name="Selecionar os escolhidos")
    ).to_be_disabled()
    caixas.nth(0).check()
    caixas.nth(1).check()
    pagina.get_by_role("button", name="Próxima página").click()
    expect(pagina.get_by_text(re.compile("Página 2 de 2"))).to_be_visible()
    caixas.nth(0).check()
    expect(pagina.get_by_text("3 candidatos selecionados.")).to_be_visible()

    pagina.get_by_role("button", name="Selecionar os escolhidos").click()
    expect(pagina.get_by_role("heading", name="Seleção feita")).to_be_visible()
    expect(
        pagina.get_by_text(
            "3 execuções na fila, uma para cada candidato selecionado, no modo manual."
        )
    ).to_be_visible()
    execucoes = pagina.get_by_role("table", name="Execuções criadas")
    expect(execucoes.get_by_role("row")).to_have_count(4)  # cabeçalho e 3 execuções


def _data_da_linha_nao_quebra(pagina: Page, tabela: Locator):
    """A data da última coluna ocupa uma linha de texto, no desktop e no celular.

    Conta linhas em vez de comparar pixels: não depende da fonte da máquina.
    """
    from playwright.sync_api import expect

    original = pagina.viewport_size
    celula = tabela.get_by_role("row").nth(1).get_by_role("cell").last
    for largura, altura in ((1280, 900), (390, 844)):
        pagina.set_viewport_size({"width": largura, "height": altura})
        expect(celula).to_have_text(re.compile(r"^\d{2}/\d{2}/\d{4}"))
        linhas_de_texto = celula.evaluate(
            """(td) => {
                const trecho = document.createRange();
                trecho.selectNodeContents(td);
                const caixas = [...trecho.getClientRects()];
                const topos = caixas.map(({ top }) => Math.round(top));
                return new Set(topos).size;
            }"""
        )
        assert linhas_de_texto == 1, f"data em {linhas_de_texto} linhas a {largura} px"
    pagina.set_viewport_size(original)


@pytest.mark.parametrize("app_url", [("--execucao-duravel",)], indirect=True)
def test_monitor_mostra_eventos_funil_itens_e_duplica(pagina: Page, app_url: str):
    from playwright.sync_api import expect

    pagina.goto(app_url)
    pagina.get_by_label("URL do lead").fill("https://consulta-sift.example.com/")
    pagina.get_by_role("button", name="Gerar Raio-X").click()
    expect(pagina.get_by_text("Raio-X gerado.", exact=True)).to_be_visible()

    pagina.goto(f"{app_url}/execucoes")
    tabela = pagina.get_by_role("table", name="Execuções")
    tabela.get_by_role("link").first.click()
    titulo = pagina.get_by_role("heading", level=1, name=re.compile("^Execução "))
    expect(titulo).to_be_focused()
    origem = titulo.inner_text()

    funil = pagina.get_by_role("region", name="Funil")
    expect(funil.get_by_text("Concluído", exact=True)).to_be_visible()
    expect(funil.get_by_role("term")).to_have_count(5)
    eventos = pagina.get_by_role("region", name="Eventos")
    expect(eventos.get_by_role("listitem").first).to_contain_text("execucao_criada")
    expect(eventos.get_by_text("execucao_concluida")).to_be_visible()

    itens = pagina.get_by_role("region", name="Itens", exact=True)
    linhas = itens.get_by_role("row")
    expect(itens.get_by_role("rowheader", name="preparar")).to_be_visible()
    expect(itens.get_by_role("rowheader", name="coletar")).to_be_visible()
    total = linhas.count()
    itens.get_by_label("Filtrar por estado").select_option("falhou")
    expect(itens.get_by_text("Nenhum item no estado “Falhou”.")).to_be_visible()
    itens.get_by_label("Filtrar por estado").select_option("concluido")
    expect(linhas).to_have_count(total)
    _data_da_linha_nao_quebra(
        pagina, itens.get_by_role("region", name="Tabela de itens")
    )

    pagina.get_by_role("button", name="Duplicar pesquisa").click()
    pagina.get_by_role("link", name="Abrir a execução nova").click()
    expect(titulo).not_to_have_text(origem)
    expect(titulo).to_be_focused()
    expect(eventos.get_by_text("execucao_criada")).to_be_visible()


def _cinquenta_itens_e_falha_na_segunda_pagina(pagina: Page, primeira: dict):
    """A primeira página vira 50 linhas, no formato de um item real; a segunda falha."""
    modelo = primeira["itens"][0]
    linhas = [
        {
            **modelo,
            "recurso": f"https://loja-{n}.example.com/",
            "escopo": f"{n}:L{n}",
        }
        for n in range(1, 51)
    ]

    def responder(rota):
        if "depois=0&" in rota.request.url:
            rota.fulfill(json={**primeira, "itens": linhas, "proximo": 50})
        else:
            rota.fulfill(status=500, json={})

    pagina.route(re.compile(r"/itens\?"), responder)


@pytest.mark.parametrize("app_url", [("--execucao-duravel",)], indirect=True)
def test_monitor_erro_de_carregar_mais_aparece_junto_do_botao(
    pagina: Page, app_url: str
):
    """Issue 294: com 50 linhas, quem clicou vê o aviso, no desktop e no celular.

    Só a rota de itens é interceptada: a fila local não gera 50 itens nem falha a pedido.
    """
    from playwright.sync_api import expect

    pagina.goto(app_url)
    pagina.get_by_label("URL do lead").fill("https://consulta-sift.example.com/")
    pagina.get_by_role("button", name="Gerar Raio-X").click()
    expect(pagina.get_by_text("Raio-X gerado.", exact=True)).to_be_visible()
    pagina.goto(f"{app_url}/execucoes")
    itens = pagina.get_by_role("region", name="Itens", exact=True)
    with pagina.expect_response(re.compile(r"/itens\?")) as primeira:
        pagina.get_by_role("table", name="Execuções").get_by_role("link").first.click()
    expect(itens.get_by_role("rowheader", name="preparar")).to_be_visible()
    detalhe = pagina.url
    _cinquenta_itens_e_falha_na_segunda_pagina(pagina, primeira.value.json())

    mais = itens.get_by_role("button", name="Carregar mais")
    aviso = itens.get_by_role("alert")
    for largura, altura in ((1280, 900), (390, 844)):
        pagina.set_viewport_size({"width": largura, "height": altura})
        pagina.goto(detalhe)
        expect(itens.get_by_role("row")).to_have_count(51)  # cabeçalho e 50 itens
        # O pior caso: o botão encostado na borda de baixo da janela.
        mais.evaluate("(botao) => botao.scrollIntoView({block: 'end'})")
        mais.click()
        expect(aviso).to_be_in_viewport(ratio=1)
        expect(aviso.get_by_role("button", name="Tentar de novo")).to_be_in_viewport(
            ratio=1
        )
        expect(mais).to_be_focused()
        expect(mais).to_be_in_viewport()
        expect(aviso).to_have_count(1)


def _itens_sob_controle(pagina: Page, app_url: str) -> tuple[str, dict]:
    """Abre o monitor com 50 itens sintéticos e devolve o que a jornada pode mudar.

    `falha`: a primeira página responde 500. `completa`: ela deixa de ter próxima.
    `rodando`: o detalhe diz que a execução não terminou, e o polling fica ligado.
    A segunda página sempre falha.
    """
    from playwright.sync_api import expect

    pagina.goto(app_url)
    pagina.get_by_label("URL do lead").fill("https://consulta-sift.example.com/")
    pagina.get_by_role("button", name="Gerar Raio-X").click()
    expect(pagina.get_by_text("Raio-X gerado.", exact=True)).to_be_visible()
    pagina.goto(f"{app_url}/execucoes")
    itens = pagina.get_by_role("region", name="Itens", exact=True)
    rota_do_detalhe = re.compile(r"/api/tarefas/[^/?]+$")
    with (
        pagina.expect_response(rota_do_detalhe) as lido,
        pagina.expect_response(re.compile(r"/itens\?")) as primeira,
    ):
        pagina.get_by_role("table", name="Execuções").get_by_role("link").first.click()
    expect(itens.get_by_role("rowheader", name="preparar")).to_be_visible()

    execucao, modelo = lido.value.json(), primeira.value.json()
    linhas = [
        {
            **modelo["itens"][0],
            "recurso": f"https://loja-{n}.example.com/",
            "escopo": f"{n}:L{n}",
        }
        for n in range(1, 51)
    ]
    estado = {"falha": False, "completa": False, "rodando": False}

    def responder_itens(rota):
        if "depois=0&" not in rota.request.url or estado["falha"]:
            rota.fulfill(status=500, json={})
        else:
            proximo = None if estado["completa"] else 50
            rota.fulfill(json={**modelo, "itens": linhas, "proximo": proximo})

    def responder_detalhe(rota):
        if estado["rodando"]:
            rota.fulfill(json={**execucao, "estado_execucao": "rodando"})
        else:
            rota.continue_()

    pagina.route(re.compile(r"/itens\?"), responder_itens)
    pagina.route(rota_do_detalhe, responder_detalhe)
    return pagina.url, estado


def _abrir_com_cinquenta(pagina: Page, detalhe: str, estado: dict, **mudancas):
    from playwright.sync_api import expect

    estado.update({"falha": False, "completa": False, "rodando": False, **mudancas})
    pagina.goto(detalhe)
    itens = pagina.get_by_role("region", name="Itens", exact=True)
    expect(itens.get_by_role("row")).to_have_count(51)  # cabeçalho e 50 itens
    return itens


@pytest.mark.parametrize("app_url", [("--execucao-duravel",)], indirect=True)
def test_monitor_erro_de_atualizar_itens_aparece_junto_do_botao(
    pagina: Page, app_url: str
):
    """Issue 303: o erro do botão fica junto dele; o da releitura não rola a página."""
    from playwright.sync_api import expect

    detalhe, estado = _itens_sob_controle(pagina, app_url)
    for largura, altura in ((1280, 900), (390, 844)):
        pagina.set_viewport_size({"width": largura, "height": altura})

        itens = _abrir_com_cinquenta(pagina, detalhe, estado)
        atualizar = itens.get_by_role("button", name="Atualizar itens")
        aviso = itens.get_by_role("alert")
        atualizar.evaluate("(botao) => botao.scrollIntoView({block: 'end'})")
        estado["falha"] = True
        atualizar.click()
        expect(aviso).to_be_in_viewport(ratio=1)
        expect(aviso.get_by_role("button", name="Tentar de novo")).to_be_in_viewport(
            ratio=1
        )
        expect(atualizar).to_be_focused()
        expect(atualizar).to_be_in_viewport()
        expect(aviso).to_have_count(1)

        # O par oposto: a mesma falha, vinda do polling.
        itens = _abrir_com_cinquenta(pagina, detalhe, estado, rodando=True)
        atualizar.evaluate("(botao) => botao.scrollIntoView({block: 'end'})")
        estado["falha"] = True
        expect(aviso).to_have_count(1, timeout=12_000)
        expect(aviso).not_to_be_in_viewport()
        expect(atualizar).to_be_in_viewport()
        tabela = itens.get_by_role("table")
        assert aviso.bounding_box()["y"] < tabela.bounding_box()["y"]


@pytest.mark.parametrize("app_url", [("--execucao-duravel",)], indirect=True)
def test_monitor_releitura_automatica_nao_puxa_a_pagina(pagina: Page, app_url: str):
    """Issue 303: a lista se completa sozinha, o botão some e a página fica parada."""
    from playwright.sync_api import expect

    detalhe, estado = _itens_sob_controle(pagina, app_url)
    for largura, altura in ((1280, 900), (390, 844)):
        pagina.set_viewport_size({"width": largura, "height": altura})
        for nome in ("Carregar mais", "Tentar de novo"):
            itens = _abrir_com_cinquenta(pagina, detalhe, estado, rodando=True)
            mais = itens.get_by_role("button", name="Carregar mais")
            mais.click()
            expect(itens.get_by_role("alert")).to_have_count(1)
            itens.get_by_role("button", name=nome).focus()
            titulo = pagina.get_by_role("heading", level=1)
            titulo.evaluate("(no) => no.scrollIntoView({block: 'start'})")
            antes = titulo.bounding_box()["y"]

            estado["completa"] = True
            expect(mais).to_have_count(0, timeout=12_000)
            expect(itens.get_by_role("alert")).to_have_count(0)
            expect(pagina.locator(".exec-lista-itens")).to_be_focused()
            assert titulo.bounding_box()["y"] == antes, (largura, nome)


def _registrar(pagina: Page, pasta, etapa: str):
    assert pagina.evaluate("document.documentElement.scrollWidth <= innerWidth")
    pagina.screenshot(
        path=pasta / f"{etapa}.png", full_page=True, animations="disabled"
    )


def _selecionar_para_investigar(pagina: Page, app_url: str, pasta):
    from playwright.sync_api import expect

    _revisar_plano_de_prospeccao(pagina, app_url)
    pagina.get_by_role("button", name=re.compile("^Confirmar orçamento de 100")).click()
    pagina.get_by_role("button", name="Criar prévia").click()
    entrada = pagina.get_by_role("link", name="Revisar sites e orçamento")
    selecionar = pagina.get_by_role("button", name="Selecionar todos os candidatos")
    expect(selecionar).to_be_enabled()
    expect(entrada).to_have_count(0)
    with pagina.expect_response(lambda r: r.url.endswith("/selecao")) as resposta:
        selecionar.press("Enter")
    selecao = resposta.value.json()
    assert resposta.value.status == 201
    assert len(selecao["execucoes"]) == 2
    assert len({e["investigation_run_id"] for e in selecao["execucoes"]}) == 2
    expect(pagina.get_by_role("heading", name="Seleção feita")).to_be_focused()
    _registrar(pagina, pasta, "selecao")
    pagina.keyboard.press("Tab")
    expect(entrada).to_be_focused()
    pagina.keyboard.press("Enter")
    expect(
        pagina.get_by_role("heading", name="Investigação das empresas")
    ).to_be_focused()
    assert (
        pagina.url
        == f"{app_url}/prospectar/{selecao['prospecting_run_id']}/investigacao"
    )
    return resposta.value, selecao["execucoes"]


def _revisar_investigacao(pagina: Page, pasta):
    from playwright.sync_api import expect

    site = pagina.get_by_label("Site de Ponto Sintético 0001")
    expect(site).to_have_value("example.com")
    expect(pagina.get_by_text(re.compile("Sugestão do OpenStreetMap"))).to_be_visible()
    expect(pagina.get_by_label("Ações", exact=True)).to_have_value("16")
    _registrar(pagina, pasta, "sugestao")
    site.fill("example.org")
    pagina.get_by_role("button", name="Revisar antes de confirmar").press("Enter")
    expect(pagina.get_by_role("heading", name="Revise e confirme")).to_be_focused()
    expect(
        pagina.get_by_text(re.compile("A leitura de sites está ligada"))
    ).to_be_visible()
    _registrar(pagina, pasta, "revisao")


def _conferir_banco(pasta, confirmada: bool):
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco

    with ArmazenamentoSqlite.abrir(pasta_do_banco(pasta / "saida")) as arm:
        assert arm.tx.execute(
            "SELECT count(*) FROM investigation_run WHERE tipo_origem='prospeccao'"
            " AND investigation_run_id NOT LIKE 'ana-%'"  # a análise é execução própria
        ).fetchone() == (2,)
        assert arm.tx.execute("SELECT confirmado_acoes FROM orcamento").fetchall() == (
            [(1,)] if confirmada else []
        )
        assert arm.tx.execute("SELECT count(*) FROM orcamento_gasto").fetchone() == (
            int(confirmada),
        )
    assert (pasta / "leitura").exists() == confirmada


def _repetir(pagina: Page, resposta):
    # A mesma origem e o mesmo filtro de rede da jornada.
    status, corpo = pagina.evaluate(
        """async ([url, body]) => {
            const r = await fetch(url, {
                method: "POST", mode: "same-origin", redirect: "error",
                headers: {"Content-Type": "application/json"}, body,
                signal: AbortSignal.timeout(5000)
            });
            return [r.status, await r.json()];
        }""",
        [resposta.url, resposta.request.post_data],
    )
    assert status == 200 and corpo["criada"] is False
    return corpo


def _controlar_sem_site(pagina: Page, pasta):
    from playwright.sync_api import expect

    pagina.get_by_role("link", name="Ponto Sintético 0003").press("Enter")
    pagina.get_by_role("button", name="Pausar").press("Enter")
    expect(pagina.get_by_text("Pausada por você.")).to_be_visible()
    _registrar(pagina, pasta, "pausada")
    pagina.get_by_role("button", name="Retomar").press("Enter")
    expect(pagina.get_by_text("Aguardando o site", exact=True)).to_be_visible()
    _registrar(pagina, pasta, "retomada")
    pagina.get_by_role("button", name="Cancelar investigação").press("Enter")
    pagina.get_by_role("button", name="Confirmar cancelamento").press("Enter")
    expect(pagina.get_by_text("Cancelada por você.")).to_be_visible()
    _registrar(pagina, pasta, "cancelada")


@pytest.mark.parametrize(
    "app_url", [("--execucao-duravel", "--investigacao")], indirect=True
)
@pytest.mark.parametrize("largura", [375, 1280])
def test_issue_325_da_previa_a_conclusao(pagina: Page, app_url: str, tmp_path, largura):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": largura, "height": 812})
    envios = []

    def confirmou(req):
        return req.method == "POST" and req.url.endswith("/investigacao")

    pagina.on("request", lambda req: envios.append(req) if confirmou(req) else None)
    selecao, execucoes = _selecionar_para_investigar(pagina, app_url, tmp_path)
    _revisar_investigacao(pagina, tmp_path)
    assert not envios
    _conferir_banco(tmp_path, False)
    pagina.keyboard.press("Tab")
    expect(
        pagina.get_by_role("button", name="Confirmar limite e começar")
    ).to_be_focused()
    with pagina.expect_response(lambda r: confirmou(r.request)) as resposta:
        pagina.keyboard.press("Enter")
    assert resposta.value.status == 201 and resposta.value.json()["sites_gravados"] == 1
    fim = pagina.get_by_text("As fontes permitidas acabaram. Isto não reprova o Lead.")
    expect(fim).to_be_visible(timeout=15000)
    pagina.reload()
    expect(fim).to_be_visible()
    expect(pagina.get_by_role("heading", name="Limite e gasto")).to_be_visible()
    _registrar(pagina, tmp_path, "conclusao")
    assert len(envios) == 1
    _conferir_banco(tmp_path, True)
    # Só depois de contar os envios da interface, simular a reentrega dos pedidos.
    assert _repetir(pagina, selecao)["execucoes"] == execucoes
    assert _repetir(pagina, resposta.value)["sites_gravados"] == 0
    _controlar_sem_site(pagina, tmp_path)
    _conferir_banco(tmp_path, True)


@pytest.mark.parametrize("largura", [375, 1280])
def test_issue_329_cria_rascunho_e_ativa_o_limiar_pelo_teclado(
    pagina: Page, app_url: str, largura
):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": largura, "height": 800})
    pagina.goto(f"{app_url}/estrategia")
    sem_limiar = pagina.get_by_text("Nenhum limiar ativado ainda.")
    expect(sem_limiar).to_be_visible()
    pagina.get_by_role("radio", name="3").press("Space")
    limiar = pagina.get_by_role("region", name="Limiar de Fit")
    limiar.get_by_role("button", name="Salvar rascunho").press("Enter")
    ativar = pagina.get_by_role("button", name="Ativar a versão 1 do limiar")
    expect(ativar).to_be_visible()
    expect(sem_limiar).to_be_visible()  # o rascunho não muda o que está em uso

    ativar.press("Enter")
    nome = pagina.get_by_label("Seu nome")
    expect(nome).to_be_focused()
    nome.fill("Pessoa Sintética")
    nome.press("Enter")
    expect(pagina.get_by_text("Limiar 3 ativado.")).to_be_focused()
    pagina.reload()
    expect(pagina.get_by_text("Em uso: 3")).to_be_visible()
    expect(limiar.get_by_text("por Pessoa Sintética")).to_be_visible()
    expect(ativar).to_have_count(0)  # versão ativa não volta a ser rascunho

    icp = pagina.get_by_role("region", name="Cliente ideal")
    obrigatorios = icp.get_by_label("Obrigatórios")
    salvar = icp.get_by_role("button", name="Salvar rascunho")
    obrigatorios.fill("tipo_negocio:presente")
    salvar.press("Enter")
    expect(icp.get_by_role("alert")).to_contain_text("cnae_principal")
    obrigatorios.fill("uf:um_de:RJ")
    salvar.press("Enter")
    icp.get_by_role("button", name="Ativar a versão 1 do cliente ideal").press("Enter")
    nome = pagina.get_by_label("Seu nome")
    expect(nome).to_be_focused()
    nome.fill("Pessoa Sintética")
    nome.press("Enter")
    expect(pagina.get_by_text("Cliente ideal na versão 1 ativado.")).to_be_focused()
    _nada_passa_da_largura(pagina)


@pytest.mark.parametrize("largura", [375, 1280])
def test_issue_440_cria_rascunho_e_ativa_os_pesos_pelo_teclado(
    pagina: Page, app_url: str, largura
):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": largura, "height": 800})
    pagina.goto(f"{app_url}/estrategia")
    pesos = pagina.get_by_role("region", name="Pesos da ordem da fila")
    iniciais = pesos.get_by_text("(iniciais)")
    expect(iniciais).to_be_visible()
    pesos.get_by_role("spinbutton", name="Fit").fill("35")
    pesos.get_by_role("spinbutton", name="Cobertura").fill("20")
    pesos.get_by_role("button", name="Salvar rascunho").press("Enter")
    ativar = pagina.get_by_role("button", name="Ativar a versão 2 dos pesos")
    expect(ativar).to_be_visible()
    expect(iniciais).to_be_visible()  # o rascunho não muda o que está em uso

    ativar.press("Enter")
    # Sem Lead qualificado, a prévia diz exatamente que não há fila a comparar.
    expect(
        pesos.get_by_text(
            "Não há o que comparar: não há fila ordenada para estes pesos.", exact=True
        )
    ).to_be_visible()
    confirmar = pagina.get_by_role("button", name="Confirmar ativação")
    expect(confirmar).to_be_focused()
    expect(pagina.get_by_label("Seu nome")).to_have_count(0)
    confirmar.press("Enter")
    expect(pagina.get_by_text("Pesos na versão 2 ativados.")).to_be_focused()
    pagina.reload()
    expect(pesos.get_by_text("Em uso: Fit 35")).to_be_visible()
    expect(ativar).to_have_count(0)
    _nada_passa_da_largura(pagina)


@pytest.mark.parametrize("app_url", [("--fila",)], indirect=True)
@pytest.mark.parametrize("largura", [375, 1280])
def test_issue_486_previa_com_nomes_e_outra_aba_muda_o_cliente_ideal(
    pagina: Page, app_url: str, largura
):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": largura, "height": 800})
    pagina.goto(f"{app_url}/estrategia")
    aurora = re.compile(
        r"unidade \w+ de Aurora Sintética, oferta Consultoria Sintética"
    )

    pesos = pagina.get_by_role("region", name="Pesos da ordem da fila")
    pesos.get_by_role("spinbutton", name="Fit").fill("35")
    pesos.get_by_role("spinbutton", name="Cobertura").fill("20")
    pesos.get_by_role("button", name="Salvar rascunho").press("Enter")
    pagina.get_by_role("button", name="Ativar a versão 2 dos pesos").press("Enter")
    mudam = pesos.get_by_role("list", name="Mudam de posição ou nota")
    expect(mudam).to_contain_text(aurora)
    expect(pagina.get_by_role("button", name="Confirmar ativação")).to_be_focused()
    _nada_passa_da_largura(pagina)
    pesos.get_by_role("button", name="Cancelar").press("Enter")

    limiar = pagina.get_by_role("region", name="Limiar de Fit")
    limiar.get_by_role("radio", name="10").press("Space")
    limiar.get_by_role("button", name="Salvar rascunho").press("Enter")
    ativar = limiar.get_by_role("button", name="Ativar a versão 2 do limiar")
    ativar.press("Enter")
    saem = limiar.get_by_role("list", name="Deixam de ser acionáveis")
    expect(saem).to_contain_text(aurora)
    nome = limiar.get_by_label("Seu nome")
    expect(nome).to_be_focused()
    nome.fill("Pessoa Sintética")

    outra = pagina.context.new_page()
    outra.goto(f"{app_url}/estrategia")
    icp = outra.get_by_role("region", name="Cliente ideal")
    icp.get_by_label("Obrigatórios").fill("uf:um_de:SP")
    icp.get_by_role("button", name="Salvar rascunho").press("Enter")
    icp.get_by_role("button", name="Ativar a versão 2 do cliente ideal").press("Enter")
    # A prévia do cliente ideal também usa os nomes.
    expect(icp.get_by_role("list", name="Deixam de ser acionáveis")).to_contain_text(
        aurora
    )
    icp.get_by_label("Seu nome").fill("Pessoa Sintética")
    icp.get_by_label("Seu nome").press("Enter")
    expect(outra.get_by_text("Cliente ideal na versão 2 ativado.")).to_be_visible()
    outra.close()

    pagina.bring_to_front()
    nome.press("Enter")
    gerar = limiar.get_by_role("button", name="Gerar a prévia de novo")
    expect(limiar.get_by_text("O que está em uso mudou.")).to_be_visible()
    expect(limiar.get_by_text("Limiar 10 ativado.")).to_have_count(0)
    _nada_passa_da_largura(pagina)
    gerar.press("Enter")
    expect(gerar).to_have_count(0)
    expect(nome).to_be_focused()
    expect(nome).to_have_value("Pessoa Sintética")


def _publicar_no_app(pagina: Page, rota: str, corpo: dict) -> int:
    # Pela própria página: o `pagina.request` passaria pelo proxy bloqueado do harness.
    return pagina.evaluate(
        """async ([rota, corpo]) => (await fetch(rota, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(corpo),
        })).status""",
        [rota, corpo],
    )


def _criar_lista_com_o_lead_acionavel(pagina: Page, app_url: str, nome: str):
    """Com `--acionaveis`: a oferta, pelo nome que vira o id "oferta" da semente, e a lista."""
    from playwright.sync_api import expect

    pagina.goto(app_url)
    status = _publicar_no_app(
        pagina,
        "/api/portfolio",
        {
            "nome": "Oferta",
            "descricao": "Organiza pedidos de lojas.",
            "criterio_3": "Loja recebe pedidos.",
            "criterio_7": "Loja recebe pedidos toda semana.",
        },
    )
    assert status == 201, status

    pagina.goto(f"{app_url}/prospectar/p-1/investigacao")
    pagina.get_by_role("button", name="Criar lista com estes Leads").click()
    pagina.get_by_label("Nome da lista").fill(nome)
    pagina.get_by_label("Oferta do Portfólio").select_option("oferta")
    pagina.get_by_role("button", name="Criar lista", exact=True).click()
    expect(pagina.get_by_text("Lista criada com 1 Lead.")).to_be_visible()


# Leads acionáveis (#330).
@pytest.mark.parametrize("app_url", [("--acionaveis",)], indirect=True)
@pytest.mark.parametrize("largura", [375, 1280])
def test_issue_330_cria_filtra_le_o_briefing_entrega_e_bloqueia(
    pagina: Page, app_url: str, tmp_path, largura: int
):
    from playwright.sync_api import expect

    pagina.set_viewport_size({"width": largura, "height": 812})
    _criar_lista_com_o_lead_acionavel(pagina, app_url, "Lojas acionáveis")
    _registrar(pagina, tmp_path, f"criada-{largura}")
    pagina.get_by_role("link", name="Abrir a lista Lojas acionáveis").click()

    secao = pagina.get_by_role("region", name="Leads acionáveis", exact=True)
    expect(secao.get_by_text("1 Lead acionável.", exact=True)).to_be_visible()
    secao.get_by_label("UF").select_option("AC")
    secao.get_by_role("button", name="Filtrar", exact=True).click()
    expect(
        secao.get_by_text("Nenhum Lead acionável com estes filtros.")
    ).to_be_visible()
    secao.get_by_label("UF").select_option("RJ")
    secao.get_by_label("Nome da empresa").fill("aurora")
    secao.get_by_role("button", name="Filtrar", exact=True).click()
    expect(secao.get_by_text("1 Lead acionável com estes filtros.")).to_be_visible()
    _registrar(pagina, tmp_path, f"filtrada-{largura}")

    # Briefing pelo teclado, sem corte, com o foco de volta ao Lead.
    abrir = secao.get_by_role("button", name="Ver briefing:")
    abrir.focus()
    pagina.keyboard.press("Enter")
    painel = pagina.get_by_role(
        "dialog", name=re.compile("^Briefing: .*Aurora Sintética$")
    )
    expect(painel).to_contain_text("Versão 1")
    expect(painel.get_by_role("button", name="Fechar")).to_be_focused()
    caixa = painel.bounding_box()
    assert caixa and caixa["x"] >= 0 and caixa["x"] + caixa["width"] <= largura, caixa
    assert painel.evaluate("d => d.scrollWidth <= d.clientWidth")
    pagina.screenshot(path=tmp_path / f"briefing-{largura}.png", animations="disabled")
    pagina.keyboard.press("Escape")
    expect(painel).to_be_hidden()
    expect(abrir).to_be_focused()

    secao.get_by_role("button", name="Registrar entrega:").click()
    dialogo = pagina.get_by_role("dialog", name="Registrar entrega")
    dialogo.get_by_role("button", name="Registrar entrega").click()
    expect(dialogo).to_be_hidden()
    expect(secao.get_by_text("Entregue", exact=True)).to_be_visible()
    _registrar(pagina, tmp_path, f"entregue-{largura}")

    secao.get_by_role("button", name="Bloquear:").click()
    dialogo = pagina.get_by_role("dialog", name="Bloquear contato")
    dialogo.get_by_role("button", name="Bloquear contato").click()
    expect(dialogo).to_be_hidden()
    expect(
        secao.get_by_text("Nenhum Lead acionável com estes filtros.")
    ).to_be_visible()
    expect(secao.get_by_role("listitem")).to_have_count(0)
    _registrar(pagina, tmp_path, f"bloqueada-{largura}")


# Exportação da lista em CSV (#332).
def _linhas_do_csv_baixado(pagina: Page, clicar: Locator) -> list[dict[str, str]]:
    with pagina.expect_download() as evento:
        clicar.click()
    arquivo = evento.value
    assert re.fullmatch(r"exportacao-[0-9a-f]{32}\.csv", arquivo.suggested_filename)
    # O arquivo tem de chegar como o servidor o fez: com BOM e separado por `;`.
    assert arquivo.path().read_bytes().startswith(b"\xef\xbb\xbfalvo_tipo;")
    with arquivo.path().open(encoding="utf-8-sig", newline="") as baixado:
        return list(csv.DictReader(baixado, delimiter=";"))


@pytest.mark.parametrize("app_url", [("--acionaveis",)], indirect=True)
@pytest.mark.parametrize("largura", [375, 1280])
def test_issue_332_da_lista_ao_csv_baixado(
    pagina: Page, app_url: str, tmp_path, largura: int
):
    from playwright.sync_api import expect

    from raio_x.exportar.modelo import COLUNAS_DA_ENTREGA

    pagina.set_viewport_size({"width": largura, "height": 812})
    _criar_lista_com_o_lead_acionavel(pagina, app_url, "Lojas para exportar")
    pagina.get_by_role("link", name="Abrir a lista Lojas para exportar").click()
    expect(
        pagina.get_by_role("heading", name="Lojas para exportar", level=1)
    ).to_be_visible()
    lista = pagina.url

    pagina.get_by_role("link", name="Exportar CSV").click()
    previa = pagina.get_by_role("region", name="Prévia")
    expect(previa.get_by_role("heading", name="Entram no arquivo (1)")).to_be_visible()
    gerar = previa.get_by_role("button", name="Gerar CSV")
    expect(gerar).to_have_attribute("aria-disabled", "true")
    pagina.get_by_label("Prospecção comercial").check()
    expect(gerar).to_have_attribute("aria-disabled", "false")
    _registrar(pagina, tmp_path, f"previa-{largura}")

    gerar.click()
    dialogo = pagina.get_by_role("dialog", name="Gerar o arquivo CSV")
    expect(dialogo).to_contain_text("não é enviado a ninguém")
    marcar = dialogo.get_by_label("Marcar os Leads do arquivo como entregues")
    expect(marcar).not_to_be_checked()
    marcar.check()
    gerado = _linhas_do_csv_baixado(
        pagina, dialogo.get_by_role("button", name="Gerar e baixar")
    )
    assert [tuple(linha) for linha in gerado] == [COLUNAS_DA_ENTREGA]
    assert gerado[0]["oferta_id"] == "oferta"
    assert gerado[0]["nome"] == "Aurora Sintética"
    expect(pagina.get_by_role("heading", name="Arquivo gerado")).to_be_focused()
    expect(pagina.get_by_text("Marcados como entregues: 1 Lead.")).to_be_visible()
    _registrar(pagina, tmp_path, f"gerado-{largura}")

    # Do registro, "baixar de novo" confere outra vez e grava outra exportação.
    pagina.get_by_role("link", name="Ver o registro desta exportação").click()
    repetir = pagina.get_by_role("button", name="Baixar de novo")
    expect(repetir).to_have_accessible_description(re.compile("mesmos Leads"))
    _registrar(pagina, tmp_path, f"registro-{largura}")
    repetir.click()
    repetido = _linhas_do_csv_baixado(
        pagina,
        pagina.get_by_role("dialog", name="Baixar de novo").get_by_role(
            "button", name="Conferir e baixar"
        ),
    )
    assert [linha["alvo_id"] for linha in repetido] == [gerado[0]["alvo_id"]]
    pagina.get_by_role("navigation", name="Localização").get_by_role(
        "link", name="Exportações"
    ).click()
    historico = pagina.get_by_role("region", name="Histórico")
    expect(historico.get_by_role("listitem")).to_have_count(2)
    expect(historico.get_by_role("listitem").first).to_contain_text(
        "1 no arquivo, 0 fora"
    )
    _registrar(pagina, tmp_path, f"historico-{largura}")

    # A marcação chegou à lista.
    pagina.goto(lista)
    acionaveis = pagina.get_by_role("region", name="Leads acionáveis", exact=True)
    expect(acionaveis.get_by_text("Entregue", exact=True)).to_be_visible()

    # Lista sem Lead: o servidor recusa a prévia, e a tela diz o que há.
    status = _publicar_no_app(
        pagina,
        "/api/listas",
        {"list_id": "lista-vazia", "nome": "Lista vazia", "oferta_id": "oferta"},
    )
    assert status == 200, status
    pagina.goto(f"{app_url}/listas/lista-vazia/exportar")
    expect(
        pagina.get_by_text("Esta lista não tem Leads para exportar.")
    ).to_be_visible()
    expect(pagina.get_by_role("button", name="Gerar CSV")).to_have_count(0)
    _registrar(pagina, tmp_path, f"vazia-{largura}")
