"""Um teste por campo da extração do site, com a origem de cada valor (#170)."""

import pytest
from raio_x.site.extracao import extrair

from site_sintetico import (
    CNPJ_JSON_LD,
    CNPJ_RODAPE,
    URL_COMPLETA,
    ler,
    por_valor,
    valores,
)


@pytest.fixture(scope="module")
def dados():
    return extrair(URL_COMPLETA, ler("pagina_completa.html"))


def test_a_pagina_completa_traz_a_url_e_todos_os_campos(dados):
    assert dados.url == URL_COMPLETA
    for nome in (
        "json_ld",
        "cnpjs",
        "servicos",
        "links_institucionais",
        "emails",
        "telefones",
        "whatsapps",
    ):
        assert getattr(dados, nome), nome


def test_json_ld_traz_tipo_nome_e_contatos_com_origem(dados):
    por_rotulo = {c.rotulo: c for c in dados.json_ld}
    tipos = [c.valor for c in dados.json_ld if c.rotulo == "@type"]
    assert tipos == ["LocalBusiness", "Offer", "Service"]
    nome = por_rotulo["LocalBusiness.name"]
    assert nome.valor == "Clínica Exemplo"
    assert nome.origem.url == URL_COMPLETA
    assert nome.origem.seletor == 'script[type="application/ld+json"]'
    assert nome.origem.trecho == "Clínica Exemplo"
    assert por_rotulo["LocalBusiness.legalName"].valor == "Clínica Exemplo Ltda"
    assert por_rotulo["LocalBusiness.email"].valor == "json@clinica.example"
    assert por_rotulo["LocalBusiness.telephone"].valor == "+55 21 3333-4444"
    assert por_rotulo["LocalBusiness.url"].valor == "https://www.clinica.example/"
    assert (
        por_rotulo["LocalBusiness.sameAs"].valor
        == "https://perfil.example/clinicaexemplo"
    )


def test_cnpj_valido_vem_do_json_ld_e_do_texto_com_origem(dados):
    assert valores(dados.cnpjs) == [CNPJ_JSON_LD, CNPJ_RODAPE]
    do_json_ld = por_valor(dados.cnpjs, CNPJ_JSON_LD)
    assert do_json_ld.origem.seletor == 'script[type="application/ld+json"]'
    rodape = por_valor(dados.cnpjs, CNPJ_RODAPE)
    assert rodape.origem.url == URL_COMPLETA
    assert rodape.origem.seletor == "body > footer > p"
    assert rodape.origem.trecho == "Clínica Exemplo Ltda — CNPJ 90.000.002/0001-73"


def test_servicos_saem_da_lista_sob_o_titulo_e_do_json_ld(dados):
    assert valores(dados.servicos) == [
        "Fisioterapia ortopédica",
        "Pilates clínico",
        "Avaliação postural",
        "Consulta de rotina",
    ]
    assert "Plano Alfa" not in valores(dados.servicos)
    primeiro = dados.servicos[0]
    assert primeiro.origem.seletor == "main > ul > li"
    assert primeiro.origem.trecho == "Fisioterapia ortopédica"
    assert dados.servicos[-1].origem.seletor == 'script[type="application/ld+json"]'


@pytest.mark.parametrize("id_da_secao", ["servicos", "services", "solucoes"])
@pytest.mark.parametrize("tag", ["section", "div"])
def test_servicos_da_secao_com_id_e_sem_titulo(id_da_secao, tag):
    html = (
        f'<html><body><{tag} id="{id_da_secao}" class="x" data-a="b" onclick="f()">'
        "<ul><li>Fisioterapia ortopédica</li><li>Pilates clínico</li></ul>"
        f"</{tag}><ul><li>Fora da seção</li></ul></body></html>"
    )
    dados = extrair(URL_COMPLETA, html)
    assert valores(dados.servicos) == ["Fisioterapia ortopédica", "Pilates clínico"]
    assert dados.servicos[0].origem.url == URL_COMPLETA
    assert dados.servicos[0].origem.seletor == f"{tag} > ul > li"
    assert dados.servicos[0].origem.trecho == "Fisioterapia ortopédica"


def test_id_de_secao_que_nao_e_de_servicos_nao_vira_servico():
    html = (
        '<html><body><section id="depoimentos"><ul><li>Gostei</li></ul>'
        "</section></body></html>"
    )
    assert extrair(URL_COMPLETA, html).servicos == ()


def test_secao_de_servicos_removida_pela_limpeza_nao_vaza():
    html = (
        '<html><body><noscript><section id="servicos"><ul><li>Escondido</li></ul>'
        '</section></noscript><template><div id="services"><ul><li>Molde</li></ul>'
        "</div></template></body></html>"
    )
    assert extrair(URL_COMPLETA, html).servicos == ()


def test_links_institucionais_sao_as_paginas_do_proprio_site(dados):
    assert valores(dados.links_institucionais) == [
        "https://www.clinica.example/sobre",
        "https://www.clinica.example/contato",
        "https://www.clinica.example/politica-de-privacidade",
    ]
    sobre = dados.links_institucionais[0]
    assert sobre.origem.seletor == "a[href]"
    assert sobre.origem.trecho == "Quem somos"


def test_link_de_rede_social_nao_e_agregador_nem_institucional(dados):
    assert dados.links_agregadores == ()
    assert "instagram.com" not in " ".join(valores(dados.links_institucionais))


def test_email_vem_do_json_ld_e_do_mailto_sem_a_consulta(dados):
    assert valores(dados.emails) == ["json@clinica.example", "contato@clinica.example"]
    contato = por_valor(dados.emails, "contato@clinica.example")
    assert contato.origem.seletor == 'a[href^="mailto:"]'
    assert contato.origem.trecho == "mailto:contato@clinica.example?subject=Oi"


def test_telefone_vem_do_json_ld_do_tel_e_do_texto_em_e164(dados):
    assert sorted(valores(dados.telefones)) == [
        "552133334444",
        "552133335555",
        "5521988887777",
    ]
    do_tel = por_valor(dados.telefones, "552133335555")
    assert do_tel.origem.seletor == 'a[href^="tel:"]'
    assert por_valor(dados.telefones, "552133334444").origem.seletor == (
        'script[type="application/ld+json"]'
    )


def test_whatsapp_declarado_vem_do_texto_e_do_link_com_numero(dados):
    assert sorted(valores(dados.whatsapps)) == ["5521977776666", "5521988887777"]
    do_link = por_valor(dados.whatsapps, "5521977776666")
    assert do_link.origem.seletor == 'a[href*="wa.me"]'
    assert do_link.origem.trecho == "Chamar no zap"
    do_texto = por_valor(dados.whatsapps, "5521988887777")
    assert do_texto.origem.seletor == "body > footer > p"
    assert do_texto.origem.trecho == "WhatsApp: (21) 98888-7777"


def test_campo_nao_encontrado_fica_ausente():
    vazio = extrair(URL_COMPLETA, "<html><body><p>Olá</p></body></html>")
    assert vazio.url == URL_COMPLETA
    for nome in (
        "json_ld",
        "cnpjs",
        "servicos",
        "links_institucionais",
        "links_agregadores",
        "emails",
        "telefones",
        "whatsapps",
    ):
        assert getattr(vazio, nome) == (), nome


def test_a_extracao_e_deterministica():
    html = ler("pagina_completa.html")
    assert extrair(URL_COMPLETA, html) == extrair(URL_COMPLETA, html)
