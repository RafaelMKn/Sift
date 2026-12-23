"""Rubricas de cobertura por eixo (#252, parte 1 da #43).

Contrato e uso: `docs/engenharia/rubricas.md`.
"""

from raio_x.rubricas.cobertura import (
    ClaimDoEixo,
    Cobertura,
    EixoAvaliado,
    GrupoAvaliado,
    MotivoSemCobertura,
    ResultadoDeCobertura,
    SituacaoDoEixo,
    avaliar_cobertura,
)
from raio_x.rubricas.configuracao import (
    GRUPOS,
    EixoDaRubrica,
    GrupoDaRubrica,
    Rubrica,
    TipoDeNegocio,
    carregar_rubrica,
    rubrica_padrao,
)
from raio_x.rubricas.erros import (
    EntradaInvalida,
    MisturaDeAlvo,
    MisturaDeWorkspace,
    RubricaInvalida,
)

__all__ = [
    "GRUPOS",
    "ClaimDoEixo",
    "Cobertura",
    "EixoAvaliado",
    "EixoDaRubrica",
    "EntradaInvalida",
    "GrupoAvaliado",
    "GrupoDaRubrica",
    "MisturaDeAlvo",
    "MisturaDeWorkspace",
    "MotivoSemCobertura",
    "ResultadoDeCobertura",
    "Rubrica",
    "RubricaInvalida",
    "SituacaoDoEixo",
    "TipoDeNegocio",
    "avaliar_cobertura",
    "carregar_rubrica",
    "rubrica_padrao",
]
