"""#457: o dossiê segue a regra de endereço da página da empresa. Só dado sintético."""

import json
from datetime import timedelta
from urllib.parse import quote

import pytest
from base_sintetica import AGORA, CPF_SINTETICO, Base, company, unidade
from dossie_sintetico import Dossie
from fastapi.testclient import TestClient

from raio_x.cli import ligar_empresas
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

ID = "empresa-dossie"
CADASTRO = "Dados abertos RFB/CNPJ"
FECHADA = "Busca web"
RUA = "Rua Sintetica Alfa"
PAGINA = "https://example.com/rua-sintetica-alfa"
RAZAO = "Comercio Exemplo Ltda"
OUTROS = {
    "municipio_nome": "Marcador Sul",
    "uf": "SC (sintetica)",
    "telefone": "(11) 5555-0142",
}


def semear(saida, *, onde="company", nome="Endereco Exemplo", razoes=()):
    """A afirmação de endereço, com prova aberta, e as leituras de razão social do caso.

    `razoes` são `(alvo, política, há quantos dias, valor)`.
    """
    d = Dossie(saida)
    try:
        d.empresa(nome, ID)
        loja = d.empresas.registrar_estabelecimento(d.ws, ID).entidade.establishment_id
        alvos = {"company": company(ID), "establishment": unidade(loja)}
        run = d.investigacao()
        ids = {
            campo: d.afirmar(ID, campo, valor, run=run)
            for campo, valor in OUTROS.items()
        }
        ids["endereco"] = d.afirmar(
            ID, "endereco", RUA, run=run, endereco=PAGINA, alvo=alvos[onde]
        )
        citadas = ["municipio_nome"] + (["endereco"] if onde == "company" else [])
        d.analisar(ID, [ids[campo] for campo in citadas])
    finally:
        d.fechar()
    with Base(saida, _ids=iter(range(9000, 9999))) as base:
        for alvo, politica, ha_dias, valor in razoes:
            base.ler(
                alvos[alvo],
                "rfb",
                ha_dias=ha_dias,
                politica=politica,
                pagina=PAGINA,
                razao_social=valor,
            )
    return ids


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        empresas=ligar_empresas(tmp_path / "saida"),
    )
    with TestClient(app) as c:
        yield c


def respostas(cliente):
    """A página da empresa e o dossiê, do mesmo caso."""
    pagina = cliente.get(f"/api/empresas/{ID}")
    dossie = cliente.get(f"/api/empresas/{ID}/dossie")
    assert (pagina.status_code, dossie.status_code) == (200, 200), dossie.text
    return pagina, dossie


def afirmacoes(dossie):
    return {a["claim_id"]: a for a in dossie.json()["afirmacoes"]}


def briefing_de(dossie):
    (oferta,) = dossie.json()["ofertas"]
    return oferta["analises"][-1]["briefing"]


def conferir_oculto(cliente, ids, onde="company"):
    pagina, dossie = respostas(cliente)
    for resposta in (pagina, dossie):
        assert RUA not in resposta.text
        assert "rua-sintetica-alfa" not in resposta.text
    lidas = afirmacoes(dossie)
    endereco = lidas[ids["endereco"]]
    assert (endereco["valor"], endereco["estado"]) == (None, "restrito")
    assert [
        (e["restrita"], e["trecho"], e["endereco"]) for e in endereco["evidencias"]
    ] == [(True, None, None)]
    briefing = briefing_de(dossie)
    fatos = {f["claim_id"]: f["valor"] for f in briefing["fatos"]}
    assert fatos.pop(ids["municipio_nome"]) == OUTROS["municipio_nome"]
    # A análise é da empresa: só cita o endereço quando a afirmação é dela.
    assert fatos == ({ids["endereco"]: None} if onde == "company" else {})
    for campo, valor in OUTROS.items():
        assert (lidas[ids[campo]]["valor"], lidas[ids[campo]]["estado"]) == (
            valor,
            "observado",
        )


