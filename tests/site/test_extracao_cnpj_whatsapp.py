"""CNPJ com dígito inválido e WhatsApp genérico não viram dado (#170)."""

import pytest
from raio_x.site.extracao import extrair

from site_sintetico import (
    CNPJ_NO_SCRIPT,
    URL_CNPJ,
    URL_GENERICA,
    com_pedaco,
    ler,
    valores,
)


def _cnpjs(texto: str) -> list[str]:
    return valores(extrair(URL_CNPJ, com_pedaco(f"<p>{texto}</p>")).cnpjs)


def test_cnpj_com_digito_invalido_e_descartado_e_o_valido_fica():
    dados = extrair(URL_CNPJ, ler("pagina_cnpj_invalido.html"))
    assert valores(dados.cnpjs) == [CNPJ_NO_SCRIPT]


@pytest.mark.parametrize(
    "texto",
    [
        "CNPJ 90.000.001/0001-28",  # dígito verificador errado
        "CNPJ 90.000.001/0001-92",  # dígitos verificadores trocados
        "CNPJ 11.111.111/1111-11",  # repetido
        "CNPJ 00.000.000/0000-00",
        "CNPJ 9000000100012",  # 13 dígitos
        "CNPJ 900000010001290",  # 15 dígitos
        "CNPJ 90.000.001/0001-299",  # sobra dígito
        "protocolo 190000001000129",  # CNPJ válido dentro de número maior
    ],
)
def test_cnpj_malformado_ou_inexistente_nao_passa(texto):
    assert _cnpjs(texto) == []


@pytest.mark.parametrize(
    "texto",
    [
        "CNPJ 90.000.001/0001-29",
        "CNPJ: 90000001000129.",
        "(CNPJ 90.000.001/0001-29)",
        "CNPJ 90.000.001/000129",
        "CNPJ 90000001/000129",  # máscara parcial: só separadores, mesmos dígitos
    ],
)
def test_cnpj_valido_sai_com_14_digitos(texto):
    assert _cnpjs(texto) == ["90000001000129"]


def test_wa_me_generico_nao_vira_whatsapp():
    dados = extrair(URL_GENERICA, ler("pagina_wa_generico.html"))
    assert dados.whatsapps == ()
    assert valores(dados.telefones) == ["551133334444"]


def _whatsapps(html_corpo: str) -> list[str]:
    return valores(extrair(URL_GENERICA, com_pedaco(html_corpo)).whatsapps)


@pytest.mark.parametrize(
    "href",
    [
        "https://wa.me/?text=oi",
        "https://wa.me/",
        "https://wa.me/message/ABC123",
        "https://wa.me/qr/ABC123",
        "https://wa.me/5521955500003/outro",
        "https://wa.me/12345",
        "https://api.whatsapp.com/send?text=oi",
        "https://api.whatsapp.com/send?phone=123",
        "https://api.whatsapp.com/outro?phone=5521955500003",
        "https://wa.me.invalido.example/5521955500003",
        "ftp://wa.me/5521955500003",
        "javascript:void(window.open('https://wa.me/5521955500003'))",
        "https://wa.me/55219555000039999",
    ],
)
def test_link_sem_numero_valido_nao_vira_whatsapp(href):
    assert _whatsapps(f'<a href="{href}">Fale no zap</a>') == []


@pytest.mark.parametrize(
    "href",
    [
        "https://wa.me/5521955500003",
        "https://wa.me/+5521955500003?text=Ola",
        "https://www.wa.me/5521955500003/",
        "https://api.whatsapp.com/send?phone=5521955500003&text=Ola",
        "https://api.whatsapp.com/send/?phone=5521955500003",
        "https://web.whatsapp.com/send?phone=5521955500003",
        "https://wa.me/21955500003",
    ],
)
def test_link_com_numero_escrito_pelo_site_vira_whatsapp(href):
    assert _whatsapps(f'<a href="{href}">Fale no zap</a>') == ["5521955500003"]


@pytest.mark.parametrize(
    "trecho",
    [
        "Telefone (21) 95550-0003",  # sem a palavra WhatsApp
        "WhatsApp 0800 123 4567",  # 0800 não tem WhatsApp
        "Atendimento via WhatsApp de segunda a sexta, 8h às 18h",
        "(21) 95550-0003 e whatsappzinho",  # a palavra precisa estar inteira
    ],
)
def test_texto_sem_numero_declarado_como_whatsapp_nao_vira_whatsapp(trecho):
    assert _whatsapps(f"<p>{trecho}</p>") == []


@pytest.mark.parametrize(
    "trecho",
    [
        "WhatsApp: (21) 95550-0003",
        "Whatsapp 21 9 5550-0003",
        "Zap: +55 21 95550-0003",
        "Fale no <b>WhatsApp</b>: <b>(21) 95550-0003</b>",
    ],
)
def test_numero_declarado_no_texto_depois_da_palavra_whatsapp(trecho):
    assert _whatsapps(f"<p>{trecho}</p>") == ["5521955500003"]
