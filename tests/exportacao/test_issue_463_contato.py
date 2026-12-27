"""#463: as escritas de contato em texto livre e o par de cada uma. Só dado sintético."""

import csv
import io
import sys
from datetime import UTC, datetime
from urllib.parse import quote

import pytest

from raio_x.exportar import gerar_csv
from raio_x.exportar.bloqueados import BloqueadosNoTexto
from raio_x.exportar.fila import sanitizar
from raio_x.exportar.texto import Contatos
from raio_x.listas.bloqueio import Bloqueio, MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.normalizacao import normalizar_email

WS = "ws-a"


def _teclas(digitos: str) -> str:
    return "".join(f"{d}\ufe0f\u20e3" for d in digitos)


# Entrada numérica muito longa.
_LIMITE = sys.get_int_max_str_digits()
LONGA = "&#" + "9" * (_LIMITE + 1) + ";"
OUTRA_LONGA = "&#" + "0" * _LIMITE + "65;"

# Escrito como preço, data, CEP ou CNPJ, mas que pode ser um telefone.
NUMERO_AMBIGUO = {
    "preco-antes-do-hifen": "R$ 95555-0199",
    "preco-antes-do-numero-curto": "R$ 5555-0199",
    "preco-colado-ao-numero": "R$ 505555-0199",
    "preco-seguido-de-grupos": "R$ 500800 555 0199",
    "preco-antes-do-espaco": "R$ 5555 0199",
    "preco-com-milhar": "R$ 95.555-0199",
    "preco-faixa-sem-milhar": "R$ 1500-2000",
    "data-com-dia-impossivel": "55/11/5555-0199",
    "data-com-ano-impossivel": "15/11/5555-0199",
    "data-com-mes-impossivel": "32/13/2020",
    "data-iso-com-mes-impossivel": "2020-13-15",
    "data-seguida-de-numero": "10/05/2020-9555",
    "data-precedida-de-numero": "9555-01/02/2020",
    "data-com-ddd-entre-parenteses": "(11) 2012-10-30",
    "data-com-ddd": "11 2012-10-30",
    "cnpj-com-digito-errado": "11.955.550/1990-00",
    "cep-seguido-de-numero": "CEP 11955-550-199",
    "data-com-dia-32": "32/05/2020",
    "data-com-mes-13": "10/13/2020",
    "data-com-ano-antigo": "10/05/1855",
    "data-iso-com-dia-32": "2020-01-32",
    "preco-com-ponto-fora-do-milhar": "R$ 5.5550199",
}
TELEFONE_ESCRITO = {
    "entidade-html": "(11) 5555&#45;0199",
    "entidade-html-de-outro-traco": "5555&#8209;0199",
    "entidade-dentro-da-url": "5555%26%2345%3B0199",
    "codificado-duas-vezes": "tel=5555%252D0199",
    "entidade-duas-vezes": "5555&amp;#45;0199",
    "teclas-de-emoji": _teclas("1155550199"),
    "espacos-repetidos": "11 5555     0199",
}
EMAIL_ESCRITO = {
    "entidade-html": "vendas&#64;example.org",
    "codificado-duas-vezes": "?m=vendas%2540example.org",
    "dominio-acentuado": "contato@ótica.example",
    "por-extenso": "vendas arroba example ponto org",
    "por-extenso-com-varios-rotulos": "vendas arroba loja ponto example ponto com ponto br",
    "por-extenso-em-ingles": "vendas at example dot com",
}
ILEGIVEL = {
    "numerica-longa-1": LONGA,
    "numerica-longa-2": OUTRA_LONGA,
    "numerica-longa-3": quote(LONGA),
    "substituto-solto": "\ud800",
}
COM_CONTATO = {
    **{f"numero-{k}": v for k, v in NUMERO_AMBIGUO.items()},
    **{f"telefone-{k}": v for k, v in TELEFONE_ESCRITO.items()},
    **{f"email-{k}": v for k, v in EMAIL_ESCRITO.items()},
}
SEM_CONTATO = [
    "R$ 100",
    "A partir de R$ 1.234,56 por mês.",
    "R$ 15.000.000",
    "R$ 999999",
    "Entre R$ 1.000 - 2.000 por mês.",
    "De R$ 1500 a 2000.",
    "Planos de R$ 100-200.",
    "Custa R$ 1500 (2024).",
    "10/05/2020",
    "Fundada em 10/05/2020. 1500 clientes.",
    "Desde 10/05/2020 1500 clientes.",
    "(desde 10/05/2020) 1500 clientes",
    "10/05/2020 14h30",
    "Aberto em 10/05/2020 14:30.",
    "01/01/2020-31/12/2020",
    "31/12/2025 - 2000 vagas",
    "2024-01-15",
    "Atualizado em 2024-01-15T10:00:00.",
    "CEP 01000-000",
    "CEP: 01000-000, 100 lojas",
    "(CEP 01.000-000)",
    "CNPJ 11.222.333/0001-81",
    "A arroba do boi fechou em R$ 300.",
    "Cotação da arroba: R$ 280,00, ponto positivo.",
    "Look at example.org.",
    "Fish &amp; chips 24h",
    "desconto%2520de%252020",
    "Top 1\ufe0f\u20e30\ufe0f\u20e3 da cidade",
    "Sala 1500     turma 2000",
    "Fatura R$ 500000 100 lojas",
    "31/12/2025-10 vagas",
    "Turma 12-10/05/2020",
    "Turma 100 2024-01-15",
    "Sala 5 2024-01-15",
    "Item 11 10/05/2020",
    "CEP 01000-000 100",
    "(11) CEP 01000-000",
]


