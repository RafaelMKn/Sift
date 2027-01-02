"""#587: `limpar_trecho` tira imagens e, nos links, deixa o rótulo. Só texto sintético."""

import random
import re

from raio_x.web.dados import limpar_trecho

PECAS = ("a", "é", " ", "\n", "!", "[", "]", "(", ")", "![", "](", "x.example")


def _por_expressao(texto):
    """A mesma regra, escrita como expressão regular, para comparar."""
    sem_imagem = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", texto)
    return " ".join(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", sem_imagem).split())


def test_limpar_trecho_da_o_mesmo_resultado_da_expressao_regular():
    sorteio = random.Random(587)  # noqa: S311 — sorteio repetível de teste
    textos = [
        "".join(sorteio.choices(PECAS, k=sorteio.randint(0, 40))) for _ in range(20_000)
    ]
    assert [t for t in textos if limpar_trecho(t) != _por_expressao(t)] == []
    assert limpar_trecho("ver ![foto](f.png) [o  site](https://x.example)\nhoje") == (
        "ver o site hoje"
    )
