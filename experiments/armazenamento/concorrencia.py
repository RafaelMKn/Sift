"""Orquestra 1 escritor e N leitores em processos separados (contexto spawn)."""

from __future__ import annotations

import multiprocessing
from collections.abc import Callable
from typing import Any

from medir import resumo

CONTEXTO = multiprocessing.get_context("spawn")


def rodar(
    escritor: Callable[..., None] | None,
    args_escritor: tuple[Any, ...],
    leitor: Callable[..., None],
    args_leitor: tuple[Any, ...],
    leitores: int,
    duracao: float,
) -> dict[str, Any]:
    """Dispara todos os processos juntos e agrega latências e erros.

    `escritor` e `leitor` recebem (*args, inicio, duracao, fila) e publicam
    na fila uma tupla ("escritor" | "leitor", dados).
    """
    inicio = CONTEXTO.Event()
    fila = CONTEXTO.Queue()
    processos = [
        CONTEXTO.Process(target=leitor, args=(*args_leitor, inicio, duracao, fila))
        for _ in range(leitores)
    ]
    if escritor is not None:
        processos.append(
            CONTEXTO.Process(
                target=escritor, args=(*args_escritor, inicio, duracao, fila)
            )
        )
    for processo in processos:
        processo.start()
    inicio.set()
    resultados = [fila.get(timeout=duracao + 120) for _ in processos]
    for processo in processos:
        processo.join(timeout=30)
    return agregar(resultados, duracao)


def agregar(
    resultados: list[tuple[str, dict[str, Any]]], duracao: float
) -> dict[str, Any]:
    leitores = [dados for papel, dados in resultados if papel == "leitor"]
    escritor = next((dados for papel, dados in resultados if papel == "escritor"), None)
    tempos = [t for dados in leitores for t in dados["tempos_ms"]]
    saida: dict[str, Any] = {
        "leitores": len(leitores),
        "duracao_s": duracao,
        "consultas": len(tempos),
        "consultas_por_s": round(len(tempos) / duracao, 1),
        "erros_leitura": sum(dados["erros"] for dados in leitores),
        "latencia_leitura": resumo(tempos) if tempos else None,
    }
    if any("versoes_lidas" in dados for dados in leitores):
        saida["versoes_distintas_lidas"] = len(
            {v for dados in leitores for v in dados.get("versoes_lidas", [])}
        )
        saida["leituras_de_versao_incompleta"] = sum(
            dados.get("versoes_incompletas", 0) for dados in leitores
        )
    if escritor is not None:
        lote = escritor.pop("lote_ms", [])
        saida["escritor"] = escritor
        saida["escritor"]["commits_por_s"] = round(escritor["commits"] / duracao, 1)
        saida["escritor"]["latencia_commit"] = resumo(lote) if lote else None
        for chave in ("gravacao_ms", "ponteiro_ms"):
            if chave in escritor:
                amostras = escritor.pop(chave)
                nome = "latencia_" + chave.removesuffix("_ms")
                saida["escritor"][nome] = resumo(amostras) if amostras else None
    return saida
