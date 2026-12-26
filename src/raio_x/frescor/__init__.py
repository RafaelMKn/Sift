"""Política de validade dos dados por campo e por fonte (#269, parte 1 da #42).

Contrato e configuração: `docs/engenharia/frescor.md`. Uso em `raio_x.web.empresas_leitura` (#322) e `raio_x.evidencias` (#282).
"""

from raio_x.frescor.erros import ConfiguracaoDeFrescorInvalida, FrescorRecusado
from raio_x.frescor.politica import (
    CAMINHO_PADRAO,
    Avaliacao,
    PoliticaFrescor,
    PrazoAplicado,
    Situacao,
)

__all__ = [
    "CAMINHO_PADRAO",
    "Avaliacao",
    "ConfiguracaoDeFrescorInvalida",
    "FrescorRecusado",
    "PoliticaFrescor",
    "PrazoAplicado",
    "Situacao",
]
