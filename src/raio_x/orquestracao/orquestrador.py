"""Laço do orquestrador sobre os passos do roteador (#196, parte 1 da #39).

O roteador continua sendo o único que decide quais Actions existem (`iniciar`, `receber`,
`instantaneo`). O orquestrador decide a ordem e se ainda vale admitir trabalho: pontua as Actions
pendentes, reserva orçamento, executa pelo adaptador, devolve o `Result` ao roteador e reavalia a
parada. Roda em memória, uma Action por vez, sem IA, sem rede e sem relógio: o tempo e o volume
gastos chegam pelo `Medidor` injetado, e o cancelamento chega por um sinal injetado.
"""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Protocol

from raio_x.orquestracao.erros import OrcamentoRecusado, OrquestracaoInvalida
from raio_x.orquestracao.gates import AvaliadorDeGates, VeredictoDeGate
from raio_x.orquestracao.lacunas import Capacidades, GapAnalyzer, Lacuna, Objetivo
from raio_x.orquestracao.orcamento import BudgetLedger, Dimensoes, Reserva, Violacao
from raio_x.orquestracao.parada import MotivoDeParada, Situacao, StopEvaluator
from raio_x.orquestracao.prioridade import Heuristica, Pontuacao, PriorityScheduler
from raio_x.pistas import (
    Action,
    Adaptador,
    AvaliadorPolitica,
    Descarte,
    Manifesto,
    Node,
    Result,
    Roteador,
    Roteamento,
)


class Estimador(Protocol):
    """Quanto uma Action deve gastar, em cada dimensão, antes de rodar."""

    def estimar(self, acao: Action, manifesto: Manifesto) -> Dimensoes: ...


class Medidor(Protocol):
    """Quanto a Action gastou de fato. O tempo em ms vem daqui, medido por quem chama."""

    def medir(self, acao: Action, resultado: Result) -> Dimensoes: ...


class ExtratorDeCampos(Protocol):
    """Diz quais campos do objetivo o grafo atual já preenche."""

    def campos(self, roteamento: Roteamento) -> frozenset[str]: ...


class UmaAcaoPorPasso:
    """Estimador e medidor padrão: cada Action custa uma ação; ms, bytes e tokens ficam em 0."""

    def estimar(self, acao: Action, manifesto: Manifesto) -> Dimensoes:
        return Dimensoes(acoes=1)

    def medir(self, acao: Action, resultado: Result) -> Dimensoes:
        return Dimensoes(acoes=1)


class CamposPorTipoDeNo:
    """Extrator padrão: cada tipo de nó presente no grafo é um campo conhecido, com o mesmo nome."""

    def campos(self, roteamento: Roteamento) -> frozenset[str]:
        return frozenset(no.tipo for no in roteamento.nos)


@dataclass(frozen=True, slots=True)
class Passo:
    """Uma Action executada: a pontuação que a pôs na frente e o que ela gastou."""

    acao: Action
    pontuacao: Pontuacao
    gasto: Dimensoes


@dataclass(frozen=True, slots=True)
class Retrato:
    """Retrato da investigação orquestrada, em ordem determinística.

    `reprovado` só é verdadeiro na parada `gate_impeditivo`. `parou_sem_achar` é a parada normal
    por falta de pistas (`pistas_esgotadas`): não reprova o alvo.
    """

    motivo: MotivoDeParada
    reprovado: bool
    parou_sem_achar: bool
    gates_reprovados: tuple[str, ...]
    passos: tuple[Passo, ...]
    nao_executadas: tuple[Action, ...]
    gasto: Dimensoes
    limites: Dimensoes
    violacoes: tuple[Violacao, ...]
    descartes: tuple[Descarte, ...]
    lacunas: tuple[Lacuna, ...]
    campos_conhecidos: tuple[str, ...]
    versao_da_heuristica: str
    roteamento: Roteamento

    @property
    def acoes_executadas(self) -> tuple[Action, ...]:
        return tuple(passo.acao for passo in self.passos)


