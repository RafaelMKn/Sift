"""Adaptadores, gates, medidores e objetivos falsos, em memória, para o orquestrador (#196).

Só dados sintéticos: domínios `example.com` e `example.com.br`, CNPJ por contador com dígitos
verificadores calculados e perfis inventados. Nada aqui abre rede nem lê relógio.
"""

from collections.abc import Callable, Collection, Iterable

from catalogo_sintetico import cnpj_sintetico

from raio_x.orquestracao import (
    BudgetLedger,
    Capacidades,
    Dimensoes,
    Heuristica,
    Objetivo,
    Orquestrador,
    VeredictoDeGate,
)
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
PERFIL = Node("perfil_plataforma", "agregador/exemplo")
ALVO = "alvo_exemplo"

FONTE_SITES = "Sites das empresas (HTTPX + lxml, Extruct)"
FONTE_RFB = "Dados abertos RFB/CNPJ"
FONTE_AGREGADOR = "Agregadores de links"

MANIFESTO_SITE = Manifesto(
    nome="leitor_site",
    accepts=("dominio",),
    emits=("cnpj", "perfil_plataforma"),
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
    acao: Action, manifesto: Manifesto, relacao: Relacao, de: Node, para: Node
) -> Edge:
    """Aresta com a origem que o contrato de pistas exige para a Action dada."""
    origem = Origem(manifesto.nome, manifesto.politica, acao.recurso)
    return Edge(relacao, de, para, origem, EvidenciaRef("ev-1"))


class AdaptadorFalso:
    """Devolve as arestas do roteiro e registra cada chamada, em ordem."""

    def __init__(self, manifesto: Manifesto, roteiro: Roteiro | None = None) -> None:
        self.manifesto = manifesto
        self._roteiro = roteiro or (lambda acao: ())
        self.chamadas: list[Action] = []

    def executar(self, acao: Action) -> Result:
        self.chamadas.append(acao)
        return Result(acao, tuple(self._roteiro(acao)))


def leitor_site(achar_cnpj_em: Collection[Node] = (SITE,)) -> AdaptadorFalso:
    """Lê o site; o site que está em `achar_cnpj_em` declara o CNPJ."""

    def roteiro(acao: Action) -> Iterable[Edge]:
        if acao.recurso in achar_cnpj_em:
            yield aresta(acao, MANIFESTO_SITE, Relacao.DECLARA, acao.recurso, CNPJ)

    return AdaptadorFalso(MANIFESTO_SITE, roteiro)


def consulta_rfb(achar_sites: Collection[Node] = ()) -> AdaptadorFalso:
    def roteiro(acao: Action) -> Iterable[Edge]:
        for site in achar_sites:
            yield aresta(acao, MANIFESTO_RFB, Relacao.DECLARA, acao.recurso, site)

    return AdaptadorFalso(MANIFESTO_RFB, roteiro)


def gerador(limite_do_adaptador: int = 1000) -> AdaptadorFalso:
    """Adaptador que sempre acha um perfil novo: só um limite o interrompe."""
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


class PoliticaSintetica:
    """Aprova tudo, menos as fontes negadas."""

    def __init__(self, negar: Iterable[str] = ()) -> None:
        self.negar = frozenset(negar)

    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
        if manifesto.politica in self.negar:
            return Decisao(False, f"fonte negada: {manifesto.politica}")
        return Decisao(True)


class GatesFalsos:
    """Veredito por gate, decidido por uma função dos campos conhecidos."""

    def __init__(
        self, regra: Callable[[str, Collection[str]], VeredictoDeGate]
    ) -> None:
        self._regra = regra
        self.chamadas: list[tuple[str, frozenset[str]]] = []

    def avaliar(self, gate: str, conhecidos: Collection[str]) -> VeredictoDeGate:
        self.chamadas.append((gate, frozenset(conhecidos)))
        return self._regra(gate, conhecidos)


class MedidorFalso:
    """Mede um gasto por Action, vindo de uma tabela injetada (o tempo não vem de relógio)."""

    def __init__(self, gastos: dict[str, Dimensoes] | None = None) -> None:
        self._gastos = gastos or {}
        self.medidas: list[Action] = []

    def medir(self, acao: Action, resultado: Result) -> Dimensoes:
        self.medidas.append(acao)
        return self._gastos.get(acao.adaptador, Dimensoes(acoes=1))


class EstimadorFalso:
    def __init__(self, estimativas: dict[str, Dimensoes]) -> None:
        self._estimativas = estimativas

    def estimar(self, acao: Action, manifesto: Manifesto) -> Dimensoes:
        return self._estimativas.get(acao.adaptador, Dimensoes(acoes=1))


DADOS_DA_HEURISTICA = {
    "versao": "teste-1",
    "pesos": {"custo": 1.0, "novidade": 0.5, "utilidade": 3.0, "qualidade": 1.0},
    "limites": {"custo_de_referencia": 10},
    "pontos_por_classe": {"gate_impeditivo": 3, "comercial": 2, "opcional": 1},
    "qualidade": {"padrao": 0.5, "por_adaptador": {}},
}


def heuristica(
    por_adaptador: dict[str, float] | None = None, **pesos: float
) -> Heuristica:
    dados = {**DADOS_DA_HEURISTICA, "pesos": {**DADOS_DA_HEURISTICA["pesos"], **pesos}}
    if por_adaptador:
        dados["qualidade"] = {"padrao": 0.5, "por_adaptador": por_adaptador}
    return Heuristica.carregar(dados)


CAPACIDADES = Capacidades.carregar(
    {"ler_site": ["cnpj"], "consultar_cnpj": ["dominio"], "ler_perfil": ["dominio"]}
)

LIMITE_FOLGADO = Dimensoes(acoes=100, ms=10**9, bytes=10**9, tokens=0)


def objetivo_cnpj() -> Objetivo:
    return Objetivo(gates=frozenset(), comerciais=frozenset({"cnpj"}))


def objetivo_inalcancavel() -> Objetivo:
    return Objetivo(gates=frozenset(), comerciais=frozenset({"campo_inalcancavel"}))


def montar(
    adaptadores: Iterable[object],
    *,
    objetivo: Objetivo | None = None,
    orcamento: BudgetLedger | None = None,
    limite_de_passos: int = 50,
    limite_de_acoes: int = 50,
    politica: PoliticaSintetica | None = None,
    heur: Heuristica | None = None,
    **extras: object,
) -> Orquestrador:
    return Orquestrador(
        alvo=ALVO,
        adaptadores=adaptadores,  # type: ignore[arg-type]
        avaliador_de_politica=politica or PoliticaSintetica(),
        limite_de_acoes=limite_de_acoes,
        objetivo=objetivo or objetivo_cnpj(),
        heuristica=heur or heuristica(),
        capacidades=CAPACIDADES,
        orcamento=orcamento or BudgetLedger(LIMITE_FOLGADO),
        limite_de_passos=limite_de_passos,
        **extras,  # type: ignore[arg-type]
    )
