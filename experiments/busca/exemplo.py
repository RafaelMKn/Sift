"""Exemplo sintético e determinístico, sem leitura de entradas externas."""

import json
from dataclasses import asdict, replace
from decimal import Decimal

from .medicao import Gasto, Rodada, comparar


def simular() -> str:
    base = Rodada(
        amostra=(101, 102, 103),
        referencia=((101, 201), (102, 202), (103, 203)),
        janela=(1, 7),
        limite_consultas=3,
        natureza="estimativa",
        moeda="BRL",
        vinculos=(),
        consultas=0,
        sem_retorno=0,
        motores=(),
        gasto=Gasto(Decimal(0), Decimal(0), Decimal(8), Decimal(2), Decimal(0)),
    )
    opcao = replace(
        base,
        vinculos=(
            (101, 201, True),
            (102, 201, True),
            (101, 201, True),
            (103, 203, False),
        ),
        consultas=3,
        sem_retorno=1,
        motores=((301, 3, 1), (302, 2, 0)),
        gasto=Gasto(Decimal(5), Decimal(2), Decimal(8), Decimal(2), Decimal(1)),
    )
    return json.dumps(
        {"simulação": asdict(comparar(base, opcao))},
        default=str,
        ensure_ascii=False,
        sort_keys=True,
    )


if __name__ == "__main__":
    print(simular())
