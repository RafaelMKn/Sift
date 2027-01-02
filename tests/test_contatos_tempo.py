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


def _custo(texto: str) -> float:
    """O menor tempo de processador entre várias leituras."""
    menor, voltas, comeco = float("inf"), 0, time.process_time()
    while voltas < 3 or (time.process_time() - comeco < 0.05 and voltas < 50):
        antes = time.process_time()
        extrair_contatos(texto)
        menor = min(menor, time.process_time() - antes)
        voltas += 1
    return menor


@pytest.mark.parametrize("peca", _TEXTOS, ids=[f"t{n}" for n in range(len(_TEXTOS))])
def test_issue_601_leitura_em_tempo_proporcional(peca: str) -> None:
    for menor, maior in _PARES:
        base, quadruplo = (
            _custo((peca * (tamanho // len(peca) + 1))[:tamanho])
            for tamanho in (menor, maior)
        )
        assert quadruplo <= _RAZAO_MAXIMA * max(base, 1e-6), (
            f"{menor} para {maior}: {base:.6f} s para {quadruplo:.6f} s"
        )
