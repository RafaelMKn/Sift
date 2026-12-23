"""Qualificação pelos oito gates, com ICP e política versionados (#306, parte 1 da #46).

Contrato e regras: `docs/engenharia/qualificacao.md`.
"""

from raio_x.qualificacao.erros import CodigoDeRecusa, QualificacaoRecusada
from raio_x.qualificacao.regras import conferir_validade, qualificar
from raio_x.qualificacao.tipos import (
    ESCALA_DO_FIT,
    CodigoDoGate,
    CriterioAvaliado,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    EntradaDaQualificacao,
    Estado,
    Gate,
    GateResult,
    Icp,
    MotivoDeStale,
    Qualification,
    QualificationPolicy,
    Referencia,
    Resultado,
    StaleQualification,
    TipoDeReferencia,
)

__all__ = [
    "ESCALA_DO_FIT",
    "CodigoDeRecusa",
    "CodigoDoGate",
    "CriterioAvaliado",
    "Dado",
    "DadoDeFit",
    "DadoDeIcp",
    "EntradaDaQualificacao",
    "Estado",
    "Gate",
    "GateResult",
    "Icp",
    "MotivoDeStale",
    "QualificacaoRecusada",
    "Qualification",
    "QualificationPolicy",
    "Referencia",
    "Resultado",
    "StaleQualification",
    "TipoDeReferencia",
    "conferir_validade",
    "qualificar",
]
