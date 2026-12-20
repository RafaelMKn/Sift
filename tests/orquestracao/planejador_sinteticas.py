"""Cenário e planejadores falsos para o gancho do planejador semântico (#203).

Só dados sintéticos: domínios `example.com` e `example.com.br`, CNPJ por contador e perfil
inventado. O CNPJ semente leva a dois sites com evidências distintas; só o segundo site declara o
perfil que fecha a meta. Sem planejador, a ordem padrão lê o primeiro site antes (desempate pela
chave); um planejador que escolhe a 2ª candidata chega à meta um passo antes.
"""

from collections.abc import Callable, Iterable
from dataclasses import replace

from orquestracao_sinteticas import (
    CNPJ,
    MANIFESTO_RFB,
    MANIFESTO_SITE,
    OUTRO_SITE,
    PERFIL,
    SITE,
    AdaptadorFalso,
    aresta,
    montar,
)

from raio_x.orquestracao import (
    Candidata,
    Dimensoes,
    Lacuna,
    Objetivo,
    Orquestrador,
    Proposta,
    Retrato,
)
from raio_x.pistas import Action, Edge, EvidenciaRef, Manifesto, Origem, Relacao

EV_SITE = "ev-rfb-site"
EV_OUTRO = "ev-rfb-outro"
OBJETIVO_PERFIL = Objetivo(
    gates=frozenset(), comerciais=frozenset({"perfil_plataforma"})
)

Regra = Callable[[tuple[Candidata, ...], tuple[Lacuna, ...], frozenset[str]], object]


def consulta_rfb_com_evidencias() -> AdaptadorFalso:
    """O CNPJ declara os dois sites, cada um com a sua evidência."""

    def roteiro(acao: Action) -> Iterable[Edge]:
        origem = Origem(MANIFESTO_RFB.nome, MANIFESTO_RFB.politica, acao.recurso)
        yield Edge(Relacao.DECLARA, CNPJ, SITE, origem, EvidenciaRef(EV_SITE))
        yield Edge(Relacao.DECLARA, CNPJ, OUTRO_SITE, origem, EvidenciaRef(EV_OUTRO))

    return AdaptadorFalso(MANIFESTO_RFB, roteiro)


def leitor_que_acha_o_perfil() -> AdaptadorFalso:
    """Só o segundo site declara o perfil."""

    def roteiro(acao: Action) -> Iterable[Edge]:
        if acao.recurso == OUTRO_SITE:
            yield aresta(acao, MANIFESTO_SITE, Relacao.DECLARA, acao.recurso, PERFIL)

    return AdaptadorFalso(MANIFESTO_SITE, roteiro)


class EstimadorPorRecurso:
    """Estima mais bytes para os recursos listados; o resto custa uma ação."""

    def __init__(self, caros: Iterable[object], bytes_: int) -> None:
        self._caros = frozenset(caros)
        self._bytes = bytes_

    def estimar(self, acao: Action, manifesto: Manifesto) -> Dimensoes:
        if acao.recurso in self._caros:
            return Dimensoes(acoes=1, bytes=self._bytes)
        return Dimensoes(acoes=1)


class PlanejadorFalso:
    """Aplica a regra a cada consulta e guarda o que recebeu."""

    def __init__(self, regra: Regra) -> None:
        self._regra = regra
        self.chamadas: list[
            tuple[tuple[Candidata, ...], tuple[Lacuna, ...], frozenset[str]]
        ] = []

    def propor(
        self,
        candidatas: tuple[Candidata, ...],
        lacunas: tuple[Lacuna, ...],
        conhecidos: frozenset[str],
    ) -> Proposta | None:
        self.chamadas.append((candidatas, lacunas, conhecidos))
        return self._regra(candidatas, lacunas, conhecidos)  # type: ignore[return-value]


def proposta_para(candidata: Candidata, lacunas: tuple[Lacuna, ...]) -> Proposta:
    """Proposta válida para a candidata: a própria pista, as lacunas e as evidências dela."""
    return Proposta(
        chave=candidata.chave,
        pista=candidata.pista,
        campos=tuple(lacuna.campo for lacuna in lacunas),
        evidencias=candidata.evidencias,
    )


def escolher(indice: int) -> Regra:
    """Regra que propõe a candidata na posição `indice`, quando ela existe."""

    def regra(
        candidatas: tuple[Candidata, ...],
        lacunas: tuple[Lacuna, ...],
        conhecidos: frozenset[str],
    ) -> Proposta | None:
        if len(candidatas) <= indice:
            return None
        return proposta_para(candidatas[indice], lacunas)

    return regra


def cenario(**extras: object) -> Orquestrador:
    return montar(
        [consulta_rfb_com_evidencias(), leitor_que_acha_o_perfil()],
        objetivo=OBJETIVO_PERFIL,
        **extras,
    )


def sem_planejamento(retrato: Retrato) -> Retrato:
    """O retrato sem o registro do planejador, para comparar com o da parte 1."""
    return replace(retrato, planejamento=())