class Orquestrador:
    """Orquestra uma investigação do `alvo` até uma parada enumerada."""

    def __init__(
        self,
        *,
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
        cancelada: Callable[[], bool] | None = None,
        estimador: Estimador | None = None,
        medidor: Medidor | None = None,
        extrator: ExtratorDeCampos | None = None,
        conhecidos_iniciais: Iterable[str] = (),
    ) -> None:
        if isinstance(limite_de_passos, bool) or not (
            isinstance(limite_de_passos, int) and limite_de_passos >= 1
        ):
            raise OrquestracaoInvalida(
                "limite_de_passos deve ser um inteiro maior ou igual a 1."
            )
        if objetivo.gates and avaliador_de_gates is None:
            raise OrquestracaoInvalida(
                "avaliador_de_gates é obrigatório quando o objetivo tem gates."
            )
        lista = list(adaptadores)
        self._roteador = Roteador(
            alvo=alvo,
            adaptadores=lista,
            avaliador=avaliador_de_politica,
            limite_de_acoes=limite_de_acoes,
        )
        self._adaptadores = {a.manifesto.nome: a for a in lista}
        self._manifestos = {n: a.manifesto for n, a in self._adaptadores.items()}
        self._objetivo = objetivo
        self._analisador = GapAnalyzer(capacidades)
        self._agendador = PriorityScheduler(heuristica, capacidades)
        self._parada = StopEvaluator()
        self._orcamento = orcamento
        self._limite_de_passos = limite_de_passos
        self._gates = avaliador_de_gates
        self._cancelada = cancelada or (lambda: False)
        padrao = UmaAcaoPorPasso()
        self._estimador: Estimador = estimador or padrao
        self._medidor: Medidor = medidor or padrao
        self._extrator: ExtratorDeCampos = extrator or CamposPorTipoDeNo()
        self._iniciais = frozenset(conhecidos_iniciais)
        self._aprovados: set[str] = set()
        self._reprovados: set[str] = set()
        self._pendentes: list[Action] = []
        self._passos: list[Passo] = []
        self._usos: Counter[str] = Counter()

    # ------------------------------------------------------------------ interface
    def executar(self, sementes: Iterable[Node]) -> Retrato:
        """Roda até uma parada. Uma Action por vez; o que roda termina e é absorvido."""
        self._pendentes = list(self._roteador.iniciar(sementes))
        while True:
            situacao = self._situacao()
            motivo = self._parada.avaliar(situacao)
            if motivo is None:
                motivo = self._admitir_uma(situacao)
            if motivo is not None:
                return self._retrato(motivo)

    # ------------------------------------------------------------------ passo
    def _admitir_uma(self, situacao: Situacao) -> MotivoDeParada | None:
        """Reserva e executa a melhor Action que cabe; sem nenhuma que caiba, para."""
        admitida = self._reservar_a_melhor()
        if admitida is None:
            return self._parada.avaliar(replace(situacao, orcamento_bloqueia=True))
        pontuacao, reserva = admitida
        self._pendentes.remove(pontuacao.acao)
        self._executar(pontuacao, reserva)
        return None

    def _reservar_a_melhor(self) -> tuple[Pontuacao, Reserva] | None:
        ordem = self._agendador.ordenar(
            self._pendentes,
            manifestos=self._manifestos,
            lacunas=self._lacunas(),
            usos=self._usos,
        )
        for pontuacao in ordem:
            acao = pontuacao.acao
            estimativa = self._estimador.estimar(acao, self._manifestos[acao.adaptador])
            try:
                return pontuacao, self._orcamento.reservar(estimativa)
            except OrcamentoRecusado:
                continue  # esta não cabe; uma Action mais barata ainda pode caber.
        return None

    def _executar(self, pontuacao: Pontuacao, reserva: Reserva) -> None:
        acao = pontuacao.acao
        concluido = False
        try:
            resultado = self._adaptadores[acao.adaptador].executar(acao)
            gasto = self._medidor.medir(acao, resultado)
            concluido = True
        finally:
            if not concluido:
                # O adaptador ou o medidor falhou: nada foi gasto de forma medida.
                self._orcamento.liberar(reserva)
        self._orcamento.confirmar(reserva, gasto)
        self._passos.append(Passo(acao, pontuacao, gasto))
        self._usos[acao.adaptador] += 1
        self._pendentes.extend(self._roteador.receber(resultado))

    # ------------------------------------------------------------------ situação
    def _situacao(self) -> Situacao:
        self._avaliar_gates()
        roteamento = self._roteador.instantaneo()
        sabidos = self._conhecidos(roteamento)
        return Situacao(
            cancelada=bool(self._cancelada()),
            gates_reprovados=len(self._reprovados),
            meta_atingida=self._objetivo.exigidos <= sabidos,
            orcamento_bloqueia=self._orcamento.fechado,
            passos=len(self._passos),
            limite_de_passos=self._limite_de_passos,
            pendentes=len(self._pendentes),
            roteador_completo=roteamento.completo,
        )

    def _conhecidos(self, roteamento: Roteamento | None = None) -> frozenset[str]:
        """Campos preenchidos. Um gate só conta quando o avaliador o aprova."""
        roteamento = roteamento or self._roteador.instantaneo()
        do_grafo = self._iniciais | self._extrator.campos(roteamento)
        return (do_grafo - self._objetivo.gates) | frozenset(self._aprovados)

    def _lacunas(self) -> tuple[Lacuna, ...]:
        return self._analisador.analisar(self._objetivo, self._conhecidos())

    def _avaliar_gates(self) -> None:
        if self._gates is None:
            return
        sabidos = self._conhecidos()
        for gate in sorted(self._objetivo.gates - self._aprovados - self._reprovados):
            veredito = self._gates.avaliar(gate, sabidos)
            # O tipo vem antes: um StrEnum compara igual ao texto, e texto não é veredito.
            if not isinstance(veredito, VeredictoDeGate):
                raise OrquestracaoInvalida(
                    "O avaliador de gates deve devolver um VeredictoDeGate."
                )
            if veredito is VeredictoDeGate.APROVADO:
                self._aprovados.add(gate)
            elif veredito is VeredictoDeGate.REPROVADO:
                self._reprovados.add(gate)

    # ------------------------------------------------------------------ retrato
    def _retrato(self, motivo: MotivoDeParada) -> Retrato:
        roteamento = self._roteador.instantaneo()
        sabidos = self._conhecidos(roteamento)
        gasto = Dimensoes()
        for passo in self._passos:
            gasto = gasto.somar(passo.gasto)
        return Retrato(
            motivo=motivo,
            reprovado=motivo is MotivoDeParada.GATE_IMPEDITIVO,
            parou_sem_achar=motivo is MotivoDeParada.PISTAS_ESGOTADAS,
            gates_reprovados=tuple(sorted(self._reprovados)),
            passos=tuple(self._passos),
            nao_executadas=tuple(sorted(self._pendentes, key=lambda a: a.chave)),
            gasto=gasto,
            limites=self._orcamento.limites,
            violacoes=self._orcamento.violacoes,
            descartes=roteamento.descartes,
            lacunas=self._analisador.analisar(self._objetivo, sabidos),
            campos_conhecidos=tuple(sorted(sabidos)),
            versao_da_heuristica=self._agendador.versao,
            roteamento=roteamento,
        )
