"""Critério 9 da #414: a base de empresas não envia valor de fonte restrita ou desconhecida."""

import pytest
from base_sintetica import AGORA, company, unidade
from fastapi.testclient import TestClient

from raio_x.cli import ligar_empresas
from raio_x.execucao.analise import fonte_restrita_por_politica
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app
from raio_x.web.empresas_leitura import _vigentes

pytestmark = pytest.mark.integracao


@pytest.fixture
def cliente_com_a_politica(tmp_path, monkeypatch):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        empresas=ligar_empresas(tmp_path / "saida"),
    )
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize(
    ("politica", "restrita"),
    [
        ("Dados abertos RFB/CNPJ", False),
        ("Sites das empresas (HTTPX + lxml, Extruct)", False),
        ("legado-beta", False),
        ("Busca web", True),
        ("Agregadores de links", True),
        ("politica-que-ninguem-conhece", True),
    ],
)
def test_a_politica_responde_se_a_fonte_e_restrita(politica, restrita):
    assert fonte_restrita_por_politica(politica) is restrita


@pytest.mark.parametrize(
    ("politica", "estado"),
    [
        ("Dados abertos RFB/CNPJ", "presente"),
        ("Busca web", "restrito"),
        ("politica-que-ninguem-conhece", "restrito"),
    ],
)
def test_sem_evidence_a_politica_decide_o_que_a_api_envia(
    base, cliente_com_a_politica, politica, estado
):
    id_ = base.empresa("Politica Exemplo")
    base.ler(company(id_), "osm", politica=politica, municipio_nome="Marcador Sul")
    r = cliente_com_a_politica.get("/api/empresas")
    assert r.json()["itens"][0]["municipio"]["estado"] == estado
    assert ("Marcador Sul" in r.text) is (estado == "presente")
    detalhe = cliente_com_a_politica.get(f"/api/empresas/{id_}")
    assert ("Marcador Sul" in detalhe.text) is (estado == "presente")


# ---------------------------------------------------- fonte aberta que virou restrita (#442)
SITE = "Sites das empresas (HTTPX + lxml, Extruct)"
CADASTRO = "Dados abertos RFB/CNPJ"
FECHADA = "Busca web"
PAGINA = "https://example.com/contato"
OUTRA_PAGINA = "https://example.com/unidade"
# Fictícios: o prefixo 555 não é distribuído.
TELEFONE = "(11) 5555-0142"
VALORES = {
    "telefone": TELEFONE,
    "municipio_nome": "Marcador Sul",
    "uf": "SC",
    "situacao_cadastral": "ativa",
}


def alvo_de(base, tipo):
    id_ = base.empresa("Virada Exemplo")
    if tipo == "company":
        return id_, company(id_)
    return id_, unidade(base.unidade(id_))


def ler_aberta(base, alvo, fonte, ha_dias, *, pagina=PAGINA, **campos):
    politica = SITE if fonte == "site" else CADASTRO
    base.ler(alvo, fonte, ha_dias=ha_dias, politica=politica, pagina=pagina, **campos)


def ler_fechada(base, alvo, fonte, ha_dias, *, pagina=PAGINA, **campos):
    base.ler(alvo, fonte, ha_dias=ha_dias, politica=FECHADA, pagina=pagina, **campos)


def o_que_a_api_envia(cliente, id_):
    """Detalhe, lista, filtros e opções da mesma empresa."""
    detalhe = cliente.get(f"/api/empresas/{id_}")
    lista = cliente.get("/api/empresas")
    filtrados = {
        nome: cliente.get("/api/empresas", params={nome: valor}).json()["total"]
        for nome, valor in (
            ("uf", "SC"),
            ("municipio", "Marcador Sul"),
            ("situacao", "ativa"),
        )
    }
    return detalhe, lista, filtrados


def conferir_visibilidade(cliente, id_, *, visivel):
    detalhe, lista, filtrados = o_que_a_api_envia(cliente, id_)
    for valor in (TELEFONE, "Marcador Sul"):
        assert (valor in detalhe.text) is visivel
    assert ("Marcador Sul" in lista.text) is visivel
    (item,) = lista.json()["itens"]
    for campo in ("uf", "municipio", "situacao"):
        esperado = "presente" if visivel else "restrito"
        assert (item[campo]["estado"], detalhe.json()[campo]["estado"]) == (
            esperado,
            esperado,
        )
    assert filtrados == dict.fromkeys(filtrados, int(visivel))
    opcoes = lista.json()["opcoes"]
    assert (opcoes["ufs"], opcoes["municipios"], opcoes["situacoes"]) == (
        (["SC"], ["Marcador Sul"], ["ativa"]) if visivel else ([], [], [])
    )
    telefones = {
        (c["estado"] == "restrito", c["leitura"]["valor"])
        for c in detalhe.json()["contatos"]
        if c["campo"] == "telefone"
    }
    # Reaberta, a entrada restrita antiga continua listada ao lado do valor.
    assert telefones - {(True, None)} == ({(False, TELEFONE)} if visivel else set())
    assert telefones