def _linha(texto_csv: str) -> dict[str, str]:
    (linha,) = csv.DictReader(
        io.StringIO(texto_csv.removeprefix("\ufeff")), delimiter=";"
    )
    return linha


def _bloqueados(tipo: TipoDeBloqueio, valor: str) -> BloqueadosNoTexto:
    em = datetime(2026, 1, 15, tzinfo=UTC)
    motivo = next(iter(MotivoDoBloqueio))
    return BloqueadosNoTexto([Bloqueio(WS, "b-1", tipo, valor, motivo, em)], WS)


@pytest.mark.parametrize("texto", COM_CONTATO.values(), ids=COM_CONTATO)
def test_issue_463_escrita_de_contato_e_reconhecida(texto):
    assert Contatos().em(f"Ver {texto}")


@pytest.mark.parametrize("texto", COM_CONTATO.values(), ids=COM_CONTATO)
def test_issue_463_csv_da_fila_esvazia_a_celula_com_contato(texto):
    saida = gerar_csv([{"id": "1", "motivo_status": f"Ver {texto}"}])

    assert _linha(saida)["motivo_status"] == ""


@pytest.mark.parametrize("texto", ILEGIVEL.values(), ids=ILEGIVEL)
def test_issue_463_csv_da_fila_nao_falha_com_texto_ilegivel(texto):
    saida = gerar_csv([{"id": "1", "motivo_status": f"Ver {texto}"}])

    assert _linha(saida)["motivo_status"] == ""
    saida.encode()  # o arquivo pode ser escrito


@pytest.mark.parametrize("texto", SEM_CONTATO)
def test_issue_463_texto_sem_contato_continua_saindo(texto):
    assert not Contatos().em(texto)


@pytest.mark.parametrize(
    "valor",
    [
        "10/05/2020",
        "2024-01-15",
        "14h30",
        "14:30",
        "CEP 01000-000",
        "11.222.333/0001-81",
        "R$ 1.234,56",
        "R$ 1500",
    ],
)
def test_issue_463_formato_valido_sai_sozinho_e_no_meio_da_frase(valor):
    assert not Contatos().em(valor)
    assert not Contatos().em(f"Registro de {valor} na loja modelo.")


@pytest.mark.parametrize(
    "texto",
    [
        "(11) 5555&#45;0101",
        "contato@ótica.example",
        "Escreva para contato@ótica.example.",
        "contato%2540%C3%B3tica.example",
        "R$ 100 11 5555-0101",
        "10/05/2020-11 5555-0101",
        "1155550101-10/05/2020",
        "CEP 01000-000/11 5555-0101",
    ],
)
def test_issue_463_contato_liberado_continua_saindo(texto):
    liberados = {"+551155550101", normalizar_email("contato@ótica.example")}

    assert not Contatos(permitidos=liberados).em(texto)


@pytest.mark.parametrize("texto", ["R$ 11 5555-0101", "R$ 1.000.000 55", "%2555550101"])
def test_issue_463_o_que_ja_saia_oculto_continua_oculto(texto):
    assert Contatos(permitidos={"+551155550101"}).em(texto)


