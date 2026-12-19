"""Regras de identidade da ADR 0010 (nomes, CNPJ, recursos) e matriz de validação."""

import socket

import pytest
from publicsuffixlist import PublicSuffixList

from sinteticos import (
    CNPJ_FILIAL,
    CNPJ_HOMONIMO,
    CNPJ_MATRIZ,
    CNPJ_OUTRA_FILIAL,
    CNPJ_OUTRA_MATRIZ,
    CNPJ_RAIZ_NORTE_SUL,
)
from raio_x import empresas
from raio_x.empresas import (
    IdentidadeInvalida,
    cnpj_raiz_de,
    normalizar_cnpj,
    normalizar_cnpj_raiz,
    normalizar_nome,
    normalizar_recurso,
    validar_workspace,
)

_USUARIO = "usuario"


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("15.740.317/0001-31", CNPJ_MATRIZ),
        (CNPJ_MATRIZ, CNPJ_MATRIZ),
        (f"  {CNPJ_FILIAL}  ", CNPJ_FILIAL),
        ("28.745.631/0001-59", CNPJ_OUTRA_MATRIZ),
        (CNPJ_OUTRA_FILIAL, CNPJ_OUTRA_FILIAL),
        (CNPJ_HOMONIMO, CNPJ_HOMONIMO),
    ],
)
def test_cnpj_valido_e_normalizado_para_14_digitos(entrada, esperado):
    assert normalizar_cnpj(entrada) == esperado


@pytest.mark.parametrize(
    "entrada",
    [
        "15740317000132",  # dígito verificador errado
        "15740317000141",  # dígito verificador errado
        "1574031700013",  # 13 dígitos
        "157403170001311",  # 15 dígitos
        "1574031700013A",  # letra
        "11111111111111",  # dígitos repetidos
        "00000000000000",
        "",
        "   ",
        "15.740.317/0001",
    ],
)
def test_cnpj_invalido_e_recusado_sem_ecoar_o_valor(entrada):
    with pytest.raises(IdentidadeInvalida) as erro:
        normalizar_cnpj(entrada)
    assert "cnpj" in str(erro.value).lower()
    if entrada.strip():
        assert entrada.strip() not in str(erro.value)


def test_cnpj_raiz_sai_dos_8_primeiros_digitos():
    assert cnpj_raiz_de(CNPJ_MATRIZ) == CNPJ_RAIZ_NORTE_SUL
    assert cnpj_raiz_de(CNPJ_FILIAL) == CNPJ_RAIZ_NORTE_SUL
    assert normalizar_cnpj_raiz("15.740.317") == CNPJ_RAIZ_NORTE_SUL


@pytest.mark.parametrize(
    "entrada", ["1574031", "157403170", "1574031A", "", "15.740.317/0001"]
)
def test_cnpj_raiz_invalida_e_recusada(entrada):
    with pytest.raises(IdentidadeInvalida):
        normalizar_cnpj_raiz(entrada)


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("Empresa Exemplo", "empresa exemplo"),
        ("  Empresa   EXEMPLO\tLtda. ", "empresa exemplo ltda."),
        ("Café Ação São João", "cafe acao sao joao"),
        ("ＥＭＰＲＥＳＡ", "empresa"),
    ],
)
def test_nome_normalizado_para_alias(entrada, esperado):
    assert normalizar_nome(entrada) == esperado


@pytest.mark.parametrize("entrada", ["", "   ", "\t\n"])
def test_nome_vazio_e_recusado(entrada):
    with pytest.raises(IdentidadeInvalida):
        normalizar_nome(entrada)


@pytest.mark.parametrize(
    ("tipo", "entrada", "esperado"),
    [
        ("dominio", "example.com", "example.com"),
        ("dominio", " WWW.Example.COM. ", "example.com"),
        # ADR 0010: a chave do tipo domínio é o domínio registrável (eTLD+1).
        ("dominio", "loja.example.com", "example.com"),
        ("dominio", "a.b.loja.example.com", "example.com"),
        ("dominio", "exemplo-um.example.org", "example.org"),
        ("dominio", "example.com.br", "example.com.br"),
        ("dominio", "www.example.com.br", "example.com.br"),
        ("dominio", "loja.example.com.br", "example.com.br"),
        ("dominio", "LOJA.Example.Com.BR.", "example.com.br"),
        ("dominio", "açaí.example.com", "example.com"),
        ("dominio", "xn--ao-zia.example.com.br", "example.com.br"),
        (
            "url_canonica",
            "HTTPS://Example.com/contato#topo",
            "https://example.com/contato",
        ),
        ("url_canonica", "http://example.com", "http://example.com"),
        ("perfil_plataforma", "LinkedIn/Empresa-Exemplo", "linkedin/empresa-exemplo"),
        ("perfil_plataforma", "instagram/exemplo_oficial", "instagram/exemplo_oficial"),
    ],
)
def test_recurso_canonico(tipo, entrada, esperado):
    assert normalizar_recurso(tipo, entrada) == esperado


@pytest.mark.parametrize(
    "entrada",
    ["example.com", "www.example.com", "loja.example.com", "a.b.example.com"],
)
def test_issue_141_hosts_do_mesmo_registravel_dao_a_mesma_chave(entrada):
    assert normalizar_recurso("dominio", entrada) == "example.com"


@pytest.mark.parametrize(
    "entrada",
    ["example.com.br", "www.example.com.br", "loja.example.com.br"],
)
def test_issue_141_sufixo_composto_vale_pelo_registravel(entrada):
    assert normalizar_recurso("dominio", entrada) == "example.com.br"


