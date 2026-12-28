"""Jornada do objetivo ao CSV baixado, pela tela (#56): o app que `raio-x web` monta.

Nada é gravado direto no banco. São simulados só o socket, o DNS, o provedor de IA e o
catálogo (`tests/jornada_completa_suporte.py`, o mesmo da prova pela API).
"""

from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Page

pytestmark = pytest.mark.e2e

LARGURAS = [375, 1280]
JORNADA = [("--jornada",)]
SEM_IA = [("--jornada", "--sem-ia")]
# As colunas do CSV que levam contato ou texto. As outras levam identificador, número ou
# data, e um pedaço de telefone nelas é coincidência.
COM_CONTATO_OU_TEXTO = (
    "nome",
    "segmento",
    "telefones",
    "emails",
    "hipotese",
    "pergunta",
    "evidencia",
    "fonte",
    "atribuicao",
)


def _suporte():
    """O mesmo módulo que o servidor usa; importá-lo aqui só dá as constantes."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import jornada_completa_suporte

    return jornada_completa_suporte


def _fonte_externa() -> str:
    """O único endereço de fora que o app pede: a folha de fontes do CSS, que o harness
    aborta."""
    css = Path(__file__).resolve().parents[2] / "web" / "src" / "styles" / "global.css"
    (url,) = re.findall(r'@import url\("(https://[^"?]+)', css.read_text("utf-8"))
    return url


def _mundo(pasta: Path) -> dict[str, list]:
    """O que o servidor anotou do lado de fora: pedidos, destinos, nomes, externas e IA."""
    lido: dict[str, list] = {
        c: [] for c in ("pedidos", "destinos", "nomes", "externas", "ia")
    }
    arquivo = pasta / "registro.jsonl"
    if arquivo.exists():
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            chave, valor = json.loads(linha)
            lido[chave].append(valor)
    return lido


def _nomes(s) -> dict[int, str]:
    return {
        s.BOA: s.NOME_COM_FORMULA,
        s.REPROVADA: f"Empresa Sintética {s.REPROVADA:04d} Ltda",
        s.HOSTIL: f"Fantasia Sintética {s.HOSTIL:04d}",
    }


def _leva_o_telefone(linhas: list[dict[str, str]], telefone: str) -> bool:
    """Procura o telefone inteiro, só pelos dígitos, onde o CSV leva contato ou texto."""
    numero = re.sub(r"\D", "", telefone)
    return any(
        numero in re.sub(r"\D", "", linha[coluna])
        for linha in linhas
        for coluna in COM_CONTATO_OU_TEXTO
    )


class Navegador:
    """Pedidos, diálogos e erros de tudo o que o navegador fez na jornada."""

    def __init__(self, pagina: Page, app_url: str) -> None:
        self.app_url = app_url
        self.pedidos: set[str] = set()
        self.fora: set[str] = set()
        self.dialogos: list[str] = []
        pagina.context.on("request", self._anotar)
        pagina.on("dialog", lambda d: self.dialogos.append(d.message))

    def _anotar(self, pedido) -> None:
        url = urlsplit(pedido.url)
        if f"{url.scheme}://{url.netloc}" != self.app_url:
            self.fora.add(f"{url.scheme}://{url.netloc}{url.path}")
            return
        caminho = re.sub(r"^/assets/.+", "/assets/*", url.path)
        # Identificadores gerados mudam a cada execução.
        caminho = re.sub(r"/[a-z]*-?[0-9a-f]{16,}(?=/|$)", "/{id}", caminho)
        caminho = re.sub(
            r"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{13,}(?=/|$)", "/{id}", caminho
        )
        # As ofertas de fábrica que a configuração apaga.
        caminho = re.sub(r"^(/api/portfolio)/.+", r"\1/{id}", caminho)
        self.pedidos.add(f"{pedido.method} {caminho}")


def _nada_passa_da_largura(pagina: Page) -> None:
    sobra = pagina.evaluate("() => document.documentElement.scrollWidth - innerWidth")
    assert sobra <= 0, (pagina.url, sobra)


def _api(pagina: Page, metodo: str, rota: str, corpo: dict | None = None):
    # Pela própria página: o `pagina.request` passaria pelo proxy bloqueado do harness.
    status, lido = pagina.evaluate(
        """async ([metodo, rota, corpo]) => {
            const r = await fetch(rota, {
                method: metodo,
                headers: corpo ? {"Content-Type": "application/json"} : {},
                body: corpo ? JSON.stringify(corpo) : undefined,
            });
            return [r.status, await r.json()];
        }""",
        [metodo, rota, corpo],
    )
    assert status in (200, 201), (rota, status, lido)
    return lido


def _configurar(pagina: Page, app_url: str) -> None:
    """IA, a oferta única do Portfólio e o ICP em uso, pelas rotas do produto."""
    s = _suporte()
    pagina.goto(app_url)
    _api(pagina, "PUT", "/api/config/ia", {"provedor_ativo": "anthropic"})
    for padrao in _api(pagina, "GET", "/api/portfolio"):
        _api(pagina, "DELETE", "/api/portfolio/" + padrao["id"])
    oferta = {
        "nome": s.OFERTA.nome,
        "descricao": "Ordenar pedidos",
        "criterio_3": "Equipe",
        "criterio_7": "Pedidos",
    }
    _api(pagina, "POST", "/api/portfolio", oferta)
    criterios = {"obrigatorios": ["uf:um_de:RJ"], "impeditivos": [], "opcionais": []}
    versao = _api(pagina, "POST", "/api/estrategia/icp/rascunho", criterios)["versao"]
    ativacao = {"versao": versao, "versao_ativa": None, "autor": "pessoa"}
    _api(pagina, "POST", "/api/estrategia/icp/ativacao", ativacao)


def _esperar_as_investigacoes(pagina: Page, rota: str) -> None:
    """Lê até as três terem análise e qualificação; o prazo só impede o teste de pendurar."""

    def pronta(item: dict) -> bool:
        dados = item["investigacao"]
        analise, qualificacao = dados["analise"], dados["qualificacao"]
        acabou = analise is not None and analise["estado"] in ("concluida", "falhou")
        return acabou and bool(qualificacao and qualificacao["ofertas"])

    limite = time.monotonic() + 45
    while not all(map(pronta, (lido := _api(pagina, "GET", rota))["itens"])):
        assert time.monotonic() < limite, lido
        pagina.wait_for_timeout(250)


def _ate_a_investigacao(pagina: Page, app_url: str) -> str:
    """Do objetivo à prévia, à seleção e à confirmação do limite, até terminar."""
    from playwright.sync_api import expect

    s = _suporte()
    _configurar(pagina, app_url)
    pagina.goto(app_url)
    expect(pagina.get_by_role("banner")).to_be_visible()
    menu = pagina.get_by_role("button", name="Abrir navegação")
    if menu.is_visible():
        menu.click()
    pagina.get_by_role("link", name="Prospectar").click()
    pagina.get_by_label(re.compile("^Objetivo")).fill("Sintética")
    pagina.get_by_label(re.compile("^UFs")).fill("RJ")
    pagina.get_by_label(re.compile("^Meta de candidatos")).fill("10")
    pagina.get_by_label(re.compile("^Orçamento")).fill("100")
    pagina.get_by_role("button", name="Revisar plano").click()
    expect(pagina.get_by_role("heading", name="Revisão do plano")).to_be_visible()
    pagina.get_by_role("button", name=re.compile("^Confirmar orçamento de 100")).click()
    pagina.get_by_role("button", name="Criar prévia").click()
    expect(pagina.get_by_role("heading", name="Prospecção criada")).to_be_visible()
    expect(pagina.get_by_text("3 de 10 candidatos")).to_be_visible()
    _nada_passa_da_largura(pagina)

    pagina.get_by_role("button", name="Selecionar todos os candidatos").click()
    expect(pagina.get_by_role("heading", name="Seleção feita")).to_be_visible()
    pagina.get_by_role("link", name="Revisar sites e orçamento").click()
    expect(
        pagina.get_by_role("heading", name="Investigação das empresas")
    ).to_be_visible()
    prospeccao = pagina.url.split("/")[-2]
    for n, nome in _nomes(s).items():
        pagina.get_by_label(f"Site de {nome}").fill(s.DOMINIO[n])
    pagina.get_by_role("button", name="Revisar antes de confirmar").click()
    expect(pagina.get_by_role("heading", name="Revise e confirme")).to_be_visible()
    _nada_passa_da_largura(pagina)
    pagina.get_by_role("button", name="Confirmar limite e começar").click()
    expect(pagina.get_by_role("heading", name="Limite e gasto")).to_be_visible()
    # O fim vem do servidor; a tela é conferida depois de recarregada.
    _esperar_as_investigacoes(pagina, f"/api/prospeccoes/{prospeccao}/investigacoes")
    pagina.reload()
    expect(pagina.get_by_role("heading", name="Limite e gasto")).to_be_visible()
    _nada_passa_da_largura(pagina)
    return prospeccao


def _abrir_dossie(pagina: Page, app_url: str, nome: str):
    from playwright.sync_api import expect

    pagina.goto(f"{app_url}/empresas")
    tabela = pagina.get_by_role("table", name="Empresas da base")
    expect(tabela).to_be_visible()
    tabela.get_by_role("link", name=nome).click()
    expect(pagina.get_by_role("heading", level=1, name=nome)).to_be_visible()
    gates = pagina.get_by_role("region", name="Gates")
    expect(gates.locator("li[data-gate]")).to_have_count(8)
    _nada_passa_da_largura(pagina)
    return gates


def _nada_executou(pagina: Page, navegador: Navegador) -> None:
    assert pagina.evaluate("() => window.siftInvadido") is None
    assert not navegador.dialogos
    seletor = 'img[src*="isca"], [onmouseover], [onerror]'
    assert pagina.locator(seletor).count() == 0
    assert pagina.locator("script").filter(has_text="siftInvadido").count() == 0


def _criar_lista(pagina: Page, app_url: str, prospeccao: str) -> None:
    from playwright.sync_api import expect

    s = _suporte()
    pagina.goto(f"{app_url}/prospectar/{prospeccao}/investigacao")
    pagina.get_by_role("button", name="Criar lista com estes Leads").click()
    pagina.get_by_label("Nome da lista").fill("Lista da jornada")
    pagina.get_by_label("Oferta do Portfólio").select_option(label=s.OFERTA.nome)
    pagina.get_by_role("button", name="Criar lista", exact=True).click()
    pagina.get_by_role("link", name="Abrir a lista Lista da jornada").click()
    expect(
        pagina.get_by_role("heading", level=1, name="Lista da jornada")
    ).to_be_visible()


@pytest.mark.parametrize("app_url", JORNADA, indirect=True)
@pytest.mark.parametrize("largura", LARGURAS)
def test_issue_56_do_objetivo_ao_csv_baixado(
    pagina: Page, app_url: str, tmp_path: Path, largura: int
):
    from playwright.sync_api import expect

    s = _suporte()
    nomes = _nomes(s)
    pagina.set_viewport_size({"width": largura, "height": 812})
    navegador = Navegador(pagina, app_url)
    prospeccao = _ate_a_investigacao(pagina, app_url)

    for n in s.EMPRESAS:
        gates = _abrir_dossie(pagina, app_url, nomes[n])
        aprovada = n != s.REPROVADA
        situacao = "Pronta para abordagem" if aprovada else "Não elegível"
        expect(gates.get_by_text(f"Situação: {situacao}", exact=True)).to_be_visible()
        cadastro = gates.locator('li[data-gate="cadastro_ativo"]')
        veredito = "Passou" if aprovada else "Falhou"
        expect(cadastro.get_by_text(veredito, exact=True)).to_be_visible()

    # Texto hostil da página, no dossiê: o nome que ela declara aparece escrito.
    _abrir_dossie(pagina, app_url, nomes[s.HOSTIL])
    afirmacoes = pagina.get_by_role("region", name="Afirmações por rubrica")
    for resumo in afirmacoes.locator("summary").all():
        resumo.click()
    expect(afirmacoes).to_contain_text(s.NOME_HOSTIL)
    _nada_executou(pagina, navegador)

    _criar_lista(pagina, app_url, prospeccao)
    secao = pagina.get_by_role("region", name="Leads acionáveis", exact=True)
    expect(secao.get_by_text("2 Leads acionáveis.", exact=True)).to_be_visible()
    expect(secao.get_by_role("listitem")).to_have_count(2)
    expect(secao).not_to_contain_text(nomes[s.REPROVADA])

    # A mesma empresa na lista e no briefing, que não mostram texto da página.
    hostil = secao.get_by_role("listitem").filter(has_text=nomes[s.HOSTIL])
    hostil.get_by_role("button", name="Ver briefing:").click()
    painel = pagina.get_by_role("dialog", name=re.compile("^Briefing: "))
    expect(painel).to_contain_text(s.HIPOTESE)
    _nada_executou(pagina, navegador)
    pagina.keyboard.press("Escape")
    expect(painel).to_be_hidden()

    hostil.get_by_role("button", name="Bloquear:").click()
    dialogo = pagina.get_by_role("dialog", name="Bloquear contato")
    dialogo.get_by_role("button", name="Bloquear contato").click()
    expect(dialogo).to_be_hidden()
    expect(secao.get_by_text("1 Lead acionável.", exact=True)).to_be_visible()
    expect(secao.get_by_role("listitem")).to_have_count(1)
    expect(secao.get_by_role("listitem")).to_contain_text(nomes[s.BOA])
    _nada_passa_da_largura(pagina)

    pagina.get_by_role("link", name="Exportar CSV").click()
    previa = pagina.get_by_role("region", name="Prévia")
    expect(previa.get_by_role("heading", name="Entram no arquivo (1)")).to_be_visible()
    pagina.get_by_label("Prospecção comercial").check()
    previa.get_by_role("button", name="Gerar CSV").click()
    dialogo = pagina.get_by_role("dialog", name="Gerar o arquivo CSV")
    with pagina.expect_download() as evento:
        dialogo.get_by_role("button", name="Gerar e baixar").click()
    with evento.value.path().open(encoding="utf-8-sig", newline="") as baixado:
        linhas = list(csv.DictReader(baixado, delimiter=";"))
    assert [(x["cnpj"], x["nome"]) for x in linhas] == [
        (s.CNPJ[s.BOA], "'" + nomes[s.BOA])
    ]
    conteudo = evento.value.path().read_text(encoding="utf-8-sig")
    assert _leva_o_telefone(linhas, s.TELEFONE[s.BOA])
    for n in (s.REPROVADA, s.HOSTIL):
        assert s.CNPJ[n] not in conteudo
        assert not _leva_o_telefone(linhas, s.TELEFONE[n])
    expect(pagina.get_by_role("heading", name="Arquivo gerado")).to_be_visible()
    _nada_executou(pagina, navegador)

    mundo = _mundo(tmp_path)
    assert sorted(map(tuple, mundo["pedidos"])) == _pedidos_do_site(s)
    assert set(mundo["destinos"]) == {s.PUBLICO}
    assert set(mundo["nomes"]) == set(s.DOMINIO.values())
    assert mundo["externas"] == []
    assert sorted(mundo["ia"]) == ["fit"] * 3 + ["proposta"] * 3
    assert navegador.fora == {_fonte_externa()}
    assert navegador.pedidos == PEDIDOS_DO_NAVEGADOR


def test_issue_553_o_telefone_e_procurado_inteiro_e_onde_ha_contato_ou_texto():
    telefone = "(11) 5555-0104"
    linha = dict.fromkeys(COM_CONTATO_OU_TEXTO, "") | {
        "alvo_id": "lead-7f0104c2",  # tem os quatro últimos dígitos do telefone
        "telefones": "(11) 5555-0103",
    }
    assert not _leva_o_telefone([linha], telefone)
    for escrito in (telefone, "1155550104", "+55 11 5555-0104"):
        for coluna in COM_CONTATO_OU_TEXTO:
            com_o_numero = linha | {coluna: f"Contato: {escrito}"}
            assert _leva_o_telefone([com_o_numero], telefone), (coluna, escrito)


def _pedidos_do_site(s) -> list[tuple[str, str]]:
    todas = [(d, c) for d in s.DOMINIO.values() for c in ("/robots.txt", "/")]
    seguidas = [(s.DOMINIO[s.HOSTIL], c) for c in ("/sobre", "/contato")]
    return sorted(todas + seguidas)


# Tudo o que o navegador pede na jornada, igual nas duas larguras. Um pedido a mais ou a
# menos reprova: confira se ele é esperado antes de mudar a lista.
PEDIDOS_DO_NAVEGADOR = {
    "GET /",
    "GET /assets/*",
    "GET /empresas",
    "GET /prospectar/{id}/investigacao",
    "GET /api/confirmacoes-de-site",
    "GET /api/empresas",
    "GET /api/empresas/{id}",
    "GET /api/empresas/{id}/dossie",
    "GET /api/fila",
    "GET /api/listas/{id}",
    "GET /api/listas/{id}/acionaveis",
    "GET /api/listas/{id}/historico",
    "GET /api/listas/{id}/pesquisa",
    "GET /api/lotes",
    "GET /api/portfolio",
    "GET /api/prospeccoes/{id}",
    "GET /api/prospeccoes/{id}/investigacao",
    "GET /api/prospeccoes/{id}/investigacoes",
    "GET /api/prospeccoes/{id}/previa",
    "GET /api/status",
    "GET /api/tarefas",
    "DELETE /api/portfolio/{id}",
    "POST /api/bloqueios",
    "POST /api/estrategia/icp/ativacao",
    "POST /api/estrategia/icp/rascunho",
    "POST /api/exportacoes",
    "POST /api/exportacoes/previa",
    "POST /api/listas/de-prospeccao",
    "POST /api/portfolio",
    "POST /api/prospeccoes",
    "POST /api/prospeccoes/{id}/investigacao",
    "POST /api/prospeccoes/{id}/selecao",
    "PUT /api/config/ia",
}


@pytest.mark.parametrize("app_url", SEM_IA, indirect=True)
@pytest.mark.parametrize("largura", LARGURAS)
def test_issue_56_sem_ia_diz_o_que_falta_e_nao_gera_arquivo(
    pagina: Page, app_url: str, tmp_path: Path, largura: int
):
    from playwright.sync_api import expect

    s = _suporte()
    pagina.set_viewport_size({"width": largura, "height": 812})
    baixados: list[object] = []
    pagina.on("download", baixados.append)
    prospeccao = _ate_a_investigacao(pagina, app_url)

    gates = _abrir_dossie(pagina, app_url, _nomes(s)[s.BOA])
    expect(gates.get_by_text("Situação: Pendente", exact=True)).to_be_visible()
    # O que falta, e o que resolve, escrito no próprio gate.
    for gate, veredito, falta in (
        ("fit", "Pendente", "O Fit ficou sem resultado."),
        ("oportunidade", "Sem dado", "Falta a informação para avaliar."),
    ):
        item = gates.locator(f'li[data-gate="{gate}"]')
        expect(item.get_by_text(veredito, exact=True)).to_be_visible()
        expect(item).to_contain_text(falta)

    _criar_lista(pagina, app_url, prospeccao)
    secao = pagina.get_by_role("region", name="Leads acionáveis", exact=True)
    expect(secao.get_by_role("listitem")).to_have_count(0)
    pagina.get_by_role("link", name="Exportar CSV").click()
    previa = pagina.get_by_role("region", name="Prévia")
    expect(previa.get_by_text(re.compile("^0 no arquivo, 3 fora"))).to_be_visible()
    pagina.get_by_label("Prospecção comercial").check()
    expect(previa.get_by_role("button", name="Gerar CSV")).to_be_disabled()
    assert not baixados
    mundo = _mundo(tmp_path)
    assert mundo["ia"] == [] and mundo["externas"] == []
