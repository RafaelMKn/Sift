"""Listas, histórico de entrega e bloqueio de contato (#317, parte 1 da #48).

Contrato e regras: `docs/engenharia/listas.md`.
"""

from raio_x.listas.bloqueio import (
    Bloqueio,
    ContatosDoAlvo,
    MotivoDoBloqueio,
    TipoDeBloqueio,
    desfazer_bloqueio,
    registrar_bloqueio,
    tipos_bloqueados,
)
from raio_x.listas.erros import (
    CodigoDeRecusa,
    ListaRecusada,
)
from raio_x.listas.lista import (
    ENTRADAS,
    SAIDAS,
    Chave,
    DeliveryHistory,
    EstadoDaQualificacao,
    EventoDaLista,
    LeadAcionavel,
    LeadList,
    ListMembership,
    ListaComHistorico,
    MotivoDoHistorico,
    SituacaoDoLead,
    incluir,
    projetar_acionaveis,
    registrar_entrega,
    remover,
)

__all__ = [
    "ENTRADAS",
    "SAIDAS",
    "Bloqueio",
    "Chave",
    "CodigoDeRecusa",
    "ContatosDoAlvo",
    "DeliveryHistory",
    "EstadoDaQualificacao",
    "EventoDaLista",
    "LeadAcionavel",
    "LeadList",
    "ListMembership",
    "ListaComHistorico",
    "ListaRecusada",
    "MotivoDoBloqueio",
    "MotivoDoHistorico",
    "SituacaoDoLead",
    "TipoDeBloqueio",
    "desfazer_bloqueio",
    "incluir",
    "projetar_acionaveis",
    "registrar_bloqueio",
    "registrar_entrega",
    "remover",
    "tipos_bloqueados",
]
