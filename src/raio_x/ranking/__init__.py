"""Ranking explicável e versionado dos candidatos acionáveis (#316, parte 1 da #47).

Pesos e rankings são gravados com histórico (#433). Contrato e uso: `docs/engenharia/ranking.md`.
Nada no produto chama o pacote ainda.
"""

from raio_x.ranking.armazenamento import ArmazenamentoRankings
from raio_x.ranking.configuracao import (
    CAMINHO_PADRAO,
    PesosIniciais,
    ler_pesos_iniciais,
)
from raio_x.ranking.erros import CodigoDeRecusa, RankingRecusado
from raio_x.ranking.motor import (
    Colocado,
    Contribuicao,
    ForaDaOrdem,
    Incompleto,
    RankingResult,
    ranquear,
)
from raio_x.ranking.servico import (
    AUTOR_DO_SISTEMA,
    POLITICA_INICIAL,
    Ativacao,
    HistoricoDeRankings,
    RankingGravado,
    RegistroDoRanking,
)
from raio_x.ranking.tipos import (
    Candidato,
    Componente,
    EstadoDaQualificacao,
    Pesos,
    RankingPolicy,
    Referencia,
    TipoDeReferencia,
    Unidade,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
)

__all__ = [
    "AUTOR_DO_SISTEMA",
    "CAMINHO_PADRAO",
    "POLITICA_INICIAL",
    "ArmazenamentoRankings",
    "Ativacao",
    "Candidato",
    "CodigoDeRecusa",
    "Colocado",
    "Componente",
    "Contribuicao",
    "EstadoDaQualificacao",
    "ForaDaOrdem",
    "HistoricoDeRankings",
    "Incompleto",
    "Pesos",
    "PesosIniciais",
    "RankingGravado",
    "RankingPolicy",
    "RankingRecusado",
    "RankingResult",
    "Referencia",
    "RegistroDoRanking",
    "TipoDeReferencia",
    "Unidade",
    "ValorDoComponente",
    "VersaoDaQualificacao",
    "VersaoDoIcp",
    "ler_pesos_iniciais",
    "ranquear",
]
