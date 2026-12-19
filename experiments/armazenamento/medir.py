"""Cronômetro, percentis e utilitários de disco do spike de armazenamento (#10)."""

from __future__ import annotations

import hashlib
import math
import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any


class FalhaDeInvariante(RuntimeError):
    """Um resultado contradiz o esperado (contagem, checksum, idempotência)."""


def exigir(condicao: bool, mensagem: str) -> None:
    if not condicao:
        raise FalhaDeInvariante(mensagem)


def cronometrar(funcao: Callable[[], Any]) -> tuple[float, Any]:
    """Executa `funcao` e devolve (milissegundos, retorno)."""
    inicio = time.perf_counter()
    retorno = funcao()
    return (time.perf_counter() - inicio) * 1000, retorno


def percentil(amostras: Iterable[float], q: float) -> float:
    """Percentil pelo método nearest-rank (sem interpolação)."""
    ordenadas = sorted(amostras)
    if not ordenadas:
        return math.nan
    posicao = max(1, math.ceil(q * len(ordenadas)))
    return ordenadas[posicao - 1]


def resumo(amostras: list[float]) -> dict[str, float | int]:
    return {
        "n": len(amostras),
        "p50_ms": round(percentil(amostras, 0.50), 3),
        "p95_ms": round(percentil(amostras, 0.95), 3),
        "min_ms": round(min(amostras), 3) if amostras else math.nan,
        "max_ms": round(max(amostras), 3) if amostras else math.nan,
    }


def restaurar_verificado(
    copiar: Callable[[], Any], verificar: Callable[[], Any]
) -> tuple[float, float, Any]:
    """Escopo único de restore nas opções: cópia do backup + verificação completa.

    Devolve (ms da cópia, ms da verificação, retorno da verificação). O restore
    verificado relatado é a soma dos dois tempos.
    """
    copia_ms, _ = cronometrar(copiar)
    verificacao_ms, resultado = cronometrar(verificar)
    return copia_ms, verificacao_ms, resultado


def tamanho(caminho: Path) -> int:
    """Bytes de um arquivo ou soma recursiva de um diretório."""
    if caminho.is_file():
        return caminho.stat().st_size
    return sum(p.stat().st_size for p in caminho.rglob("*") if p.is_file())


def sha256_arquivo(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()


def hash_linhas(linhas: Iterable[tuple[Any, ...]]) -> str:
    """SHA-256 de linhas já ordenadas; igual entre motores para o mesmo dado.

    O leitor de CSV do DuckDB lê campo vazio como NULL; aqui NULL e "" contam
    igual para comparar o conteúdo entre motores.
    """
    digest = hashlib.sha256()
    for linha in linhas:
        digest.update("\x1f".join("" if v is None else str(v) for v in linha).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def manifesto(diretorio: Path) -> dict[str, str]:
    """SHA-256 por arquivo, com caminho relativo, em ordem estável."""
    return {
        str(p.relative_to(diretorio)): sha256_arquivo(p)
        for p in sorted(diretorio.rglob("*"))
        if p.is_file()
    }


def cpu_do_host() -> tuple[float, float]:
    """(s de CPU ocupada no host inteiro, s de CPU deste processo e filhos já reaproveitados).

    A diferença entre os dois, num intervalo, é a CPU usada por outros processos
    (inclui `steal`), ou seja, a disputa externa durante a medição.
    """
    campos = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0].split()
    user, nice, system, _idle, _iowait, irq, softirq, steal = map(int, campos[1:9])
    hz = os.sysconf("SC_CLK_TCK")
    t = os.times()
    return (
        (user + nice + system + irq + softirq + steal) / hz,
        t.user + t.system + t.children_user + t.children_system,
    )


def trocar_atomico(destino: Path, conteudo: str) -> None:
    """Grava num temporário da mesma pasta e troca com `os.replace`."""
    temporario = destino.with_name(f".{destino.name}.{os.getpid()}.tmp")
    with temporario.open("w", encoding="utf-8") as arquivo:
        arquivo.write(conteudo)
        arquivo.flush()
        os.fsync(arquivo.fileno())
    os.replace(temporario, destino)
