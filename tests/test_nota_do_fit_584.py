"""Nota do Fit pela soma dos critérios (#584): arredondamento, bordas e recusas."""

from decimal import ROUND_HALF_UP, Decimal

import pytest

from raio_x.nota_do_fit import MAX_CRITERIOS, nota_do_fit

# Todo par (total, atendidos) de 1 a 10 critérios.
CASOS = [(total, n) for total in range(1, 11) for n in range(total + 1)]


def _esperada(atendidos: int, total: int) -> int:
    exata = Decimal(10 * atendidos) / Decimal(total)
    return int(exata.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def test_issue_584_sao_65_casos_ate_dez_criterios():
    assert MAX_CRITERIOS == 10
    assert len(CASOS) == 65


@pytest.mark.parametrize(("total", "atendidos"), CASOS)
def test_issue_584_nota_arredonda_como_decimal(total, atendidos):
    situacoes = ["atende"] * atendidos + ["nao_atende"] * (total - atendidos)
    nota = nota_do_fit(situacoes)
    assert type(nota) is int
    assert nota == _esperada(atendidos, total)
    # Com um atendido a nota não é 0; só com todos ela é 10.
    assert (nota == 0) == (atendidos == 0)
    assert (nota == 10) == (atendidos == total)
    assert nota_do_fit(list(reversed(situacoes))) == nota


@pytest.mark.parametrize(("total", "atendidos"), CASOS)
def test_issue_584_sem_informacao_conta_no_total_e_nao_soma(total, atendidos):
    situacoes = ["atende"] * atendidos + ["sem_informacao"] * (total - atendidos)
    esperada = None if atendidos == 0 else _esperada(atendidos, total)
    assert nota_do_fit(situacoes) == esperada


def test_issue_584_um_nao_atende_ja_da_nota_zero():
    assert nota_do_fit(["nao_atende", *["sem_informacao"] * 9]) == 0


@pytest.mark.parametrize(
    "situacoes",
    [
        [],
        ["atende"] * 11,
        ["sem_informacao"] * 11,
        ["talvez"],
        ["atende", "Atende"],
        ["atende", None],
        ["atende", True],
    ],
)
def test_issue_584_lista_fora_da_regra_e_recusada(situacoes):
    with pytest.raises(ValueError):
        nota_do_fit(situacoes)
