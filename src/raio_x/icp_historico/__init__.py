"""Histórico comercial para o ICP, sem persistência ou proposta automática."""

from .criterios import Amostra, Avaliacao, Contagem, avaliar_criterios
from .leitura import (
    Descarte,
    Empresa,
    ErroHistorico,
    Historico,
    Registro,
    Resultado,
    ler_csv_historico,
)

__all__ = [
    "Amostra",
    "Avaliacao",
    "Contagem",
    "Descarte",
    "Empresa",
    "ErroHistorico",
    "Historico",
    "Registro",
    "Resultado",
    "avaliar_criterios",
    "ler_csv_historico",
]
