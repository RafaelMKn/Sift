"""Orquestrador sobre a fila durável, o grafo persistido e o orçamento compartilhado (#215, parte 3a da #39).

`OrquestradorDuravel` roda o mesmo laço do `Orquestrador` (parte 1) sobre uma InvestigationRun
persistida. O pacote continua sem depender de `raio_x.execucao` nem de `raio_x.db` (contrato
`orquestracao-isolada`): a fila (`raio_x.execucao.fila.Fila`), o grafo (`ServicoGrafo`), os eventos
(`Eventos`) e o ciclo (`Ciclo`) entram por injeção e são aceitos por tipagem estrutural, pelos
Protocols abaixo. Todos têm de estar sobre o mesmo armazenamento (a mesma conexão), para que as
transações deles se juntem.

O que muda em cada passo, em relação à parte 1:

1. A reserva sai do `BudgetLedger` compartilhado, no rodízio entre execuções: `AguardandoVez` faz o
   laço esperar (`esperar`, injetado) e pedir de novo, conferindo o cancelamento a cada volta.
2. Com a reserva feita, a Action escolhida vira WorkItem pelo grafo (`gravar`), na mesma transação
   que confere que a execução ainda está `rodando`; o item é tomado pela fila (lease) e a reserva é
   vinculada a esse lease. Sem `rodando`, a reserva é liberada e a Action volta às pendentes.
3. O adaptador roda fora de qualquer transação. Depois, numa só transação: o gasto é confirmado, o
   grafo recebe o resultado, o item é concluído e o RunEvent do término é registrado. Falha no
   adaptador, no medidor ou na gravação devolve o item à fila (`falhar`), libera a reserva e para a
   execução com o código `erro`.
4. Na parada, a última transição da execução e o RunEvent `orquestracao_parada`, com um
   `CodigoDeParada`, são gravados na mesma transação.

Retomar uma execução que já tinha itens trabalhados fica para a #257: um item que não está
pendente na hora de ser tomado para a execução com `erro`, sem rodar nada.
"""

from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Literal, Protocol

from raio_x.erros import LeaseInvalido
from raio_x.orquestracao.configuracao import conferir_campos, secao
from raio_x.orquestracao.disjuntor import Disjuntor, Passagem
from raio_x.orquestracao.erros import (
    AguardandoVez,
    OrquestracaoInvalida,
    ReservaInvalida,
)
from raio_x.orquestracao.gates import AvaliadorDeGates
from raio_x.orquestracao.lacunas import Capacidades, Objetivo
from raio_x.orquestracao.orcamento import (
    DIMENSOES,
    BudgetLedger,
    Compartilhamento,
    Dimensoes,
    Reserva,
    segundos,
)
from raio_x.orquestracao.orquestrador import (
    Estimador,
    ExtratorDeCampos,
    Medidor,
    Orquestrador,
    Passo,
    Retrato,
)
from raio_x.orquestracao.parada import MotivoDeParada
from raio_x.orquestracao.planejamento import PlanejadorSemantico
from raio_x.orquestracao.prioridade import Heuristica, Pontuacao
from raio_x.pistas import (
    Action,
    Adaptador,
    AvaliadorPolitica,
    Node,
    Result,
    ResultadoInvalido,
    Roteamento,
)

EVENTO_DE_PARADA = "orquestracao_parada"
# O motivo gravado na execução que para por erro: um código de `raio_x.execucao.eventos.MOTIVOS_DE_FALHA`.
MOTIVO_DO_ERRO = "erro_interno"
# Estados em que o grafo não aceita nada novo (`raio_x.execucao.fila.EXECUCAO_SEM_ITEM_NOVO`).
_SEM_GRAFO_NOVO = frozenset({"cancelando", "cancelada", "concluida", "falhou"})
_PEDIDOS = {"cancelando": "cancelada", "pausando": "pausada"}
_ESTADOS_DE_PARTIDA = frozenset({"na_fila", "rodando", "pausando", "cancelando"})


class CodigoDeParada(StrEnum):
    """Código fixo do RunEvent `orquestracao_parada`. Nunca texto livre."""

    META_ATINGIDA = "meta_atingida"
    SEM_PISTAS = "sem_pistas"
    ORCAMENTO = "orcamento"
    CANCELADA = "cancelada"
    PAUSADA = "pausada"
    LIMITE_DE_PASSOS = "limite_de_passos"
    GATE_IMPEDITIVO = "gate_impeditivo"
    ERRO = "erro"