def conferir_visivel(cliente, ids):
    _, dossie = respostas(cliente)
    endereco = afirmacoes(dossie)[ids["endereco"]]
    assert (endereco["valor"], endereco["estado"]) == (RUA, "observado")
    assert [(e["trecho"], e["endereco"]) for e in endereco["evidencias"]] == [
        (f"endereco: {RUA}", PAGINA)
    ]
    assert RUA in json.dumps(briefing_de(dossie))


@pytest.mark.parametrize("da_razao", ["company", "establishment"])
@pytest.mark.parametrize("do_endereco", ["company", "establishment"])
def test_issue_457_razao_social_restrita_oculta_o_endereco_no_dossie(
    tmp_path, cliente, da_razao, do_endereco
):
    ids = semear(
        tmp_path / "saida",
        onde=do_endereco,
        razoes=[(da_razao, FECHADA, 1, RAZAO)],
    )
    conferir_oculto(cliente, ids, do_endereco)


@pytest.mark.parametrize(
    "caso",
    [
        {"nome": f"Exemplo {CPF_SINTETICO}"},
        {"razoes": [("company", CADASTRO, 1, f"Exemplo {CPF_SINTETICO}")]},
        {"razoes": [("establishment", CADASTRO, 1, f"Exemplo {CPF_SINTETICO}")]},
    ],
    ids=["no-nome", "na-razao-social", "na-razao-da-unidade"],
)
def test_issue_457_cpf_mascarado_oculta_o_endereco_no_dossie(tmp_path, cliente, caso):
    conferir_oculto(cliente, semear(tmp_path / "saida", **caso))


def test_issue_457_razao_social_aberta_sem_cpf_mantem_o_endereco(tmp_path, cliente):
    ids = semear(tmp_path / "saida", razoes=[("company", CADASTRO, 1, RAZAO)])
    conferir_visivel(cliente, ids)


def test_issue_457_fonte_reaberta_sem_cpf_mantem_o_endereco(tmp_path, cliente):
    ids = semear(
        tmp_path / "saida",
        razoes=[("company", FECHADA, 5, RAZAO), ("company", CADASTRO, 1, RAZAO)],
    )
    conferir_visivel(cliente, ids)


@pytest.mark.parametrize(
    ("razoes", "visivel"),
    [
        ([], True),
        ([(FECHADA, 3), (CADASTRO, 3)], False),
        ([(CADASTRO, 5), (FECHADA, 1)], False),
        ([(FECHADA, 5), (CADASTRO, 1)], True),
    ],
    ids=["sem-razao", "mesma-data", "fechou", "reabriu"],
)
def test_issue_457_pagina_e_dossie_decidem_igual(tmp_path, cliente, razoes, visivel):
    semear(
        tmp_path / "saida",
        onde="establishment",
        razoes=[("company", politica, dias, RAZAO) for politica, dias in razoes],
    )
    pagina, dossie = respostas(cliente)
    assert (RUA in pagina.text, RUA in dossie.text) == (visivel, visivel)
    # A segunda chamada dá a mesma resposta.
    assert respostas(cliente)[1].json() == dossie.json()


def test_issue_457_prova_compartilhada_perde_o_trecho_e_a_outra_mantem_o_valor(
    tmp_path, cliente
):
    """A Evidence do endereço que também apoia outra afirmação não sai por nenhuma das duas."""
    saida = tmp_path / "saida"
    ids = semear(saida, razoes=[("company", FECHADA, 1, RAZAO)])
    d = Dossie(saida, prefixo="c")
    try:
        porte = d.afirmar(ID, "porte", "pequeno", run="", sem_evidencia=True)
        (apoio,) = d.evidencias.situacao(
            d.ws, ids["endereco"], prazo=timedelta(days=30)
        ).evidencias
        d.evidencias.vincular(d.ws, porte, apoio.ref.evidence_id)
    finally:
        d.fechar()
    _, dossie = respostas(cliente)
    outra = afirmacoes(dossie)[porte]
    assert outra["valor"] == "pequeno"
    assert [(e["trecho"], e["endereco"]) for e in outra["evidencias"]] == [(None, None)]
    assert RUA not in dossie.text


