"""Confere a tela do app com o navegador do ensaio (Chromium sem janela).

Uso: python tela.py abrir URL FOTO.png
     python tela.py criar URL FOTO.png
     python tela.py ler URL FOTO.png
     python tela.py aviso URL EMPRESA.txt FOTO.png [sem-aviso]
"""

import json
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import expect, sync_playwright

OFERTA = "Revisão técnica de ensaio, com ação"
CRITERIOS = [
    "Atende público, com hora marcada",
    "Possui equipe técnica própria, não terceirizada",
    "Usa sistema de gestão (ERP), mesmo que simples",
    "Tem área de expedição, estoque e conferência",
    "Vende para órgãos públicos, licitações incluídas",
    "Publica catálogo atualizado, com preços à vista",
    "Oferece manutenção após a entrega, sem custo",
    "Menciona integração com marketplaces, ex.: pedidos",
    "Opera em mais de um município, inclusive São Gonçalo",
    "Diz quantas pessoas trabalham: até 19, no máximo",
]
AVISO = "Nota calculada com os critérios antigos. Analise de novo para atualizar."
NOTA = "Pontuado · nota 7 de 10"


def conferir(onde: str, lidos: list[str]) -> None:
    print(f"{onde}:")
    for numero, texto in enumerate(lidos, start=1):
        print(f"  {numero}. {texto}")
    assert lidos == CRITERIOS, f"{onde}: diferente do que foi salvo"
    print(f"OK: {onde} traz os 10, na ordem e com o texto igual")


def portfolio_de(pagina, url):
    pagina.goto(url + "/fit")
    pagina.get_by_role("button", name="Portfólio", exact=True).click()
    return pagina.get_by_role("region", name="Portfólio")


def cartao(portfolio, pagina):
    return portfolio.get_by_role("listitem").filter(
        has=pagina.get_by_role("heading", name=OFERTA, exact=True)
    )


def abrir(pagina, url):
    pagina.goto(url)
    expect(pagina.get_by_role("navigation", name="Principal")).to_be_visible()
    print("OK: a tela abre, com o menu principal")


def criar(pagina, url):
    portfolio = portfolio_de(pagina, url)
    portfolio.get_by_role("button", name="Nova oferta").click()
    portfolio.get_by_label("Nome", exact=True).fill(OFERTA)
    portfolio.get_by_label("Descrição").fill("Oferta sintética, criada só no ensaio.")
    portfolio.get_by_label("Critério 1", exact=True).fill(CRITERIOS[0])
    adicionar = portfolio.get_by_role("button", name="Adicionar critério")
    for numero, texto in enumerate(CRITERIOS[1:], start=2):
        adicionar.press("Enter")
        campo = portfolio.get_by_label(f"Critério {numero}", exact=True)
        expect(campo).to_be_focused()
        campo.fill(texto)
    expect(adicionar).to_be_disabled()
    portfolio.get_by_role("button", name="Salvar oferta").click()
    expect(cartao(portfolio, pagina)).to_be_visible()
    print("OK: oferta com 10 critérios salva pela tela")


def ler(pagina, url, foto):
    portfolio = portfolio_de(pagina, url)
    oferta = cartao(portfolio, pagina)
    oferta.get_by_text("Ver todos os critérios").click()
    itens = oferta.get_by_role("listitem")
    expect(itens).to_have_count(10)
    conferir("tela, lista da oferta", itens.all_inner_texts())
    pagina.screenshot(path=foto, full_page=True)
    portfolio.get_by_role("button", name=f"Editar {OFERTA}").click()
    campos = portfolio.get_by_role("textbox", name=re.compile(r"^Critério \d+$"))
    expect(campos).to_have_count(10)
    conferir(
        "tela, formulário de edição",
        [campos.nth(i).input_value() for i in range(10)],
    )
    with urllib.request.urlopen(url + "/api/portfolio", timeout=60) as resposta:
        ofertas = [o for o in json.load(resposta) if o["nome"] == OFERTA]
    assert len(ofertas) == 1, ofertas
    conferir("API /api/portfolio", ofertas[0]["criterios"])


def aviso(pagina, url, empresa, sem_aviso):
    pagina.goto(f"{url}/empresas/{quote(empresa, safe=':')}")
    expect(pagina.get_by_text(NOTA).first).to_be_visible()
    vezes = pagina.get_by_text(AVISO).count()
    print(f"tela da empresa: '{NOTA}' visível; aviso de critérios antigos: {vezes}x")
    if sem_aviso:
        assert vezes == 0, "a versão anterior não deveria mostrar o aviso"
        print("OK: nota na tela, sem o aviso (versão anterior)")
    else:
        assert vezes >= 1, "faltou o aviso de critérios antigos"
        print("OK: nota na tela, com o mesmo número e o aviso")


def principal(argumentos: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    acao, url = argumentos[0], argumentos[1]
    foto = argumentos[3] if acao == "aviso" else argumentos[2]
    Path(foto).parent.mkdir(parents=True, exist_ok=True)
    expect.set_options(timeout=30_000)
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        pagina = navegador.new_page(viewport={"width": 1366, "height": 900})
        pagina.set_default_timeout(30_000)
        try:
            if acao == "abrir":
                abrir(pagina, url)
            elif acao == "criar":
                criar(pagina, url)
            elif acao == "ler":
                ler(pagina, url, foto)
            else:
                empresa = Path(argumentos[2]).read_text(encoding="utf-8").strip()
                aviso(pagina, url, empresa, "sem-aviso" in argumentos[4:])
        finally:
            if acao != "ler" or not Path(foto).exists():
                pagina.screenshot(path=foto, full_page=True)
            navegador.close()
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
