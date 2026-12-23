"""Endereço e descrição declarados no JSON-LD da organização (#293). Só dados sintéticos."""

import json
import logging

import pytest

from raio_x.site.extracao import DadosDoSite, extrair

URL = "https://empresa.example/"
ENDERECO = {
    "@type": "PostalAddress",
    "streetAddress": "Rua Sintetica, 100",
    "addressLocality": "Cidade Ficticia",
    "addressRegion": "SP",
    "postalCode": "00000-000",
    "addressCountry": "BR",
}
MONTADO = "Rua Sintetica, 100, Cidade Ficticia, SP, 00000-000, BR"
DESCRICAO = "Empresa sintetica que presta servicos de teste."


def ler(*blocos: object) -> DadosDoSite:
    scripts = "".join(
        f'<script type="application/ld+json">{json.dumps(b)}</script>' for b in blocos
    )
    return extrair(URL, f"<html><head>{scripts}</head><body><p>x</p></body></html>")


def org(**sobre: object) -> dict[str, object]:
    return {"@type": "Organization", "name": "Nome Sintetico"} | sobre


def de(dados: DadosDoSite, propriedade: str) -> list[str]:
    return [d.campo.valor for d in dados.declarados if d.propriedade == propriedade]


def test_issue_293_endereco_e_descricao_saem_com_origem():
    dados = ler(org(address=ENDERECO, description=DESCRICAO))
    assert de(dados, "address") == [MONTADO]
    assert de(dados, "description") == [DESCRICAO]
    for declarado in dados.declarados:
        assert declarado.tipos == ("Organization",)
        assert declarado.campo.origem.url == URL
        assert declarado.campo.origem.trecho in (DESCRICAO, "Rua Sintetica, 100")


def test_issue_293_no_grafo_o_no_de_organizacao_e_lido():
    grafo = {"@graph": [{"@type": "WebSite"}, org(address=ENDERECO)]}
    assert de(ler(grafo), "address") == [MONTADO]
    assert de(ler([org(address=ENDERECO)]), "address") == [MONTADO]


@pytest.mark.parametrize(
    "envolver",
    [
        lambda no: {"@type": "Person", "name": "P", "worksFor": no},
        lambda no: {"@type": "Event", "name": "E", "organizer": no},
        lambda no: {"@type": "JobPosting", "hiringOrganization": no},
        lambda no: org(parentOrganization=no),
        lambda no: {"@graph": [{"@type": "Review", "itemReviewed": no}]},
        lambda no: no | {"url": "https://outra.example/"},
        lambda no: no | {"@type": "Person"},
        lambda no: no | {"@type": ["Organization", "Patient"]},
    ],
    ids=[
        "pessoa",
        "evento",
        "vaga",
        "outra",
        "resenha",
        "outro-host",
        "person",
        "misto",
    ],
)
def test_issue_293_endereco_de_outro_nao_e_lido(envolver):
    dados = ler(envolver(org(address=ENDERECO, description=DESCRICAO)))
    assert de(dados, "address") == []
    assert de(dados, "description") == []


def test_issue_293_url_do_mesmo_host_com_www_vale():
    dados = ler(org(address=ENDERECO, url="https://www.empresa.example/sobre"))
    assert de(dados, "address") == [MONTADO]


@pytest.mark.parametrize(
    ("endereco", "esperado"),
    [
        (
            {"addressRegion": "SP", "streetAddress": "Rua Sintetica, 100"},
            ["Rua Sintetica, 100, SP"],
        ),
        ({"postalCode": "00000-000"}, ["00000-000"]),
        (
            ENDERECO | {"addressCountry": {"@type": "Country", "name": "BR"}},
            ["Rua Sintetica, 100, Cidade Ficticia, SP, 00000-000"],
        ),
        ({}, []),
        ({"@type": "PostalAddress"}, []),
        ({"@type": "Place", "streetAddress": "Rua Sintetica, 100"}, []),
        ("Rua Sintetica, 100", []),
        (7, []),
        (None, []),
        ([], []),
        ({"streetAddress": "<b>rua</b>", "addressLocality": 7}, []),
        ({"streetAddress": "a" * 200, "addressLocality": "b" * 200}, []),
    ],
)
def test_issue_293_endereco_parcial_ou_invalido(endereco, esperado):
    assert de(ler(org(address=endereco)), "address") == esperado


@pytest.mark.parametrize("descricao", ["", "   ", 7, {"a": "b"}, "<p>x</p>", "a" * 301])
def test_issue_293_descricao_fora_do_formato_ou_do_limite(descricao):
    assert de(ler(org(description=descricao)), "description") == []


def test_issue_293_limite_de_quantidade():
    nos = [org(description=f"Descricao sintetica {n}") for n in range(30)]
    assert len(de(ler(nos), "description")) == 20


def test_issue_293_texto_solto_da_pagina_nao_vira_endereco():
    html = "<html><body><address>Rua Sintetica, 100</address></body></html>"
    assert extrair(URL, html).declarados == ()


