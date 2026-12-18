"""Testes de caracterização do guardrile.py (avaliar_url, avaliar_lote, lista_final)."""

import pytest

from raio_x.guardrails_url import (
    TLDS_INFORMATIVOS,
    avaliar_lote,
    avaliar_url,
    lista_final,
)


def test_entrada_vazia_e_bloqueada():
    r = avaliar_url("   ")
    assert r["decisao"] == "BLOQUEADA"
    assert "Entrada vazia" in r["motivos"]


def test_email_e_bloqueado_como_tipo_email():
    r = avaliar_url("contato@loja.example")
    assert r["decisao"] == "BLOQUEADA"
    assert r["tipo"] == "e-mail"


def test_handle_arroba_e_bloqueado_como_perfil_social():
    r = avaliar_url("@minhaloja")
    assert r["decisao"] == "BLOQUEADA"
    assert r["tipo"] == "perfil social"


def test_url_limpa_preserva_url_bruta_e_remove_rastreio():
    bruta = "HTTPS://WWW.GAMERLOJA-EXEMPLO.COM.BR/?utm_source=google&gclid=abc"
    r = avaliar_url(bruta)
    assert r["url_bruta"] == bruta
    assert r["url_limpa"] == "https://www.gamerloja-exemplo.com.br/"
    assert r["decisao"] == "APROVADA"


def test_parametros_nao_rastreio_sao_mantidos():
    r = avaliar_url("https://www.loja.com.br/busca?q=tenis&utm_medium=email")
    assert r["url_limpa"] == "https://www.loja.com.br/busca?q=tenis"


def test_sem_protocolo_assume_https():
    r = avaliar_url("www.gamerloja-exemplo.com.br")
    assert r["url_limpa"] == "https://www.gamerloja-exemplo.com.br/"
    assert r["decisao"] == "APROVADA"


def test_http_e_forcado_para_https():
    r = avaliar_url("http://www.gamerloja-exemplo.com.br/")
    assert r["url_limpa"].startswith("https://")


def test_protocolo_nao_permitido_e_bloqueado():
    r = avaliar_url("ftp://www.loja.com.br/")
    assert r["decisao"] == "BLOQUEADA"
    assert "Protocolo não permitido" in r["motivos"]


def test_dominio_ip_e_bloqueado():
    assert avaliar_url("https://192.168.0.1/loja")["decisao"] == "BLOQUEADA"


def test_usuario_e_senha_no_host_e_bloqueado():
    r = avaliar_url("https://banco:123@loja.example/")
    assert r["decisao"] == "BLOQUEADA"


def test_porta_incomum_e_bloqueada():
    assert avaliar_url("https://loja.com.br:8080/")["decisao"] == "BLOQUEADA"


def test_tld_reservado_e_bloqueado():
    assert avaliar_url("https://loja.example/")["decisao"] == "BLOQUEADA"


def test_dominio_da_lista_negra_do_procon_e_bloqueado():
    r = avaliar_url("https://www.123importados.com/")
    assert r["decisao"] == "BLOQUEADA"
    assert "Procon-SP" in r["motivos"]


def test_rede_social_e_bloqueada_como_perfil_social():
    r = avaliar_url("https://www.instagram.com/minhaloja")
    assert r["decisao"] == "BLOQUEADA"
    assert r["tipo"] == "perfil social"


def test_palavra_de_phishing_no_host_vai_para_revisar():
    r = avaliar_url("https://loja-login.com.br/")
    assert r["decisao"] == "REVISAR"


def test_punycode_vai_para_revisar():
    r = avaliar_url("https://xn--loja-9qa.com.br/")
    assert r["decisao"] == "REVISAR"


def test_dominio_registravel_com_br_usa_tres_rotulos():
    assert avaliar_url("https://www.loja.com.br/")["dominio"] == "loja.com.br"