def test_issue_463_email_bloqueado_dentro_de_outro_continua_oculto():
    bloqueados = _bloqueados(TipoDeBloqueio.EMAIL, "vendas@example.org")

    assert bloqueados.em("cadastro-vendas@example.org")


def test_issue_463_email_que_nao_se_le_conta_quando_ha_dominio_bloqueado():
    bloqueados = _bloqueados(TipoDeBloqueio.DOMINIO, "example.org")
    so_email = _bloqueados(TipoDeBloqueio.EMAIL, "vendas@example.org")

    assert bloqueados.em("x@modelo..example")
    assert not bloqueados.em("x@modelo.example")
    assert not so_email.em("x@modelo..example")


@pytest.mark.parametrize("texto", ILEGIVEL.values(), ids=ILEGIVEL)
def test_issue_463_entrada_que_nao_se_decodifica_conta_como_contato(texto):
    bloqueados = _bloqueados(TipoDeBloqueio.TELEFONE, "(11) 5555-0101")

    assert Contatos().em(f"Loja {texto} modelo")
    assert bloqueados.em(f"Loja {texto} modelo")
    assert not BloqueadosNoTexto([], WS).em(f"Loja {texto} modelo")


@pytest.mark.parametrize(
    "texto, par",
    [
        ("tel=5555%252D0101", "tel=4444%252D0101"),
        ("5555&#45;0101", "4444&#45;0101"),
        (_teclas("55550101"), _teclas("44440101")),
        ("5555     0101", "4444     0101"),
    ],
    ids=["codificado-duas-vezes", "entidade", "teclas-de-emoji", "espacos-repetidos"],
)
def test_issue_463_telefone_bloqueado_em_outra_escrita(texto, par):
    bloqueados = _bloqueados(TipoDeBloqueio.TELEFONE, "(11) 5555-0101")

    assert bloqueados.em(texto)
    assert not bloqueados.em(par)


@pytest.mark.parametrize(
    "texto",
    [
        "?m=vendas%2540example.org",
        "vendas&#64;example.org",
        "vendas arroba example ponto org",
        "vendas [at] example.org",
        "vendas @ example (ponto) org",
        "vendas at example ponto org",
    ],
)
def test_issue_463_email_bloqueado_em_outra_escrita(texto):
    bloqueados = _bloqueados(TipoDeBloqueio.EMAIL, "vendas@example.org")

    assert bloqueados.em(texto)
    assert not bloqueados.em(texto.replace("vendas", "suporte"))


def test_issue_463_email_bloqueado_com_dominio_acentuado():
    bloqueados = _bloqueados(TipoDeBloqueio.EMAIL, "contato@ótica.example")

    assert bloqueados.em("contato@ótica.example")
    assert not bloqueados.em("contato@optica.example")


@pytest.mark.parametrize(
    "texto",
    [
        "x&#64;example.org",
        "x%2540example.org",
        "contato (arroba) example (ponto) org",
        "contato arroba example ponto org",
    ],
)
def test_issue_463_dominio_bloqueado_em_outra_escrita(texto):
    bloqueados = _bloqueados(TipoDeBloqueio.DOMINIO, "example.org")

    assert bloqueados.em(texto)
    assert not bloqueados.em(texto.replace("example", "modelo"))


@pytest.mark.parametrize(
    "texto",
    ["A arroba do boi fechou.", "contato@example.net", "No ponto com a equipe."],
)
def test_issue_463_texto_fora_do_dominio_bloqueado_continua_saindo(texto):
    assert not _bloqueados(TipoDeBloqueio.DOMINIO, "example.org").em(texto)


@pytest.mark.parametrize(
    "valor",
    [
        "\uff1dSOMA(A1)",
        "\uff0b55 11",
        "\uff20loja",
        "\uff0d1+1",
        "\u22121+1",
        "\u200b=1+1",
        "\u2013 10% off",
    ],
    ids=ascii,
)
def test_issue_463_protecao_contra_formula_conta_o_texto_normalizado(valor):
    assert sanitizar(valor) == "'" + valor


@pytest.mark.parametrize(
    "valor",
    [
        "São Paulo",
        "Loja \u2013 Centro",
        "a=b",
        " texto",
        "\uff110 lojas",
        "\u200btexto",
    ],
    ids=ascii,
)
def test_issue_463_texto_comum_nao_ganha_apostrofo(valor):
    assert sanitizar(valor) == valor