def test_issue_293_json_ld_nao_ganha_as_propriedades_novas():
    dados = ler(org(address=ENDERECO, description=DESCRICAO))
    assert {c.rotulo for c in dados.json_ld} == {"@type", "Organization.name"}


def test_issue_293_nada_vai_para_o_log(caplog):
    caplog.set_level(logging.DEBUG)
    ler(org(address=ENDERECO, description=DESCRICAO))
    assert "Sintetica" not in caplog.text and "sintetic" not in caplog.text


# ---------------------------------------------- outra organização na mesma página

ENDERECO_DE_OUTRA = ENDERECO | {"streetAddress": "Avenida Alheia, 9"}
OUTRA = {"address": ENDERECO_DE_OUTRA, "description": "Texto de outra organizacao."}


def outra(**sobre: object) -> dict[str, object]:
    return org(name="Outra Sintetica") | OUTRA | sobre


def alheio(dados: DadosDoSite) -> list[str]:
    valores = [*de(dados, "address"), *de(dados, "description")]
    return [v for v in valores if "Alheia" in v or "outra organizacao" in v]


def test_issue_293_so_a_organizacao_que_declara_o_site_e_lida():
    dados = ler([org(url=URL), outra()])
    assert not de(dados, "address")
    assert not de(dados, "description")


@pytest.mark.parametrize("site", [URL, "/", "empresa.example"])
def test_issue_293_a_organizacao_que_declara_o_site_continua_lida(site):
    dados = ler([org(url=site, address=ENDERECO, description=DESCRICAO), outra()])
    assert de(dados, "address") == [MONTADO]
    assert de(dados, "description") == [DESCRICAO]


@pytest.mark.parametrize(
    ("tipo", "propriedade"),
    [
        ("Event", "organizer"),
        ("JobPosting", "hiringOrganization"),
        ("Review", "itemReviewed"),
        ("Organization", "parentOrganization"),
    ],
)
def test_issue_293_organizacao_citada_por_id_nao_e_lida(tipo, propriedade):
    identificador = "https://empresa.example/#outra"
    grafo = {
        "@graph": [
            org(address=ENDERECO, description=DESCRICAO),
            {"@type": tipo, propriedade: {"@id": identificador}},
            outra(**{"@type": "LocalBusiness", "@id": identificador}),
        ]
    }
    dados = ler(grafo)
    assert de(dados, "address") == [MONTADO]
    assert de(dados, "description") == [DESCRICAO]


def test_issue_293_a_empresa_citada_por_id_que_declara_o_site_e_lida():
    identificador = "https://empresa.example/#org"
    grafo = {
        "@graph": [
            {"@type": "WebSite", "publisher": {"@id": identificador}},
            org(url=URL, address=ENDERECO) | {"@id": identificador},
            {"@type": "LocalBusiness", "@id": identificador, "description": DESCRICAO},
        ]
    }
    dados = ler(grafo)
    assert de(dados, "address") == [MONTADO]
    assert de(dados, "description") == [DESCRICAO]


@pytest.mark.parametrize(
    "marca",
    [
        {"url": "outra.example/sobre"},
        {"url": "www.outra.example:8080"},
        {"url": "//outra.example"},
        {"url": "https://outra.example/"},
        {"url": "https://[quebrado"},
        {"@id": "https://outra.example/#org"},
        {"@id": "//outra.example/#org"},
    ],
)
def test_issue_293_organizacao_de_outro_site_nao_e_lida(marca):
    dados = ler([org(address=ENDERECO, description=DESCRICAO), outra(**marca)])
    assert de(dados, "address") == [MONTADO]
    assert not alheio(dados)


@pytest.mark.parametrize(
    "marca",
    [
        {"url": "sobre.html"},
        {"url": "sobre"},
        {"url": "loja.empresa.example/sobre"},
        {"url": "https://loja.empresa.example/"},
        {"@id": "#org"},
        {"@id": "https://empresa.example/#org"},
        {"@id": "urn:sintetico:org"},
    ],
)
def test_issue_293_o_mesmo_dominio_registravel_vale(marca):
    assert de(ler(org(address=ENDERECO, **marca)), "address") == [MONTADO]


def test_issue_293_limite_aceito_no_unico_sem_url_nem_id_e_lido():
    assert alheio(ler([{"@type": "WebSite"}, outra()]))


def test_issue_293_cpf_na_descricao_e_na_razao_social_sai_mascarado():
    cpf = "000.000.001-91"
    dados = ler(
        org(
            legalName=f"Fulano Sintetico {cpf}",
            description=f"Atendimento de teste pelo CPF {cpf} na cidade.",
        )
    )
    assert de(dados, "legalName") == ["Fulano Sintetico ***.***.***-**"]
    assert de(dados, "description") == [
        "Atendimento de teste pelo CPF ***.***.***-** na cidade."
    ]
    assert [d.campo.origem.trecho for d in dados.declarados] == [
        "Fulano Sintetico",
        "Atendimento de teste pelo CPF",
    ]


def test_issue_293_cnpj_na_descricao_nao_e_mascarado():
    texto = "Empresa sintetica de CNPJ 00.000.000/0001-91."
    assert de(ler(org(description=texto)), "description") == [texto]
