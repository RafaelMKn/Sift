"""#470: grafias de CPF em nome de empresa. Só números sintéticos."""

import time

import pytest

from raio_x.mascara_cpf import (
    CPF_MASCARA,
    _mascarar_parciais,
    mascarar_cpf_no_nome,
    tem_sequencia_sensivel,
)

M = CPF_MASCARA

GRAFIAS = [
    "***.000.111-**",
    "***000111**",
    "*** 000 111 **",
    "***.000.111 **",
    "*** . 000 . 111 - **",
    "***.000.111–**",
    "***/000/111-**",
    "xxx.000.111-xx",
    "XXX000111XX",
    "•••.000.111-••",
    "●●●.000.111-●●",
    "###.000.111-##",
    "___.000.111-__",
    "****.000.111-***",
    "***.000.111-22",
    "000.111.222-**",
    "000.***.***-22",
    "***.***.111-**",
    "**0.000.11*-**",
    "***.٠٠٠.١١١-**",
]


@pytest.mark.parametrize("grafia", GRAFIAS)
@pytest.mark.parametrize("modelo", ["{}", "Exemplo {}", "{} Exemplo", "Exemplo ({})."])
def test_issue_470_grafia_sai_com_a_mascara_completa(grafia, modelo):
    saida = mascarar_cpf_no_nome(modelo.format(grafia))
    assert saida == modelo.format(M)
    assert mascarar_cpf_no_nome(saida) == saida
    assert tem_sequencia_sensivel(modelo.format(grafia))
    assert not tem_sequencia_sensivel(saida)


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("***.000.111-** e xxx.222.333-xx", f"{M} e {M}"),
        ("***.000.111-** 123456789", f"{M} {M}"),
        ("123456789 ***.000.111-**", f"{M} {M}"),
        ("Lote 12 ***.000.111-**", f"Lote 12 {M}"),
        ("***.000.111-**, 2", f"{M}, 2"),
        (f"{M} ***.000.111-**", f"{M} {M}"),
    ],
)
def test_issue_470_vizinhos_e_repeticao(entrada, esperado):
    assert mascarar_cpf_no_nome(entrada) == esperado
    assert mascarar_cpf_no_nome(esperado) == esperado


@pytest.mark.parametrize(
    "nome",
    [
        "CNPJ 00.000.000/0001-00",
        "CNPJ 00.000.000/****-**",
        "CNPJ 00 000 000 ****-**",
        "Fone (11) 5555-0177",
        "Fone (11) 9****-0177",
        "Fone 11 9xxxx-0177",
        "Fone 119****0177",
        "CEP 01000-000",
        "CEP 01000-***",
        "Loja 12345",
        "Loja ***45",
        "Loja *** 100 **",
        "Exemplo *** Comércio ***",
        "Exemplo ***.***.***-** Ltda",
        "XXX Comércio 2000",
        "Medida 100x200x30",
    ],
)
def test_issue_470_par_oposto_nao_muda(nome):
    assert mascarar_cpf_no_nome(nome) == nome


@pytest.mark.parametrize(
    "nome",
    [
        "CNPJ **.000.111/0001-**",
        "CNPJ **.***.000/0001-00",
        "CNPJ xx.000.111/0001-xx",
    ],
)
def test_issue_470_cnpj_parcial_nao_entra_na_regra_nova(nome):
    """A regra de 9 e 10 dígitos já alcançava estes; a da #470 não os toca."""
    assert _mascarar_parciais(nome) == nome


@pytest.mark.parametrize(
    "trecho",
    [
        "*",
        "x",
        "***.",
        "***.000.",
        "000 ",
        "* 0",
        "*** 000 111 ",
        "- ",
        "***.000.111-**",
    ],
)
def test_issue_470_texto_longo_termina_no_prazo(trecho):
    texto = (trecho * 100_000)[:100_000] + ".1"
    inicio = time.perf_counter()
    saida = mascarar_cpf_no_nome(texto)
    assert time.perf_counter() - inicio < 10
    assert mascarar_cpf_no_nome(saida) == saida
