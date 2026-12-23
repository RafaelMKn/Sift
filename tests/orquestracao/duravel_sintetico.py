"""Apoio sintético da orquestração durável (#215): o armazenamento SQLite, a fila, o grafo e o orçamento.

Só dados sintéticos (os nós de `orquestracao_sinteticas`, com domínios `example.com`). Sem rede e sem
`sleep`: o relógio é injetado e avança por leitura, e quem espera a vez no rodízio é uma função dada.
Cada execução tem os próprios geradores de id, com prefixo próprio, para que dois orquestradores sobre
o mesmo arquivo nunca gerem o mesmo id.
"""

import multiprocessing
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from orquestracao_sinteticas import (
    ALVO,
    CAPACIDADES,
    PoliticaSintetica,
    heuristica,
    objetivo_cnpj,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_orcamento import OrcamentoSqlite
from raio_x.db.sqlite_posse import PosseSqlite
from raio_x.execucao.ciclo import Ciclo
from raio_x.execucao.eventos import Eventos
from raio_x.execucao.fila import Fila
from raio_x.execucao.grafo import ServicoGrafo
from raio_x.orquestracao import (
    EVENTO_DE_PARADA,
    BudgetLedger,
    Calibracao,
    CalibracaoDuravel,
    Compartilhamento,
    Dimensoes,
    Objetivo,
    OrquestradorDuravel,
)

WS = "ws-orq"
ORCAMENTO = "orc-1"
INICIO = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
LIMITE = Dimensoes(acoes=10, ms=10**6, bytes=10**6, tokens=0)


class Relogio:
    """Cada leitura avança `passo` (1 ms): instantes distintos e previsíveis. Seguro entre threads.

    Com `passo` zero, o relógio só anda por `avancar`: é o que prova os instantes exatos de limite.
    """

    def __init__(
        self, inicio: datetime = INICIO, passo: timedelta = timedelta(milliseconds=1)
    ) -> None:
        self.agora = inicio
        self._passo = passo
        self._trava = threading.Lock()

    def __call__(self) -> datetime:
        with self._trava:
            atual = self.agora
            self.agora += self._passo
            return atual

    def avancar(self, **delta: float) -> None:
        with self._trava:
            self.agora += timedelta(**delta)


class Contador:
    def __init__(self, prefixo: str) -> None:
        self._n = 0
        self._p = prefixo
        self._trava = threading.Lock()

    def __call__(self) -> str:
        with self._trava:
            self._n += 1
            return f"{self._p}-{self._n}"


def calibracao() -> CalibracaoDuravel:
    return Calibracao.ler().duravel


def compartilhamento() -> Compartilhamento:
    return calibracao().compartilhamento


@dataclass
class Ambiente:
    """As peças da execução durável sobre UMA conexão (as transações delas se juntam)."""

    arm: ArmazenamentoSqlite
    relogio: Relogio
    eventos: Eventos
    ciclo: Ciclo
    fila: Fila
    grafo: ServicoGrafo

    def armazenamento_do_orcamento(
        self, orcamento_id: str = ORCAMENTO
    ) -> OrcamentoSqlite:
        return OrcamentoSqlite(
            self.arm, workspace_id=WS, orcamento_id=orcamento_id, relogio=self.relogio
        )

    def posse(self) -> PosseSqlite:
        return PosseSqlite(self.arm, workspace_id=WS, relogio=self.relogio)

    def livro(
        self,
        dono: str,
        limites: Dimensoes = LIMITE,
        *,
        armazenamento: Any = None,
        regras: Compartilhamento | None = None,
    ) -> BudgetLedger:
        return BudgetLedger(
            limites,
            armazenamento=armazenamento or self.armazenamento_do_orcamento(),
            dono=dono,
            compartilhamento=regras or compartilhamento(),
        )

    def criar_run(self, run_id: str) -> None:
        self.ciclo.criar_avulsa(WS, investigation_run_id=run_id)

    def estado(self, run_id: str) -> str:
        linha = self.arm.execucao.obter_execucao(WS, run_id)
        assert linha is not None
        return str(linha["estado"])

    def eventos_da_run(self, run_id: str) -> list[dict[str, Any]]:
        return self.arm.execucao.listar_eventos(WS, "investigation_run", run_id)

    def paradas(self, run_id: str) -> list[dict[str, Any]]:
        return [
            e["carga"]
            for e in self.eventos_da_run(run_id)
            if e["evento"] == EVENTO_DE_PARADA
        ]

    def itens(self, run_id: str) -> list[dict[str, Any]]:
        return self.arm.execucao.listar_work_items(WS, run_id)

    def orquestrador(
        self,
        run_id: str,
        adaptadores: Iterable[object],
        *,
        orcamento: BudgetLedger | None = None,
        objetivo: Objetivo | None = None,
        esperar: Callable[[], None] = lambda: None,
        consumidor: str = "",
        limite_de_passos: int = 50,
        **extras: Any,
    ) -> OrquestradorDuravel[Any]:
        return OrquestradorDuravel(
            workspace_id=WS,
            investigation_run_id=run_id,
            consumidor=consumidor or f"proc-{run_id}",
            fila=self.fila,
            grafo=self.grafo,
            eventos=self.eventos,
            ciclo=self.ciclo,
            execucoes=self.arm.execucao,
            calibracao=calibracao(),
            posse=extras.pop("posse", None) or self.posse(),
            esperar=esperar,
            alvo=ALVO,
            adaptadores=adaptadores,  # type: ignore[arg-type]
            avaliador_de_politica=extras.pop("politica", None) or PoliticaSintetica(),
            limite_de_acoes=50,
            objetivo=objetivo or objetivo_cnpj(),
            heuristica=heuristica(),
            capacidades=CAPACIDADES,
            orcamento=orcamento or self.livro(run_id),
            limite_de_passos=limite_de_passos,
            **extras,
        )


def ambiente(
    arm: ArmazenamentoSqlite, relogio: Relogio | None = None, prefixo: str = "a"
) -> Ambiente:
    relogio = relogio or Relogio()
    eventos = Eventos(arm.execucao, agora=relogio, gerar_id=Contador(f"{prefixo}-ev"))
    return Ambiente(
        arm=arm,
        relogio=relogio,
        eventos=eventos,
        ciclo=Ciclo(
            arm.execucao,
            agora=relogio,
            gerar_id=Contador(f"{prefixo}-ci"),
            eventos=eventos,
        ),
        fila=Fila(
            arm.execucao, WS, relogio=relogio, gerar_id=Contador(f"{prefixo}-fi")
        ),
        grafo=ServicoGrafo(
            workspace_id=WS,
            execucao=arm.execucao,
            grafo=arm.grafo,
            agora=relogio,
            gerar_id=Contador(f"{prefixo}-gr"),
            gerar_id_item=Contador(f"{prefixo}-wi"),
        ),
    )


def abrir(pasta: Path) -> ArmazenamentoSqlite:
    return ArmazenamentoSqlite.abrir(pasta)


# ---------------------------------------------------------------------- dois processos
ESTIMATIVA_DA_DISPUTA = Dimensoes(acoes=1, ms=3, bytes=7)
LIMITE_DA_DISPUTA = Dimensoes(acoes=10, ms=25, bytes=60, tokens=0)


def disputar(livro: BudgetLedger, rodada: int) -> int:
    """Reserva e confirma até o orçamento recusar; a cada terceira admissão, libera em vez de gastar.

    Devolve quantas admissões confirmou. `AguardandoVez` é só esperar a vez (1 ms) e pedir de novo.
    """
    from raio_x.orquestracao import AguardandoVez, OrcamentoExcedido

    confirmadas = 0
    tentativa = 0
    try:
        while True:
            try:
                reserva = livro.reservar(ESTIMATIVA_DA_DISPUTA)
            except AguardandoVez:
                # sem esta pausa curta, quem espera retoma a trava em laço e atrasa a vez do outro.
                threading.Event().wait(0.001)
                continue
            except OrcamentoExcedido:
                return confirmadas
            tentativa += 1
            if (tentativa + rodada) % 3 == 0:
                livro.liberar(reserva)
            else:
                livro.confirmar(reserva, ESTIMATIVA_DA_DISPUTA)
                confirmadas += 1
    finally:
        livro.encerrar()


def _trabalhador(
    pasta: str, dono: str, rodadas: int, barreira: Any, saida: Any
) -> None:
    arm = ArmazenamentoSqlite.abrir(Path(pasta))
    try:
        total = []
        for rodada in range(rodadas):
            barreira.wait(timeout=60)
            livro = BudgetLedger(
                LIMITE_DA_DISPUTA,
                armazenamento=OrcamentoSqlite(
                    arm, workspace_id=WS, orcamento_id=f"disputa-{rodada}"
                ),
                dono=dono,
                compartilhamento=compartilhamento(),
            )
            total.append(disputar(livro, rodada))
        saida.put((dono, total))
    finally:
        arm.fechar()


def disputar_em_processos(pasta: Path, rodadas: int) -> dict[str, list[int]]:
    """Dois processos de verdade, cada um com a sua conexão, disputam `rodadas` orçamentos novos."""
    contexto = multiprocessing.get_context("spawn")
    barreira = contexto.Barrier(2)
    saida = contexto.Queue()
    processos = [
        contexto.Process(
            target=_trabalhador, args=(str(pasta), dono, rodadas, barreira, saida)
        )
        for dono in ("run-p1", "run-p2")
    ]
    for processo in processos:
        processo.start()
    resultados = dict(saida.get(timeout=300) for _ in processos)
    for processo in processos:
        processo.join(timeout=60)
    assert all(processo.exitcode == 0 for processo in processos)
    return resultados
