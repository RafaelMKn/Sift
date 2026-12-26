"""Claim, Evidence, revisão auditada e estados, em memória (#200, parte 1 da #41).

Contrato, estados e regra de relevância: `docs/engenharia/evidencias.md`.
"""

from raio_x.evidencias.armazenamento import (
    ArmazenamentoEmMemoria,
    ArmazenamentoEvidencias,
    LeituraDeObservacoes,
)
from raio_x.evidencias.atribuicao import (
    SituacaoDoSite,
    cita_so_a_unidade,
    situacao_do_site,
)
from raio_x.evidencias.erros import (
    ConteudoDivergente,
    EvidenciaInvalida,
    TrechoNaoEncontrado,
    VereditoInvalido,
)
from raio_x.evidencias.estado import (
    CAMPOS_MULTIVALORADOS,
    VERSAO_CAMPOS_MULTIVALORADOS,
)
from raio_x.evidencias.relevancia import ValidadorSemantico
from raio_x.evidencias.servico import ServicoEvidencias
from raio_x.evidencias.tipos import (
    Claim,
    Dimensao,
    EstadoClaim,
    Evidence,
    EvidenceRef,
    EvidenciaDoClaim,
    Metodo,
    Natureza,
    Revisao,
    SituacaoDoClaim,
    SituacaoPorPolitica,
    TipoEvidencia,
    Veredito,
    VersaoDoClaim,
)

__all__ = [
    "CAMPOS_MULTIVALORADOS",
    "VERSAO_CAMPOS_MULTIVALORADOS",
    "ArmazenamentoEmMemoria",
    "ArmazenamentoEvidencias",
    "Claim",
    "ConteudoDivergente",
    "Dimensao",
    "EstadoClaim",
    "EvidenciaDoClaim",
    "EvidenciaInvalida",
    "Evidence",
    "EvidenceRef",
    "LeituraDeObservacoes",
    "Metodo",
    "Natureza",
    "Revisao",
    "ServicoEvidencias",
    "SituacaoDoClaim",
    "SituacaoPorPolitica",
    "SituacaoDoSite",
    "TipoEvidencia",
    "TrechoNaoEncontrado",
    "ValidadorSemantico",
    "Veredito",
    "VereditoInvalido",
    "VersaoDoClaim",
    "cita_so_a_unidade",
    "situacao_do_site",
]
