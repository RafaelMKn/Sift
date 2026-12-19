"""Apoio dos testes do Policy Gate (#151): resolvedor falso, gate montado e pistas prontas.

Só dados sintéticos: domínios `example.com` e `example.com.br`; endereços de uso interno ou
de documentação para o que deve ser recusado e um endereço público fixo para o que deve passar.
Nada aqui abre rede: o DNS é uma tabela em memória.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

from raio_x.guardrails_url import avaliar_url
from raio_x.pistas import (
    Action,
    Clue,
    Decisao,
    Edge,
    EvidenciaRef,
    Manifesto,
    Node,
    Origem,
    Relacao,
)
from raio_x.pistas.politica import Direitos, PolicyGate

SITE = Node("dominio", "example.com")
PUBLICO = "93.184.216.34"
INTERNO = "10.0.0.7"

FONTE_SITES = "Sites das empresas (HTTPX + lxml, Extruct)"
FONTE_RFB = "Dados abertos RFB/CNPJ"
FONTE_AGREGADOR = "Agregadores de links"
FONTE_LINKEDIN = "LinkedIn"
FONTE_BRASILAPI_CNPJ = "BrasilAPI: CNPJ"


class ResolvedorFalso:
    """DNS em memória: `tabela` por nome; o que não está nela resolve para `padrao`.

    `falhas` são nomes que não resolvem (levantam `OSError`, como o resolvedor do sistema).
    `consultas` guarda cada nome pedido, para provar que uma recusa anterior ao DNS não consulta.
    """

    def __init__(
        self,
        tabela: Mapping[str, Sequence[str]] | None = None,
        *,
        padrao: Sequence[str] = (PUBLICO,),
        falhas: Iterable[str] = (),
    ) -> None:
        self.tabela = dict(tabela or {})
        self.padrao = tuple(padrao)
        self.falhas = frozenset(falhas)
        self.consultas: list[str] = []

    def __call__(self, host: str) -> Sequence[str]:
        self.consultas.append(host)
        if host in self.falhas:
            raise OSError("nome não resolvido")
        return self.tabela.get(host, self.padrao)


class ResolvedorInterrompido:
    """DNS cuja resposta falha enquanto é lida: devolve um iterável, não uma lista pronta.

    Cada endereço de `antes` é entregue e, em seguida, o iterável levanta `erro`. Com `antes`
    vazio, a falha vem na primeira leitura (depois de a chamada do resolvedor ter voltado).
    `consultas` guarda cada nome pedido.
    """

    def __init__(
        self,
        antes: Sequence[str] = (PUBLICO,),
        erro: OSError | None = None,
        *,
        nomes: Iterable[str] | None = None,
    ) -> None:
        self.antes = tuple(antes)
        self.erro = erro or OSError("falha de DNS durante a leitura da resposta")
        self.nomes = None if nomes is None else frozenset(nomes)
        self.consultas: list[str] = []

    def __call__(self, host: str) -> Iterable[str]:
        self.consultas.append(host)
        if self.nomes is not None and host not in self.nomes:
            return (PUBLICO,)
        return self._ler()

    def _ler(self) -> Iterator[str]:
        yield from self.antes
        raise self.erro


def montar_gate(
    resolvedor: Callable[[str], Iterable[str]] | None = None,
    direitos: Mapping[str, Direitos] | None = None,
) -> PolicyGate:
    """Gate com o guardrail de URL real (`guardrails_url.avaliar_url`) e DNS falso."""
    resolvedor = resolvedor or ResolvedorFalso()
    if direitos is None:
        return PolicyGate(resolvedor=resolvedor, guardrail_url=avaliar_url)
    return PolicyGate(
        resolvedor=resolvedor, guardrail_url=avaliar_url, direitos=direitos
    )


def manifesto(
    politica: str = FONTE_SITES,
    *,
    nome: str = "leitor_pagina",
    accepts: tuple[str, ...] = ("dominio", "url_canonica"),
    capabilities: tuple[str, ...] = ("ler_pagina",),
) -> Manifesto:
    return Manifesto(
        nome=nome,
        accepts=accepts,
        emits=("dominio", "url_canonica", "cnpj", "perfil_plataforma"),
        capabilities=capabilities,
        custo=1,
        limite=50,
        politica=politica,
    )


def url(valor: str) -> Node:
    return Node("url_canonica", valor)


def semente(recurso: Node, escopo: str = "completo") -> Clue:
    return Clue(recurso, escopo)


def descoberta(
    recurso: Node,
    fonte: str = FONTE_SITES,
    *,
    de: Node = SITE,
    adaptador: str = "leitor_site",
) -> Clue:
    """Pista trazida por uma aresta `links_to` que saiu da `fonte`."""
    aresta = Edge(
        Relacao.LINKS_TO,
        de,
        recurso,
        Origem(adaptador, fonte, de),
        EvidenciaRef("ev-1"),
    )
    return Clue(recurso, aresta.escopo, aresta)


def acao_de(pista: Clue, alvo: Manifesto) -> Action:
    return Action(alvo.capabilities[0], pista.recurso, pista.escopo, alvo.nome)


def decidir(
    gate: PolicyGate,
    recurso: Node,
    fonte: str = "Sites das empresas (HTTPX + lxml, Extruct)",
) -> Decisao:
    alvo = manifesto(fonte)
    pista = semente(recurso)
    return gate.avaliar(acao_de(pista, alvo), alvo, pista)


PAGINA = "https://example.com/"


def gate_dns(tabela: Mapping[str, list[str]] | None = None) -> PolicyGate:
    return montar_gate(ResolvedorFalso(tabela))
