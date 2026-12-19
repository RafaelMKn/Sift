"""Adaptadores falsos, em memória, e um avaliador de política sintético (#150).

Só dados sintéticos: domínios `example.com` e `example.com.br`, CNPJ montado por contador
com dígitos verificadores calculados (`cnpj_sintetico`, o mesmo do catálogo), perfis
`plataforma/handle` inventados. Nada aqui abre rede.
"""

from collections.abc import Callable, Iterable

from catalogo_sintetico import cnpj_sintetico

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
    Result,
)

SITE = Node("dominio", "example.com")
OUTRO_SITE = Node("dominio", "example.com.br")
CNPJ = Node("cnpj", cnpj_sintetico(1))
# Mesmos 13 primeiros dígitos, último dígito verificador trocado: 14 dígitos que não conferem.
CNPJ_DV_ERRADO = Node("cnpj", CNPJ.valor[:-1] + str((int(CNPJ.valor[-1]) + 1) % 10))
PERFIL = Node("perfil_plataforma", "agregador/exemplo")
ALVO = "alvo_exemplo"

FONTE_SITES = "Sites das empresas (HTTPX + lxml, Extruct)"
FONTE_RFB = "Dados abertos RFB/CNPJ"
FONTE_AGREGADOR = "Agregadores de links"

MANIFESTO_SITE = Manifesto(
    nome="leitor_site",
    accepts=("dominio",),
    emits=("cnpj", "perfil_plataforma", "dominio"),
    capabilities=("ler_site",),
    custo=2,
    limite=10,
    politica=FONTE_SITES,
)
MANIFESTO_RFB = Manifesto(
    nome="consulta_rfb",
    accepts=("cnpj",),
    emits=("dominio",),
    capabilities=("consultar_cnpj",),
    custo=1,
    limite=10,
    politica=FONTE_RFB,
)
MANIFESTO_AGREGADOR = Manifesto(
    nome="leitor_agregador",
    accepts=("perfil_plataforma",),
    emits=("dominio",),
    capabilities=("ler_perfil",),
    custo=1,
    limite=10,
    politica=FONTE_AGREGADOR,
)

Roteiro = Callable[[Action], Iterable[Edge]]


def aresta(
    acao: Action,
    manifesto: Manifesto,
    relacao: Relacao,
    de: Node,
    para: Node,
    evidencia: str = "ev-1",
    **extras: object,
) -> Edge:
    """Aresta com a origem que o contrato exige para a Action dada."""
    origem = Origem(manifesto.nome, manifesto.politica, acao.recurso)
    return Edge(relacao, de, para, origem, EvidenciaRef(evidencia), **extras)  # type: ignore[arg-type]


class AdaptadorFalso:
    """Adaptador em memória: devolve as arestas do roteiro e registra cada chamada."""

    def __init__(self, manifesto: Manifesto, roteiro: Roteiro | None = None) -> None:
        self.manifesto = manifesto
        self._roteiro = roteiro or (lambda acao: ())
        self.chamadas: list[Action] = []

    def executar(self, acao: Action) -> Result:
        self.chamadas.append(acao)
        return Result(acao, tuple(self._roteiro(acao)))


class AvaliadorSintetico:
    """Aprova tudo, menos o que a política sintética nega.

    `negar` são as fontes de destino (nome na política do manifesto) proibidas; `negar_origem`
    são as fontes que não podem repassar o dado, decididas pela origem da pista descoberta.
    """

    def __init__(
        self, negar: Iterable[str] = (), negar_origem: Iterable[str] = ()
    ) -> None:
        self.negar = frozenset(negar)
        self.negar_origem = frozenset(negar_origem)
        self.avaliadas: list[Action] = []
        self.pistas: list[Clue] = []

    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
        self.avaliadas.append(acao)
        self.pistas.append(pista)
        if manifesto.politica in self.negar:
            return Decisao(False, f"fonte negada: {manifesto.politica}")
        if pista.origem is not None and pista.origem.fonte in self.negar_origem:
            return Decisao(False, f"origem negada: {pista.origem.fonte}")
        return Decisao(True)


def roteiro_site_cnpj_rfb(
    site: AdaptadorFalso | None = None,
) -> tuple[AdaptadorFalso, AdaptadorFalso]:
    """site -> CNPJ -> RFB: o site declara o CNPJ; a RFB corrobora o site e aponta outro."""

    def no_site(acao: Action) -> Iterable[Edge]:
        if acao.recurso == SITE:
            yield aresta(acao, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-site")

    def na_rfb(acao: Action) -> Iterable[Edge]:
        yield aresta(acao, MANIFESTO_RFB, Relacao.CORROBORATES, CNPJ, SITE, "ev-rfb-1")
        yield aresta(acao, MANIFESTO_RFB, Relacao.DECLARA, CNPJ, OUTRO_SITE, "ev-rfb-2")

    return AdaptadorFalso(MANIFESTO_SITE, no_site), AdaptadorFalso(
        MANIFESTO_RFB, na_rfb
    )


def roteiro_site_agregador_site() -> tuple[AdaptadorFalso, AdaptadorFalso]:
    """site -> agregador -> site: o agregador aponta de volta para o site de partida."""

    def no_site(acao: Action) -> Iterable[Edge]:
        yield aresta(
            acao, MANIFESTO_SITE, Relacao.LINKS_TO, acao.recurso, PERFIL, "ev-a"
        )

    def no_agregador(acao: Action) -> Iterable[Edge]:
        yield aresta(acao, MANIFESTO_AGREGADOR, Relacao.LINKS_TO, PERFIL, SITE, "ev-b")

    return AdaptadorFalso(MANIFESTO_SITE, no_site), AdaptadorFalso(
        MANIFESTO_AGREGADOR, no_agregador
    )


def gerador_infinito(limite_do_adaptador: int = 1000) -> AdaptadorFalso:
    """Adaptador que sempre acha um perfil novo: só um limite de passos o interrompe."""
    manifesto = Manifesto(
        nome="gerador",
        accepts=("perfil_plataforma",),
        emits=("perfil_plataforma",),
        capabilities=("expandir",),
        custo=1,
        limite=limite_do_adaptador,
        politica=FONTE_SITES,
    )

    def proximo(acao: Action) -> Iterable[Edge]:
        indice = int(acao.recurso.valor.rsplit("/n", 1)[1])
        novo = Node("perfil_plataforma", f"cadeia/n{indice + 1}")
        yield aresta(acao, manifesto, Relacao.LINKS_TO, acao.recurso, novo)

    return AdaptadorFalso(manifesto, proximo)
