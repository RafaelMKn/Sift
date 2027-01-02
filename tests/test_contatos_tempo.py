"""A leitura dos contatos termina em tempo proporcional ao tamanho do texto.

A medida é a razão entre dois tamanhos, um 4 vezes o outro, no mesmo processo: não depende
da velocidade da máquina. Os textos são sintéticos.
"""

import time
from collections.abc import Callable

import pytest

from raio_x.contatos import extrair_contatos
from raio_x.execucao.exclusao_contato import _em_lotes

# Texto proporcional fica perto de 4; o limite deixa folga para a oscilação da medida.
_RAZAO_MAXIMA = 10
# Acima do limite, os dois tamanhos são medidos mais este número de vezes antes de reprovar.
_CONFERENCIAS = 3
_MEDIDA_CURTA = 1.0  # segundos no tamanho maior; a partir daí a medida não é refeita
# O par menor vem primeiro, para uma reprovação aparecer em segundos.
_PARES = ((1_000, 4_000), (8_000, 32_000))
# Há perdas que só aparecem acima do custo fixo da leitura, em textos bem maiores.
_PARES_MEDIOS = (*_PARES, (64_000, 256_000))
_PARES_GRANDES = (*_PARES, (500_000, 2_000_000))
_TEXTOS = (
    "a ",
    ". ",
    "a@",
    "@b.co ",
    "![",
    "![a](",
    "![](a) ",
    "[",
    "[]",
    "[a](",
    "[](",
    "[a](b) ",
    "\\_",
    "%20",
    "api.whatsapp.com/send?",
    "api.whatsapp.com/send?a&",
    "api.whatsapp.com/send?phone=1234567890",
    "api.whatsapp.com/send?&phone=1234567890",
    "wa.me/5511912345678 ",
    "11 91234-5678 ",
    "0800 123 4567 ",
    "sac@loja.example ",
)
# Texto que é uma peça repetida e, no caso dos pares, um final diferente do resto.
_CASOS = (
    *((peca, "", _PARES) for peca in _TEXTOS),
    ("api.whatsapp.com/send?phone=1234567890 ", " sac@loja.example", _PARES),
    ("api.whatsapp.com/send?phone=1234567890", " 11 91234-5678", _PARES),
    ("api.whatsapp.com/send?a&", "", _PARES_MEDIOS),
    ("api.whatsapp.com/send?phone=1234567890", "", _PARES_MEDIOS),
    ("[", "", _PARES_GRANDES),
    ("[", "]", _PARES_GRANDES),
    ("![", "]", _PARES_GRANDES),
    ("![](", "", _PARES_GRANDES),
    ("[](", "", _PARES_GRANDES),
)


def _custo(texto: str, ler: Callable[[str], object] = extrair_contatos) -> float:
    """O menor tempo de processador entre várias leituras."""
    menor, voltas, comeco = float("inf"), 0, time.process_time()
    while voltas < 3 or (time.process_time() - comeco < 0.05 and voltas < 50):
        antes = time.process_time()
        ler(texto)
        menor = min(menor, time.process_time() - antes)
        voltas += 1
    return menor


def _montar(peca: str, fim: str, tamanho: int) -> str:
    return (peca * (tamanho // len(peca) + 1))[: tamanho - len(fim)] + fim


def _exigir_proporcional(medir: Callable[[int], float], menor: int, maior: int) -> None:
    """Reprova se o tamanho maior custa mais que o limite, com o menor tempo de cada."""
    base, quadruplo = medir(menor), medir(maior)
    if quadruplo > _RAZAO_MAXIMA * max(base, 1e-6) and quadruplo < _MEDIDA_CURTA:
        for _ in range(_CONFERENCIAS):
            base = min(base, medir(menor))
            quadruplo = min(quadruplo, medir(maior))
    assert quadruplo <= _RAZAO_MAXIMA * max(base, 1e-6), (
        f"{menor} para {maior}: {base:.6f} s para {quadruplo:.6f} s"
    )


@pytest.mark.serie
@pytest.mark.parametrize(
    ("peca", "fim", "pares"), _CASOS, ids=[f"t{n}" for n in range(len(_CASOS))]
)
def test_issue_601_leitura_em_tempo_proporcional(
    peca: str, fim: str, pares: tuple[tuple[int, int], ...]
) -> None:
    for menor, maior in pares:
        _exigir_proporcional(
            lambda tamanho: _custo(_montar(peca, fim, tamanho)), menor, maior
        )


# A leitura da exclusão de contato, nos casos dos pares menores.
_CASOS_DA_EXCLUSAO = tuple(
    (peca, fim) for peca, fim, pares in _CASOS if pares == _PARES
)


def _lotes(texto: str) -> None:
    list(_em_lotes(texto))


@pytest.mark.serie
@pytest.mark.parametrize(
    ("peca", "fim"),
    _CASOS_DA_EXCLUSAO,
    ids=[f"t{n}" for n in range(len(_CASOS_DA_EXCLUSAO))],
)
def test_issue_604_exclusao_em_tempo_proporcional(peca: str, fim: str) -> None:
    for menor, maior in _PARES:
        _exigir_proporcional(
            lambda tamanho: _custo(_montar(peca, fim, tamanho), _lotes), menor, maior
        )


def _simulado(
    menores: tuple[float, ...], maiores: tuple[float, ...]
) -> Callable[[int], float]:
    """Os tempos de cada medida, na ordem, sem depender da máquina."""
    filas = {1: iter(menores), 4: iter(maiores)}
    return lambda tamanho: next(filas[tamanho])


@pytest.mark.parametrize(
    ("menores", "maiores"),
    [
        ((0.01, 0.01, 0.01, 0.01), (0.2, 0.04, 0.04, 0.04)),
        ((0.01, 0.01, 0.01, 0.01), (0.2, 0.2, 0.2, 0.04)),
        ((0.001, 0.01, 0.01, 0.01), (0.04, 0.04, 0.009, 0.04)),
    ],
    ids=["alto-no-comeco", "boa-so-na-ultima", "menor-de-cada-tamanho"],
)
def test_issue_604_medida_ruim_isolada_nao_reprova(
    menores: tuple[float, ...], maiores: tuple[float, ...]
) -> None:
    _exigir_proporcional(_simulado(menores, maiores), 1, 4)


@pytest.mark.parametrize(
    ("menores", "maiores"),
    [
        ((0.01, 0.01, 0.01, 0.01), (0.2, 0.2, 0.2, 0.2)),
        ((0.01, 0.02, 0.02, 0.02), (0.15, 0.15, 0.15, 0.15)),
        ((0.1,), (2.0,)),
    ],
    ids=["alto-em-todas", "menor-de-cada-tamanho", "longa"],
)
def test_issue_604_tempo_alto_em_todas_as_medidas_reprova(
    menores: tuple[float, ...], maiores: tuple[float, ...]
) -> None:
    with pytest.raises(AssertionError, match="1 para 4"):
        _exigir_proporcional(_simulado(menores, maiores), 1, 4)
