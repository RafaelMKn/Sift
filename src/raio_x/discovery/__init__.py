"""Descoberta de candidatos a partir do catálogo (#35, parte 1).

Contrato: `docs/engenharia/discovery.md`. Esta parte é só leitura: o plano congelado
(`QueryPlan`), o adaptador do catálogo, a resolução contra as empresas do Workspace e a
paginação determinística. Não grava ProspectingRun (#154) e não altera o catálogo.
"""

from raio_x.discovery.adaptador import AdaptadorDescoberta, Capacidades, PaginaBruta
from raio_x.discovery.candidato import Candidato, Origem
from raio_x.discovery.catalogo import AdaptadorCatalogo
from raio_x.discovery.descoberta import (
    Contagens,
    Descoberta,
    Descobridor,
    PaginaDeCandidatos,
    Recusa,
)
from raio_x.discovery.erros import (
    AdaptadorInvalido,
    CandidatoInvalido,
    CnpjInvalido,
    CursorInvalido,
    ErroDiscovery,
    FonteNaoAutorizada,
    PlanoInvalido,
)
from raio_x.discovery.fontes import POLITICAS, PoliticaDeFonte
from raio_x.discovery.plano import ESCOPOS, QueryPlan
from raio_x.discovery.resolucao import (
    CandidatoResolvido,
    Resolucao,
    ResolvedorDeEmpresas,
)

__all__ = [
    "ESCOPOS",
    "POLITICAS",
    "AdaptadorCatalogo",
    "AdaptadorDescoberta",
    "AdaptadorInvalido",
    "Candidato",
    "CandidatoInvalido",
    "CandidatoResolvido",
    "Capacidades",
    "CnpjInvalido",
    "Contagens",
    "CursorInvalido",
    "Descoberta",
    "Descobridor",
    "ErroDiscovery",
    "FonteNaoAutorizada",
    "Origem",
    "PaginaBruta",
    "PaginaDeCandidatos",
    "PlanoInvalido",
    "PoliticaDeFonte",
    "QueryPlan",
    "Recusa",
    "Resolucao",
    "ResolvedorDeEmpresas",
]