def test_issue_141_registraveis_diferentes_dao_chaves_diferentes():
    entradas = [
        "example.com",
        "example.org",
        "example.net",
        "example.com.br",
        "www.example.org",
    ]
    chaves = [normalizar_recurso("dominio", e) for e in entradas]
    assert len(set(chaves[:-1])) == len(entradas) - 1
    assert chaves[-1] == chaves[1]


def test_issue_141_nao_ha_equivalencia_entre_com_e_com_br():
    assert normalizar_recurso("dominio", "example.com") != normalizar_recurso(
        "dominio", "example.com.br"
    )


def test_issue_141_sufixo_privado_isola_cada_cliente(monkeypatch):
    """Um sufixo privado da lista (hospedagem compartilhada) não junta clientes distintos."""
    lista = PublicSuffixList(
        [
            "// ===BEGIN ICANN DOMAINS===",
            "com",
            "// ===END ICANN DOMAINS===",
            "// ===BEGIN PRIVATE DOMAINS===",
            "hospedagem.example.com",
            "// ===END PRIVATE DOMAINS===",
        ],
        accept_unknown=False,
    )
    monkeypatch.setattr(empresas, "_sufixos_publicos", lambda: lista)
    assert (
        normalizar_recurso("dominio", "www.cliente-um.hospedagem.example.com")
        == "cliente-um.hospedagem.example.com"
    )
    assert (
        normalizar_recurso("dominio", "cliente-dois.hospedagem.example.com")
        == "cliente-dois.hospedagem.example.com"
    )
    assert normalizar_recurso("dominio", "loja.example.com") == "example.com"


def test_issue_141_resolve_sufixos_sem_acessar_a_rede(monkeypatch):
    """A lista é a do pacote, lida do disco: qualquer socket aberto falha o teste."""

    def sem_rede(*_args, **_kwargs):
        raise AssertionError("acesso à rede ao resolver o sufixo público")

    monkeypatch.setattr(socket, "socket", sem_rede)
    monkeypatch.setattr(socket, "create_connection", sem_rede)
    monkeypatch.setattr(socket, "getaddrinfo", sem_rede)
    empresas._sufixos_publicos.cache_clear()
    try:
        assert normalizar_recurso("dominio", "loja.example.com.br") == "example.com.br"
    finally:
        empresas._sufixos_publicos.cache_clear()


@pytest.mark.parametrize(
    ("entrada", "motivo"),
    [
        ("com.br", "só um sufixo público"),
        ("com", "só um sufixo público"),
        ("192.0.2.1", "endereço IP"),
        ("198.51.100.255", "endereço IP"),
        ("2001:db8::1", "endereço IP"),
        ("[2001:db8::1]", "endereço IP"),
        ("example.invalid", "sufixo público desconhecido"),
        ("example.internal", "sufixo público desconhecido"),
        ("example", "sufixo público desconhecido"),
        ("localhost", "sufixo público desconhecido"),
        ("example.com:8080", "só o nome de domínio"),
        ("https://example.com", "só o nome de domínio"),
        ("example.com/contato", "só o nome de domínio"),
        ("example.com?x=1", "só o nome de domínio"),
        (f"{_USUARIO}@example.com", "só o nome de domínio"),
        ("exa mple.example.com", "só o nome de domínio"),
        ("-example.com", "só o nome de domínio"),
        ("example..com", "só o nome de domínio"),
        (".example.com", "só o nome de domínio"),
        ("*.example.com", "só o nome de domínio"),
        ("a" * 64 + ".example.com", "só o nome de domínio"),
        (".".join(["a" * 60] * 5) + ".example.com", "só o nome de domínio"),
        ("xn--.example.com", "só o nome de domínio"),
    ],
)
def test_issue_141_dominio_malformado_e_recusado_com_o_motivo(entrada, motivo):
    with pytest.raises(IdentidadeInvalida, match=motivo) as erro:
        normalizar_recurso("dominio", entrada)
    if len(entrada) > 3:
        assert entrada not in str(erro.value)


@pytest.mark.parametrize(
    ("tipo", "entrada"),
    [
        ("dominio", ""),
        ("dominio", "   "),
        ("url_canonica", "example.com/contato"),
        ("url_canonica", "ftp://example.com/x"),
        ("url_canonica", f"https://{_USUARIO}@example.com/x"),
        ("url_canonica", "https:///sem-host"),
        ("url_canonica", "https://example.com:99999/x"),
        ("url_canonica", "https://" + "a" * 64 + ".example.com/x"),
        ("url_canonica", ""),
        ("perfil_plataforma", "linkedin"),
        ("perfil_plataforma", "a/b/c"),
        ("perfil_plataforma", "linkedin/"),
        ("perfil_plataforma", ""),
        ("tipo_inexistente", "example.com"),
        ("", "example.com"),
    ],
)
def test_recurso_invalido_e_recusado_sem_ecoar_o_valor(tipo, entrada):
    with pytest.raises(IdentidadeInvalida) as erro:
        normalizar_recurso(tipo, entrada)
    if entrada.strip():
        assert entrada not in str(erro.value)


@pytest.mark.parametrize("valor", ["ws-a", "empresa.exemplo", "A1", "w" * 64])
def test_workspace_valido(valor):
    assert validar_workspace(valor) == valor


@pytest.mark.parametrize(
    "valor", ["", " ", "a b", "w" * 65, "../x", "-a", "a/b", "ação"]
)
def test_workspace_invalido_e_recusado(valor):
    with pytest.raises(IdentidadeInvalida):
        validar_workspace(valor)
