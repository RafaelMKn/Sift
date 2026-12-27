"""Porta de persistência das listas (#320). A SQLite é `raio_x.db.sqlite_listas`.

O Protocol usa linhas (`dict`), como o de `qualificacao`, para o adaptador não importar o Domínio.
Todo método recebe o `workspace_id` e só enxerga o que é dele. A linha de um bloqueio leva o valor do
contato: quem a recebe não a leva a log, evento nem mensagem de erro.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Any, Protocol

type Linha = dict[str, Any]

# `(alvo_tipo, alvo_id, escopo)`: a ordem dos Leads numa lista.
type Posicao = tuple[str, str, str]


class ArmazenamentoListas(Protocol):
    def lendo(self) -> AbstractContextManager[object]:
        """Tudo o que for lido no bloco vem do mesmo estado do banco."""
        ...

    def escrevendo(self) -> AbstractContextManager[object]:
        """Uma escrita por vez: o que o bloco lê e grava é indivisível, e erro desfaz tudo."""
        ...

    def inserir_lista(self, workspace_id: str, linha: Linha) -> None: ...

    def obter_lista(self, workspace_id: str, list_id: str) -> Linha | None: ...

    def paginar_listas(
        self, workspace_id: str, depois_de: tuple[str, str] | None, limite: int
    ) -> list[Linha]:
        """Até `limite` listas por `(criada_em, list_id)`, depois de `depois_de`."""
        ...

    def inserir_vinculo(self, workspace_id: str, linha: Linha) -> None: ...

    def inserir_evento(
        self,
        workspace_id: str,
        membership_id: str,
        *,
        presente: bool,
        motivo: str,
        em: str,
    ) -> None:
        """Acrescenta o evento no fim do histórico do vínculo."""
        ...

    def listar_vinculos(
        self, workspace_id: str, list_id: str, posicao: Posicao | None = None
    ) -> list[Linha]:
        """Vínculos com `presente`; todos, ou só o da `posicao`."""
        ...

    def listar_eventos(
        self, workspace_id: str, list_id: str, posicao: Posicao | None = None
    ) -> list[Linha]:
        """Eventos com as colunas do vínculo, na ordem de gravação de cada um."""
        ...

    def paginar_eventos(
        self,
        workspace_id: str,
        list_id: str,
        depois_de: tuple[str, str, str, str, int] | None,
        limite: int,
    ) -> list[Linha]:
        """Até `limite` eventos por `(em, posição, sequencia)`, com essa `sequencia`."""
        ...

    def listar_presentes(
        self, workspace_id: str, list_id: str, depois_de: Posicao | None, limite: int
    ) -> list[Linha]:
        """Até `limite` vínculos presentes, em ordem de posição, com `entregue_em` ou nulo."""
        ...

    def inserir_entrega(self, workspace_id: str, linha: Linha) -> None: ...

    def obter_entrega(
        self, workspace_id: str, oferta_id: str, posicao: Posicao
    ) -> Linha | None: ...

    def inserir_bloqueio(self, workspace_id: str, linha: Linha) -> None: ...

    def desfazer_bloqueio(
        self, workspace_id: str, bloqueio_id: str, *, em: str, por: str
    ) -> None: ...

    def ler_empresas_dos_alvos(
        self,
        workspace_id: str,
        alvos: Sequence[tuple[str, str]],
        campos: Sequence[str],
        fonte_restrita: Callable[[str], bool],
    ) -> dict[str, list[Linha]]:
        """Companies, unidades, apelidos e leituras das donas dos alvos, em consultas em número fixo.

        O valor de uma leitura de fonte restrita não vem.
        """
        ...

    def ler_contatos_dos_alvos(
        self, workspace_id: str, alvos: Sequence[tuple[str, str]]
    ) -> dict[str, list[Linha]]:
        """O que há para conferir contra os bloqueios, em consultas em número fixo.

        `donas`: `establishment_id` e `company_id` das unidades. `contatos`: `alvo_tipo`,
        `alvo_id`, `campo` (`telefone` ou `email`) e `valor`, o original e o vigente de cada Claim,
        de qualquer estado ou fonte. `dominios`: `company_id` e `valor`, das donas.
        """
        ...

    def obter_bloqueio(self, workspace_id: str, bloqueio_id: str) -> Linha | None: ...

    def obter_bloqueio_ativo(
        self, workspace_id: str, tipo: str, valor: str
    ) -> Linha | None: ...

    def listar_bloqueios(
        self, workspace_id: str, *, so_ativos: bool = False
    ) -> list[Linha]:
        """Por data de criação."""
        ...

    def paginar_bloqueios(
        self, workspace_id: str, depois_de: tuple[str, str] | None, limite: int
    ) -> list[Linha]:
        """Até `limite` bloqueios por `(criado_em, bloqueio_id)`, depois de `depois_de`."""
        ...
