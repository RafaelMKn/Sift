"""A nota do Fit pela soma dos critérios da oferta (#583, seção 1).

A conta é do código, nunca da IA: `10 × atendidos ÷ total`, em número inteiro, com meio ponto para
cima. O critério sem resposta não soma, mas conta no total. Sem nenhuma resposta não há nota:
desconhecido não vira zero.
"""

from collections.abc import Sequence
from typing import Final, Literal, get_args

__all__ = ["MAX_CRITERIOS", "SituacaoDoCriterio", "nota_do_fit"]

SituacaoDoCriterio = Literal["atende", "nao_atende", "sem_informacao"]
MAX_CRITERIOS: Final = 10


def nota_do_fit(situacoes: Sequence[SituacaoDoCriterio]) -> int | None:
    """A nota de 0 a 10, ou `None` quando nenhum critério teve resposta."""
    total = len(situacoes)
    conhecidas = get_args(SituacaoDoCriterio)
    if not 0 < total <= MAX_CRITERIOS or any(s not in conhecidas for s in situacoes):
        raise ValueError("A nota pede de 1 a 10 critérios com situação conhecida.")
    if all(s == "sem_informacao" for s in situacoes):
        return None
    atendidos = sum(s == "atende" for s in situacoes)
    return (20 * atendidos + total) // (2 * total)
