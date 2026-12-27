"""A função que diz se um texto livre parece trazer endereço (#459). Dados sintéticos."""

import pytest
from raio_x.exportar.endereco import parece_endereco

GUARDADO = "Rua Sintética Alfa, 100 - Bairro Modelo, Cidade Teste/SP, 01000-000"
SEM_TIPO = "Sintética Gama, 55, Bairro Modelo"


@pytest.mark.parametrize(
    "texto",
    [
        f"Fica na {GUARDADO}.",
        "R. Sintetica Alfa",
        "r.sintetica alfa",
        "RUA SINTÉTICA ALFA",
        "Rua: Sintetica Alfa",
        "Av Sintética Beta, 7",
        "Avenida 7 de Setembro",
        "Av. Sintética Beta",
        "Travessa Delta",
        "Tv. Delta",
        "Alameda Épsilon",
        "Al. Epsilon, 9",
        "na praça da Sé",
        "Pça. Sintética",
        "Estrada Velha Sintética",
        "Estr. do Modelo",
        "Rodovia XX-000, km 3",
        "Rod. Modelo",
        "Largo Sintético",
        "Rua E, 12",
        "fica na rua e, 12",
        "Fica na Rua Pará, 100",
        "fica na rua pará, 100",
        "fica na rua para 100",
        "https://example.com/rua-para-100",
        "fica na avenida por do sol, 45",
        "Pc. Sintética",
        "Lgo. Sintético",
        "Rodov. Modelo",
        "Tr. Delta",
        "CEP 01000-000",
        "cep: 01000000",
        "Atendemos no 01000-000",
        "01.000-000",
        "01000\u2013000",
        "sintetica gama 55 bairro modelo",
        "SinteticaGama,55 - BairroModelo",
        "https://example.com/rua-sintetica-alfa",
        "https://example.com/?q=Rua%20Sintetica",
        "https://example.com/sintetica_gama_55_bairro_modelo",
    ],
)
def test_texto_que_parece_endereco_e_reconhecido(texto):
    assert parece_endereco(texto, [GUARDADO, SEM_TIPO])


@pytest.mark.parametrize(
    "texto",
    [
        None,
        "",
        "Segunda a sexta, das 8h às 18h.",
        "Cidade Teste",
        "Cidade Teste - SP",
        "Atende o Bairro Modelo e região.",
        "A partir de R$ 1.234,56 por mês.",
        "Telefone (11) 5555-0142 ou 11 95555-0142.",
        "CNPJ 00.000.000/0000-00",
        "Fundada em 01/02/2020.",
        "Aluguel de carruagem e ferrugem na arruda.",
        "A praçagem do porto.",
        "Ruas arborizadas e praças da região.",
        "Comida de rua.",
        "Anúncios em rádio e TV aberta.",
        "Dr. Silva e Sr. Souza.",
        "https://example.com/contato",
    ],
)
def test_texto_comum_nao_e_ocultado(texto):
    assert not parece_endereco(texto, [GUARDADO, SEM_TIPO])


@pytest.mark.parametrize(
    "texto",
    [
        "Loja de rua e venda online.",
        "Tratores de esteira para a estrada que liga as cidades.",
    ],
)
def test_issue_459_tipo_seguido_de_palavra_conta_na_duvida(texto):
    assert parece_endereco(texto)


def test_endereco_sem_tipo_sem_cep_e_diferente_do_guardado_passa():
    """O limite aceito e escrito no contrato."""
    assert not parece_endereco("Sintética Delta, 3", [GUARDADO])


@pytest.mark.parametrize("curto", ["", "  ", "SP", "s/n", "12"])
def test_valor_guardado_curto_demais_nao_oculta_texto_comum(curto):
    assert not parece_endereco("Atende 12 cidades de SP s/n", [curto])


def test_issue_459_o_guardado_conta_a_partir_de_seis_letras_e_numeros():
    assert parece_endereco("Sala XY-12-34 aberta", ["xy1234"])
    assert not parece_endereco("Sala XY-12-3 aberta", ["xy123"])
