"""Orquestrador determinístico, em memória e sem IA (#196, parte 1 da #39).

Camada de Domínio, acima de `pistas`: orçamento com reserva que falha fechado, análise de
lacunas, prioridade por heurística versionada, avaliação de parada e o laço sobre os passos do
roteador (`iniciar`, `receber`, `instantaneo`). O gancho `PlanejadorSemantico` (#203, parte 2)
deixa um planejador injetado propor a próxima Action da lista; o pacote valida e falha fechado.
`OrquestradorDuravel` (#215, parte 3a) roda o mesmo laço sobre uma InvestigationRun persistida, com
a fila, o grafo e os eventos injetados por Protocol e o orçamento compartilhado entre processos.
Com um `Disjuntor` injetado (#216, parte 3b), a fonte instável é deixada de lado: a Action vai para
outra fonte elegível ou a pista fica adiada. A posse (`ArmazenamentoPosse`, #257, parte 3c) deixa um
orquestrador por execução, e a retomada refaz o laço a partir do grafo persistido. Contrato: `docs/engenharia/orquestracao.md`.
"""

from raio_x.orquestracao.calibracao import CAMINHO_PADRAO, Calibracao
from raio_x.orquestracao.disjuntor import (
    EVENTO_DE_ABERTURA,
    EVENTO_DE_ADIAMENTO,
    EVENTO_DE_FECHAMENTO,
    EVENTO_DE_TROCA,
    Adiamento,
    ArmazenamentoDisjuntor,
    CalibracaoDoDisjuntor,
    CodigoDoDisjuntor,
    Disjuntor,
    EstadoDoDisjuntor,
    MotivoDoAdiamento,
    Passagem,
    chave_da_fonte,
)
from raio_x.orquestracao.duravel import (
    EVENTO_DE_PARADA,
    CalibracaoDuravel,
    CicloDaExecucao,
    CodigoDeParada,
    FilaDuravel,
    GrafoPersistido,
    ItemDaFila,
    LeitorDeExecucao,
    OrquestradorDuravel,
    RegistroDeEventos,
)
from raio_x.orquestracao.erros import (
    AdmissaoFechada,
    AguardandoVez,
    ConfiguracaoInvalida,
    ExecucaoComOrquestrador,
    OrcamentoExcedido,
    OrcamentoRecusado,
    OrquestracaoInvalida,
    PartidaRecusada,
    PosseDoOrquestradorPerdida,
    ReservaInvalida,
    RetomadaDivergente,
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
    ArmazenamentoOrcamento,
    BudgetLedger,
    Compartilhamento,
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
from raio_x.orquestracao.posse import ArmazenamentoPosse
from raio_x.orquestracao.prioridade import (
    Heuristica,
    Pesos,
    Pontuacao,
    PontosPorClasse,
    PriorityScheduler,
)

__all__ = [
    "CAMINHO_PADRAO",
    "EVENTO_DE_ABERTURA",
    "EVENTO_DE_ADIAMENTO",
    "EVENTO_DE_FECHAMENTO",
    "EVENTO_DE_PARADA",
    "EVENTO_DE_TROCA",
    "Adiamento",
    "ArmazenamentoDisjuntor",
    "AdmissaoFechada",
    "AguardandoVez",
    "ArmazenamentoOrcamento",
    "ArmazenamentoPosse",
    "AvaliadorDeGates",
    "BudgetLedger",
    "Calibracao",
    "CalibracaoDoDisjuntor",
    "CalibracaoDuravel",
    "CamposPorTipoDeNo",
    "Candidata",
    "Capacidades",
    "CicloDaExecucao",
    "ClasseDeCampo",
    "CodigoDeParada",
    "CodigoDoDisjuntor",
    "Compartilhamento",
    "ConfiguracaoInvalida",
    "Dimensoes",
    "Disjuntor",
    "EstadoDoDisjuntor",
    "Estimador",
    "ExecucaoComOrquestrador",
    "ExtratorDeCampos",
    "FilaDuravel",
    "GapAnalyzer",
    "GrafoPersistido",
    "Heuristica",
    "ItemDaFila",
    "Lacuna",
    "LeitorDeExecucao",
    "Medidor",
    "MotivoDeParada",
    "MotivoDoAdiamento",
    "MotivoDoFallback",
    "Objetivo",
    "OrcamentoExcedido",
    "OrcamentoRecusado",
    "OrigemDaEscolha",
    "Orquestrador",
    "OrquestradorDuravel",
    "OrquestracaoInvalida",
    "PartidaRecusada",
    "Passagem",
    "Passo",
    "Pesos",
    "PlanejadorSemantico",
    "Planejamento",
    "Pontuacao",
    "PontosPorClasse",
    "PosseDoOrquestradorPerdida",
    "PriorityScheduler",
    "Proposta",
    "RegistroDeEventos",
    "Reserva",
    "ReservaInvalida",
    "RetomadaDivergente",
    "Retrato",
    "Situacao",
    "StopEvaluator",
    "UmaAcaoPorPasso",
    "VeredictoDeGate",
    "Violacao",
    "chave_da_fonte",
]
