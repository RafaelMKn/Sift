"""Qualificação pelos oito gates, com ICP, política e histórico gravados (#306 e #319, partes da #46).

Contrato e regras: `docs/engenharia/qualificacao.md`.
"""

from raio_x.qualificacao.armazenamento import (
    ArmazenamentoQualificacoes,
    LinhasDaQualificacao,
    TipoDeVersao,
)
from raio_x.qualificacao.erros import CodigoDeRecusa, QualificacaoRecusada
from raio_x.qualificacao.regras import conferir_validade, qualificar
from raio_x.qualificacao.servico import (
    Acionaveis,
    Ativacao,
    HistoricoDeQualificacoes,
    Registro,
)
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
    "Acionaveis",
    "ArmazenamentoQualificacoes",
    "Ativacao",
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
    "HistoricoDeQualificacoes",
    "Icp",
    "LinhasDaQualificacao",
    "MotivoDeStale",
    "QualificacaoRecusada",
    "Qualification",
    "QualificationPolicy",
    "Referencia",
    "Registro",
    "Resultado",
    "StaleQualification",
    "TipoDeReferencia",
    "TipoDeVersao",
    "conferir_validade",
    "qualificar",
]
