"""Extração determinística de telefones e e-mails do markdown coletado (raio_x.contatos)."""

import itertools
import re
from urllib.parse import unquote

import pytest
from test_catalogo_rfb_cpf import _dv, _pontuado

from raio_x.contatos import _PADRAO, LIMITE, _achados, _limpar, extrair_contatos


def _e164(texto):
    return [t["e164"] for t in extrair_contatos(texto)["telefones"]]


def _emails(texto):
    return [e["email"] for e in extrair_contatos(texto)["emails"]]


def test_formatos_brasileiros_normalizados():
    tels = extrair_contatos(
        "Fixo (11) 3333-4444 · zap 11 9 1234-5678 · +55 (21) 98765-4321 · "
        "+55 41 3030.4040 · 4899887766x"
    )["telefones"]
    assert [t["e164"] for t in tels] == [
        "551133334444",
        "5511912345678",
        "5521987654321",
        "554130304040",
    ]
    assert tels[0] == {
        "numero": "(11) 3333-4444",
        "e164": "551133334444",
        "whatsapp": "https://wa.me/551133334444",
        "celular": False,
    }
    assert tels[1]["numero"] == "(11) 91234-5678" and tels[1]["celular"] is True
    assert tels[1]["whatsapp"] == "https://wa.me/5511912345678"


def test_links_whatsapp_e_tel_no_markdown():
    md = (
        "[![zap](https://cdn.example.com/whats@2x.png)](https://wa.me/5531999998888?text=Oi) "
        "[Fale conosco](https://api.whatsapp.com/send?phone=5511912345678&text=oi) "
        "[ligue](tel:+55%2041%203030-4040)"
    )
    assert _e164(md) == ["5531999998888", "5511912345678", "554130304040"]
    assert _emails(md) == []


def test_0800_sem_whatsapp():
    (t,) = extrair_contatos("SAC 0800 123 4567")["telefones"]
    assert t == {
        "numero": "0800 123 4567",
        "e164": "08001234567",
        "whatsapp": None,
        "celular": False,
    }


def test_rejeita_cnpj_cpf_cep_preco_data():
    texto = (
        "CNPJ 12.345.678/0001-90 ou 12345678000190. CPF 123.456.789-09. CEP 01310-100. "
        "R$ 1.299,90 em 12x de R$ 108,33. Promoção até 10/12/2024 ou 2024-05-12. "
        "Pedido #1234567890123, SKU 9912345678901"
    )
    assert _e164(texto) == []


def test_emails_com_mailto_e_rejeicao_de_imagem_e_domino_falso():
    md = (
        "[SAC@Loja.example](mailto:sac@loja.example) contato@loja.example logo@2x.png "
        "banner@3x.webp abcdef0123456789abcdef@sentry.wixpress.com nome@example.com "
        "seuemail@loja.example vendas\\_online@loja.example."
    )
    contatos = extrair_contatos(md)
    assert [e["email"] for e in contatos["emails"]] == [
        "sac@loja.example",
        "contato@loja.example",
        "vendas_online@loja.example",
    ]
    assert contatos["emails"][0]["mailto"] == "mailto:sac@loja.example"


def test_dedupe_ordem_e_limite():
    tels = " ".join(f"(11) 9{i}000-000{i}" for i in range(1, 9))
    texto = "(11) 91234-5678 11912345678 +5511912345678 " + tels
    e164 = _e164(texto)
    assert e164[0] == "5511912345678" and len(e164) == LIMITE == len(set(e164))
    emails = " ".join(f"c{i}@loja.example" for i in range(8))
    assert _emails("C0@loja.example " + emails) == [
        f"c{i}@loja.example" for i in range(LIMITE)
    ]


def test_texto_vazio():
    assert extrair_contatos("") == {"telefones": [], "emails": []}


@pytest.mark.parametrize("corpo", ["119000313", "011300313"], ids=["celular", "fixo"])
@pytest.mark.parametrize(
    "modelo", ["CPF {}", "cpf: {}", "{} (CPF)", "{} - CPF", "CPF: https://wa.me/{}"]
)
def test_issue_313_cpf_rotulado_nao_vira_contato(corpo, modelo, caplog):
    # Prefixos de teste, contador da issue e os dois verificadores calculados.
    cpf = corpo + _dv(corpo) + _dv(corpo + _dv(corpo))
    assert extrair_contatos(modelo.format(cpf))["telefones"] == []
    assert cpf not in caplog.text


@pytest.mark.parametrize("corpo", ["119000313", "011300313"])
def test_issue_313_sem_rotulo_ou_junto_a_outro_cpf_preserva_telefone(corpo):
    numero = corpo + _dv(corpo) + _dv(corpo + _dv(corpo))
    esperado = ["55" + numero.lstrip("0")]
    assert _e164(numero) == esperado
    assert _e164(f"CPF {_pontuado(numero)} Celular {numero}") == esperado
    assert _e164(f"{numero} CPF {_pontuado(numero)}") == esperado
    assert _e164(f"{numero} (CPF: {_pontuado(numero)})") == esperado


