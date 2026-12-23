"""Oportunidade por oferta e briefing só com fatos (#292, parte 1 da #44).

Contrato e regras: `docs/engenharia/oportunidades.md`.
"""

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

__all__ = [
    "VERSAO_REGRAS",
    "Briefing",
    "CodigoDeRecusa",
    "Contraindicacao",
    "ContraindicacaoSustentada",
    "Edicao",
    "EntradaDaAnalise",
    "EstadoDaOportunidade",
    "Fato",
    "FitDaOferta",
    "Hipotese",
    "HistoricoDoBriefing",
    "Lacuna",
    "MotivoDaLacuna",
    "MotivoDoEstado",
    "OfertaAnalisada",
    "Oportunidade",
    "OportunidadeRecusada",
    "Pergunta",
    "Proposicao",
    "Sinal",
    "chave_de_entrada",
    "editar_briefing",
    "iniciar_historico",
    "montar_briefing",
    "montar_oportunidade",
    "oportunidade_vencida",
]
