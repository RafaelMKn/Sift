"""Funções que rodam em processos separados nos testes de concorrência (#112)."""

from __future__ import annotations

import time
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Event
from pathlib import Path
from typing import Any

from catalogo_sintetico import FONTE_RFB, lote_estabelecimentos
from raio_x.catalogo import abrir, publicar
from raio_x.catalogo.armazenamento import trava_publicacao


def publicador(raiz: str, tamanhos: list[int], saida: Queue[Any]) -> None:
    try:
        versoes = [
            publicar(
                Path(raiz),
                estabelecimentos=lote_estabelecimentos(n),
                fonte_estabelecimentos=FONTE_RFB,
            ).versao
            for n in tamanhos
        ]
        saida.put(("ok", versoes))
    except Exception as erro:  # noqa: BLE001 — o teste confere o que voltou
        saida.put(("erro", repr(erro)))


def leitor(raiz: str, parar: Event, pronto: Event, saida: Queue[Any]) -> None:
    """Consulta em laço até `parar`; devolve (versão, linhas lidas) de cada leitura."""
    vistas: list[tuple[str, int]] = []
    try:
        while not parar.is_set() or not vistas:
            try:
                catalogo = abrir(Path(raiz))
            except Exception as erro:  # noqa: BLE001
                if "ATUAL" in str(erro) or "versão atual" in str(erro):
                    time.sleep(0.005)
                    continue
                raise
            with catalogo:
                total = 0
                apos = None
                while True:
                    pagina = catalogo.estabelecimentos(limite=1000, apos=apos)
                    total += len(pagina.itens)
                    if pagina.proximo is None:
                        break
                    apos = pagina.proximo
                vistas.append((catalogo.versao, total))
            pronto.set()
        saida.put(("ok", vistas))
    except Exception as erro:  # noqa: BLE001
        saida.put(("erro", repr(erro)))


def segurar_trava(raiz: str, pegou: Event, soltar: Event) -> None:
    with trava_publicacao(Path(raiz)):
        pegou.set()
        soltar.wait(30)
