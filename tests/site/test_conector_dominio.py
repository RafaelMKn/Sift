"""Domínio oficial por evidência (#171): ambíguo vai para a revisão humana, sem escolha sozinho."""

import pytest
from site_conector import CNPJ, CNPJ_OUTRO, ambiente, formatado, html, site_completo
from transporte_falso import pagina

from raio_x.site.conector import Indicio, Situacao, decidir_dominio_oficial
from raio_x.site.extracao import DadosDoSite, extrair

A, B = "example.com", "example.org"


def dados(url: str, corpo: str = "", *, json_ld: str = "") -> list[DadosDoSite]:
    pagina_html = html(f"<h1>Início</h1><p>{corpo}</p>{json_ld}").decode("utf-8")
    return [extrair(url, pagina_html)]


def com_cnpj(url: str, cnpj: str = CNPJ) -> list[DadosDoSite]:
    return dados(url, f"Empresa Ltda — CNPJ {formatado(cnpj)}")


def sem_cnpj(url: str) -> list[DadosDoSite]:
    return dados(url, "Atendimento de segunda a sexta.")


def json_ld_com_url(url: str, alvo: str) -> list[DadosDoSite]:
    bloco = (
        '<script type="application/ld+json">'
        f'{{"@type": "Organization", "name": "Empresa", "url": "https://{alvo}/"}}'
        "</script>"
    )
    return dados(url, json_ld=bloco)


def json_ld_com_tax_id(url: str, cnpj: str) -> list[DadosDoSite]:
    bloco = (
        '<script type="application/ld+json">'
        f'{{"@type": "Organization", "name": "Empresa", "taxID": "{cnpj}"}}'
        "</script>"
    )
    return dados(url, json_ld=bloco)


def test_um_so_dominio_com_o_cnpj_do_alvo_e_o_oficial():
    r = decidir_dominio_oficial(
        {A: com_cnpj(f"https://{A}/"), B: sem_cnpj(f"https://{B}/")}, cnpj=CNPJ
    )
    assert (r.situacao, r.dominio, r.motivo) == (Situacao.OFICIAL, A, "cnpj_na_pagina")
    assert Indicio.CNPJ_NA_PAGINA in r.indicios[A]


def test_o_tax_id_do_json_ld_conta_como_o_cnpj_na_pagina():
    r = decidir_dominio_oficial(
        {A: json_ld_com_tax_id(f"https://{A}/", CNPJ), B: sem_cnpj(f"https://{B}/")},
        cnpj=CNPJ,
    )
    assert (r.situacao, r.dominio) == (Situacao.OFICIAL, A)


def test_dois_dominios_com_o_mesmo_cnpj_vao_para_a_revisao_humana():
    r = decidir_dominio_oficial(
        {A: com_cnpj(f"https://{A}/"), B: com_cnpj(f"https://{B}/")}, cnpj=CNPJ
    )
    assert (r.situacao, r.dominio, r.motivo) == (
        Situacao.REVISAO_HUMANA,
        None,
        "mais_de_um_dominio_com_o_cnpj",
    )


def test_catalogo_e_pagina_que_apontam_dominios_diferentes_vao_para_a_revisao_humana():
    r = decidir_dominio_oficial(
        {A: sem_cnpj(f"https://{A}/"), B: com_cnpj(f"https://{B}/")},
        cnpj=CNPJ,
        dominios_do_catalogo=[A],
    )
    assert (r.situacao, r.dominio, r.motivo) == (
        Situacao.REVISAO_HUMANA,
        None,
        "evidencias_apontam_dominios_diferentes",
    )


def test_catalogo_e_pagina_que_apontam_o_mesmo_dominio_o_confirmam():
    r = decidir_dominio_oficial(
        {A: com_cnpj(f"https://{A}/"), B: sem_cnpj(f"https://{B}/")},
        cnpj=CNPJ,
        dominios_do_catalogo=[A],
    )
    assert (r.situacao, r.dominio) == (Situacao.OFICIAL, A)
    assert set(r.indicios[A]) == {Indicio.CATALOGO, Indicio.CNPJ_NA_PAGINA}


