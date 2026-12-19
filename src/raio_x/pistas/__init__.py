"""Grafo de pistas e roteador determinístico (#150, parte 1 da #37).

Contrato das partes seguintes (Policy Gate #151, adaptadores #152): `docs/engenharia/pistas.md`.
"""

from raio_x.pistas.erros import ManifestoInvalido, PistaInvalida, ResultadoInvalido
from raio_x.pistas.manifesto import FONTES_DE_POLITICA, Manifesto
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
    Node,
    Origem,
    Relacao,
    Result,
)

__all__ = [
    "ESCOPO_PADRAO",
    "FONTES_DE_POLITICA",
    "TIPOS_DE_NO",
    "Action",
    "Adaptador",
    "AvaliadorPolitica",
    "Clue",
    "Decisao",
    "Descarte",
    "Edge",
    "EvidenciaRef",
    "Manifesto",
    "ManifestoInvalido",
    "Motivo",
    "Node",
    "Origem",
    "PistaInvalida",
    "Relacao",
    "ResultadoInvalido",
    "Result",
    "Roteador",
    "Roteamento",
]