@pytest.mark.parametrize("tipo", ["company", "establishment"])
@pytest.mark.parametrize("fonte", ["site", "osm"])
@pytest.mark.parametrize(
    ("aberta_ha", "restrita_ha", "visivel"),
    [(5, 1, False), (3, 3, False), (1, 5, True)],
    ids=["virou-restrita", "mesma-data", "virou-aberta"],
)
def test_issue_442_vale_a_leitura_restrita_igual_ou_mais_nova(
    base, cliente_com_a_politica, tipo, fonte, aberta_ha, restrita_ha, visivel
):
    id_, alvo = alvo_de(base, tipo)
    ler_aberta(base, alvo, fonte, aberta_ha, **VALORES)
    ler_fechada(base, alvo, fonte, restrita_ha, **VALORES)
    conferir_visibilidade(cliente_com_a_politica, id_, visivel=visivel)


@pytest.mark.parametrize("tipo", ["company", "establishment"])
@pytest.mark.parametrize(
    ("fonte", "pagina", "outra_fonte", "outra_pagina"),
    [
        ("osm", PAGINA, "rfb", PAGINA),
        ("site", PAGINA, "rfb", PAGINA),
        ("site", PAGINA, "site", OUTRA_PAGINA),
    ],
    ids=["outra-fonte", "cadastro-e-site", "outra-pagina"],
)
def test_issue_442_outra_origem_aberta_mantem_o_valor(
    base, cliente_com_a_politica, tipo, fonte, pagina, outra_fonte, outra_pagina
):
    id_, alvo = alvo_de(base, tipo)
    ler_aberta(base, alvo, outra_fonte, 8, pagina=outra_pagina, **VALORES)
    ler_aberta(base, alvo, fonte, 5, pagina=pagina, **VALORES)
    ler_fechada(base, alvo, fonte, 1, pagina=pagina, **VALORES)
    detalhe, lista, filtrados = o_que_a_api_envia(cliente_com_a_politica, id_)
    assert TELEFONE in detalhe.text
    assert "Marcador Sul" in lista.text
    assert filtrados == dict.fromkeys(filtrados, 1)


def test_issue_442_restrita_de_outro_campo_ou_alvo_nao_oculta(
    base, cliente_com_a_politica
):
    id_ = base.empresa("Vizinha Exemplo")
    loja = base.unidade(id_)
    ler_aberta(base, company(id_), "osm", 5, telefone=TELEFONE)
    ler_fechada(base, company(id_), "osm", 1, uf="SC")
    ler_fechada(base, unidade(loja), "osm", 1, telefone=TELEFONE)
    assert TELEFONE in cliente_com_a_politica.get(f"/api/empresas/{id_}").text


@pytest.mark.parametrize(
    ("restrita_ha", "fonte"), [(1, None), (9, "osm")], ids=["restrita", "aberta"]
)
def test_issue_442_o_nome_nao_cita_leitura_que_ficou_restrita(
    base, cliente_com_a_politica, restrita_ha, fonte
):
    id_ = base.empresa("Nome Exemplo")
    ler_aberta(base, company(id_), "osm", 5, nome="Nome Exemplo")
    ler_fechada(base, company(id_), "osm", restrita_ha, nome="Nome Exemplo")
    nome = cliente_com_a_politica.get(f"/api/empresas/{id_}").json()["nome"]
    assert (nome["valor"], nome["fonte"]) == ("Nome Exemplo", fonte)


def linha(fonte, pagina, *, restrita, dia):
    lido_em = f"2026-12-{dia:02d}T12:00:00+00:00"
    return {"fonte": fonte, "pagina": pagina, "restrita": restrita, "lido_em": lido_em}


@pytest.mark.parametrize(
    ("fonte_fechada", "pagina_fechada", "sobra"),
    [
        ("site", None, False),
        ("site", "", False),
        (SITE, PAGINA, False),  # os dois nomes do site, a mesma página
        (SITE, None, True),  # sem a página, só a mesma fonte
    ],
)
def test_issue_442_sem_a_pagina_vale_a_fonte(fonte_fechada, pagina_fechada, sobra):
    aberta = linha("site", PAGINA, restrita=0, dia=1)
    fechada = linha(fonte_fechada, pagina_fechada, restrita=1, dia=2)
    assert (aberta in _vigentes([aberta, fechada])) is sobra