def test_pagina_com_o_cnpj_de_outra_empresa_e_descartada():
    r = decidir_dominio_oficial(
        {A: com_cnpj(f"https://{A}/", CNPJ_OUTRO), B: com_cnpj(f"https://{B}/")},
        cnpj=CNPJ,
    )
    assert (r.situacao, r.dominio) == (Situacao.OFICIAL, B)
    assert Indicio.CNPJ_DIVERGENTE in r.indicios[A]


def test_todos_os_candidatos_divergentes_vao_para_a_revisao_humana():
    r = decidir_dominio_oficial({A: com_cnpj(f"https://{A}/", CNPJ_OUTRO)}, cnpj=CNPJ)
    assert (r.situacao, r.motivo) == (Situacao.REVISAO_HUMANA, "cnpj_divergente")


@pytest.mark.parametrize(
    ("candidatos", "catalogo", "situacao", "dominio", "motivo"),
    [
        (
            {A: sem_cnpj(f"https://{A}/")},
            [A],
            Situacao.OFICIAL,
            A,
            "unico_candidato_declarado",
        ),
        (
            {A: json_ld_com_url(f"https://{A}/", A)},
            [],
            Situacao.OFICIAL,
            A,
            "unico_candidato_declarado",
        ),
        (
            {A: sem_cnpj(f"https://{A}/")},
            [],
            Situacao.SEM_EVIDENCIA,
            None,
            "sem_evidencia",
        ),
        ({}, [], Situacao.SEM_EVIDENCIA, None, "sem_candidato"),
        (
            {A: sem_cnpj(f"https://{A}/"), B: sem_cnpj(f"https://{B}/")},
            [A],
            Situacao.REVISAO_HUMANA,
            None,
            "candidatos_ambiguos",
        ),
        (
            {A: sem_cnpj(f"https://{A}/"), B: sem_cnpj(f"https://{B}/")},
            [],
            Situacao.REVISAO_HUMANA,
            None,
            "candidatos_sem_evidencia",
        ),
    ],
)
def test_sem_cnpj_do_alvo_vale_so_o_unico_candidato_declarado(
    candidatos, catalogo, situacao, dominio, motivo
):
    r = decidir_dominio_oficial(candidatos, dominios_do_catalogo=catalogo)
    assert (r.situacao, r.dominio, r.motivo) == (situacao, dominio, motivo)


def test_cnpj_do_alvo_que_nao_confere_e_ignorado_como_alvo():
    r = decidir_dominio_oficial({A: com_cnpj(f"https://{A}/")}, cnpj="11111111111111")
    assert r.situacao is Situacao.SEM_EVIDENCIA


# ------------------------------------------------------------- lendo os sites de verdade
def test_dois_sites_que_mostram_o_cnpj_vao_para_a_revisao_humana_sem_escolher():
    rotas = {
        **site_completo("https://example.com"),
        **site_completo("https://example.org"),
    }
    r = ambiente(rotas).conector().resolver_dominio_oficial([A, B], cnpj=CNPJ)
    assert (r.situacao, r.dominio) == (Situacao.REVISAO_HUMANA, None)


def test_so_um_site_mostra_o_cnpj_e_ele_e_o_oficial():
    rotas = {
        **site_completo("https://example.com"),
        "https://example.org/": pagina(html("<h1>Outro</h1><p>Loja de roupas.</p>")),
    }
    r = (
        ambiente(rotas)
        .conector()
        .resolver_dominio_oficial([A, B, A], cnpj=CNPJ, dominios_do_catalogo=[A])
    )
    assert (r.situacao, r.dominio) == (Situacao.OFICIAL, A)


def test_candidatos_demais_sao_recusados_antes_de_buscar():
    amb = ambiente()
    nomes = [f"site{n}.test" for n in range(6)]
    with pytest.raises(ValueError, match="limite"):
        amb.conector().resolver_dominio_oficial(nomes, cnpj=CNPJ)
    assert amb.servidor.pedidos == []
