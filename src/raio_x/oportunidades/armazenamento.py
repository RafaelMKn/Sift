"""Porta de persistência das análises de oportunidade (#315). A SQLite é `raio_x.db.sqlite_oportunidades`.

O Protocol usa linhas (`dict`), como o de `evidencias`, para o adaptador não importar o Domínio. Todo
método recebe o `workspace_id` e só enxerga o que é dele.
"""

from typing import Protocol

from raio_x.observacoes import Linha

# As linhas de uma análise, por tabela das migrações 0012 e 0022. `oportunidade`, `oportunidade_fit` e
# `oportunidade_proposicao` têm uma linha; as demais, zero ou mais.
type LinhasDaAnalise = dict[str, list[Linha]]


class ArmazenamentoOportunidades(Protocol):
    def gravar_analise(
        self, workspace_id: str, linhas: LinhasDaAnalise, em: str
    ) -> tuple[str, bool]:
        """Grava a análise inteira ou nada, numa operação indivisível. Devolve `(id, criada)`.

        "Nada" vale também dentro de uma transação maior que quem chama confirme depois.

        Se `buscar_analise` acha uma, nada é duplicado e o id devolvido é o dela. A análise nova
        passa a ser a vigente. A repetida só volta a ser se a vigente for de outra entrada, ou se
        for a sem IA e a repetida tiver IA.
        """
        ...

    def buscar_analise(self, workspace_id: str, cabeca: Linha) -> str | None:
        """Id da análise com o alvo, a oferta e as duas chaves da linha `oportunidade` dada.

        Com `sem_ia`, a última análise com IA da mesma entrada tem preferência.
        """
        ...

    def obter_analise(
        self, workspace_id: str, oportunidade_id: str
    ) -> LinhasDaAnalise | None: ...

    def listar_analises(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str, oferta_id: str
    ) -> list[str]:
        """Ids das análises do alvo e da oferta; a última é a vigente."""
        ...

    def listar_vigentes(self, workspace_id: str) -> list[Linha]:
        """`oportunidade_id`, alvo, `oferta_id`, `oferta_sha256` e `sequencia` de cada análise vigente."""
        ...

    def inserir_versao(
        self, workspace_id: str, oportunidade_id: str, versao: int, dados: Linha
    ) -> bool:
        """`False` se a versão já existe: duas edições simultâneas não se sobrepõem."""
        ...

    def listar_versoes(self, workspace_id: str, oportunidade_id: str) -> list[Linha]:
        """Edições do briefing, por `versao` crescente."""
        ...
