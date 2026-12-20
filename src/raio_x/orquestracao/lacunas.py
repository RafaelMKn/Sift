"""Objetivo, capacidades e GapAnalyzer (#196, parte 1 da #39).

O objetivo traz os campos exigidos em três classes, da mais barata de barrar à mais
dispensável. O GapAnalyzer devolve o que ainda falta, nessa ordem, e diz quais Actions
(capacidades) podem preencher cada lacuna segundo o mapa de capacidade da calibração.
Sem rede, sem banco, sem relógio.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from raio_x.orquestracao.configuracao import nome_seguro, secao
from raio_x.orquestracao.erros import ConfiguracaoInvalida, OrquestracaoInvalida


class ClasseDeCampo(IntEnum):
    """Classe do campo exigido; o valor numérico é a ordem em que as lacunas saem."""

    GATE_IMPEDITIVO = 0
    COMERCIAL = 1
    OPCIONAL = 2


def _campos(rotulo: str, valor: Iterable[str]) -> frozenset[str]:
    if isinstance(valor, str) or not hasattr(valor, "__iter__"):
        raise OrquestracaoInvalida(
            f"{rotulo} deve ser uma sequência de nomes de campo."
        )
    itens = tuple(valor)
    if not all(nome_seguro(c) for c in itens):
        raise OrquestracaoInvalida(
            f"{rotulo} deve conter só nomes no formato [a-z][a-z0-9_]*."
        )
    return frozenset(itens)


@dataclass(frozen=True, slots=True)
class Objetivo:
    """Campos exigidos em três classes.

    `gates` são os gates impeditivos baratos: um gate reprovado encerra a investigação. A meta
    está atingida quando todos os gates e todas as lacunas comerciais estão preenchidos; os
    campos `opcionais` só entram na ordem de prioridade e não seguram a parada.
    """

    gates: frozenset[str]
    comerciais: frozenset[str]
    opcionais: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "gates", _campos("gates", self.gates))
        object.__setattr__(self, "comerciais", _campos("comerciais", self.comerciais))
        object.__setattr__(self, "opcionais", _campos("opcionais", self.opcionais))
        todos = [*self.gates, *self.comerciais, *self.opcionais]
        if len(todos) != len(set(todos)):
            raise OrquestracaoInvalida("Um campo não pode estar em duas classes.")
        if not (self.gates or self.comerciais):
            raise OrquestracaoInvalida(
                "O objetivo precisa de ao menos um gate ou uma lacuna comercial."
            )

    @property
    def exigidos(self) -> frozenset[str]:
        return self.gates | self.comerciais


@dataclass(frozen=True, slots=True)
class Lacuna:
    """Campo que ainda falta, a classe dele e as capacidades que podem preenchê-lo."""

    campo: str
    classe: ClasseDeCampo
    capacidades: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Capacidades:
    """Mapa `capacidade -> campos que ela pode preencher`, vindo da calibração."""

    campos_por_capacidade: tuple[tuple[str, frozenset[str]], ...] = ()

    def __post_init__(self) -> None:
        pares = tuple(sorted((c, frozenset(f)) for c, f in self.campos_por_capacidade))
        nomes = [c for c, _ in pares]
        if len(nomes) != len(set(nomes)) or not all(nome_seguro(n) for n in nomes):
            raise ConfiguracaoInvalida(
                "capacidades tem capacidade repetida ou inválida."
            )
        for _, campos in pares:
            if not all(nome_seguro(c) for c in campos):
                raise ConfiguracaoInvalida("capacidades tem campo com nome inválido.")
        object.__setattr__(self, "campos_por_capacidade", pares)

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "Capacidades":
        """Carrega o mapa de um dicionário (por exemplo, lido de JSON)."""
        dados = secao("capacidades", dados)
        pares: list[tuple[str, frozenset[str]]] = []
        for capacidade, campos in dados.items():
            if not nome_seguro(capacidade):
                raise ConfiguracaoInvalida(
                    "capacidades tem um nome de capacidade inválido."
                )
            if isinstance(campos, str) or not isinstance(campos, list | tuple):
                raise ConfiguracaoInvalida(
                    f"capacidades.{capacidade} deve ser uma lista de campos."
                )
            if not all(nome_seguro(c) for c in campos) or len(set(campos)) != len(
                campos
            ):
                raise ConfiguracaoInvalida(
                    f"capacidades.{capacidade} deve listar nomes de campo válidos, sem repetir."
                )
            pares.append((capacidade, frozenset(campos)))
        return cls(tuple(pares))

    def campos(self, capacidade: str) -> frozenset[str]:
        """Campos que a capacidade pode preencher; vazio para capacidade desconhecida."""
        for nome, campos in self.campos_por_capacidade:
            if nome == capacidade:
                return campos
        return frozenset()

    def capacidades_de(self, campo: str) -> tuple[str, ...]:
        """Capacidades que podem preencher o campo, em ordem alfabética."""
        return tuple(n for n, campos in self.campos_por_capacidade if campo in campos)


class GapAnalyzer:
    """Devolve as lacunas do objetivo na ordem das classes (gates, comerciais, opcionais)."""

    def __init__(self, capacidades: Capacidades) -> None:
        self._capacidades = capacidades

    @property
    def capacidades(self) -> Capacidades:
        return self._capacidades

    def analisar(
        self, objetivo: Objetivo, conhecidos: Iterable[str]
    ) -> tuple[Lacuna, ...]:
        """Campos do objetivo que não estão em `conhecidos`, por classe e depois por nome."""
        sabidos = frozenset(conhecidos)
        lacunas: list[Lacuna] = []
        for classe, campos in (
            (ClasseDeCampo.GATE_IMPEDITIVO, objetivo.gates),
            (ClasseDeCampo.COMERCIAL, objetivo.comerciais),
            (ClasseDeCampo.OPCIONAL, objetivo.opcionais),
        ):
            lacunas.extend(
                Lacuna(campo, classe, self._capacidades.capacidades_de(campo))
                for campo in sorted(campos - sabidos)
            )
        return tuple(lacunas)