GRAFIAS_485 = (
    "Rua, Sintetica",
    "RUA | SINTÉTICA",
    "R Sintetica",
    "Pç Sintética",
    "Vila Sintetica, 45",
    "Qd 5",
    "BR-116",
)


def semear_485(saida, grafia, *, fechada):
    """Uma afirmação que não é de endereço, com `grafia` no valor, no link e na análise."""
    d = Dossie(saida)
    try:
        d.empresa("Endereco Exemplo", ID)
        run = d.investigacao()
        link = f"https://example.com/?onde={quote(grafia)}"
        claim = d.afirmar(
            ID, "canal_de_atendimento", f"balcao: {grafia}", run=run, endereco=link
        )
        d.analisar(
            ID,
            [claim],
            hipotese=f"Atendem em {grafia}",
            pergunta=f"Entregam em {grafia}?",
        )
    finally:
        d.fechar()
    if fechada:
        with Base(saida, _ids=iter(range(9000, 9999))) as base:
            base.ler(
                company(ID),
                "rfb",
                ha_dias=1,
                politica=FECHADA,
                pagina=PAGINA,
                razao_social=RAZAO,
            )
    return claim


@pytest.mark.parametrize("grafia", GRAFIAS_485)
def test_issue_485_dossie_oculta_a_grafia_nova(tmp_path, cliente, grafia):
    claim = semear_485(tmp_path / "saida", grafia, fechada=True)

    _, dossie = respostas(cliente)

    assert grafia not in dossie.text
    assert quote(grafia) not in dossie.text
    afirmacao = afirmacoes(dossie)[claim]
    assert (afirmacao["valor"], afirmacao["estado"]) == (None, "restrito")
    assert [(e["trecho"], e["endereco"]) for e in afirmacao["evidencias"]] == [
        (None, None)
    ]


@pytest.mark.parametrize("grafia", GRAFIAS_485)
def test_issue_485_dossie_sem_a_regra_mantem_o_texto(tmp_path, cliente, grafia):
    claim = semear_485(tmp_path / "saida", grafia, fechada=False)

    _, dossie = respostas(cliente)

    assert afirmacoes(dossie)[claim]["valor"] == f"balcao: {grafia}"
    (hipotese,) = briefing_de(dossie)["hipoteses"]
    assert hipotese.endswith(f"Atendem em {grafia}")


@pytest.mark.parametrize("fechada", [True, False], ids=["regra", "sem_regra"])
def test_issue_485_fato_do_briefing_diferente_da_afirmacao(tmp_path, cliente, fechada):
    grafia = "Vila Sintetica, 45"
    claim = semear_485(tmp_path / "saida", grafia, fechada=fechada)
    d = Dossie(tmp_path / "saida", prefixo="r")
    try:
        d.evidencias.registrar_revisao(
            d.ws,
            claim,
            revisor="Pessoa",
            motivo="m",
            valor_corrigido="somente por telefone",
        )
    finally:
        d.fechar()

    _, dossie = respostas(cliente)

    assert afirmacoes(dossie)[claim]["valor"] == "somente por telefone"
    (fato,) = briefing_de(dossie)["fatos"]
    assert fato["valor"] == (None if fechada else f"balcao: {grafia}")


@pytest.mark.parametrize(
    "grafia",
    [
        "Via Sintetica n° 45",
        "Vila Sintetica s/n",
        "R, Sintetica 45",
        "SP-310",
        "Jardim Sintetico, 45",
        "Rua<br>Sintetica",
        "BR/230",
    ],
)
def test_issue_495_dossie_oculta_a_escrita_usual(tmp_path, cliente, grafia):
    claim = semear_485(tmp_path / "saida", grafia, fechada=True)

    _, dossie = respostas(cliente)

    assert grafia not in dossie.text
    assert quote(grafia) not in dossie.text
    afirmacao = afirmacoes(dossie)[claim]
    assert (afirmacao["valor"], afirmacao["estado"]) == (None, "restrito")
