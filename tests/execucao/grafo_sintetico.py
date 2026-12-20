"""Apoio sintético do grafo de pistas persistido (#152). Sem rede, sem `sleep` e sem dado real.

Só domínios reservados (`example.com`, `example.com.br`) e CNPJ montado por contador. Os adaptadores
são falsos e o avaliador de política é sintético (o Policy Gate real é testado em `tests/pistas`).
`rotear()` roda o Roteador de verdade e devolve o `Roteamento` que o serviço grava.
"""

import multiprocessing
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from catalogo_sintetico import cnpj_sintetico
from execucao_sintetica import AGORA, WS_A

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
    Roteador,
    Roteamento,
)

SITE = Node("dominio", "example.com")
OUTRO_SITE = Node("dominio", "example.com.br")
CNPJ = Node("cnpj", cnpj_sintetico(1))
CNPJ_DV_ERRADO = Node("cnpj", CNPJ.valor[:-1] + str((int(CNPJ.valor[-1]) + 1) % 10))
PERFIL = Node("perfil_plataforma", "agregador/exemplo")
URL = Node("url_canonica", "https://example.com/contato")
ALVO = "alvo_exemplo"

FONTE_SITES = "Sites das empresas (HTTPX + lxml, Extruct)"
FONTE_RFB = "Dados abertos RFB/CNPJ"
FONTE_AGREGADOR = "Agregadores de links"

MANIFESTO_SITE = Manifesto(
    nome="leitor_site",
    accepts=("dominio",),
    emits=("cnpj", "perfil_plataforma", "dominio", "url_canonica"),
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

INICIO = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)


class Contador:
    """Gerador de ids determinístico e distinto por prefixo (cada processo usa o seu)."""

    def __init__(self, prefixo: str = "id") -> None:
        self._n = 0
        self._prefixo = prefixo

    def __call__(self) -> str:
        self._n += 1
        return f"{self._prefixo}-{self._n:03d}"


class Relogio:
    """Cada leitura avança um segundo: nenhum teste dorme."""

    def __init__(self, inicio: datetime = INICIO) -> None:
        self.agora = inicio

    def __call__(self) -> datetime:
        atual = self.agora
        self.agora += timedelta(seconds=1)
        return atual


def _aresta(
    acao: Action,
    manifesto: Manifesto,
    relacao: Relacao,
    de: Node,
    para: Node,
    evidencia: str,
    **extras: Any,
) -> Edge:
    origem = Origem(manifesto.nome, manifesto.politica, acao.recurso)
    return Edge(relacao, de, para, origem, EvidenciaRef(evidencia), **extras)


class Adaptador:
    def __init__(
        self, manifesto: Manifesto, roteiro: Callable[[Action], Iterable[Edge]]
    ):
        self.manifesto = manifesto
        self._roteiro = roteiro

    def executar(self, acao: Action) -> Result:
        return Result(acao, tuple(self._roteiro(acao)))


class Avaliador:
    """Aprova tudo, menos o destino em `negar`; o motivo da negação é o que o teste escolher."""

    def __init__(self, negar: Iterable[str] = (), motivo: str = "destino_sem_direito"):
        self.negar = frozenset(negar)
        self.motivo = motivo

    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
        if manifesto.politica in self.negar:
            return Decisao(False, self.motivo)
        return Decisao(True)


def _no_site(acao: Action) -> Iterable[Edge]:
    if acao.recurso == SITE:
        yield _aresta(acao, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-site")
        yield _aresta(
            acao, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ_DV_ERRADO, "ev-dv"
        )
        yield _aresta(acao, MANIFESTO_SITE, Relacao.LINKS_TO, SITE, PERFIL, "ev-perfil")
        yield _aresta(acao, MANIFESTO_SITE, Relacao.LINKS_TO, SITE, URL, "ev-url")
    else:
        yield _aresta(
            acao, MANIFESTO_SITE, Relacao.LINKS_TO, acao.recurso, SITE, "ev-volta"
        )


def _na_rfb(acao: Action) -> Iterable[Edge]:
    yield _aresta(
        acao,
        MANIFESTO_RFB,
        Relacao.CORROBORATES,
        CNPJ,
        SITE,
        "ev-rfb-1",
        identidades=(ALVO,),
    )
    yield _aresta(acao, MANIFESTO_RFB, Relacao.DECLARA, CNPJ, OUTRO_SITE, "ev-rfb-2")
    # Outra fonte afirma a mesma relação com outra evidência: é outra aresta.
    yield _aresta(acao, MANIFESTO_RFB, Relacao.DECLARA, CNPJ, OUTRO_SITE, "ev-rfb-3")


def rotear(
    *, negar: Iterable[str] = (FONTE_AGREGADOR,), motivo: str = "destino_sem_direito"
) -> Roteamento:
    """site -> CNPJ -> RFB -> outro site, com uma pista negada, uma duplicada, um CNPJ que não
    confere e um recurso sem adaptador: tudo o que o serviço grava ou registra."""
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[
            Adaptador(MANIFESTO_SITE, _no_site),
            Adaptador(MANIFESTO_RFB, _na_rfb),
            Adaptador(MANIFESTO_AGREGADOR, lambda acao: ()),
        ],
        avaliador=Avaliador(negar, motivo),
        limite_de_acoes=20,
    )
    return roteador.executar([SITE])


