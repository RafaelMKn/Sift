"""StopEvaluator: por que a investigação para (#196, parte 1 da #39).

Os motivos são enumerados. Só `gate_impeditivo` é reprovação: `pistas_esgotadas` quer dizer que
a investigação parou sem achar, o que não reprova o alvo. Quando mais de um motivo vale ao mesmo
tempo, a ordem de `StopEvaluator.avaliar` decide.
"""

from dataclasses import dataclass
from enum import StrEnum


class MotivoDeParada(StrEnum):
    META_ATINGIDA = "meta_atingida"
    PISTAS_ESGOTADAS = "pistas_esgotadas"
    ORCAMENTO_ESGOTADO = "orcamento_esgotado"
    CANCELADA = "cancelada"
    LIMITE_DE_PASSOS = "limite_de_passos"
    GATE_IMPEDITIVO = "gate_impeditivo"


@dataclass(frozen=True, slots=True)
class Situacao:
    """O que o StopEvaluator precisa saber para decidir, tudo já calculado por quem chama."""

    cancelada: bool
    gates_reprovados: int
    meta_atingida: bool
    orcamento_bloqueia: bool
    passos: int
    limite_de_passos: int
    pendentes: int
    roteador_completo: bool


class StopEvaluator:
    """Decide se a admissão de trabalho novo continua. Devolve `None` para seguir."""

    def avaliar(self, situacao: Situacao) -> MotivoDeParada | None:
        """Ordem: cancelada, gate reprovado, meta, orçamento, limite e, por fim, falta de pistas.

        A meta vem antes do orçamento e do limite: quem preenche a meta no último passo
        permitido terminou com `meta_atingida`. Sem pendentes, a fila acabou; se o roteador
        cortou Actions por limite (`completo` falso), o motivo é `limite_de_passos`, não
        `pistas_esgotadas`.
        """
        if situacao.cancelada:
            return MotivoDeParada.CANCELADA
        if situacao.gates_reprovados:
            return MotivoDeParada.GATE_IMPEDITIVO
        if situacao.meta_atingida:
            return MotivoDeParada.META_ATINGIDA
        if situacao.orcamento_bloqueia:
            return MotivoDeParada.ORCAMENTO_ESGOTADO
        if situacao.passos >= situacao.limite_de_passos:
            return MotivoDeParada.LIMITE_DE_PASSOS
        if situacao.pendentes == 0:
            return (
                MotivoDeParada.PISTAS_ESGOTADAS
                if situacao.roteador_completo
                else MotivoDeParada.LIMITE_DE_PASSOS
            )
        return None
