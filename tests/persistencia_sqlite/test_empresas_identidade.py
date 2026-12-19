"""Regras de identidade da ADR 0010 (nomes, CNPJ, recursos) e matriz de validação."""

import pytest

from sinteticos import (
    CNPJ_FILIAL,
    CNPJ_HOMONIMO,
    CNPJ_MATRIZ,
    CNPJ_OUTRA_FILIAL,
    CNPJ_OUTRA_MATRIZ,
    CNPJ_RAIZ_NORTE_SUL,
)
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
        # Provisório (#105): a chave do tipo domínio guarda o subdomínio; a ADR 0010 (Proposta)
        # fala em domínio registrável e a #105 decide se ele é normalizado ou recusado.
        ("dominio", "loja.example.com", "loja.example.com"),
        ("dominio", "exemplo-um.example.org", "exemplo-um.example.org"),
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
    ("tipo", "entrada"),
    [
        ("dominio", "example"),
        ("dominio", "https://example.com"),
        ("dominio", "example.com/contato"),
        ("dominio", f"{_USUARIO}@example.com"),
        ("dominio", "exa mple.example.com"),
        ("dominio", "-example.com"),
        ("dominio", "example..com"),
        ("dominio", ""),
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
    if entrada:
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
