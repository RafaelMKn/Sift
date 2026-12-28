"""Porta do armazenamento do histórico de ganhos e perdidos (#543).

Cada Workspace tem no máximo um histórico. De cada linha do CSV fica só o que as contas usam:
`linha`, `referencia_tipo`, `referencia`, `resultado`, `oferta` e `data`; da linha recusada na
leitura, só `linha` e `codigo`. O arquivo e as outras colunas não passam por aqui.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol


class ArmazenamentoDoHistorico(Protocol):
    def ler_historico(self, workspace_id: str) -> dict[str, Any] | None:
        """`{"historico_id", "criado_em", "linhas"}` com as linhas em ordem, ou `None`."""
        ...

    def gravar_historico(
        self,
        workspace_id: str,
        historico_id: str,
        criado_em: str,
        linhas: Sequence[Mapping[str, Any]],
        *,
        substitui: str | None,
    ) -> bool:
        """Grava tudo ou nada; `False` se já há um histórico e `substitui` não é o dele.

        Na troca, as linhas e as propostas do anterior saem junto.
        """
        ...

    def remover_historico(self, workspace_id: str, historico_id: str) -> bool:
        """Apaga o histórico, as linhas e as propostas; `False` se não é o do Workspace."""
        ...
