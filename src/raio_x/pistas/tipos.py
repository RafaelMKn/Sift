"""Tipos imutáveis do grafo de pistas (#150, parte 1 da #37).

Camada de Domínio: só tipos e validação, sem rede, sem banco e sem relógio. Todo objeto é
validado na criação e não muda depois. Contrato completo: `docs/engenharia/pistas.md`.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit

from raio_x.empresas import (
    TIPOS_DE_RECURSO,
    IdentidadeInvalida,
    normalizar_recurso,
)
from raio_x.pistas.erros import PistaInvalida

TIPOS_DE_NO = (*TIPOS_DE_RECURSO, "cnpj")
ESCOPO_PADRAO = "completo"

_ROTULO = re.compile(r"[a-z][a-z0-9_]{0,63}")
_SEPARADORES_CNPJ = re.compile(r"[.\-/\s]")
_CNPJ = re.compile(r"[0-9]{14}")


class Relacao(StrEnum):
    """Relação entre dois nós. Só `declara` e `links_to` ampliam a investigação."""

    DECLARA = "declara"
    LINKS_TO = "links_to"
    CORROBORATES = "corroborates"
    CONFLICTS = "conflicts"


RELACOES_QUE_AMPLIAM = frozenset({Relacao.DECLARA, Relacao.LINKS_TO})


class FalhaDaFonte(StrEnum):
    """Por que a fonte não respondeu a uma Action (#275). Lista fechada: nunca endereço nem conteúdo."""

    TEMPO_ESGOTADO = "tempo_esgotado"
    CONEXAO_RECUSADA = "conexao_recusada"
    NOME_NAO_RESOLVIDO = "nome_nao_resolvido"
    ERRO_DO_SERVIDOR = "erro_do_servidor"  # HTTP 5xx
    LIMITE_DE_REQUISICOES = "limite_de_requisicoes"  # HTTP 429


def rotulo(campo: str, valor: object) -> str:
    """Nome curto em minúsculas (`[a-z][a-z0-9_]*`), usado em adaptadores, ações e escopos."""
    if not isinstance(valor, str) or not _ROTULO.fullmatch(valor):
        raise PistaInvalida(
            f"{campo} inválido: use de 1 a 64 caracteres [a-z0-9_], começando por letra."
        )
    return valor


def _texto(campo: str, valor: object) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise PistaInvalida(f"{campo} é obrigatório.")
    return valor.strip()


def _valor_de_no(tipo: str, valor: str) -> str:
    if tipo != "cnpj":
        return normalizar_recurso(tipo, valor)
    # Aqui só o formato (14 dígitos), para o adaptador poder relatar um CNPJ lido na fonte.
    # Os dígitos verificadores são conferidos pelo roteador com `empresas.normalizar_cnpj`:
    # o CNPJ que não confere é descartado com motivo (ver docs/engenharia/pistas.md).
    digitos = _SEPARADORES_CNPJ.sub("", valor) if isinstance(valor, str) else ""
    if not _CNPJ.fullmatch(digitos):
        raise PistaInvalida("CNPJ inválido: informe 14 dígitos.")
    return digitos


@dataclass(frozen=True, slots=True, order=True)
class Node:
    """Recurso do grafo. Domínio, URL e perfil são normalizados por `normalizar_recurso`."""

    tipo: str
    valor: str

    def __post_init__(self) -> None:
        if self.tipo not in TIPOS_DE_NO:
            raise PistaInvalida(
                f"Tipo de nó desconhecido; use um de: {', '.join(TIPOS_DE_NO)}."
            )
        object.__setattr__(self, "valor", _valor_de_no(self.tipo, self.valor))

    @property
    def dominio(self) -> str | None:
        """Domínio registrável do servidor do recurso; `None` para o que não é um servidor.

        Um host que não tem domínio registrável (IP, sufixo fora da lista) vale por si.
        """
        if self.tipo == "dominio":
            return self.valor
        if self.tipo != "url_canonica":
            return None
        host = urlsplit(self.valor).hostname or ""
        try:
            return normalizar_recurso("dominio", host)
        except IdentidadeInvalida:
            return host


@dataclass(frozen=True, slots=True, order=True)
class Origem:
    """De onde a aresta saiu: adaptador, fonte (nome na política) e recurso consultado."""

    adaptador: str
    fonte: str
    recurso: Node

    def __post_init__(self) -> None:
        rotulo("adaptador da origem", self.adaptador)
        _texto("fonte da origem", self.fonte)
        if not isinstance(self.recurso, Node):
            raise PistaInvalida("recurso da origem é obrigatório.")


@dataclass(frozen=True, slots=True, order=True)
class EvidenciaRef:
    """Referência opaca à Evidência que sustenta uma aresta (a entidade vem na parte 3)."""

    evidence_id: str

    def __post_init__(self) -> None:
        _texto("evidence_id", self.evidence_id)


@dataclass(frozen=True, slots=True, order=True)
class Edge:
    """Relação entre dois nós, sempre com origem e evidência.

    `identidades` são os alvos que o nó `para` resolve; vazio quer dizer que a aresta não
    afirma nenhum. `escopo` é o recorte que a pista pede sobre o recurso de `para`.
    """

    relacao: Relacao
    de: Node
    para: Node
    origem: Origem
    evidencia: EvidenciaRef
    identidades: tuple[str, ...] = ()
    escopo: str = ESCOPO_PADRAO

    def __post_init__(self) -> None:
        try:
            relacao = Relacao(self.relacao)
        except ValueError:
            raise PistaInvalida(
                f"Relação desconhecida; use uma de: {', '.join(Relacao)}."
            ) from None
        object.__setattr__(self, "relacao", relacao)
        for campo, tipo in (("de", Node), ("para", Node)):
            if not isinstance(getattr(self, campo), tipo):
                raise PistaInvalida(f"{campo} da aresta é obrigatório.")
        if not isinstance(self.origem, Origem):
            raise PistaInvalida("Toda aresta precisa de origem.")
        if not isinstance(self.evidencia, EvidenciaRef):
            raise PistaInvalida("Toda aresta precisa de evidência.")
        if self.de == self.para:
            raise PistaInvalida("Aresta de um nó para ele mesmo não é permitida.")
        object.__setattr__(self, "identidades", _identidades(self.identidades))
        rotulo("escopo", self.escopo)


def _identidades(valor: Any) -> tuple[str, ...]:
    if isinstance(valor, str) or not hasattr(valor, "__iter__"):
        raise PistaInvalida("identidades deve ser uma sequência de textos.")
    itens = {_texto("identidade", item) for item in valor}
    return tuple(sorted(itens))


@dataclass(frozen=True, slots=True)
class Clue:
    """Pista: um recurso a investigar. `aresta` é None quando é semente informada com o alvo."""

    recurso: Node
    escopo: str
    aresta: Edge | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.recurso, Node):
            raise PistaInvalida("recurso da pista é obrigatório.")
        rotulo("escopo", self.escopo)

    @property
    def semente(self) -> bool:
        """Verdadeiro para o recurso informado com o alvo; falso para pista descoberta."""
        return self.aresta is None

    @property
    def origem(self) -> Origem | None:
        """Origem da aresta que levou à pista; `None` para a semente."""
        return None if self.aresta is None else self.aresta.origem


