"""A normalização da página é linear e dá o mesmo resultado dos padrões que ela substituiu."""

import random
import re
import time

import pytest

from raio_x.verificacao_evidencia import _sem_sintaxe

_IMAGEM = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_ALFABETO = ["!", "[", "]", "(", ")", "a", " ", "\n", "![", "](", "é"]


def _pelos_padroes(texto: str) -> str:
    return _LINK.sub(r"\1", _IMAGEM.sub("", texto))


def test_mesmo_resultado_dos_padroes_em_textos_sinteticos() -> None:
    sorteio = random.Random(587)  # noqa: S311
    for _ in range(20_000):
        texto = "".join(sorteio.choice(_ALFABETO) for _ in range(sorteio.randrange(30)))
        assert _sem_sintaxe(texto) == _pelos_padroes(texto), repr(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "![logo](a.png) [Equipe](/sobre) própria",
        "[rótulo\nem duas linhas](/a\n/b)",
        "[![selo](s.png)](/premio)",
        "[sem par(x) [outro](/y)",
        "[sem fim](/z ![tambem](",
    ],
)
def test_casos_de_markdown(texto: str) -> None:
    assert _sem_sintaxe(texto) == _pelos_padroes(texto)


@pytest.mark.parametrize("abertura", ["[", "![", "[](", "![]("])
def test_abertura_sem_par_nao_volta_a_varrer_o_texto(abertura: str) -> None:
    # 1 MiB: uma varredura por abertura levaria minutos.
    texto = (abertura * (1_048_576 // len(abertura) + 1))[:1_048_576]
    inicio = time.process_time()
    assert _sem_sintaxe(texto) == texto
    assert time.process_time() - inicio < 2
