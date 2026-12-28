"""E2E da #333: do histórico de vendas ao cliente ideal em uso, pela tela, com a IA simulada.

O app é o que `raio-x web` monta (`servidor_app.py --jornada`). O catálogo é próprio: o mínimo
da amostra é de dez vendas, e o da jornada completa tem três empresas. As vendas, o catálogo e
a IA são sintéticos.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest
from test_jornada_completa import (
    JORNADA,
    LARGURAS,
    _api,
    _mundo,
    _nada_passa_da_largura,
    _suporte,
)

if TYPE_CHECKING:
    from playwright.sync_api import Locator

pytestmark = pytest.mark.e2e

# O CNAE e o município saem do número (`catalogo_sintetico.estabelecimento`); o cadastro
# público do Beta só tem o RJ.
GANHOS = [12, 17, 22, 27, 32, 37, 11, 16]
PERDIDOS = [42, 21, 26, 31, 36]
FORA_DO_CADASTRO = 99
# A linha da planilha de cada empresa: a primeira é o cabeçalho.
LINHA = {n: i for i, n in enumerate([*GANHOS, *PERDIDOS, FORA_DO_CADASTRO], start=2)}

OBRIGATORIO = "municipio_codigo:um_de:9002"
IMPEDITIVO = "cnae_principal:um_de:6204000"
OPCIONAL = "cnae_principal:um_de:8630504"
# (atendem, não atendem) entre os ganhos e entre os perdidos; ninguém fica sem dado.
CONTAGENS = {
    OBRIGATORIO: ((4, 4), (2, 3)),
    IMPEDITIVO: ((2, 6), (4, 1)),
    OPCIONAL: ((6, 2), (1, 4)),
    "cnae_principal:comeca_com:62": ((2, 6), (4, 1)),
    "cnae_principal:comeca_com:86": ((6, 2), (1, 4)),
    "municipio_codigo:um_de:9001": ((4, 4), (3, 2)),
    "uf:um_de:RJ": ((8, 0), (5, 0)),
}
# Cada critério proposto: o grupo, a frase das contagens e as empresas que atendem.
PROPOSTOS = [
    (
        "Obrigatórios",
        OBRIGATORIO,
        "Ganhos: 4 atendem, 4 não atendem, 0 sem dado. "
        "Perdidos: 2 atendem, 3 não atendem, 0 sem dado.",
        [17, 27, 37, 11],
        [21, 31],
    ),
    (
        "Impeditivos",
        IMPEDITIVO,
        "Ganhos: 2 atendem, 6 não atendem, 0 sem dado. "
        "Perdidos: 4 atendem, 1 não atende, 0 sem dado.",
        [11, 16],
        [21, 26, 31, 36],
    ),
    (
        "Opcionais",
        OPCIONAL,
        "Ganhos: 6 atendem, 2 não atendem, 0 sem dado. "
        "Perdidos: 1 atende, 4 não atendem, 0 sem dado.",
        [12, 17, 22, 27, 32, 37],
        [42],
    ),
]
# Os três critérios propostos em palavras, como a tela os diz (issue 560).
FRASES = {
    OBRIGATORIO: "Município (código): 9002",
    IMPEDITIVO: "Atividade principal (CNAE): 6204000",
    OPCIONAL: "Atividade principal (CNAE): 8630504",
}
# As palavras da tela que quebraram no meio: mais de um retângulo para um trecho sem espaço,
# vírgula, barra nem hífen. O código ganha ponto de quebra depois de `:` e `,`.
PALAVRAS_CORTADAS = """() => {
    const cortadas = [];
    const tela = document.querySelector(".estrategia");
    const textos = document.createTreeWalker(tela, NodeFilter.SHOW_TEXT);
    const faixa = document.createRange();
    while (textos.nextNode()) {
        const texto = textos.currentNode;
        if (texto.parentElement.closest(".sr-only")) continue;
        for (const achado of texto.textContent.matchAll(/[^\\s,/-]+/g)) {
            faixa.setStart(texto, achado.index);
            faixa.setEnd(texto, achado.index + achado[0].length);
            if (faixa.getClientRects().length > 1) cortadas.push(achado[0]);
        }
    }
    return cortadas;
}"""
# Total, passam, barrados e sem dado, de ganhos e de perdidos.
COM_A_PROPOSTA = ((8, 3, 5, 0), (5, 0, 5, 0))
COM_A_VERSAO_INICIAL = ((8, 4, 4, 0), (5, 3, 2, 0))


def _comparacao(escopo: Locator, legenda: str, grupos: tuple) -> None:
    """A tabela das regras juntas diz quantos ganhos e perdidos passam."""
    from playwright.sync_api import expect

    tabela = escopo.get_by_role("table", name=legenda)
    nomes = ("Total", "Passam", "Barrados", "Sem dado")
    for nome, *numeros in zip(nomes, *grupos, strict=True):
        cabeca = tabela.page.get_by_role("rowheader", name=nome, exact=True)
        linha = tabela.locator("tbody tr", has=cabeca)
        expect(linha.locator("td")).to_have_text([str(n) for n in numeros])


@pytest.mark.parametrize("app_url", JORNADA, indirect=True)
@pytest.mark.parametrize("largura", LARGURAS)
def test_do_historico_de_vendas_ao_cliente_ideal_em_uso(
    app_url, pagina, tmp_path, largura
):
    from playwright.sync_api import expect

    s = _suporte()
    from catalogo_sintetico import cnpj_sintetico, estabelecimento

    from raio_x.catalogo import fonte_rfb, publicar

    catalogo = publicar(
        tmp_path / "catalogo",
        estabelecimentos=[
            estabelecimento(n, empresario_individual=False)
            for n in [*GANHOS, *PERDIDOS]
        ],
        fonte_estabelecimentos=fonte_rfb(datetime.now(UTC).strftime("%Y-%m")),
    ).versao

    # Um cliente ideal já em uso, diferente da proposta: dá para ver se ele muda sozinho.
    pagina.set_viewport_size({"width": largura, "height": 900})
    pagina.goto(app_url)
    inicial = {
        "obrigatorios": ["municipio_codigo:um_de:9001"],
        "impeditivos": [],
        "opcionais": [],
    }
    assert _api(pagina, "POST", "/api/estrategia/icp/rascunho", inicial)["versao"] == 1
    ativacao = {"versao": 1, "versao_ativa": None, "autor": "pessoa"}
    _api(pagina, "POST", "/api/estrategia/icp/ativacao", ativacao)

    escritas: list[str] = []
    pagina.on(
        "request",
        lambda r: (
            r.method == "GET" or escritas.append(f"{r.method} {urlsplit(r.url).path}")
        ),
    )
    pagina.goto(f"{app_url}/estrategia")
    vendas = pagina.get_by_role("region", name="Histórico de vendas", exact=True)
    contagens = pagina.get_by_role("region", name="Contagens", exact=True)
    proposta = pagina.get_by_role("region", name="Proposta", exact=True)
    ideal = pagina.get_by_role("region", name="Cliente ideal", exact=True)

    # Enviar: o que entrou, o que ficou de fora e as vendas por oferta.
    planilha = "resultado,cnpj\n" + "".join(
        f"{'ganho' if n in GANHOS else 'perdido'},{cnpj_sintetico(n)}\n" for n in LINHA
    )
    vendas.get_by_label("Enviar planilha").set_input_files(
        files={
            "name": "vendas.csv",
            "mimeType": "text/csv",
            "buffer": planilha.encode(),
        }
    )
    expect(vendas.get_by_role("status")).to_have_text(
        "Planilha enviada: 13 linhas entraram e 1 ficou de fora."
    )
    oferta = vendas.get_by_role("table", name="Vendas por oferta").locator("tbody tr")
    expect(oferta.locator("th")).to_have_text(["Sem oferta informada"])
    expect(oferta.locator("td")).to_have_text(["8", "5"])
    expect(vendas.get_by_role("listitem")).to_have_text(
        [f"Empresa não encontrada (linha {LINHA[FORA_DO_CADASTRO]})"]
    )

    # Ver as contagens, critério a critério.
    expect(contagens.get_by_text("8 ganhos e 5 perdidos.")).to_be_visible()
    criterios = contagens.get_by_role("table", name="Vendas por critério")
    expect(criterios.locator("tbody")).to_have_count(len(CONTAGENS))
    for criterio, ((g, gn), (p, pn)) in CONTAGENS.items():
        grupo = criterios.locator("tbody", has=pagina.get_by_text(criterio, exact=True))
        expect(grupo.locator("td")).to_have_text([str(n) for n in (g, gn, 0, p, pn, 0)])
        if criterio in FRASES:
            expect(grupo.get_by_text(FRASES[criterio], exact=True)).to_be_visible()
    _nada_passa_da_largura(pagina)
    assert pagina.evaluate(PALAVRAS_CORTADAS) == []

    # Pedir a proposta: a IA só é chamada depois da confirmação, e o gesto que abre
    # (Enter segurado ou o segundo clique do duplo clique) não confirma.
    confirmacao = proposta.get_by_role("form", name="Pedir uma proposta à IA?")
    confirmar = confirmacao.get_by_role("button", name="Pedir proposta", exact=True)
    proposta.get_by_role("button", name="Pedir proposta à IA").focus()
    for _ in range(3):
        pagina.keyboard.down("Enter")  # do segundo em diante, com `repeat`
    pagina.keyboard.up("Enter")
    expect(confirmar).to_be_focused()
    confirmar.hover()
    pagina.mouse.down(click_count=2)
    pagina.mouse.up(click_count=2)
    expect(proposta.get_by_role("status")).to_be_empty()
    assert _mundo(tmp_path)["ia"] == []
    confirmar.click()
    expect(proposta.get_by_role("status")).to_have_text(
        "Proposta pronta. O cliente ideal não mudou: confira e use no formulário."
    )
    assert _mundo(tmp_path)["ia"] == ["cliente_ideal"]

    # Cada critério proposto traz as contagens e as empresas de origem.
    for titulo, criterio, frase, ganhos, perdidos in PROPOSTOS:
        grupo = proposta.locator(
            "div.est-grupo",
            has=pagina.get_by_role("heading", name=titulo, exact=True),
        )
        expect(grupo.locator("code")).to_have_text([criterio])
        expect(grupo.get_by_text(FRASES[criterio], exact=True)).to_be_visible()
        expect(grupo.get_by_text(s.CLIENTE_IDEAL[criterio][1])).to_be_visible()
        expect(grupo.get_by_text(frase, exact=True)).to_be_visible()
        botao = f"Empresas que atendem ao critério {FRASES[criterio]}"
        grupo.get_by_role("button", name=botao).click()
        for nome, numeros in (
            ("Ganhos que atendem", ganhos),
            ("Perdidos que atendem", perdidos),
        ):
            expect(
                grupo.get_by_role("list", name=nome).get_by_role("listitem")
            ).to_have_text([f"Linha {LINHA[n]}: {cnpj_sintetico(n)}" for n in numeros])
    _comparacao(proposta, "Teste da proposta no histórico", COM_A_PROPOSTA)
    expect(
        proposta.get_by_text("Amostra: 13 vendas (8 ganhos e 5 perdidos).")
    ).to_be_visible()
    _nada_passa_da_largura(pagina)
    assert pagina.evaluate(PALAVRAS_CORTADAS) == []

    # Usar no formulário: nada é salvo nem ativado.
    antes = _api(pagina, "GET", "/api/estrategia")
    proposta.get_by_role("button", name="Usar no formulário").click()
    ideal.get_by_role("form", name="Substituir o que está no formulário?").get_by_role(
        "button", name="Substituir"
    ).click()
    for caixa, criterio in (
        ("Obrigatórios", OBRIGATORIO),
        ("Impeditivos", IMPEDITIVO),
        ("Opcionais", OPCIONAL),
    ):
        campo = ideal.get_by_role("textbox", name=re.compile(rf"^{caixa}\."))
        expect(campo).to_have_value(criterio)
    expect(
        ideal.get_by_text(
            "A proposta está no formulário. Nada foi salvo: revise e salve o rascunho."
        )
    ).to_be_visible()
    assert _api(pagina, "GET", "/api/estrategia") == antes
    assert escritas == [
        "POST /api/icp/historico",
        "POST /api/icp/historico/proposta",
    ]

    # Salvar: vira rascunho, e a versão em uso continua a mesma.
    ideal.get_by_role("button", name="Salvar rascunho").click()
    expect(
        ideal.get_by_text("Rascunho na versão 2 salvo. Nada mudou ainda.")
    ).to_be_visible()
    salvo = _api(pagina, "GET", "/api/estrategia")["icp"]
    assert salvo["ativa"] == antes["icp"]["ativa"]
    assert salvo["ativacoes"] == antes["icp"]["ativacoes"]
    assert [r["versao"] for r in salvo["rascunhos"]] == [2]

    def testar(versao: int) -> str:
        nome = f"Testar no histórico a versão {versao}"
        ideal.get_by_role("button", name=nome).click()
        return f"Teste da versão {versao} no histórico"

    origem = (
        "Calculado com a versão 2 do cliente ideal, as regras h1, "
        f"o cadastro público {catalogo} e sem fila."
    )
    _comparacao(ideal, testar(1), COM_A_VERSAO_INICIAL)
    _comparacao(ideal, testar(2), COM_A_PROPOSTA)
    expect(ideal.get_by_text(origem)).to_be_visible()

    # Ativar: só com o nome e a confirmação da pessoa.
    ideal.get_by_role("button", name="Ativar a versão 2 do cliente ideal").click()
    confirmar = ideal.get_by_role("form", name="Ativar a versão 2 do cliente ideal?")
    expect(confirmar.get_by_text("Não há o que comparar")).to_be_visible()
    confirmar.get_by_label("Seu nome").fill("pessoa")
    confirmar.get_by_role("button", name="Confirmar ativação").click()
    expect(ideal.get_by_text("Cliente ideal na versão 2 ativado.")).to_be_visible()
    expect(ideal.get_by_role("list", name="Rascunhos do cliente ideal")).to_have_count(
        0
    )
    ativado = _api(pagina, "GET", "/api/estrategia")["icp"]
    assert ativado["ativa"]["versao"] == 2
    assert [ativado["ativa"][c] for c in inicial] == [
        [OBRIGATORIO],
        [IMPEDITIVO],
        [OPCIONAL],
    ]

    # Testar a versão em uso: o mesmo resultado, com as versões citadas.
    _comparacao(ideal, testar(2), COM_A_PROPOSTA)
    expect(ideal.get_by_text(origem)).to_be_visible()
    expect(
        ideal.get_by_text("Sem posição na fila: estas vendas não têm oferta informada.")
    ).to_be_visible()
    _nada_passa_da_largura(pagina)

    # Remover o histórico: as versões salvas continuam.
    vendas.get_by_role("button", name="Remover histórico").click()
    vendas.get_by_role("form", name="Remover o histórico de vendas?").get_by_role(
        "button", name="Remover", exact=True
    ).click()
    expect(vendas.get_by_role("status")).to_have_text(
        "Histórico removido. As versões do cliente ideal salvas continuam."
    )
    expect(vendas.get_by_text("Nenhum histórico enviado.")).to_be_visible()
    expect(contagens).to_have_count(0)
    expect(proposta).to_have_count(0)
    expect(
        ideal.get_by_role("button", name=re.compile("^Testar no histórico"))
    ).to_have_count(0)
    assert _api(pagina, "GET", "/api/icp/historico")["historico"] is None
    assert _api(pagina, "GET", "/api/estrategia")["icp"] == ativado

    # De ponta a ponta, a tela só escreveu o que a pessoa mandou; a IA, uma vez.
    assert [
        re.sub(r"^(DELETE /api/icp/historico)/.+", r"\1/{id}", e) for e in escritas
    ] == [
        "POST /api/icp/historico",
        "POST /api/icp/historico/proposta",
        "POST /api/estrategia/icp/rascunho",
        "POST /api/estrategia/icp/ativacao",
        "DELETE /api/icp/historico/{id}",
    ]
    mundo = _mundo(tmp_path)
    assert (mundo["ia"], mundo["externas"]) == (["cliente_ideal"], [])

    # Uma lista longa de municípios cabe na tela, sem palavra cortada (issue 560).
    codigos = ",".join(str(n) for n in range(9001, 9021))
    longo = f"municipio_codigo:um_de:{codigos}"
    rascunho = {**inicial, "obrigatorios": [longo]}
    assert _api(pagina, "POST", "/api/estrategia/icp/rascunho", rascunho)["versao"] == 3
    pagina.reload()
    rascunhos = ideal.get_by_role("list", name="Rascunhos do cliente ideal")
    expect(rascunhos.get_by_text(longo, exact=True)).to_be_visible()
    _nada_passa_da_largura(pagina)
    assert pagina.evaluate(PALAVRAS_CORTADAS) == []
