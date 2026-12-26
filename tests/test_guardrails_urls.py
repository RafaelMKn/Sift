"""Testes de caracterização do guardrile.py (avaliar_url, avaliar_lote, lista_final)."""

import json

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
    bruta = "HTTPS://WWW.EXAMPLE-GAMERLOJA.COM.BR/?utm_source=google&gclid=abc"
    r = avaliar_url(bruta)
    assert r["url_bruta"] == bruta
    assert r["url_limpa"] == "https://www.example-gamerloja.com.br/"
    assert r["decisao"] == "APROVADA"


def test_parametros_nao_rastreio_sao_mantidos():
    r = avaliar_url("https://www.example.com.br/busca?q=tenis&utm_medium=email")
    assert r["url_limpa"] == "https://www.example.com.br/busca?q=tenis"


def test_sem_protocolo_assume_https():
    r = avaliar_url("www.example-gamerloja.com.br")
    assert r["url_limpa"] == "https://www.example-gamerloja.com.br/"
    assert r["decisao"] == "APROVADA"


def test_http_e_forcado_para_https():
    r = avaliar_url("http://www.example-gamerloja.com.br/")
    assert r["url_limpa"].startswith("https://")


def test_protocolo_nao_permitido_e_bloqueado():
    r = avaliar_url("ftp://www.example.com.br/")
    assert r["decisao"] == "BLOQUEADA"
    assert "Protocolo não permitido" in r["motivos"]


def test_dominio_ip_e_bloqueado():
    assert avaliar_url("https://192.168.0.1/loja")["decisao"] == "BLOQUEADA"


def test_usuario_e_senha_no_host_e_bloqueado():
    r = avaliar_url("https://banco:123@loja.example/")
    assert r["decisao"] == "BLOQUEADA"


def test_porta_incomum_e_bloqueada():
    assert avaliar_url("https://example.com.br:8080/")["decisao"] == "BLOQUEADA"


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
    r = avaliar_url("https://example-login.com.br/")
    assert r["decisao"] == "REVISAR"


def test_punycode_vai_para_revisar():
    r = avaliar_url("https://xn--example-9qa.com.br/")
    assert r["decisao"] == "REVISAR"


def test_dominio_registravel_com_br_usa_tres_rotulos():
    assert avaliar_url("https://www.example.com.br/")["dominio"] == "example.com.br"


def test_lote_marca_segundo_item_do_mesmo_dominio_como_duplicata():
    res = avaliar_lote(
        [
            "https://www.example-gamerloja.com.br/",
            "https://example-gamerloja.com.br/ofertas",
        ]
    )
    assert res[0]["decisao"] == "APROVADA"
    assert res[1]["decisao"] == "DUPLICADA"
    assert res[1]["duplicata_de"] == 1


def test_lista_final_exclui_bloqueadas_e_duplicatas():
    res = lista_final(
        [
            "https://www.example-gamerloja.com.br/",
            "https://example-gamerloja.com.br/ofertas",
            "contato@loja.example",
            "https://www.example-megaloja.com.br/",
        ]
    )
    assert [r["dominio"] for r in res] == [
        "example-gamerloja.com.br",
        "example-megaloja.com.br",
    ]


@pytest.mark.parametrize(
    ("url", "dominio_esperado", "sufixo_esperado"),
    [
        ("https://example.site/", "example.site", ".site"),
        ("https://example.online/", "example.online", ".online"),
        ("https://example.org/", "example.org", ".org"),
        ("https://www.example.org.br/", "example.org.br", ".org.br"),
        ("https://example.info/", "example.info", ".info"),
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
        ("https://example.io/", "example.io"),
        ("https://example.ai/", "example.ai"),
        ("https://example.app/", "example.app"),
        ("https://example.dev/", "example.dev"),
        ("https://www.example.med.br/", "example.med.br"),
        ("https://example.net/", "example.net"),
        ("https://example.co/", "example.co"),
        ("https://example.tech/", "example.tech"),
    ],
)
def test_tlds_corporativos_saas_clinicas_sao_aprovados(url, dominio_esperado):
    r = avaliar_url(url)
    assert r["decisao"] == "APROVADA"
    assert r["dominio"] == dominio_esperado


