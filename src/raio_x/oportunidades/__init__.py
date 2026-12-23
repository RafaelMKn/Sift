"""Oportunidade por oferta e briefing só com fatos (#292), com gravação e histórico (#315).

Contrato e regras: `docs/engenharia/oportunidades.md`.
"""

from raio_x.oportunidades.armazenamento import ArmazenamentoOportunidades
from raio_x.oportunidades.briefing import (
    Briefing,
    Edicao,
    Fato,
    Hipotese,
    HistoricoDoBriefing,
    Pergunta,
    editar_briefing,
    iniciar_historico,
    montar_briefing,
)
from raio_x.oportunidades.entrada import (
    VERSAO_REGRAS,
    EntradaDaAnalise,
    FitDaOferta,
    OfertaAnalisada,
    chave_de_entrada,
)
from raio_x.oportunidades.erros import CodigoDeRecusa, OportunidadeRecusada
from raio_x.oportunidades.regras import (
    Contraindicacao,
    ContraindicacaoSustentada,
    EstadoDaOportunidade,
    Lacuna,
    MotivoDaLacuna,
    MotivoDoEstado,
    Oportunidade,
    Proposicao,
    Sinal,
    montar_oportunidade,
    oportunidade_vencida,
)
from raio_x.oportunidades.servico import (
    SEM_IA,
    AnaliseGravada,
    BriefingLido,
    CodigoDaGravacao,
    FatoLido,
    GravacaoRecusada,
    OfertaMudada,
    Registro,
    RegistroDaProposicao,
    RegistroDoFit,
    ServicoOportunidades,
)

__all__ = [
    "SEM_IA",
    "VERSAO_REGRAS",
    "AnaliseGravada",
    "ArmazenamentoOportunidades",
    "Briefing",
    "BriefingLido",
    "CodigoDaGravacao",
    "CodigoDeRecusa",
    "Contraindicacao",
    "ContraindicacaoSustentada",
    "Edicao",
    "EntradaDaAnalise",
    "EstadoDaOportunidade",
    "Fato",
    "FatoLido",
    "FitDaOferta",
    "GravacaoRecusada",
    "Hipotese",
    "HistoricoDoBriefing",
    "Lacuna",
    "MotivoDaLacuna",
    "MotivoDoEstado",
    "OfertaAnalisada",
    "OfertaMudada",
    "Oportunidade",
    "OportunidadeRecusada",
    "Pergunta",
    "Proposicao",
    "Registro",
    "RegistroDaProposicao",
    "RegistroDoFit",
    "ServicoOportunidades",
    "Sinal",
    "chave_de_entrada",
    "editar_briefing",
    "iniciar_historico",
    "montar_briefing",
    "montar_oportunidade",
    "oportunidade_vencida",
]
