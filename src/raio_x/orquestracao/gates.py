"""Interface dos gates impeditivos baratos (#196). A implementação real fica no M4."""

from collections.abc import Collection
from enum import StrEnum
from typing import Protocol


class VeredictoDeGate(StrEnum):
    """Resposta de um gate: ainda não dá para dizer é `desconhecido`, e não reprova."""

    APROVADO = "aprovado"
    REPROVADO = "reprovado"
    DESCONHECIDO = "desconhecido"


class AvaliadorDeGates(Protocol):
    """Avalia um gate impeditivo barato com o que já se sabe.

    `gate` é o nome do campo da classe dos gates impeditivos no `Objetivo`; `conhecidos` são
    os campos já preenchidos. O orquestrador chama de novo a cada passo enquanto o veredito
    for `desconhecido`. Um gate `reprovado` encerra a investigação com `gate_impeditivo`.
    """

    def avaliar(self, gate: str, conhecidos: Collection[str]) -> VeredictoDeGate: ...
