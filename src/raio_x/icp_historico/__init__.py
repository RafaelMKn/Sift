"""Histórico comercial para o ICP, sem persistência ou proposta automática."""

from .criterios import Amostra, Avaliacao, Contagem, avaliar_criterios
from .leitura import (
    Descarte,
    ErroHistorico,
    Historico,
    Linha,
    Planilha,
    Referencia,
    Registro,
    Resultado,
    ler_csv_historico,
    resolver_historico,
)
from .parametros import (
    CAMINHO_DOS_PARAMETROS,
    ParametrosDoICP,
    ParametrosIniciais,
    ler_parametros,
)
from .versao import (
    Atendido,
    Grupo,
    Observados,
    Validacao,
    validar_observados,
    validar_recorte,
    validar_versao,
)

__all__ = [
    "CAMINHO_DOS_PARAMETROS",
    "Amostra",
    "Atendido",
    "Avaliacao",
    "Contagem",
    "Descarte",
    "ErroHistorico",
    "Grupo",
    "Historico",
    "Linha",
    "Observados",
    "ParametrosDoICP",
    "ParametrosIniciais",
    "Planilha",
    "Referencia",
    "Registro",
    "Resultado",
    "Validacao",
    "avaliar_criterios",
    "ler_csv_historico",
    "ler_parametros",
    "resolver_historico",
    "validar_observados",
    "validar_recorte",
    "validar_versao",
]