@pytest.mark.parametrize(
    "modelo",
    [
        "[CPF {0}](https://wa.me/{0})",
        "CPF: [{0}](https://wa.me/55{0})",
        "[CPF {0}](https://api.whatsapp.com/send?phone=55{0})",
    ],
)
def test_issue_313_destino_repete_cpf_do_link(modelo):
    corpo = "119000313"
    numero = corpo + _dv(corpo) + _dv(corpo + _dv(corpo))
    assert extrair_contatos(modelo.format(numero))["telefones"] == []
    assert _e164(modelo.replace("CPF", "Contato").format(numero)) == ["55" + numero]


@pytest.mark.parametrize("corpo", ["119000313", "011300313"])
@pytest.mark.parametrize(
    "contexto",
    [
        "Não informe CPF. Telefone: ",
        "Cadastro por CPF. Atendimento: ",
        "CPF opcional. ",
        "CPF opcional | Celular: ",
        "Solicitamos CPF para emissão da nota\nFone: ",
        "Dados de CPF ou CNPJ, telefone comercial: ",
    ],
)
def test_issue_313_rotulo_pertence_ao_mesmo_contexto(corpo, contexto):
    numero = corpo + _dv(corpo) + _dv(corpo + _dv(corpo))
    referencia = extrair_contatos(f"Telefone: {numero}")
    assert [t["e164"] for t in referencia["telefones"]] == ["55" + numero.lstrip("0")]
    assert extrair_contatos(contexto + numero) == referencia
    assert (
        extrair_contatos(f"Telefone da loja. CPF do titular: {numero}")["telefones"]
        == []
    )


_ENVIO = "api.whatsapp.com/send?"
_PECAS_DE_LINK = (
    _ENVIO,
    "phone=",
    "&phone=",
    "&",
    " ",
    "+",
    "1234567890",
    "wa.me/",
    "x@loja.test",
)
_PECAS_DE_MARCA = ("!", "[", "]", "(", ")", "\\", " ", "%40", "a")


def _combinacoes(pecas, maximo):
    for tamanho in range(maximo + 1):
        for escolha in itertools.product(pecas, repeat=tamanho):
            yield "".join(escolha)


def _trechos(achados):
    return [(m.start(), m.end(), m.group(), m.groupdict()) for m in achados]


def test_trechos_iguais_aos_do_padrao():
    for texto in _combinacoes(_PECAS_DE_LINK, 4):
        assert _trechos(_achados(texto)) == _trechos(_PADRAO.finditer(texto)), texto


def _referencia(texto):
    """O texto limpo descrito só com expressões regulares."""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", texto)
    t = re.sub(
        r"\[([^\]]*)\]\(([^)\s]*)[^)]*\)",
        lambda m: f" {m[1]} {unquote(m[2])} ",
        t,
    )
    return re.sub(r"\\([_.\-*@+()\[\]])", r"\1", t)


def test_texto_limpo_igual_ao_da_referencia():
    for texto in _combinacoes(_PECAS_DE_MARCA, 5):
        assert _limpar(texto) == _referencia(texto), texto


@pytest.mark.parametrize(
    ("texto", "e164"),
    [
        (f"{_ENVIO}phone=5511912345678", ["5511912345678"]),
        (f"{_ENVIO}phone=5511911111111&phone=5511922222222", ["5511922222222"]),
        (f"{_ENVIO}phone=5511911111111&phone=12", ["5511911111111"]),
        (f"{_ENVIO}a=1 &phone=5511912345678", []),
        (f"{_ENVIO}a=1&{_ENVIO}&phone=5511912345678", ["5511912345678"]),
    ],
)
def test_numero_escolhido_no_link_de_envio(texto, e164):
    assert _e164(texto) == e164


@pytest.mark.parametrize(
    ("texto", "e164"),
    [
        ("api.whatsapp.com/send/?phone=5511912345678", ["5511912345678"]),
        (
            f"{_ENVIO}phone=5511911111111 {_ENVIO}phone=5511922222222",
            ["5511911111111", "5511922222222"],
        ),
        (f"{_ENVIO}phone=5511911111111&phone=119222222", ["5511911111111"]),
        (f'{_ENVIO}a=1"&phone=5511912345678', []),
        (f"{_ENVIO}a=1<&phone=5511912345678", []),
        (f"{_ENVIO}a=1>&phone=5511912345678", []),
        ("[a](b)[11 91234-5678](c)", ["5511912345678"]),
        ("![a](b)![c](d)11 91234-5678", ["5511912345678"]),
        ("[11 91234-5678](a)[21 3333-4444](b)", ["5511912345678", "552133334444"]),
        ("wa.me/551191234567890", ["551191234567890"]),
    ],
)
def test_formas_da_leitura_com_resultado_fixo(texto, e164):
    assert _e164(texto) == e164


@pytest.mark.parametrize(
    ("texto", "e164"),
    [
        *(
            (f"{_ENVIO}a=1{fim}&phone=5511922222222 11 91234-5678", ["5511912345678"])
            for fim in ('"', "'", "<", ">", " ")
        ),
        (f"{_ENVIO}a=1&phone=119222222 11 91234-5678", ["5511912345678"]),
        ("![a](b)![11 91234-5678](c)", []),
    ],
    ids=["aspas", "apostrofo", "menor", "maior", "espaco", "curto", "imagens"],
)
def test_issue_604_formas_com_resultado_fixo(texto, e164):
    assert _e164(texto) == e164
