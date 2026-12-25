"""Claims de endereço e descrição, tipos de organização e nome de pessoa (#293)."""

import json
import logging

import pytest

from claims_site_sinteticos import ALVO, RAZAO, URL
from raio_x.claims_site import MotivoDoDescarte, propor
from raio_x.rubricas import avaliar_cobertura
from raio_x.site.extracao import extrair

ENDERECO = {"streetAddress": "Rua Sintetica, 100", "addressLocality": "Cidade Ficticia"}
MONTADO = "Rua Sintetica, 100, Cidade Ficticia"
DESCRICAO = "Empresa sintetica que presta servicos de teste."
EMPRESA = {"@type": "Organization", "legalName": RAZAO}
PESSOA = {"@type": "Person", "name": "Pessoa Sintetica"}


def html(*nos: dict) -> str:
    scripts = "".join(
        f'<script type="application/ld+json">{json.dumps(n)}</script>' for n in nos
    )
    return f"<html><head>{scripts}</head><body><p>x</p></body></html>"


def valores(campo: str, *nos: dict) -> list[str]:
    propostas = propor(extrair(URL, html(*nos)), ALVO)
    return [p.valor for p in propostas if p.campo == campo]


def test_issue_293_dois_claims_cobrem_endereco_e_apresentacao(banco):
    no = EMPRESA | {"address": ENDERECO, "description": DESCRICAO}
    resultado = banco.registrar(html(no))
    campos = {r.campo for r in resultado.registradas}
    assert {"endereco", "descricao_institucional"} <= campos
    assert resultado.descartadas == ()
    cobertura = avaliar_cobertura("clinica", banco.situacoes(resultado))
    eixos = {e.nome: e.situacao for g in cobertura.grupos for e in g.eixos}
    assert eixos["endereco_fisico"] == "coberto"
    assert eixos["apresentacao"] == "coberto"


def test_issue_293_endereco_de_terceiro_nao_e_proposto():
    evento = {"@type": "Event", "location": {"@type": "Place", "address": ENDERECO}}
    pessoa = PESSOA | {"address": ENDERECO}
    assert valores("endereco", evento, pessoa) == []
    assert valores("endereco", evento, EMPRESA | {"address": ENDERECO}) == [MONTADO]


def test_issue_293_duas_unidades_com_enderecos_diferentes_conflitam(banco):
    nos = [
        {"@type": "LocalBusiness", "address": ENDERECO},
        {"@type": "LocalBusiness", "address": {"streetAddress": "Avenida Ficticia, 2"}},
    ]
    resultado = banco.registrar(html(*nos))
    assert [r.campo for r in resultado.registradas] == ["endereco", "endereco"]
    assert {s.estado for s in banco.situacoes(resultado)} == {"conflitante"}


def test_issue_293_trecho_fora_do_snapshot_e_descartado(banco):
    no = EMPRESA | {"address": ENDERECO}
    resultado = banco.registrar(
        "<html><body><p>texto sem o endereco</p></body></html>",
        dados=extrair(URL, html(no)),
    )
    assert ("endereco", MotivoDoDescarte.TRECHO_NAO_LITERAL) in {
        (d.campo, d.motivo) for d in resultado.descartadas
    }


@pytest.mark.parametrize(
    "tipo",
    [
        "Hospital",
        "Pharmacy",
        "ClothingStore",
        "Restaurant",
        "LegalService",
        "schema:Hospital",
        "https://example.com/Restaurant",
        ["Bakery", "Coisa"],
    ],
)
def test_issue_293_subtipos_de_organizacao_propoem(tipo):
    assert valores("razao_social", EMPRESA | {"@type": tipo}) == [RAZAO]


def test_issue_293_tipo_desconhecido_e_descartado_sem_o_valor(banco):
    no = {
        "@type": "Coisa",
        "legalName": RAZAO,
        "address": ENDERECO,
        "description": DESCRICAO,
    }
    resultado = banco.registrar(html(no))
    assert {(d.campo, d.motivo) for d in resultado.descartadas} == {
        (c, MotivoDoDescarte.TIPO_DESCONHECIDO)
        for c in ("razao_social", "endereco", "descricao_institucional")
    }
    assert "Sintetic" not in repr(resultado)
    assert not {r.campo for r in resultado.registradas} & {"razao_social", "endereco"}


