"""Orquestrador determinístico, em memória e sem IA (#196, parte 1 da #39).

Camada de Domínio, acima de `pistas`: orçamento com reserva que falha fechado, análise de
lacunas, prioridade por heurística versionada, avaliação de parada e o laço sobre os passos do
roteador (`iniciar`, `receber`, `instantaneo`). O gancho `PlanejadorSemantico` (#203, parte 2)
deixa um planejador injetado propor a próxima Action da lista; o pacote valida e falha fechado.
Contrato: `docs/engenharia/orquestracao.md`.
"""

from raio_x.orquestracao.calibracao import CAMINHO_PADRAO, Calibracao
from raio_x.orquestracao.erros import (
    AdmissaoFechada,
    ConfiguracaoInvalida,
    OrcamentoExcedido,
    OrcamentoRecusado,
    OrquestracaoInvalida,
    ReservaInvalida,
)
from raio_x.orquestracao.gates import AvaliadorDeGates, VeredictoDeGate
from raio_x.orquestracao.lacunas import (
    Capacidades,
    ClasseDeCampo,
    GapAnalyzer,
    Lacuna,
    Objetivo,
)
from raio_x.orquestracao.orcamento import (
    BudgetLedger,
    Dimensoes,
    Reserva,
    Violacao,
)
from raio_x.orquestracao.orquestrador import (
    CamposPorTipoDeNo,
    Estimador,
    ExtratorDeCampos,
    Medidor,
    Orquestrador,
    Passo,
    Retrato,
    UmaAcaoPorPasso,
)
from raio_x.orquestracao.parada import MotivoDeParada, Situacao, StopEvaluator
from raio_x.orquestracao.planejamento import (
    Candidata,
    MotivoDoFallback,
    OrigemDaEscolha,
    Planejamento,
    PlanejadorSemantico,
    Proposta,
)
from raio_x.orquestracao.prioridade import (
    Heuristica,
    Pesos,
    Pontuacao,
    PontosPorClasse,
    PriorityScheduler,
)

__all__ = [
    "CAMINHO_PADRAO",
    "AdmissaoFechada",
    "AvaliadorDeGates",
    "BudgetLedger",
    "Calibracao",
    "CamposPorTipoDeNo",
    "Candidata",
    "Capacidades",
    "ClasseDeCampo",
    "ConfiguracaoInvalida",
    "Dimensoes",
    "Estimador",
    "ExtratorDeCampos",
    "GapAnalyzer",
    "Heuristica",
    "Lacuna",
    "Medidor",
    "MotivoDeParada",
    "MotivoDoFallback",
    "Objetivo",
    "OrcamentoExcedido",
    "OrcamentoRecusado",
    "OrigemDaEscolha",
    "Orquestrador",
    "OrquestracaoInvalida",
    "Passo",
    "Pesos",
    "PlanejadorSemantico",
    "Planejamento",
    "Pontuacao",
    "PontosPorClasse",
    "PriorityScheduler",
    "Proposta",
    "Reserva",
    "ReservaInvalida",
    "Retrato",
    "Situacao",
    "StopEvaluator",
    "UmaAcaoPorPasso",
    "VeredictoDeGate",
    "Violacao",
]
