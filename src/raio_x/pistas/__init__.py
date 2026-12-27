"""Grafo de pistas e roteador determinístico (#150, parte 1 da #37).

Contrato das partes seguintes (adaptadores #152) e do Policy Gate (#151, `politica.py`):
`docs/engenharia/pistas.md`.
"""

from raio_x.pistas.erros import ManifestoInvalido, PistaInvalida, ResultadoInvalido
from raio_x.pistas.manifesto import FONTES_DE_POLITICA, Manifesto
from raio_x.pistas.politica import (
    DIREITOS_PADRAO,
    Direitos,
    MotivoNegacao,
    PolicyGate,
    fonte_restrita_por_politica,
)
from raio_x.pistas.roteador import (
    Adaptador,
    AvaliadorPolitica,
    Decisao,
    Descarte,
    Motivo,
    Roteador,
    Roteamento,
)
from raio_x.pistas.tipos import (
    ESCOPO_PADRAO,
    TIPOS_DE_NO,
    Action,
    Clue,
    Edge,
    EvidenciaRef,
    FalhaDaFonte,
    Node,
    Origem,
    Relacao,
    Result,
)

__all__ = [
    "DIREITOS_PADRAO",
    "fonte_restrita_por_politica",
    "ESCOPO_PADRAO",
    "FONTES_DE_POLITICA",
    "TIPOS_DE_NO",
    "Action",
    "Adaptador",
    "AvaliadorPolitica",
    "Clue",
    "Decisao",
    "Descarte",
    "Direitos",
    "Edge",
    "EvidenciaRef",
    "FalhaDaFonte",
    "Manifesto",
    "ManifestoInvalido",
    "Motivo",
    "MotivoNegacao",
    "Node",
    "Origem",
    "PistaInvalida",
    "PolicyGate",
    "Relacao",
    "ResultadoInvalido",
    "Result",
    "Roteador",
    "Roteamento",
]