def test_issue_293_valor_tambem_declarado_por_tipo_aceito_nao_e_descartado(banco):
    resultado = banco.registrar(html(EMPRESA, EMPRESA | {"@type": "Coisa"}))
    assert resultado.descartadas == ()


@pytest.mark.parametrize(
    "tipo",
    [
        "person",
        "PERSON",
        "#Person",
        "https://example.com/#Person",
        "schema:person",
        "Patient",
        "Physician",
        "IndividualPhysician",
    ],
)
def test_issue_293_no_que_tambem_e_pessoa_nao_propoe(tipo):
    assert valores("razao_social", EMPRESA | {"@type": ["Organization", tipo]}) == []


def test_issue_293_physician_sozinho_nao_propoe():
    assert valores("razao_social", EMPRESA | {"@type": "Physician"}) == []


@pytest.mark.parametrize("chave", ["name", "legalName"])
def test_issue_293_nome_igual_ao_de_um_person_nao_propoe(chave):
    pessoa = {"@type": "Person", chave: RAZAO.upper()}
    assert valores("razao_social", EMPRESA, pessoa) == []
    assert valores("razao_social", EMPRESA | {"founder": pessoa}) == []
    assert valores("razao_social", EMPRESA) == [RAZAO]


def test_issue_293_no_cortado_pelo_limite_nao_propoe():
    servicos = [{"@type": "Service", "name": f"Servico {n}"} for n in range(57)]
    no = EMPRESA | {"name": "Nome Sintetico"}
    # Um `@type`, os nomes e os três campos do nó: com 57 serviços, o `legalName` é o 61º.
    assert valores("razao_social", [*servicos, no]) == []
    assert valores("razao_social", [*servicos[:56], no]) == [RAZAO]


def test_issue_293_nada_vai_para_o_log(banco, caplog):
    caplog.set_level(logging.DEBUG)
    banco.registrar(html(EMPRESA | {"@type": "Coisa", "address": ENDERECO}))
    assert "Sintetic" not in caplog.text


def test_issue_293_physicians_office_fica_fora_da_lista(banco):
    # Decisão registrada em `docs/engenharia/rubricas.md`: o consultório pode ser uma pessoa.
    no = EMPRESA | {"@type": "PhysiciansOffice", "address": ENDERECO}
    assert valores("razao_social", no) == []
    assert valores("endereco", no) == []
    resultado = banco.registrar(html(no))
    assert ("endereco", MotivoDoDescarte.TIPO_DESCONHECIDO) in {
        (d.campo, d.motivo) for d in resultado.descartadas
    }


def test_issue_293_cpf_nao_chega_ao_claim_nem_a_evidencia(banco):
    cpf = "000.000.001-91"
    no = EMPRESA | {
        "legalName": f"{RAZAO} {cpf}",
        "description": f"Atendimento sintetico pelo CPF {cpf} na cidade.",
    }
    propostas = propor(extrair(URL, html(no)), ALVO)
    assert {p.campo for p in propostas} == {"razao_social", "descricao_institucional"}
    assert not any(cpf in p.valor or cpf in p.trecho for p in propostas)
    resultado = banco.registrar(html(no))
    assert {r.campo for r in resultado.registradas} == {
        "razao_social",
        "descricao_institucional",
    }


def test_issue_293_nome_de_pessoa_com_cpf_continua_fora():
    nome = "Fulano Sintetico 000.000.001-91"
    no = EMPRESA | {"legalName": nome}
    assert valores("razao_social", no, PESSOA | {"name": nome}) == []


# ------------------------------------------------ outra organização e empresa citada (#297)

OUTRA = {"@type": "Organization", "legalName": "Outra Alheia Sintetica Ltda"}


