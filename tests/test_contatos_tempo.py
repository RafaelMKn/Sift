"""A leitura dos contatos termina em tempo proporcional ao tamanho do texto.

A medida é a razão entre dois tamanhos, um 4 vezes o outro, no mesmo processo: não depende
da velocidade da máquina. Os textos são sintéticos.
"""

import time

import pytest

from raio_x.contatos import extrair_contatos

# Texto proporcional fica perto de 4; o limite deixa folga para a oscilação da medida.
_RAZAO_MAXIMA = 10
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


def _custo(texto: str) -> float:
    """O menor tempo de processador entre várias leituras."""
    menor, voltas, comeco = float("inf"), 0, time.process_time()
    while voltas < 3 or (time.process_time() - comeco < 0.05 and voltas < 50):
        antes = time.process_time()
        extrair_contatos(texto)
        menor = min(menor, time.process_time() - antes)
        voltas += 1
    return menor


def _montar(peca: str, fim: str, tamanho: int) -> str:
    return (peca * (tamanho // len(peca) + 1))[: tamanho - len(fim)] + fim


@pytest.mark.serie
@pytest.mark.parametrize(
    ("peca", "fim", "pares"), _CASOS, ids=[f"t{n}" for n in range(len(_CASOS))]
)
def test_issue_601_leitura_em_tempo_proporcional(
    peca: str, fim: str, pares: tuple[tuple[int, int], ...]
) -> None:
    for menor, maior in pares:
        base, quadruplo = (
            _custo(_montar(peca, fim, tamanho)) for tamanho in (menor, maior)
        )
        assert quadruplo <= _RAZAO_MAXIMA * max(base, 1e-6), (
            f"{menor} para {maior}: {base:.6f} s para {quadruplo:.6f} s"
        )