def test_lista_final_mantem_informativos_e_nao_colide_dominios_med_br():
    res = lista_final(
        [
            "https://example.site/",
            "https://www.example.org.br/",
            "https://www.example-a.med.br/",
            "https://www.example-b.med.br/",
            "https://user:pass@example.org/",
            "https://loja.test/",
        ]
    )
    assert [r["dominio"] for r in res] == [
        "example.site",
        "example.org.br",
        "example-a.med.br",
        "example-b.med.br",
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
    assert avaliar_url("https://example-login.online/")["decisao"] == "REVISAR"
    assert avaliar_url("https://123example.org/")["decisao"] == "REVISAR"
    assert avaliar_url("https://xn--example-9qa.info/")["decisao"] == "REVISAR"


MOTIVO_ILEGIVEL = "URL malformada: não foi possível interpretar"


@pytest.mark.parametrize("prefixo", ["https://", ""], ids=["com", "sem-protocolo"])
@pytest.mark.parametrize(
    "resto",
    [
        "[::1/x",
        "loja.example.com]/x",
        "[loja.example.com]/x",
        "exemplo.invalid:abc",
        "loja.example.com:65536",
        "loja\u2100.example.com/",
    ],
    ids=[
        "colchete-sem-fechar",
        "colchete-sem-abrir",
        "colchete-sem-ipv6",
        "porta-nao-numerica",
        "porta-acima-do-limite",
        "normalizacao-unicode",
    ],
)
def test_issue_280_url_que_nao_se_interpreta_sai_bloqueada(prefixo, resto):
    bruta = prefixo + resto
    assert avaliar_url(bruta) == {
        "url_bruta": bruta,
        "url_limpa": "",
        "dominio": "",
        "tipo": "",
        "decisao": "BLOQUEADA",
        "motivos": MOTIVO_ILEGIVEL,
    }


def test_issue_280_motivo_nao_repete_url_nem_credencial():
    usuario, senha = "pessoa-ficticia", "valor-ficticio"
    bruta = "https://" + usuario + ":" + senha + "@loja.example.com:abc/"
    r = avaliar_url(bruta)
    assert r["url_bruta"] == bruta
    assert r["motivos"] == MOTIVO_ILEGIVEL


@pytest.mark.parametrize(
    ("bruta", "url_limpa", "decisao", "motivos"),
    [
        (
            "https://loja.example.com:443/x",
            "https://loja.example.com/x",
            "APROVADA",
            "",
        ),
        (
            "https://loja.example.com:65535/",
            "https://loja.example.com/",
            "BLOQUEADA",
            "Porta incomum: 65535",
        ),
        (
            "https://[2001:db8::1]/",
            "https://2001:db8::1/",
            "BLOQUEADA",
            "Domínio é um endereço IP; Domínio com formato inválido; "
            "Domínio começa com números (padrão comum em lojas falsas)",
        ),
        (
            "https://loja-ação.example.com/",
            "https://loja-ação.example.com/",
            "BLOQUEADA",
            "Domínio com formato inválido",
        ),
    ],
    ids=["porta-443", "porta-no-limite", "ipv6", "acentuado"],
)
def test_issue_280_url_bem_formada_mantem_o_resultado(
    bruta, url_limpa, decisao, motivos
):
    r = avaliar_url(bruta)
    assert (r["url_limpa"], r["decisao"], r["motivos"]) == (url_limpa, decisao, motivos)


def test_issue_280_linha_malformada_nao_altera_as_outras_do_lote():
    primeira = "https://www.example-gamerloja.com.br/"
    terceira = "https://example-gamerloja.com.br/ofertas"
    sem_ruim = avaliar_lote([primeira, terceira])

    com_ruim = avaliar_lote([primeira, "https://[::1/x", terceira])

    assert len(com_ruim) == 3
    assert [com_ruim[0], com_ruim[2]] == sem_ruim
    assert com_ruim[1]["decisao"] == "BLOQUEADA"
    assert com_ruim[1]["duplicata_de"] == ""
    assert com_ruim[2]["decisao"] == "DUPLICADA"


def test_issue_280_linhas_malformadas_repetidas_nao_viram_duplicata():
    res = avaliar_lote(["https://[::1/x", "https://[::1/x"])
    assert [(r["decisao"], r["duplicata_de"]) for r in res] == [("BLOQUEADA", "")] * 2


@pytest.mark.parametrize(
    "url",
    [
        "https://marcador\ud800.example.com/",
        "https://example.com/marcador\udfff",
        "https://example.com/?q=marcador\ud800",
        "https://example.com/?utm_source=marcador\udfff",
        "https://example.com/#marcador\ud800",
    ],
    ids=["host", "caminho", "consulta", "rastreio", "fragmento"],
)
def test_issue_290_unicode_invalido_nao_vaza_nem_interrompe(url, tmp_path):
    resultado = avaliar_url(url)
    assert resultado == {
        "url_bruta": "[URL omitida]",
        "url_limpa": "",
        "dominio": "",
        "tipo": "",
        "decisao": "BLOQUEADA",
        "motivos": MOTIVO_ILEGIVEL,
    }
    arquivo = tmp_path / "resultado.json"
    arquivo.write_text(json.dumps(resultado, ensure_ascii=False), encoding="utf-8")
    assert json.loads(arquivo.read_text(encoding="utf-8")) == resultado
    assert avaliar_url(resultado["url_bruta"]) == resultado


def test_issue_290_acento_e_emoji_preservam_resultado():
    url = "https://example.com/?q=café😀"
    assert avaliar_url(url) == {
        "url_bruta": url,
        "url_limpa": "https://example.com/?q=caf%C3%A9%F0%9F%98%80",
        "dominio": "example.com",
        "tipo": "site",
        "decisao": "APROVADA",
        "motivos": "",
    }
