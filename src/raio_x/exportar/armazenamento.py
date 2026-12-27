"""Portas da entrega. O adaptador é `raio_x.db.sqlite_exportacoes`."""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Any, Protocol

type Linha = dict[str, Any]


class ArmazenamentoExportacoes(Protocol):
    def lendo(self) -> AbstractContextManager[None]: ...

    def escrevendo(self) -> AbstractContextManager[None]: ...

    def inserir_execucao(self, workspace_id: str, linha: Linha) -> None: ...

    def inserir_membro(self, workspace_id: str, linha: Linha) -> None: ...

    def inserir_campo(self, workspace_id: str, linha: Linha) -> None: ...

    def obter_execucao(self, workspace_id: str, export_id: str) -> Linha | None: ...

    def listar_execucoes(
        self, workspace_id: str, limite: int, depois_de: tuple[str, str] | None
    ) -> list[Linha]:
        """Por `(criado_em, export_id)`, decrescente; `depois_de` é a última já lida."""
        ...

    def listar_membros(self, workspace_id: str, export_id: str) -> list[Linha]: ...

    def listar_campos(self, workspace_id: str, export_id: str) -> list[Linha]: ...

    def claims_do_alvo(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str, campos: Sequence[str]
    ) -> list[str]: ...

    def politicas_do_claim(self, workspace_id: str, claim_id: str) -> list[Linha]:
        """Uma linha por Evidence ligada ao Claim: `politica_fonte` e `restrita`."""
        ...

    def politicas_com_evidencia_restrita(self, workspace_id: str) -> list[str]: ...


class LeitorDeEmpresas(Protocol):
    def dominios_para_bloqueio(
        self,
        workspace_id: str,
        company_ids: Sequence[str],
        de_plataforma: Callable[[str], bool],
    ) -> dict[str, tuple[str, ...]]:
        """Por Company pedida, os domínios pelos quais o bloqueio dela vale."""
        ...

    def ler_empresa(
        self, workspace_id: str, company_id: str, campos: Sequence[str]
    ) -> dict[str, list[Linha]] | None: ...

    def obter_estabelecimento(
        self, workspace_id: str, establishment_id: str
    ) -> Linha | None: ...