def so_a_semente() -> Roteamento:
    """O retrato logo depois de `iniciar`: só a semente e a primeira Action."""
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[Adaptador(MANIFESTO_SITE, _no_site)],
        avaliador=Avaliador(),
        limite_de_acoes=20,
    )
    roteador.iniciar([SITE])
    return roteador.instantaneo()


def criar_run(arm: Any, ws: str = WS_A, run_id: str = "run-1") -> None:
    arm.execucao.inserir_execucao(ws, run_id, "avulsa", None, AGORA)


def novo_servico(arm: Any, ws: str = WS_A, prefixo: str = "g", **sobre: Any) -> Any:
    from raio_x.execucao.grafo import ServicoGrafo

    ids = Contador(prefixo)
    return ServicoGrafo(
        workspace_id=ws,
        execucao=arm.execucao,
        grafo=arm.grafo,
        agora=sobre.pop("agora", Relogio()),
        gerar_id=sobre.pop("gerar_id", ids),
        gerar_id_item=sobre.pop("gerar_id_item", Contador(f"{prefixo}-wi")),
        **sobre,
    )


@dataclass(frozen=True)
class Contagens:
    nos: int
    arestas: int
    acoes: int
    itens: int
    descartes: int
    eventos: int


def contar(arm: Any, ws: str = WS_A, run_id: str = "run-1") -> Contagens:
    def n(tabela: str, coluna: str = "investigation_run_id") -> int:
        return arm.tx.execute(
            f"SELECT count(*) FROM {tabela} WHERE workspace_id = ? AND {coluna} = ?",  # noqa: S608 — nomes fixos.
            (ws, run_id),
        ).fetchone()[0]

    return Contagens(
        n("grafo_no"),
        n("grafo_aresta"),
        n("grafo_acao"),
        n("work_item"),
        n("grafo_descarte"),
        n("run_event", "execucao_id"),
    )


# ---------------------------------------------------------------------- dois processos
def _trabalhador(
    pasta: str, ws: str, run_id: str, indice: int, barreira: Any, saida: Any
) -> None:
    from raio_x.db.sqlite import ArmazenamentoSqlite
    from raio_x.erros import ErroSift

    arm = ArmazenamentoSqlite.abrir(Path(pasta))
    try:
        servico = novo_servico(arm, ws, prefixo=f"proc{indice}")
        roteamento = rotear()
        barreira.wait(timeout=60)
        try:
            r = servico.gravar(run_id, roteamento)
            saida.put(
                (
                    indice,
                    r.nos_novos,
                    r.arestas_novas,
                    r.acoes_novas,
                    r.itens_novos,
                    r.descartadas_novas,
                    r.negadas_novas,
                )
            )
        except ErroSift as erro:
            saida.put((indice, type(erro).__name__))
    finally:
        arm.fechar()


def gravar_em_processos(pasta: Path, ws: str, run_id: str, quantos: int) -> list[Any]:
    """`quantos` processos de verdade, cada um com a sua conexão ao mesmo arquivo, largam juntos."""
    contexto = multiprocessing.get_context("spawn")
    barreira = contexto.Barrier(quantos)
    saida = contexto.Queue()
    processos = [
        contexto.Process(
            target=_trabalhador, args=(str(pasta), ws, run_id, n, barreira, saida)
        )
        for n in range(quantos)
    ]
    for p in processos:
        p.start()
    resultados = [saida.get(timeout=120) for _ in processos]
    for p in processos:
        p.join(timeout=60)
    assert all(p.exitcode == 0 for p in processos)
    return sorted(resultados, key=lambda r: r[0])