def test_lote_marca_segundo_item_do_mesmo_dominio_como_duplicata():
    res = avaliar_lote(
        [
            "https://www.gamerloja-exemplo.com.br/",
            "https://gamerloja-exemplo.com.br/ofertas",
        ]
    )
    assert res[0]["decisao"] == "APROVADA"
    assert res[1]["decisao"] == "DUPLICADA"
    assert res[1]["duplicata_de"] == 1


def test_lista_final_exclui_bloqueadas_e_duplicatas():
    res = lista_final(
        [
            "https://www.gamerloja-exemplo.com.br/",
            "https://gamerloja-exemplo.com.br/ofertas",
            "contato@loja.example",
            "https://www.megaloja-exemplo.com.br/",
        ]
    )
    assert [r["dominio"] for r in res] == [
        "gamerloja-exemplo.com.br",
        "megaloja-exemplo.com.br",
    ]


@pytest.mark.parametrize(
    ("url", "dominio_esperado", "sufixo_esperado"),
    [
        ("https://minhaempresa.site/", "minhaempresa.site", ".site"),
        ("https://servicos.online/", "servicos.online", ".online"),
        ("https://instituto.org/", "instituto.org", ".org"),
        ("https://www.ongverde.org.br/", "ongverde.org.br", ".org.br"),
        ("https://portaltech.info/", "portaltech.info", ".info"),
    ],
)
def test_tlds_informativos_sao_aprovados_com_aviso_em_motivos(
    url, dominio_esperado, sufixo_esperado
):
    assert {"site", "online", "org", "org.br", "info"} == TLDS_INFORMATIVOS
    r = avaliar_url(url)
    assert r["decisao"] == "APROVADA"
    assert r["dominio"] == dominio_esperado
    assert sufixo_esperado in r["motivos"]
    assert "informativ" in r["motivos"].lower()


@pytest.mark.parametrize(
    ("url", "dominio_esperado"),
    [
        ("https://startup.io/", "startup.io"),
        ("https://agente.ai/", "agente.ai"),
        ("https://produto.app/", "produto.app"),
        ("https://codigo.dev/", "codigo.dev"),
        ("https://www.clinica-exemplo.med.br/", "clinica-exemplo.med.br"),
        ("https://rede.net/", "rede.net"),
        ("https://empresa.co/", "empresa.co"),
        ("https://sistema.tech/", "sistema.tech"),
    ],
)
def test_tlds_corporativos_saas_clinicas_sao_aprovados(url, dominio_esperado):
    r = avaliar_url(url)
    assert r["decisao"] == "APROVADA"
    assert r["dominio"] == dominio_esperado


def test_lista_final_mantem_informativos_e_nao_colide_dominios_med_br():
    res = lista_final(
        [
            "https://minhaempresa.site/",
            "https://www.ongverde.org.br/",
            "https://www.clinicaa.med.br/",
            "https://www.clinicab.med.br/",
            "https://user:pass@example.org/",
            "https://loja.test/",
        ]
    )
    assert [r["dominio"] for r in res] == [
        "minhaempresa.site",
        "ongverde.org.br",
        "clinicaa.med.br",
        "clinicab.med.br",
    ]


@pytest.mark.parametrize(
    "url",
    [
        "https://loja.example/",
        "https://loja.invalid/",
        "https://loja.test/",
        "https://loja.localhost/",
        "https://loja.local/",
    ],
)
def test_todos_tlds_reservados_rfc2606_sao_bloqueados(url):
    assert avaliar_url(url)["decisao"] == "BLOQUEADA"


def test_tld_informativo_com_phishing_ou_alerta_mantem_protecao():
    assert avaliar_url("https://user:pass@example.org/")["decisao"] == "BLOQUEADA"
    assert avaliar_url("https://login-empresa.online/")["decisao"] == "REVISAR"
    assert avaliar_url("https://123clinica.org/")["decisao"] == "REVISAR"
    assert avaliar_url("https://xn--clinica-9qa.info/")["decisao"] == "REVISAR"
