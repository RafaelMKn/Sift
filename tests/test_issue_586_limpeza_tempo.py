"""A limpeza de contatos termina em tempo proporcional ao tamanho do texto (#586).

A medida é a razão entre dois tamanhos, um o dobro do outro, no mesmo processo: não depende
da velocidade da máquina. Os textos são sintéticos.
"""

import time

import pytest

from raio_x.mascara_cpf import limpar_contatos

# Texto proporcional fica perto de 2; o limite deixa folga para a oscilação da medida.
_RAZAO_MAXIMA = 3
# Acima do limite, os dois tamanhos são medidos mais este número de vezes antes de reprovar.
_CONFERENCIAS = 3
_MEDIDA_CURTA = 1.0  # segundos no tamanho maior; a partir daí a medida não é refeita
# O par menor vem primeiro, para uma reprovação aparecer em segundos. Cada par fica de um
# só lado do tamanho até o qual a máscara guarda o que já leu.
_PARES = ((10_000, 20_000), (125_000, 250_000))
_PRIVADOS = "".join(map(chr, range(0xE000, 0xE100))) + "\U0001f600"
_FIM = "\nAtendemos de segunda a sexta.\n"
# Começo do texto, peça repetida e final.
_CASOS = (
    (_PRIVADOS, "[](", _FIM),
    ("\x00" + _PRIVADOS, "[](", _FIM),
    ("\x00", "[a](\x00", _FIM),
    (_PRIVADOS, "[](", ")" + _FIM),
    (_PRIVADOS, "[a](b) [](\n", _FIM),
)


def _montar(comeco: str, peca: str, fim: str, tamanho: int) -> str:
    sobra = tamanho - len(comeco) - len(fim)
    return comeco + (peca * (sobra // len(peca) + 1))[:sobra] + fim


def _custo(texto: str) -> float:
    """O menor tempo de processador entre várias limpezas."""
    menor, voltas, inicio = float("inf"), 0, time.process_time()
    while voltas < 3 or (time.process_time() - inicio < 0.05 and voltas < 50):
        antes = time.process_time()
        limpar_contatos(texto)
        menor = min(menor, time.process_time() - antes)
        voltas += 1
    return menor


@pytest.mark.serie
@pytest.mark.parametrize(
    ("comeco", "peca", "fim"), _CASOS, ids=[f"t{n}" for n in range(len(_CASOS))]
)
def test_issue_586_limpeza_em_tempo_proporcional(comeco, peca, fim):
    for menor, maior in _PARES:
        textos = [_montar(comeco, peca, fim, tamanho) for tamanho in (menor, maior)]
        base, dobro = map(_custo, textos)
        if dobro > _RAZAO_MAXIMA * max(base, 1e-6) and dobro < _MEDIDA_CURTA:
            for _ in range(_CONFERENCIAS):
                base = min(base, _custo(textos[0]))
                dobro = min(dobro, _custo(textos[1]))
        assert dobro <= _RAZAO_MAXIMA * max(base, 1e-6), (
            f"{menor} para {maior}: {base:.6f} s para {dobro:.6f} s"
        )