_CODIGO_DO_MOTIVO: Mapping[MotivoDeParada, CodigoDeParada] = {
    MotivoDeParada.META_ATINGIDA: CodigoDeParada.META_ATINGIDA,
    MotivoDeParada.PISTAS_ESGOTADAS: CodigoDeParada.SEM_PISTAS,
    MotivoDeParada.ORCAMENTO_ESGOTADO: CodigoDeParada.ORCAMENTO,
    MotivoDeParada.CANCELADA: CodigoDeParada.CANCELADA,
    MotivoDeParada.LIMITE_DE_PASSOS: CodigoDeParada.LIMITE_DE_PASSOS,
    MotivoDeParada.GATE_IMPEDITIVO: CodigoDeParada.GATE_IMPEDITIVO,
}


def codigo_da_parada(motivo: MotivoDeParada) -> CodigoDeParada:
    """O código do evento para um motivo de parada da parte 1."""
    return _CODIGO_DO_MOTIVO[MotivoDeParada(motivo)]


# ---------------------------------------------------------------------- portas
class ItemDaFila(Protocol):
    """O que o orquestrador lê de um WorkItem (`raio_x.execucao.modelo.WorkItem`)."""

    @property
    def work_item_id(self) -> str: ...

    @property
    def estado(self) -> str: ...

    @property
    def tentativas(self) -> int: ...


class FilaDuravel[I: ItemDaFila](Protocol):
    """A API pública da `Fila` (#146) que o orquestrador usa: lease, checkpoint, conclusão e falha."""

    def tomar(
        self,
        consumidor: str,
        *,
        duracao_lease_s: float = ...,
        investigation_run_id: str | None = ...,
    ) -> I | None: ...

    def renovar(self, item: I, *, duracao_lease_s: float = ...) -> I: ...

    def gravar_checkpoint(
        self, item: I, *, checkpoint: Any, resultado_parcial: Any
    ) -> I: ...

    def concluir(self, item: I, *, resultado: Any) -> I: ...

    def falhar(self, item: I) -> I: ...


class GravacaoDoGrafo(Protocol):
    """O que o orquestrador lê do resultado de `ServicoGrafo.gravar`: os itens, na ordem das Actions."""

    @property
    def itens(self) -> tuple[ItemDaFila, ...]: ...


class GrafoPersistido(Protocol):
    """`ServicoGrafo` (#152): grava o retrato e transforma cada Action dele em WorkItem."""

    def gravar(
        self,
        investigation_run_id: str,
        roteamento: Roteamento,
        *,
        limite_tentativas: int = ...,
    ) -> GravacaoDoGrafo: ...


class RegistroDeEventos(Protocol):
    """`Eventos` (#147): a transação do adaptador e o registro de RunEvents dentro dela."""

    def transacao(self) -> AbstractContextManager[None]: ...

    def registrar(
        self,
        workspace_id: str,
        execucao_id: str,
        evento: str,
        carga: Mapping[str, Any] | None = None,
        *,
        tipo_execucao: str = ...,
    ) -> object: ...

    def registrar_termino_item(
        self, workspace_id: str, execucao_id: str, work_item_id: str
    ) -> object: ...


class CicloDaExecucao(Protocol):
    """`Ciclo` (#147): as transições que o orquestrador faz, cada uma com o RunEvent dela."""

    def iniciar(self, workspace_id: str, investigation_run_id: str) -> object: ...

    def concluir(self, workspace_id: str, investigation_run_id: str) -> object: ...

    def falhar(
        self, workspace_id: str, investigation_run_id: str, motivo: str
    ) -> object: ...

    def fechar_pedido(self, workspace_id: str, investigation_run_id: str) -> object: ...


class LeitorDeExecucao(Protocol):
    """Leitura do estado da execução (`ArmazenamentoExecucao.obter_execucao`)."""

    def obter_execucao(
        self, workspace_id: str, investigation_run_id: str
    ) -> Mapping[str, Any] | None: ...


# ---------------------------------------------------------------------- calibração
@dataclass(frozen=True, slots=True)
class CalibracaoDuravel:
    """Seção `execucao_duravel` de `calibracao.json`: o lease de cada Action e o compartilhamento."""

    duracao_do_lease_s: float
    compartilhamento: Compartilhamento

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "CalibracaoDuravel":
        dados = secao("execucao_duravel", dados)
        conferir_campos(
            "execucao_duravel", dados, ("duracao_do_lease_s", "compartilhamento")
        )
        return cls(
            segundos(
                "execucao_duravel.duracao_do_lease_s", dados["duracao_do_lease_s"]
            ),
            Compartilhamento.carregar(dados["compartilhamento"]),
        )


