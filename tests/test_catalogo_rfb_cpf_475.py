"""#475: número parcial em escritas e vizinhanças incomuns. Só números sintéticos."""

import time
from pathlib import Path

import pytest
from test_catalogo_rfb_digitos import _confere_nos_dois_campos

from raio_x.mascara_cpf import (
    CPF_MASCARA,
    mascarar_cpf_no_nome,
    tem_sequencia_sensivel,
)

M = CPF_MASCARA
G = "***.000.111-**"

VIZINHOS = [
    (f"Alex-{G}", f"Alex-{M}"),
    (f"Felix/{G}", f"Felix/{M}"),
    (f"Max.{G}", f"Max.{M}"),
    (f"1-{G}", f"1-{M}"),
    (f"1.{G}", f"1.{M}"),
    (f"{G}-5", f"{M}-5"),
    (f"{G}/X", f"{M}/X"),
    (f"{G}/xyz", f"{M}/xyz"),
    (f"{G}/{G}", f"{M}/{M}"),
    (f"{G}-{G}", f"{M}-{M}"),
    (f"https://empresa.example/10/{G}", f"https://empresa.example/10/{M}"),
    (f"https://empresa.example/max/{G}", f"https://empresa.example/max/{M}"),
]
VIZINHOS_COM_ESPACO = [
    (f"Alex - {G}", f"Alex - {M}"),
    (f"1 - {G}", f"1 - {M}"),
    (f"{G} - 5", f"{M} - 5"),
    (f"{G} / {G}", f"{M} / {M}"),
    (f"{G}-ME", f"{M}-ME"),
    (f"{G}/SP", f"{M}/SP"),
    (f"{G}.", f"{M}."),
]
SEPARADORES = [
    "***\u200b.000\u200b.111-**",
    "***.000.111\u2212**",
    "***.000.111\uff0d**",
    "***\uff0e000\uff0e111-**",
    "***,000,111,**",
    "***:000:111:**",
    "***;000;111;**",
    "***|000|111|**",
    "***·000·111·**",
    "***•000•111•**",
    "***_000_111_**",
    "***'000'111'**",
    "***    000    111    **",
    "***.<b>000</b>.111-**",
    "&#42;&#42;&#42;.000.111-**",
    "%2A%2A%2A.000.111-%2A%2A",
]
QUANTIDADES = [
    ("***.000.111-*", M),
    ("*.000.111-**", M),
    ("**.000.111-**", M),
    ("******000111**", M),
    ("***.000.111-*****", M),
    ("***.000.111", M),
    ("***000111", M),
    ("*** 000 111", M),
    ("**0000111**", M),
    ("00011122***", M),
    ("12***.000.111-**", f"12{M}"),
    ("***.000.111-**5", f"{M}5"),
]
SINAIS = [f"{s * 3}.000.111-{s * 2}" for s in "○■█□?-.+~$@＃＿NAZХ＊∗✱✳◦∙·⋅"]
INTERCALADOS = [
    ("000111222xxx33", M),
    ("000 111xxx22233", M),
    ("000 111.222.33***", f"{M}***"),
    ("xxx000111xxx22233", f"xxx{M}"),
    ("000111 xxx 222xxx33", M),
]
LISTA = (
    VIZINHOS
    + VIZINHOS_COM_ESPACO
    + [(e, M) for e in SEPARADORES + SINAIS]
    + QUANTIDADES
    + INTERCALADOS
)


@pytest.mark.parametrize(("entrada", "esperado"), LISTA)
def test_issue_475_funcao_oculta_e_repete_igual(entrada, esperado):
    assert mascarar_cpf_no_nome(entrada) == esperado
    assert mascarar_cpf_no_nome(esperado) == esperado
    assert tem_sequencia_sensivel(entrada)
    assert not tem_sequencia_sensivel(esperado)


# O arquivo da RFB é latin-1: as demais grafias só chegam por outros caminhos.
LATIN_1 = [par for par in LISTA if max(map(ord, par[0])) < 256]


@pytest.mark.parametrize(("entrada", "esperado"), LATIN_1)
def test_issue_475_catalogo_oculta_nos_dois_nomes(
    tmp_path: Path, entrada: str, esperado: str
):
    _confere_nos_dois_campos(tmp_path, f"Exemplo {entrada}", f"Exemplo {esperado}")


@pytest.mark.parametrize(
    "texto",
    [
        "Ação  <b>Exemplo</b> &amp; Filhos %20 ２０２６ — {} fim\u200b.",
        "Unidade\t№ ½ — {}\nRua Sintética",
    ],
)
def test_issue_475_fora_do_trecho_o_texto_nao_muda(texto):
    assert mascarar_cpf_no_nome(texto.format(SEPARADORES[0])) == texto.format(M)


NAO_MUDAM = [
    f"{vizinho}{valor}{depois}"
    for valor in (
        "00.000.000/0001-00",
        "(11) 5555-0177",
        "01000-000",
        "27/12/2026",
        "R$ 1.000,00",
    )
    for vizinho, depois in (("Alex-", ""), ("Max.", "/X"), ("Obra ", "-ME"))
]


@pytest.mark.parametrize(
    "nome",
    NAO_MUDAM
    + [
        "(11) 9****-0177",
        "11 9xxxx-0177",
        "1195555****",
        "R$ ***.200.300,00",
        "R$ ***.200.300",
        "MAX100200XX",
        "** 000 111",
        "⁰⁰⁰.¹¹¹",
        "Exemplo A.N.Z. 100",
    ],
)
def test_issue_475_par_oposto_nao_muda(nome):
    assert mascarar_cpf_no_nome(nome) == nome


@pytest.mark.parametrize(
    "trecho",
    [
        "%2A",
        "&#42;",
        "<b>",
        "\u200b",
        "    ",
        "○",
        "***,",
        "-.",
        "...000.",
        "000111**",
        "0x",
    ],
)
def test_issue_475_texto_longo_termina_no_prazo(trecho):
    texto = (trecho * 100_000)[:100_000] + ".1"
    inicio = time.perf_counter()
    saida = mascarar_cpf_no_nome(texto)
    assert time.perf_counter() - inicio < 10
    assert mascarar_cpf_no_nome(saida) == saida


@pytest.mark.parametrize("nome", ["0001***111-x", "000112.x0001"])
def test_issue_475_codigo_parecido_nao_muda(nome):
    # Dígito colado na frente, ou um ponto só num dos separadores: não é o desenho do CPF.
    assert mascarar_cpf_no_nome(nome) == nome


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        # A regra parcial vem antes das de documento.
        ("00010000***. 222***-12", M),
        # O laço repete até nada mais mudar.
        ("0001222 - *-000111000. 0001", M),
        ("9*** - 111111,222111111 -ME", f"9{M},{M} -ME"),
    ],
)
def test_issue_475_ordem_e_repeticao_das_regras(entrada, esperado):
    assert mascarar_cpf_no_nome(entrada) == esperado
    assert mascarar_cpf_no_nome(esperado) == esperado