@dataclass(frozen=True, slots=True)
class Action:
    """Ação aprovada pelo roteador: `acao` (capacidade) sobre `recurso` no `escopo`."""

    acao: str
    recurso: Node
    escopo: str
    adaptador: str

    def __post_init__(self) -> None:
        rotulo("acao", self.acao)
        rotulo("escopo", self.escopo)
        rotulo("adaptador", self.adaptador)
        if not isinstance(self.recurso, Node):
            raise PistaInvalida("recurso da ação é obrigatório.")

    @property
    def chave(self) -> tuple[str, Node, str]:
        """Tríade de deduplicação: ação, recurso e escopo (ADR 0010, WorkItem)."""
        return (self.acao, self.recurso, self.escopo)


@dataclass(frozen=True, slots=True)
class Result:
    """O que um adaptador devolve ao roteador por uma Action: arestas, nunca outras ações.

    `falha` diz que a fonte não respondeu e nada foi lido, então não vem com arestas. Sem `falha`,
    a fonte respondeu, mesmo que não haja aresta (#275).
    """

    acao: Action
    arestas: tuple[Edge, ...] = ()
    falha: FalhaDaFonte | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.acao, Action):
            raise PistaInvalida("acao do resultado é obrigatória.")
        if isinstance(self.arestas, str) or not hasattr(self.arestas, "__iter__"):
            raise PistaInvalida("arestas do resultado deve ser uma sequência.")
        arestas = tuple(self.arestas)
        if not all(isinstance(a, Edge) for a in arestas):
            raise PistaInvalida("Todo item de arestas deve ser uma Edge.")
        # Pelo tipo: um StrEnum compara igual ao texto, e texto não é código da lista.
        if self.falha is not None and not isinstance(self.falha, FalhaDaFonte):
            raise PistaInvalida("falha do resultado deve ser uma FalhaDaFonte.")
        if self.falha is not None and arestas:
            raise PistaInvalida("Resultado com falha não pode trazer arestas.")
        object.__setattr__(self, "arestas", arestas)