def _texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not 1 <= len(valor) <= 200:
        raise OrquestracaoInvalida(f"{campo} deve ser um texto de 1 a 200 caracteres.")
    return valor


def _conferir_disjuntor(
    disjuntor: Disjuntor, workspace_id: str, eventos: RegistroDeEventos
) -> None:
    """O disjuntor é do mesmo Workspace e grava na mesma conexão dos RunEvents.

    Em outra conexão, o estado não confirma junto do evento: sobre o mesmo arquivo a escrita dá
    `BancoOcupado` e o disjuntor nunca abre; sobre outro arquivo, ele abre sem o evento.
    """
    if disjuntor.workspace_id != workspace_id:
        raise OrquestracaoInvalida(
            "O disjuntor é de outro Workspace que o da execução."
        )
    with eventos.transacao():
        junto = disjuntor.em_transacao()
    if not junto:
        raise OrquestracaoInvalida(
            "O disjuntor deve gravar na mesma conexão dos RunEvents."
        )


def _resumo(resultado: Result, gasto: Dimensoes) -> dict[str, Any]:
    """O resultado gravado no WorkItem: contadores, nunca o recurso nem o conteúdo."""
    return {
        "arestas": len(resultado.arestas),
        "gasto": {n: getattr(gasto, n) for n in DIMENSOES},
    }


