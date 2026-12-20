"""Gancho do planejador semântico (#203, parte 2 da #39).

O planejador só propõe: escolhe uma das candidatas da lista enumerada que o orquestrador lhe dá,
citando a pista de origem, os campos que ela preencheria e as evidências. O orquestrador valida a
proposta e falha fechado: qualquer recusa cai na ordem determinística da parte 1, e o `Retrato`
guarda só um código fixo (`MotivoDoFallback`), nunca o texto do planejador. Este módulo não
importa IA: a implementação com IA fica em `raio_x.planejador_ia`, numa camada acima.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from raio_x.orquestracao.lacunas import Lacuna
from raio_x.orquestracao.prioridade import Pontuacao
from raio_x.pistas import Action, AvaliadorPolitica, Clue, Decisao, Manifesto, Node

type Chave = tuple[str, Node, str]


@dataclass(frozen=True, slots=True)
class Candidata:
    """Action aprovada pelo roteador e ainda não executada, já pontuada.

    `pista` é a pista que originou a Action (a que a política aprovou). `evidencias` são os ids
    das evidências das arestas do grafo que chegam ao recurso da Action, em ordem.
    """

    pontuacao: Pontuacao
    pista: Clue
    evidencias: tuple[str, ...]

    @property
    def acao(self) -> Action:
        return self.pontuacao.acao

    @property
    def chave(self) -> Chave:
        return self.pontuacao.acao.chave


@dataclass(frozen=True, slots=True)
class Proposta:
    """A escolha do planejador: a `chave` de uma candidata, a pista, os campos e as evidências.

    O orquestrador não confia em nada daqui: valida cada parte contra a própria lista e executa a
    Action da candidata, nunca um valor vindo da proposta.
    """

    chave: Chave
    pista: Clue
    campos: Collection[str]
    evidencias: Collection[str] = ()


class PlanejadorSemantico(Protocol):
    """Propõe a próxima Action entre as candidatas, ou nenhuma (`None`)."""

    def propor(
        self,
        candidatas: tuple[Candidata, ...],
        lacunas: tuple[Lacuna, ...],
        conhecidos: frozenset[str],
    ) -> Proposta | None: ...


class OrigemDaEscolha(StrEnum):
    """Quem escolheu a Action do passo."""

    PLANEJADOR = "planejador"
    FALLBACK = "fallback"


class MotivoDoFallback(StrEnum):
    """Por que a escolha caiu na ordem determinística. Código fixo, sem texto do planejador."""

    SEM_PROPOSTA = "sem_proposta"
    PROPOSTA_INVALIDA = "proposta_invalida"
    CHAVE_FORA_DA_LISTA = "chave_fora_da_lista"
    PISTA_NAO_E_A_ORIGEM = "pista_nao_e_a_origem"
    CAMPOS_FORA_DAS_LACUNAS = "campos_fora_das_lacunas"
    EVIDENCIA_FORA_DA_PISTA = "evidencia_fora_da_pista"
    ACIMA_DO_ORCAMENTO = "acima_do_orcamento"
    TEMPO_ESGOTADO = "tempo_esgotado"
    ERRO_DO_PLANEJADOR = "erro_do_planejador"
    CANCELADA_NA_CONSULTA = "cancelada_na_consulta"


@dataclass(frozen=True, slots=True)
class Planejamento:
    """Registro de uma consulta ao planejador.

    `passo` é o índice, em `Retrato.passos`, do passo que essa consulta decidiu; quando nenhuma
    Action coube no orçamento, ele é igual a `len(Retrato.passos)`. `proposta` só existe quando a
    escolha foi do planejador, e é montada com os dados da própria candidata.
    """

    passo: int
    origem: OrigemDaEscolha
    motivo: MotivoDoFallback | None = None
    proposta: Proposta | None = None


def _textos(valor: object) -> tuple[str, ...] | None:
    """Os itens, se `valor` for uma coleção de textos (`str` exato); senão, `None`."""
    if isinstance(valor, str | bytes) or not isinstance(valor, Collection):
        return None
    itens = tuple(valor)
    if not all(type(item) is str for item in itens):
        return None
    return tuple(sorted(set(itens)))


def validar(
    proposta: object,
    candidatas: Iterable[Candidata],
    lacunas: Iterable[Lacuna],
) -> tuple[Candidata, Proposta] | MotivoDoFallback:
    """Confere a proposta contra a lista. Devolve a candidata e a proposta normalizada, ou o motivo.

    A ordem das conferências é fixa, e só o primeiro motivo é devolvido. O orçamento fica com o
    orquestrador, que tenta reservar a candidata validada.
    """
    if proposta is None:
        return MotivoDoFallback.SEM_PROPOSTA
    if not isinstance(proposta, Proposta) or not isinstance(proposta.pista, Clue):
        return MotivoDoFallback.PROPOSTA_INVALIDA
    campos = _textos(proposta.campos)
    evidencias = _textos(proposta.evidencias)
    if campos is None or evidencias is None or not campos:
        return MotivoDoFallback.PROPOSTA_INVALIDA
    candidata = next((c for c in candidatas if c.chave == proposta.chave), None)
    if candidata is None:
        return MotivoDoFallback.CHAVE_FORA_DA_LISTA
    if proposta.pista != candidata.pista:
        return MotivoDoFallback.PISTA_NAO_E_A_ORIGEM
    if not set(campos) <= {lacuna.campo for lacuna in lacunas}:
        return MotivoDoFallback.CAMPOS_FORA_DAS_LACUNAS
    if not set(evidencias) <= set(candidata.evidencias):
        return MotivoDoFallback.EVIDENCIA_FORA_DA_PISTA
    # Tudo o que fica no Retrato sai da candidata e da lista do orquestrador, não da proposta.
    normalizada = Proposta(candidata.chave, candidata.pista, campos, evidencias)
    return candidata, normalizada


class RegistroDePistas:
    """Envolve a política para saber qual pista originou cada Action aprovada.

    Repassa a decisão sem mudar nada. O roteador emite a Action logo depois da primeira
    aprovação de cada chave, então a primeira pista aprovada é a origem.
    """

    def __init__(self, politica: AvaliadorPolitica) -> None:
        self._politica = politica
        self._origens: dict[Chave, Clue] = {}

    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
        decisao = self._politica.avaliar(acao, manifesto, pista)
        if isinstance(decisao, Decisao) and decisao.aprovada:
            self._origens.setdefault(acao.chave, pista)
        return decisao

    def origem(self, chave: Chave) -> Clue | None:
        return self._origens.get(chave)
