"""Os dois `CHECK` que a 0022 (#584) troca no catálogo, sem recriar a tabela.

Os testes de preservação das migrações anteriores comparam o resto, byte a byte.
"""

from __future__ import annotations

TROCADOS_PELA_0022 = {
    "oportunidade_fit": (
        "nota IN (1, 3, 7, 10)",
        "nota IN (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10)",
    ),
    "qualification_policy": (
        "limiar_de_fit IN (1, 3, 7, 10)",
        "limiar_de_fit IN (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)",
    ),
}


def com_os_checks_da_0022(dump: set[str]) -> set[str]:
    """O `iterdump` de antes, com o texto que a 0022 deixa nas duas tabelas."""
    esperado = set()
    for linha in dump:
        for tabela, (antigo, novo) in TROCADOS_PELA_0022.items():
            if linha.startswith(f"CREATE TABLE {tabela} ("):
                assert linha.count(antigo) == 1
                linha = linha.replace(antigo, novo)
        esperado.add(linha)
    return esperado
