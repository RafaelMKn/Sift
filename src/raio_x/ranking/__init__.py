"""Ranking explicável e versionado dos candidatos acionáveis (#316, parte 1 da #47).

Contrato e uso: `docs/engenharia/ranking.md`. Nada no produto chama o pacote ainda.
"""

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
    "CAMINHO_PADRAO",
    "Candidato",
    "CodigoDeRecusa",
    "Colocado",
    "Componente",
    "Contribuicao",
    "EstadoDaQualificacao",
    "ForaDaOrdem",
    "Incompleto",
    "Pesos",
    "PesosIniciais",
    "RankingPolicy",
    "RankingRecusado",
    "RankingResult",
    "Referencia",
    "TipoDeReferencia",
    "Unidade",
    "ValorDoComponente",
    "VersaoDaQualificacao",
    "VersaoDoIcp",
    "ler_pesos_iniciais",
    "ranquear",
]
