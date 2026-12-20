"""Ritmo por domínio: no máximo 1 pedido por segundo, ou o Crawl-delay, se for maior (#169).

Decisão 1 de `docs/coleta/politicas-fontes.md`. O relógio e a espera entram por injeção: os
testes usam um relógio falso e contam os intervalos sem dormir. Sem tarefas paralelas: uma
instância serve a uma execução num só fluxo (o transporte não é seguro entre threads).
"""

from collections.abc import Callable
from dataclasses import dataclass

INTERVALO_MINIMO_S = 1.0


@dataclass
class _Dominio:
    ultimo: float | None = None  # início do último pedido.
    atraso: float = 0.0  # maior Crawl-delay visto.
    nao_antes_de: float = 0.0  # Retry-After de um 429.


class Ritmo:
    """Espaça o INÍCIO dos pedidos de um domínio.

    `relogio` devolve segundos monotônicos; `dormir(s)` espera `s` segundos.
    """

    def __init__(
        self, relogio: Callable[[], float], dormir: Callable[[float], None]
    ) -> None:
        self._relogio = relogio
        self._dormir = dormir
        self._dominios: dict[str, _Dominio] = {}

    def _dominio(self, nome: str) -> _Dominio:
        return self._dominios.setdefault(nome, _Dominio())

    def registrar_atraso(self, nome: str, atraso: float) -> None:
        """Guarda o Crawl-delay do robots.txt: vale para os pedidos seguintes do domínio."""
        dominio = self._dominio(nome)
        dominio.atraso = max(dominio.atraso, atraso)

    def adiar(self, nome: str, segundos: float) -> None:
        """Nenhum pedido do domínio começa antes de `segundos` a partir de agora (429)."""
        dominio = self._dominio(nome)
        dominio.nao_antes_de = max(dominio.nao_antes_de, self._relogio() + segundos)

    def intervalo(self, nome: str) -> float:
        """Intervalo mínimo vigente entre dois pedidos do domínio."""
        return max(INTERVALO_MINIMO_S, self._dominio(nome).atraso)

    def espera_necessaria(self, nome: str) -> float:
        """Quanto falta, em segundos, para o próximo pedido do domínio poder começar."""
        dominio = self._dominio(nome)
        agora = self._relogio()
        liberado = dominio.nao_antes_de
        if dominio.ultimo is not None:
            liberado = max(liberado, dominio.ultimo + self.intervalo(nome))
        return max(liberado - agora, 0.0)

    def aguardar(self, nome: str) -> float:
        """Espera até o próximo pedido ser permitido, marca o início dele e devolve a espera."""
        espera = self.espera_necessaria(nome)
        if espera > 0:
            self._dormir(espera)
        self.marcar(nome)
        return espera

    def marcar(self, nome: str) -> None:
        """Marca agora como o início do pedido (de novo, se algo demorou entre a espera e o envio)."""
        self._dominio(nome).ultimo = self._relogio()
