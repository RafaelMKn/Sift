"""Um orquestrador por execução (#257, parte 3c da #39).

A posse é uma linha por InvestigationRun com prazo e geração. Quem assume soma 1 à geração; a
geração antiga não renova mais, então o orquestrador que perdeu o prazo não grava. Este módulo não
lê relógio: o instante é o do armazenamento.
"""

from typing import Protocol


class ArmazenamentoPosse(Protocol):
    """A porta da posse (`raio_x.db.sqlite_posse.PosseSqlite`), de um Workspace."""

    @property
    def workspace_id(self) -> str: ...

    def marcar(self) -> None:
        """Deixa uma marca (um SAVEPOINT) na conexão em que a posse é gravada."""
        ...

    def marca_desfeita(self) -> bool:
        """`True` se a marca sumiu com um rollback; senão a solta e devolve `False`."""
        ...

    def assumir(self, investigation_run_id: str, validade_s: float) -> int | None:
        """A geração da posse nova, ou `None` enquanto a anterior está no prazo."""
        ...

    def renovar(
        self, investigation_run_id: str, geracao: int, validade_s: float
    ) -> bool:
        """Estende (nunca encurta) o prazo; `False`, sem gravar, se outra geração assumiu."""
        ...

    def soltar(self, investigation_run_id: str, geracao: int) -> None:
        """Encerra o prazo desta geração, para o próximo assumir já."""
        ...