# ---------------------------------------------------------------------- orquestrador
class OrquestradorDuravel[I: ItemDaFila](Orquestrador):
    """O `Orquestrador` de uma InvestigationRun persistida, sobre a fila, o grafo e os eventos.

    `orcamento` é o `BudgetLedger` compartilhado cujo `dono` é a própria execução. `consumidor`
    identifica este processo na fila (único por processo). Use um orquestrador por execução de cada
    vez: a fila entrega o item pendente mais antigo da execução, e só a Action escolhida aqui vira
    item pendente.
    """

    def __init__(
        self,
        *,
        workspace_id: str,
        investigation_run_id: str,
        consumidor: str,
        fila: FilaDuravel[I],
        grafo: GrafoPersistido,
        eventos: RegistroDeEventos,
        ciclo: CicloDaExecucao,
        execucoes: LeitorDeExecucao,
        calibracao: CalibracaoDuravel,
        esperar: Callable[[], None],
        alvo: str,
        adaptadores: Iterable[Adaptador],
        avaliador_de_politica: AvaliadorPolitica,
        limite_de_acoes: int,
        objetivo: Objetivo,
        heuristica: Heuristica,
        capacidades: Capacidades,
        orcamento: BudgetLedger,
        limite_de_passos: int,
        avaliador_de_gates: AvaliadorDeGates | None = None,
        estimador: Estimador | None = None,
        medidor: Medidor | None = None,
        extrator: ExtratorDeCampos | None = None,
        conhecidos_iniciais: Iterable[str] = (),
        planejador: PlanejadorSemantico | None = None,
        disjuntor: Disjuntor | None = None,
    ) -> None:
        self._ws = _texto(workspace_id, "workspace_id")
        self._run = _texto(investigation_run_id, "investigation_run_id")
        self._consumidor = _texto(consumidor, "consumidor")
        if not isinstance(orcamento, BudgetLedger) or orcamento.dono != self._run:
            raise OrquestracaoInvalida(
                "orcamento deve ser o orçamento compartilhado cujo dono é a execução."
            )
        if not isinstance(calibracao, CalibracaoDuravel):
            raise OrquestracaoInvalida("calibracao deve ser uma CalibracaoDuravel.")
        if not callable(esperar):
            raise OrquestracaoInvalida("esperar deve ser uma função sem argumentos.")
        if disjuntor is not None:
            _conferir_disjuntor(disjuntor, self._ws, eventos)
        self._fila = fila
        self._grafo = grafo
        self._eventos = eventos
        self._ciclo = ciclo
        self._execucoes = execucoes
        self._lease_s = calibracao.duracao_do_lease_s
        self._esperar = esperar
        self.codigo: CodigoDeParada | None = None
        super().__init__(
            alvo=alvo,
            adaptadores=adaptadores,
            avaliador_de_politica=avaliador_de_politica,
            limite_de_acoes=limite_de_acoes,
            objetivo=objetivo,
            heuristica=heuristica,
            capacidades=capacidades,
            orcamento=orcamento,
            limite_de_passos=limite_de_passos,
            avaliador_de_gates=avaliador_de_gates,
            cancelada=self._fora_de_rodando,
            estimador=estimador,
            medidor=medidor,
            extrator=extrator,
            conhecidos_iniciais=conhecidos_iniciais,
            planejador=planejador,
            disjuntor=disjuntor,
        )

    # ------------------------------------------------------------------ interface
    def executar(self, sementes: Iterable[Node]) -> Retrato:
        """Roda a execução até uma parada e grava a última transição com `orquestracao_parada`.

        A execução precisa estar `na_fila` (é iniciada aqui), `rodando`, `pausando` ou `cancelando`;
        em qualquer outro estado nada é gravado. Um erro no laço grava a falha e é levantado de novo.
        """
        estado = self._estado()
        if estado not in _ESTADOS_DE_PARTIDA:
            raise OrquestracaoInvalida(
                "A execução terminou ou está pausada; nada foi executado."
            )
        if estado == "na_fila":
            self._ciclo.iniciar(self._ws, self._run)
        try:
            retrato = super().executar(sementes)
        except Exception:
            self._registrar_parada(None)
            raise
        finally:
            self._orcamento.encerrar()
        self._registrar_parada(retrato.motivo)
        return retrato

    # ------------------------------------------------------------------ estado
    def _estado(self) -> str:
        linha = self._execucoes.obter_execucao(self._ws, self._run)
        estado = None if linha is None else linha.get("estado")
        if not isinstance(estado, str):
            raise OrquestracaoInvalida("A execução não existe neste Workspace.")
        return estado

    def _fora_de_rodando(self) -> bool:
        """O sinal de cancelamento do laço: só a execução `rodando` admite Action nova."""
        return self._estado() != "rodando"

    # ------------------------------------------------------------------ disjuntor
    def _atomico(self) -> AbstractContextManager[None]:
        return self._eventos.transacao()

    def _anunciar(self, evento: str, carga: Mapping[str, str]) -> None:
        self._eventos.registrar(self._ws, self._run, evento, carga)

    # ------------------------------------------------------------------ admissão
    def _reservar_a_melhor(
        self,
    ) -> tuple[Pontuacao, Reserva] | Literal[MotivoDeParada.CANCELADA] | None:
        """A reserva da parte 1, esperando a vez no rodízio; o cancelamento é conferido a cada volta."""
        while True:
            try:
                return super()._reservar_a_melhor()
            except AguardandoVez:
                if self._fora_de_rodando():
                    return MotivoDeParada.CANCELADA
                self._esperar()

    def _executar(self, pontuacao: Pontuacao, reserva: Reserva) -> None:
        acao = pontuacao.acao
        passagem, self._passagem = self._passagem, None
        try:
            item = self._tomar(acao, reserva)
        except Exception:
            self._liberar(reserva)
            self._devolver_passagem(passagem)
            raise
        if item is None:  # a execução saiu de `rodando`: a Action não começa
            self._liberar(reserva)
            self._devolver_passagem(passagem)
            self._pendentes.append(acao)
            return
        self._rodar(pontuacao, reserva, item, passagem)

    def _tomar(self, acao: Action, reserva: Reserva) -> I | None:
        """Grava a Action como WorkItem, toma o lease dele e vincula a reserva a esse lease."""
        with self._eventos.transacao():
            if self._fora_de_rodando():
                return None
            gravacao = self._grafo.gravar(
                self._run, replace(self._roteador.instantaneo(), acoes=(acao,))
            )
            self._vinculadas.add(acao.chave)
        if len(gravacao.itens) != 1 or gravacao.itens[0].estado != "pendente":
            raise OrquestracaoInvalida(
                "O item da Action escolhida já foi trabalhado; retomar fica para a parte 3b (#257)."
            )
        item = self._fila.tomar(
            self._consumidor,
            duracao_lease_s=self._lease_s,
            investigation_run_id=self._run,
        )
        if item is None:
            if self._fora_de_rodando():
                return None
            raise OrquestracaoInvalida(
                "O item da Action escolhida não pôde ser tomado."
            )
        if item.work_item_id != gravacao.itens[0].work_item_id:
            self._falhar_item(item)
            raise OrquestracaoInvalida(
                "A fila entregou outro item da execução; nada foi executado."
            )
        try:
            self._orcamento.vincular(
                reserva,
                work_item_id=item.work_item_id,
                dono_do_lease=self._consumidor,
                tentativa=item.tentativas,
            )
        except ReservaInvalida:
            self._falhar_item(item)
            raise
        return item

    def _rodar(
        self,
        pontuacao: Pontuacao,
        reserva: Reserva,
        item: I,
        passagem: Passagem | None,
    ) -> None:
        """Roda o adaptador fora de transação e grava o fim do passo numa transação só."""
        acao = pontuacao.acao
        fonte_falhou = False
        try:
            item = self._fila.gravar_checkpoint(
                item,
                checkpoint={"passo": len(self._passos) + 1},
                resultado_parcial=None,
            )
            try:
                resultado = self._adaptadores[acao.adaptador].executar(acao)
            except Exception:
                fonte_falhou = True
                raise
            gasto = self._medidor.medir(acao, resultado)
            item = self._fila.renovar(item, duracao_lease_s=self._lease_s)
            try:
                novas = self._roteador.receber(resultado)
            except ResultadoInvalido:
                fonte_falhou = True
                raise
            with self._eventos.transacao():
                self._concluir(item, reserva, gasto, resultado)
                self._fonte_respondeu(passagem, acao)
        except Exception:
            self._falhar_item(item)
            self._liberar(reserva)
            if fonte_falhou:
                self._fonte_falhou(passagem, acao)
            else:
                self._devolver_passagem(passagem)
            raise
        self._passos.append(Passo(acao, pontuacao, gasto))
        self._usos[acao.adaptador] += 1
        self._pendentes.extend(novas)

    def _concluir(
        self, item: I, reserva: Reserva, gasto: Dimensoes, resultado: Result
    ) -> None:
        """Gasto, grafo, conclusão do item e RunEvent do término: confirmam juntos ou nenhum confirma.

        Com a execução cancelando, o item em curso termina e é cobrado, mas o grafo não recebe nada
        novo (a regra do `ServicoGrafo`).
        """
        with self._eventos.transacao():
            self._orcamento.confirmar(reserva, gasto)
            if self._estado() not in _SEM_GRAFO_NOVO:
                self._grafo.gravar(
                    self._run, replace(self._roteador.instantaneo(), acoes=())
                )
            self._fila.concluir(item, resultado=_resumo(resultado, gasto))
            self._eventos.registrar_termino_item(self._ws, self._run, item.work_item_id)

    def _falhar_item(self, item: I) -> None:
        """Devolve o item à fila (ou o dá por `falhou`); um lease que já venceu a fila já devolveu."""
        with suppress(LeaseInvalido), self._eventos.transacao():
            if self._fila.falhar(item).estado == "falhou":
                self._eventos.registrar_termino_item(
                    self._ws, self._run, item.work_item_id
                )

    def _liberar(self, reserva: Reserva) -> None:
        """Libera a reserva; a que já não vale (lease perdido, item falhado) não precisa de mais nada."""
        with suppress(ReservaInvalida):
            self._orcamento.liberar(reserva)

    # ------------------------------------------------------------------ parada
    def _registrar_parada(self, motivo: MotivoDeParada | None) -> None:
        """A última transição e o `orquestracao_parada` na mesma transação. `None` é parada por erro."""
        with self._eventos.transacao():
            estado = self._estado()
            codigo, final = self._fechar(estado, motivo)
            self._eventos.registrar(
                self._ws,
                self._run,
                EVENTO_DE_PARADA,
                {
                    "codigo": codigo.value,
                    "estado_final": final,
                    "passos": len(self._passos),
                },
            )
        self.codigo = codigo

    def _fechar(
        self, estado: str, motivo: MotivoDeParada | None
    ) -> tuple[CodigoDeParada, str]:
        if estado in _PEDIDOS:
            self._ciclo.fechar_pedido(self._ws, self._run)
            final = _PEDIDOS[estado]
            return (
                CodigoDeParada.ERRO if motivo is None else CodigoDeParada(final)
            ), final
        if estado != "rodando":
            raise OrquestracaoInvalida(
                "A execução saiu do estado esperado; a parada não foi registrada."
            )
        if motivo is None:
            self._ciclo.falhar(self._ws, self._run, MOTIVO_DO_ERRO)
            return CodigoDeParada.ERRO, "falhou"
        self._ciclo.concluir(self._ws, self._run)
        return codigo_da_parada(motivo), "concluida"
