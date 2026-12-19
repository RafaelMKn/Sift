"""Limite de requisições por domínio: 1 req/s ou o Crawl-delay, se for maior."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

INTERVALO_MINIMO_S = 1.0


@dataclass
class _Dominio:
    trava: threading.Lock
    ultimo: float | None = None
    atraso: float = 0.0


class LimitadorPorDominio:
    """Espaça o INÍCIO das requisições de um domínio, entre todas as threads.

    O relógio é o de parede (`time.time`) para que o estado possa seguir de uma
    rodada, que roda em outro processo, para a próxima. Um relógio que volte no
    tempo não espera mais que o próprio intervalo.
    """

    def __init__(
        self,
        relogio: Callable[[], float] = time.time,
        dormir: Callable[[float], None] = time.sleep,
        estado_inicial: dict[str, dict[str, float]] | None = None,
    ) -> None:
        self._relogio = relogio
        self._dormir = dormir
        self._trava = threading.Lock()
        self._dominios: dict[str, _Dominio] = {}
        for nome, item in (estado_inicial or {}).items():
            dominio = self._dominio(nome)
            dominio.ultimo, dominio.atraso = item["ultimo"], item["atraso"]

    def _dominio(self, nome: str) -> _Dominio:
        with self._trava:
            return self._dominios.setdefault(nome, _Dominio(threading.Lock()))

    def registrar_atraso(self, nome: str, atraso: float | None) -> None:
        """Guarda o Crawl-delay do robots.txt para as próximas requisições."""
        dominio = self._dominio(nome)
        with dominio.trava:
            dominio.atraso = max(dominio.atraso, atraso or 0.0)

    def aguardar(self, nome: str) -> float:
        """Bloqueia até a próxima requisição ser permitida; devolve a espera (s)."""
        dominio = self._dominio(nome)
        with dominio.trava:
            esperou = 0.0
            intervalo = max(INTERVALO_MINIMO_S, dominio.atraso)
            if dominio.ultimo is not None:
                falta = dominio.ultimo + intervalo - self._relogio()
                esperou = min(max(falta, 0.0), intervalo)
                if esperou > 0:
                    self._dormir(esperou)
            dominio.ultimo = self._relogio()
            return esperou

    def estado(self) -> dict[str, dict[str, float]]:
        with self._trava:
            dominios = dict(self._dominios)
        return {
            nome: {"ultimo": d.ultimo, "atraso": d.atraso}
            for nome, d in dominios.items()
            if d.ultimo is not None
        }
