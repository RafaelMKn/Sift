"""Constantes sintéticas da fundação transacional (#102). Sem rede e sem dado real.

Os CNPJs foram gerados por script, com dígitos verificadores válidos (módulo 11), e não
pertencem a empresa conhecida. Os domínios são reservados (RFC 2606).
"""

from datetime import UTC, datetime

WS_A = "ws-a"
WS_B = "ws-b"

CNPJ_MATRIZ = "15740317000131"
CNPJ_FILIAL = "15740317000212"
CNPJ_RAIZ_NORTE_SUL = "15740317"
CNPJ_OUTRA_MATRIZ = "28745631000159"
CNPJ_OUTRA_FILIAL = "28745631000230"
CNPJ_RAIZ_OUTRA = "28745631"
CNPJ_HOMONIMO = "99955400000118"
CNPJ_RAIZ_HOMONIMO = "99955400"

INICIO = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
