"""Porta de persistência da qualificação (#319). A SQLite é `raio_x.db.sqlite_qualificacao`.

O Protocol usa linhas (`dict`), como o de `evidencias`, para o adaptador não importar o Domínio. Todo
método recebe o `workspace_id` e só enxerga o que é dele.
"""

from typing import Literal, Protocol

from raio_x.observacoes import Linha

# As linhas de uma qualificação, por tabela da migração 0013: uma de `qualification`, oito de
# `gate_result` e as referências em `gate_result_claim` e `gate_result_evidencia`.
type LinhasDaQualificacao = dict[str, list[Linha]]
type TipoDeVersao = Literal["icp", "politica"]


class ArmazenamentoQualificacoes(Protocol):
    def inserir_versao(
        self,
        workspace_id: str,
        tipo: TipoDeVersao,
        id_: str,
        versao: int,
        dados: Linha,
    ) -> bool:
        """`False` se a versão já existe; nada muda nela."""
        ...

    def obter_versao(
        self, workspace_id: str, tipo: TipoDeVersao, id_: str, versao: int
    ) -> Linha | None:
        """`id`, `versao` e o conteúdo."""
        ...

    def ativar(
        self,
        workspace_id: str,
        tipo: TipoDeVersao,
        id_: str,
        versao: int,
        *,
        autor: str,
        em: str,
    ) -> None:
        """Acrescenta uma ativação. A versão que já é a ativa não ganha outra."""
        ...

    def listar_ativacoes(self, workspace_id: str, tipo: TipoDeVersao) -> list[Linha]:
        """`id`, `versao`, `autor` e `em`, por ordem de gravação; a última é a ativa."""
        ...

    def gravar_qualificacao(
        self,
        workspace_id: str,
        linhas: LinhasDaQualificacao,
        *,
        investigation_run_id: str,
        em: str,
    ) -> tuple[str, bool]:
        """Grava tudo ou nada, numa operação indivisível. Devolve `(id, criada)`.

        Se a mesma entrada já está gravada para o alvo, a oferta e a política, nada é duplicado e o
        id devolvido é o dela. Nos dois casos ela passa a ser a vigente e fica ligada à execução.
        """
        ...

    def obter_qualificacao(
        self, workspace_id: str, qualification_id: str
    ) -> LinhasDaQualificacao | None: ...

    def listar_qualificacoes(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str, oferta_id: str
    ) -> list[str]:
        """Ids das qualificações do alvo e da oferta; a última é a vigente."""
        ...

    def listar_vigentes(
        self, workspace_id: str, prospecting_run_id: str
    ) -> list[str] | None:
        """A vigente de cada alvo e oferta que a prospecção qualificou; `None` se ela não existe."""
        ...