@pytest.mark.parametrize(
    "nos",
    [
        [EMPRESA, OUTRA | {"url": "https://outra.example/"}],
        [EMPRESA | {"url": URL}, OUTRA],
        [
            EMPRESA,
            {"@type": "Event", "organizer": {"@id": "#outra"}},
            OUTRA | {"@id": "#outra"},
        ],
        [EMPRESA | {"parentOrganization": OUTRA}],
    ],
    ids=["outro-site", "url-propria", "citada", "aninhada"],
)
def test_issue_297_so_a_razao_social_da_empresa_do_site_e_registrada(banco, nos):
    resultado = banco.registrar(html(*nos))
    assert [r.campo for r in resultado.registradas] == ["razao_social"]
    assert {s.estado for s in banco.situacoes(resultado)} == {"observado"}
    assert valores("razao_social", *nos) == [RAZAO]
    assert "Alheia" not in repr(resultado)


CITADA = EMPRESA | {"@id": "#org", "address": ENDERECO, "description": DESCRICAO}
QUEM_CITA = {"@type": "WebSite", "publisher": {"@id": "#org"}}


@pytest.mark.parametrize("prefixo", ["https://", "//", ""])
@pytest.mark.parametrize("porta", ["8080", "65535", "65536", "abc", ""])
def test_issue_297_porta_da_url_da_empresa(banco, prefixo, porta):
    url = f"{prefixo}empresa.example:{porta}/sobre"
    resultado = banco.registrar(html(EMPRESA | {"url": url, "address": ENDERECO}))
    if porta in {"8080", "65535"}:
        assert {r.campo for r in resultado.registradas} == {"razao_social", "endereco"}
        assert {s.estado for s in banco.situacoes(resultado)} == {"observado"}
    else:
        assert resultado.registradas == ()
        assert set(banco.contagens().values()) == {0}


@pytest.mark.parametrize("ordem_inversa", [False, True])
def test_issue_297_citada_ao_lado_da_empresa_do_site(banco, ordem_inversa):
    propria = EMPRESA | {"url": URL, "@id": "#propria"}
    citada = OUTRA | {"@id": "#org", "address": ENDERECO}
    nos = [QUEM_CITA, citada, propria]
    if ordem_inversa:
        nos.reverse()
    resultado = banco.registrar(html(*nos))
    assert [r.campo for r in resultado.registradas] == ["razao_social"]
    assert valores("razao_social", *nos) == [RAZAO]
    assert [(d.campo, d.motivo) for d in resultado.descartadas] == [
        (c, MotivoDoDescarte.ORGANIZACAO_CITADA) for c in ("razao_social", "endereco")
    ]
    assert "Alheia" not in repr(resultado)


def test_issue_297_citada_com_mesmo_id_da_empresa_do_site(banco):
    proprio = {"@type": "Organization", "url": URL, "@id": "#org"}
    resultado = banco.registrar(html(QUEM_CITA, CITADA, proprio))
    assert {r.campo for r in resultado.registradas} == {
        "razao_social",
        "endereco",
        "descricao_institucional",
    }
    assert resultado.descartadas == ()


def test_issue_297_empresa_citada_por_id_deixa_descarte_sem_o_valor(banco):
    resultado = banco.registrar(html(QUEM_CITA, CITADA))
    assert resultado.registradas == ()
    assert [(d.campo, d.motivo) for d in resultado.descartadas] == [
        (c, MotivoDoDescarte.ORGANIZACAO_CITADA)
        for c in ("razao_social", "endereco", "descricao_institucional")
    ]
    assert "Sintetic" not in repr(resultado)


def test_issue_297_citada_que_declara_o_site_e_registrada_sem_descarte(banco):
    resultado = banco.registrar(html(QUEM_CITA, CITADA | {"url": URL}))
    assert {r.campo for r in resultado.registradas} == {
        "razao_social",
        "endereco",
        "descricao_institucional",
    }
    assert resultado.descartadas == ()


def test_issue_297_valor_da_citada_que_outra_aceita_declara_nao_e_descartado(banco):
    resultado = banco.registrar(html(QUEM_CITA, CITADA, EMPRESA))
    assert {d.campo for d in resultado.descartadas} == {
        "endereco",
        "descricao_institucional",
    }
