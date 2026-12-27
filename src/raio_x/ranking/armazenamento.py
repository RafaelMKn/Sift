"""Porta de persistência do ranking (#433). A SQLite é `raio_x.db.sqlite_ranking`.

O Protocol usa linhas (`dict`), como o de `qualificacao`, para o adaptador não importar o Domínio.
Todo método recebe o `workspace_id` e só enxerga o que é dele.
"""

from typing import Protocol

from raio_x.observacoes import Linha


class ArmazenamentoRankings(Protocol):
    def inserir_versao(
        self, workspace_id: str, policy_id: str, versao: int, dados: Linha
    ) -> bool:
        """`False` se a versão já existe; nada muda nela."""
        ...

    def obter_versao(
        self, workspace_id: str, policy_id: str, versao: int
    ) -> Linha | None:
        """Os quatro pesos e `criado_em`."""
        ...

    def ativar(
        self,
        workspace_id: str,
        policy_id: str,
        versao: int,
        *,
        autor: str,
        em: str,
        so_a_primeira: bool = False,
    ) -> None:
        """Acrescenta uma ativação, numa operação indivisível.

        A versão que já é a ativa não ganha outra. Com `so_a_primeira`, nada muda se já há ativação.
        """
        ...

    def listar_ativacoes(self, workspace_id: str) -> list[Linha]:
        """`policy_id`, `versao`, `autor` e `em`, por ordem de gravação; a última é a ativa."""
        ...

    def gravar_ranking(
        self, workspace_id: str, resultado: Linha, itens: list[Linha]
    ) -> tuple[str, bool] | None:
        """Grava tudo ou nada, numa operação indivisível. Devolve `(ranking_id, criado)`.

        Se a coorte já está gravada para a oferta, nada é duplicado, e aquele ranking volta a ser o
        vigente. Se os pesos ativos já não são os do resultado, devolve `None` e não grava nada.
        """
        ...

    def obter_ranking(
        self, workspace_id: str, ranking_id: str
    ) -> tuple[Linha, list[Linha]] | None:
        """A linha do resultado e as dos itens."""
        ...

    def listar_rankings(self, workspace_id: str, oferta_id: str) -> list[str]:
        """Os ids da oferta; o último é o vigente."""
        ...
