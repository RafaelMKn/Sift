"""Claims de cadastro, canais e presença a partir da página lida (#283, parte 2 da #43).

Contrato e uso: `docs/engenharia/rubricas.md`, seção "Claims a partir do site".
"""

from raio_x.claims_site.proposta import (
    CAMPOS_PROPOSTOS,
    Descarte,
    MotivoDoDescarte,
    Proposta,
    propor,
)
from raio_x.claims_site.registro import (
    VERSAO_EXTRACAO,
    Registrada,
    ResultadoDoRegistro,
    ler_origem,
    registrar,
)

__all__ = [
    "CAMPOS_PROPOSTOS",
    "VERSAO_EXTRACAO",
    "Descarte",
    "MotivoDoDescarte",
    "Proposta",
    "Registrada",
    "ResultadoDoRegistro",
    "ler_origem",
    "propor",
    "registrar",
]
