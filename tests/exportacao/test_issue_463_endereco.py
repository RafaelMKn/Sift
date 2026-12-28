"""#463: endereço em escrita usual sai oculto; texto parecido, sem endereço, sai.

Só dado sintético.
"""

import pytest

from raio_x.exportar.endereco import parece_endereco

_MODOS = pytest.mark.parametrize(
    "nome_de_empresa", [False, True], ids=["texto", "nome"]
)
_OITO_PALAVRAS = "um dois tres quatro cinco seis sete oito"


@_MODOS
@pytest.mark.parametrize(
    "texto",
    [
        # Sem número, abreviado.
        "Vila Sintetica sn",
        "Vila Sintetica SN",
        "Vila Sintetica S-N",
        "Vila Sintetica snº",
        "Vila Sintetica s nº",
        "Vila Sintetica s n°",
        # CEP com o nome "CEP".
        "CEP 01000.000",
        "CEP 01 000 000",
        # Tipo abreviado com número.
        "Jd. Sintetico, 45",
        "Cond. Sintetico 45",
        "Bl. 2",
        "Ed. Sintetico, 45",
        # Unidade.
        "Bl. A",
        "Apto 12",
        "Apto: 12",
        "Apartamento 12",
        "Sala 1201",
        "Apto nº 12",
        "Apto n° 12",
        "Sala n. 12",
        "Apto 12B",
        "Q 5 L 3",
        "Q.   5 lote 3",
        # Rodovia.
        "SP/300",
        "SP300",
        "BR n. 116",
        "BR, km 12",
    ],
)
def test_issue_463_endereco_abreviado_esvazia(texto, nome_de_empresa):
    assert parece_endereco(texto, nome_de_empresa=nome_de_empresa)


@pytest.mark.parametrize(
    "nome",
    [
        "R Sintetica 45º",
        "R Sintetica sn",
        "R Sintetica SN",
        "45 R Sintetica",
        "45, R Sintetica",
        "R Sintetica 1234567",
        "R Sintetica 01000000",
    ],
)
def test_issue_463_r_com_numero_no_nome_esvazia(nome):
    assert parece_endereco(nome, nome_de_empresa=True)


def test_issue_463_numero_ate_oito_palavras_depois_do_r_esvazia_o_nome():
    assert parece_endereco(f"R {_OITO_PALAVRAS} 45", nome_de_empresa=True)


@pytest.mark.parametrize(
    "texto",
    [
        "Travessas Sinteticas 45",
        "Rodovias Sinteticas 45",
        "Alamedas Sinteticas 45",
        "Tvs Sinteticas 45",
        "Vila Sintetica 45F",
        "Bloco B",
        "Setor B",
        "Lote B",
    ],
)
def test_issue_463_endereco_ja_reconhecido_continua_esvaziando(texto):
    assert parece_endereco(texto)


@_MODOS
@pytest.mark.parametrize(
    "texto",
    [
        "Optante do SN desde 2020",
        "Jardim Modelo",
        "Jd. Modelo",
        "Cond. de pagamento a combinar",
        "Bl. de notas",
        "7ª Ed. 2024",
        "Sala de reunião",
        "Apartamento de 2 quartos",
        "Apto a atender 50 clientes",
        "Antessala 2",
        "Tela 4K",
        "Atendimento via rede 5G",
        "Q 5 litros",
        "Plano RuaX1",
        "Código XSP-300",
        "Suporte ao MS365",
        "Porta RS232",
        "Cabo RS422",
        "Porta RS485",
        "Tubo PE100",
        "CEP a confirmar",
        # Grupos de algarismos que só parecem CEP quando sozinhos.
        "Código 1 12345 678",
        "Código 123456 789",
        "Código 12345 678 9",
    ],
)
def test_issue_463_texto_parecido_sem_endereco_continua_saindo(texto, nome_de_empresa):
    assert not parece_endereco(texto, nome_de_empresa=nome_de_empresa)


@pytest.mark.parametrize("nome", ["3R Modelo", "Modelo 10 R$", "R Modelo 4K"])
def test_issue_463_r_sem_numero_de_porta_no_nome_continua_saindo(nome):
    assert not parece_endereco(nome, nome_de_empresa=True)


@pytest.mark.parametrize(
    ("texto", "nome_de_empresa"),
    [
        ("Ed Sintetico 45", False),
        ("Ed Sintetico 45", True),
        (f"R {_OITO_PALAVRAS} nove 45", True),
    ],
    ids=["ed-sem-ponto-texto", "ed-sem-ponto-nome", "numero-alem-de-oito-palavras"],
)
def test_issue_463_limite_aceito_hoje_passa(texto, nome_de_empresa):
    """Endereço que a regra aceita não reconhecer: se passar a reconhecer, tire daqui."""
    assert not parece_endereco(texto, nome_de_empresa=nome_de_empresa)
