"""Interface do adaptador de descoberta (#35, parte 1).

Um adaptador lê uma ou mais fontes do manifesto e entrega registros em ordem estável:

- `capabilities`: nome estável e quais filtros do plano ele aplica de fato;
- `source_policy`: os ids das fontes do manifesto que ele consulta (veja `fontes.py`);
  quem autoriza é o manifesto, não o adaptador;
- `discover`: uma página de registros brutos, em ordem determinística, com cursor `apos`;
- `normalize`: um registro bruto vira um `Candidato`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from raio_x.discovery.candidato import Candidato
from raio_x.discovery.plano import QueryPlan

FILTROS_DO_PLANO = ("texto", "ufs", "municipios", "cnaes", "tipos_negocio")


@dataclass(frozen=True, slots=True)
class Capacidades:
    nome: str
    filtros: frozenset[str]


@dataclass(frozen=True, slots=True)
class PaginaBruta:
    """Uma página de registros brutos.

    `lidos` conta os registros entregues ao adaptador como conteúdo de página, mesmo os
    descartados por ele (é o que o orçamento do plano consome). A sondagem de presença
    do adaptador do catálogo local fica fora; a de uma fonte remota conta. `versao`
    identifica a versão da fonte e não pode mudar entre as páginas de uma descoberta.
    `avisos` são códigos para o resultado.
    """

    itens: tuple[object, ...]
    proximo: str | None
    versao: str
    lidos: int
    avisos: tuple[str, ...] = ()


class AdaptadorDescoberta(Protocol):
    def capabilities(self) -> Capacidades: ...

    def source_policy(self) -> tuple[str, ...]: ...

    def discover(
        self, plano: QueryPlan, *, limite: int, apos: str | None
    ) -> PaginaBruta: ...

    def normalize(self, bruto: object) -> Candidato: ...
