"""#485: separadores, tipos e abreviações do endereço em texto livre. Dados sintéticos."""

import pytest
from raio_x.exportar.endereco import parece_endereco

SEPARADORES = ",;\"'\u201c\u201d\u2018\u2019\u00ab\u00bb()[]{}=|\u00b7\u2022*#"
TIPOS_COM_NUMERO = (
    "via",
    "vila",
    "passagem",
    "acesso",
    "marginal",
    "quadra",
    "conjunto",
)
ABREVIACOES_COM_NUMERO = ("vl", "conj", "cj", "qd")
ABREVIACOES_COM_NOME_E_NUMERO = ("al", "tv", "tr", "pc")


@pytest.mark.parametrize("separador", list(SEPARADORES))
def test_issue_485_separador_entre_o_tipo_e_o_nome(separador):
    assert parece_endereco(f"Rua{separador}Sintetica Alfa")
    assert parece_endereco(f"RUA {separador} SINTÉTICA")


@pytest.mark.parametrize(
    "texto",
    [
        "Rua&nbsp;Sintetica",
        "Rua&amp;nbsp;Sintetica",
        "Rua%2520Sintetica",
        "https://example.com/rua%252Csintetica",
        "Rua\u200bSintetica",
        "Rua, n\u00ba 8",
        "Ru\u200ba Sintetica",
    ],
)
def test_issue_485_separador_codificado_ou_invisivel(texto):
    assert parece_endereco(texto)


@pytest.mark.parametrize("tipo", TIPOS_COM_NUMERO + ABREVIACOES_COM_NUMERO)
def test_issue_485_tipo_que_pede_numero(tipo):
    for texto in (
        f"{tipo} Sintetica, 45",
        f"{tipo.upper()} SINTÉTICA 45",
        f"{tipo}. Dr. Sintetico, 45",
        f"https://example.com/{tipo}-sintetica-45",
    ):
        assert parece_endereco(texto), texto


@pytest.mark.parametrize("tipo", ABREVIACOES_COM_NOME_E_NUMERO)
def test_issue_485_abreviacao_sem_ponto_pede_nome_e_numero(tipo):
    for texto in (
        f"{tipo} Sintetica, 45",
        f"{tipo.upper()} SINTÉTICA 45",
        f"https://example.com/{tipo}-sintetica-45",
    ):
        assert parece_endereco(texto), texto
    assert not parece_endereco(f"{tipo} 50")


@pytest.mark.parametrize(
    "texto",
    [
        "R Sintetica Alfa",
        "r sintética alfa",
        "R E, 12",
        "https://example.com/r-sintetica-alfa",
        "https://example.com/r_sintetica",
        "https://example.com/?q=r+sintetica",
        "Pç Sintética",
        "PÇ SINTÉTICA",
        "https://example.com/p%C3%A7-sintetica",
        "BR-116, km 3",
        "br 101",
        "https://example.com/br116",
        "Quadra 5",
        "Cj.12",
        "Qd 5A, lote 3",
        "Quadra 5A",
        "Via Sintetica km 12",
    ],
)
def test_issue_485_abreviacoes_rodovia_e_numero_direto(texto):
    assert parece_endereco(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "Atendimento via WhatsApp.",
        "2\u00aa via do boleto.",
        "Vila Mariana",
        "Atende a Vila Mariana e região.",
        "Passagem aérea para todo o país.",
        "Acesso remoto 24h.",
        "Custo marginal baixo.",
        "Quadra de esportes.",
        "Conjunto de soluções.",
        "Atendimento via WhatsApp. Aberto há 10 anos.",
        "Impressora via rede com resolução 4K.",
        "Planos via app por R$ 100 ao mês.",
        "Segundo Sintetico et al, 2020.",
        "Smart TV 50",
        "Smart TV 50 polegadas, modelo 2024.",
        "Anúncios em TV aberta.",
        "PC gamer.",
        "Tr de bebidas.",
        "Valor de R$ 50.",
        "Dr Silva e Sr Souza.",
        "Vendemos 10 pçs.",
        "Telefone pt-BR 2024.",
        "Venda, troca e aluguel.",
        "Comida de rua.",
        "Cidade Teste, SP",
        "Vilarejo 45",
        "Aviamentos 45",
    ],
)
def test_issue_485_texto_comum_parecido_continua_visivel(texto):
    assert not parece_endereco(texto)


@pytest.mark.parametrize(
    "unidade",
    ["via ", "tv a ", "rua,", "&", "%25", "via" + "," * 50, "a.", "\u200b"],
)
def test_issue_485_texto_longo_repetitivo_termina(unidade):
    texto = unidade * (400_000 // len(unidade))
    parece_endereco(texto + " ")
