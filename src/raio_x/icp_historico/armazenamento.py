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

    def gravar_proposta(
        self,
        workspace_id: str,
        historico_id: str,
        oferta: str | None,
        *,
        criado_em: str,
        modelo: str,
        parametros_versao: str,
        criterios: Sequence[Mapping[str, str | None]],
    ) -> bool:
        """Acrescenta uma proposta (#544); `False`, sem gravar, se o histórico não é o atual."""
        ...

    def ler_ultima_proposta(
        self, workspace_id: str, historico_id: str, oferta: str | None
    ) -> dict[str, Any] | None:
        """`{"criado_em", "modelo", "parametros_versao", "criterios"}` da oferta, ou `None`."""
        ...
