"""Proposta pura de Claims a partir de `DadosDoSite` (#283)."""

import json

import pytest
from claims_site_sinteticos import (
    ALVO,
    EMAIL_1,
    RAZAO,
    URL,
    pagina,
)

from raio_x.claims_site import CAMPOS_PROPOSTOS, propor
from raio_x.empresas import Alvo
from raio_x.evidencias import EvidenciaInvalida
from raio_x.rubricas import rubrica_padrao
from raio_x.site.extracao import DadosDoSite, extrair

pytestmark = pytest.mark.contrato


def test_issue_283_propoe_so_o_que_a_pagina_traz_com_trecho_e_url():
    html = pagina(extra='<a href="https://wa.me/5511955550103">WhatsApp</a>')
    propostas = propor(extrair(URL, html), ALVO)
    assert [(p.campo, p.valor) for p in propostas] == [
        ("cnpj", "11222333000181"),
        ("razao_social", RAZAO),
        ("telefone", "551155550101"),
        ("telefone", "5511955550103"),
        ("email", EMAIL_1),
        ("perfil_social", "instagram/empresasintetica"),
    ]
    assert all(p.url == URL and p.trecho and p.alvo == ALVO for p in propostas)


def test_issue_283_campos_propostos_existem_na_rubrica():
    da_rubrica = {c for g in rubrica_padrao().grupos for e in g.eixos for c in e.campos}
    assert set(CAMPOS_PROPOSTOS) <= da_rubrica


def test_issue_283_pagina_sem_campo_nao_propoe_nada():
    html = "<html><body><p>Ola, mundo sintetico.</p></body></html>"
    assert propor(extrair(URL, html), ALVO) == ()


def test_issue_283_nada_e_inferido_da_aparencia_do_site():
    extra = (
        "<h2>Nossa equipe</h2><p>Faturamos muito, somos 500 pessoas e respondemos "
        "em 1 hora.</p>"
    )
    campos = {p.campo for p in propor(extrair(URL, pagina(extra=extra)), ALVO)}
    assert campos <= set(CAMPOS_PROPOSTOS)


def test_issue_283_nome_de_exibicao_nao_vira_razao_social():
    propostas = propor(extrair(URL, pagina(razao=None)), ALVO)
    assert "razao_social" not in {p.campo for p in propostas}


def _razoes(no):
    script = f'<script type="application/ld+json">{json.dumps(no)}</script>'
    html = f"<html><head>{script}</head><body></body></html>"
    propostas = propor(extrair(URL, html), ALVO)
    return [p.valor for p in propostas if p.campo == "razao_social"]


PESSOA = {"@type": "Person", "legalName": "Pessoa Sintetica"}
EMPRESA = {"@type": "Organization", "legalName": RAZAO}


@pytest.mark.parametrize(
    ("no", "esperado"),
    [
        (EMPRESA, [RAZAO]),
        (PESSOA, []),
        (EMPRESA | {"founder": PESSOA}, [RAZAO]),
        # Desde a #297, só a organização que a página escolhe; a aninhada fica fora.
        (PESSOA | {"worksFor": EMPRESA}, []),
        (PESSOA | {"@type": "schema:Person"}, []),
        (PESSOA | {"@type": ["Person", "Organization"]}, []),
        (PESSOA | {"@type": ["Person", "LocalBusiness"]}, []),
        (EMPRESA | {"@type": "Patient"}, []),
        (EMPRESA | {"@type": "schema:MedicalClinic"}, [RAZAO]),
    ],
)
def test_issue_283_nome_legal_so_vale_em_no_de_organizacao(no, esperado):
    assert _razoes(no) == esperado


def test_issue_283_o_mesmo_telefone_como_telefone_e_whatsapp_sai_uma_vez():
    html = pagina(extra='<a href="https://wa.me/551155550101">WhatsApp</a>')
    telefones = [p for p in propor(extrair(URL, html), ALVO) if p.campo == "telefone"]
    assert len(telefones) == 1


def test_issue_283_repr_nao_traz_valor_extraido():
    texto = repr(propor(extrair(URL, pagina()), ALVO))
    for valor in ("11222333000181", RAZAO, "5555", "empresasintetica", URL):
        assert valor not in texto


@pytest.mark.parametrize(
    ("dados", "alvo"),
    [
        (None, ALVO),
        ("segredo", ALVO),
        (DadosDoSite(URL), None),
        (DadosDoSite(URL), Alvo("segredo", "x")),
        (DadosDoSite(URL), Alvo("company", " ")),
    ],
)
def test_issue_283_entrada_fora_do_contrato_e_recusada_sem_eco(dados, alvo):
    with pytest.raises(EvidenciaInvalida) as recusa:
        propor(dados, alvo)
    assert "segredo" not in str(recusa.value)
