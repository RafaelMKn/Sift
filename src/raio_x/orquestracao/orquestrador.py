"""Laço do orquestrador sobre os passos do roteador (#196, parte 1 da #39).

O roteador continua sendo o único que decide quais Actions existem (`iniciar`, `receber`,
`instantaneo`). O orquestrador decide a ordem e se ainda vale admitir trabalho: pontua as Actions
pendentes, reserva orçamento, executa pelo adaptador, devolve o `Result` ao roteador e reavalia a
parada. Roda em memória, uma Action por vez, sem IA, sem rede e sem relógio: o tempo e o volume
gastos chegam pelo `Medidor` injetado, e o cancelamento chega por um sinal injetado.
"""

import hashlib
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from raio_x.orquestracao.disjuntor import (
    EVENTO_DE_ABERTURA,
    EVENTO_DE_ADIAMENTO,
    EVENTO_DE_FECHAMENTO,
    EVENTO_DE_TROCA,
    Adiamento,
    CodigoDoDisjuntor,
    Disjuntor,
    MotivoDoAdiamento,
    Passagem,
    chave_da_fonte,
)
from raio_x.orquestracao.erros import OrcamentoRecusado, OrquestracaoInvalida
from raio_x.orquestracao.gates import AvaliadorDeGates, VeredictoDeGate
from raio_x.orquestracao.lacunas import Capacidades, GapAnalyzer, Lacuna, Objetivo
from raio_x.orquestracao.orcamento import BudgetLedger, Dimensoes, Reserva, Violacao
from raio_x.orquestracao.parada import MotivoDeParada, Situacao, StopEvaluator
from raio_x.orquestracao.planejamento import (
    Candidata,
    MotivoDoFallback,
    OrigemDaEscolha,
    Planejamento,
    Chave,
    PlanejadorSemantico,
    Proposta,
    RegistroDePistas,
    validar,
)
from raio_x.orquestracao.prioridade import Heuristica, Pontuacao, PriorityScheduler
from raio_x.pistas import (
    Action,
    Adaptador,
    AvaliadorPolitica,
    Descarte,
    FalhaDaFonte,
    Manifesto,
    Node,
    Result,
    ResultadoInvalido,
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
    """Uma Action executada: a pontuação que a pôs na frente e o que ela gastou.

    `falha` diz que a fonte não respondeu; sem ela, a fonte respondeu, com ou sem aresta (#275).
    """

    acao: Action
    pontuacao: Pontuacao
    gasto: Dimensoes
    falha: FalhaDaFonte | None = None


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
    planejamento: tuple[Planejamento, ...] = ()
    adiadas: tuple[Adiamento, ...] = ()

    @property
    def acoes_executadas(self) -> tuple[Action, ...]:
        return tuple(passo.acao for passo in self.passos)


def _carga_da_adiada(codigo: str, acao: Action) -> dict[str, str]:
    """Identifica a pista adiada sem gravar o recurso: só o SHA-256 dele (o mesmo dos eventos do grafo)."""
    recurso = f"{acao.recurso.tipo}:{acao.recurso.valor}".encode()
    return {
        "codigo": codigo,
        "adaptador": acao.adaptador,
        "acao": acao.acao,
        "escopo": acao.escopo,
        "recurso_tipo": acao.recurso.tipo,
        "recurso_sha256": hashlib.sha256(recurso).hexdigest(),
    }


class _FonteBloqueada(Exception):
    """A fonte fechou a passagem entre a escolha e a reserva: escolher de novo."""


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
        planejador: PlanejadorSemantico | None = None,
        disjuntor: Disjuntor | None = None,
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
        # Sem planejador, a política vai direto ao roteador, como na parte 1.
        self._planejador: tuple[PlanejadorSemantico, RegistroDePistas] | None = None
        if planejador is not None:
            origens = RegistroDePistas(avaliador_de_politica)
            self._planejador = (planejador, origens)
            avaliador_de_politica = origens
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
        self._planejamento: list[Planejamento] = []
        self._disjuntor = disjuntor
        self._passagem: Passagem | None = None  # a da Action reservada
        self._adiadas: list[Adiamento] = []
        self._vinculadas: set[Chave] = set()  # já são WorkItem: não trocam de fonte
        self._abandonadas: list[Action] = []  # sem tentativas na execução retomada

    # ------------------------------------------------------------------ interface
    def executar(self, sementes: Iterable[Node]) -> Retrato:
        """Roda até uma parada. Uma Action por vez; o que roda termina e é absorvido."""
        self._pendentes = list(self._iniciar(sementes))
        while True:
            situacao = self._situacao()
            motivo = self._parada.avaliar(situacao)
            if motivo is None:
                motivo = self._admitir_uma(situacao)
            if motivo is not None:
                return self._retrato(motivo)

    def _iniciar(self, sementes: Iterable[Node]) -> Iterable[Action]:
        """Ponto de extensão da retomada: as primeiras pendentes."""
        return self._roteador.iniciar(sementes)

    # ------------------------------------------------------------------ passo
    def _admitir_uma(self, situacao: Situacao) -> MotivoDeParada | None:
        """Reserva e executa a melhor Action que cabe; sem nenhuma que caiba, para."""
        admitida = self._reservar_a_melhor()
        if admitida is MotivoDeParada.CANCELADA:
            return self._parada.avaliar(replace(situacao, cancelada=True))
        if admitida is None:
            if not self._pendentes:  # o que restava foi adiado pelo disjuntor
                return self._parada.avaliar(self._situacao())
            return self._parada.avaliar(replace(situacao, orcamento_bloqueia=True))
        pontuacao, reserva = admitida
        self._pendentes.remove(pontuacao.acao)
        self._executar(pontuacao, reserva)
        return None

    def _reservar_a_melhor(
        self,
    ) -> tuple[Pontuacao, Reserva] | Literal[MotivoDeParada.CANCELADA] | None:
        while True:
            self._desviar_das_fontes_bloqueadas()
            if not self._pendentes:
                return None
            consultas = len(self._planejamento)
            try:
                return self._escolher_e_reservar()
            except _FonteBloqueada:
                del self._planejamento[consultas:]  # a escolha recomeça

    def _escolher_e_reservar(
        self,
    ) -> tuple[Pontuacao, Reserva] | Literal[MotivoDeParada.CANCELADA] | None:
        lacunas = self._lacunas()
        ordem = self._agendador.ordenar(
            self._pendentes,
            manifestos=self._manifestos,
            lacunas=lacunas,
            usos=self._usos,
        )
        if self._planejador is not None:
            consulta = self._consultar(*self._planejador, ordem, lacunas)
            if self._cancelada():
                # L-109: o sinal pode mudar durante a consulta. Cancelado aqui, nenhuma Action
                # nova é reservada nem começa, na proposta e no fallback.
                motivo = MotivoDoFallback.CANCELADA_NA_CONSULTA
                self._planejamento.append(
                    Planejamento(len(self._passos), OrigemDaEscolha.FALLBACK, motivo)
                )
                return MotivoDeParada.CANCELADA
            escolha = (
                consulta
                if isinstance(consulta, MotivoDoFallback)
                else self._reservar_a_proposta(*consulta)
            )
            if not isinstance(escolha, MotivoDoFallback):
                return escolha
            self._planejamento.append(
                Planejamento(len(self._passos), OrigemDaEscolha.FALLBACK, escolha)
            )
        for pontuacao in ordem:
            acao = pontuacao.acao
            try:
                return pontuacao, self._reservar(acao)
            except OrcamentoRecusado:
                continue  # esta não cabe; uma Action mais barata ainda pode caber.
        return None

    # ------------------------------------------------------------------ planejador
    def _consultar(
        self,
        planejador: PlanejadorSemantico,
        origens: RegistroDePistas,
        ordem: tuple[Pontuacao, ...],
        lacunas: tuple[Lacuna, ...],
    ) -> tuple[Candidata, Proposta] | MotivoDoFallback:
        """Consulta o planejador e valida a proposta, ou devolve o motivo do fallback.

        Falha fechado: proposta inválida, exceção ou tempo esgotado não executam nada fora da lista
        e deixam no Retrato só o código do motivo. Nada é reservado aqui.
        """
        candidatas = self._candidatas(origens, ordem)
        try:
            proposta = planejador.propor(candidatas, lacunas, self._conhecidos())
        except TimeoutError:
            return MotivoDoFallback.TEMPO_ESGOTADO
        except Exception:  # noqa: BLE001 — falha do planejador cai no fallback, sem repetir a mensagem.
            return MotivoDoFallback.ERRO_DO_PLANEJADOR
        try:
            return validar(proposta, candidatas, lacunas)
        except Exception:  # noqa: BLE001 — um objeto que quebra a comparação é proposta inválida.
            return MotivoDoFallback.PROPOSTA_INVALIDA

    def _reservar_a_proposta(
        self, candidata: Candidata, normalizada: Proposta
    ) -> tuple[Pontuacao, Reserva] | MotivoDoFallback:
        """Reserva a candidata da proposta validada; sem orçamento, devolve o motivo do fallback."""
        try:
            reserva = self._reservar(candidata.acao)
        except OrcamentoRecusado:
            return MotivoDoFallback.ACIMA_DO_ORCAMENTO
        self._planejamento.append(
            Planejamento(
                len(self._passos), OrigemDaEscolha.PLANEJADOR, proposta=normalizada
            )
        )
        return candidata.pontuacao, reserva

    def _candidatas(
        self, origens: RegistroDePistas, ordem: tuple[Pontuacao, ...]
    ) -> tuple[Candidata, ...]:
        """A lista enumerada: as pendentes na ordem da parte 1, com a pista e as evidências.

        Toda Action pendente passou pela política, então cada uma tem pista de origem registrada.
        """
        arestas = self._roteador.instantaneo().arestas
        candidatas: list[Candidata] = []
        for pontuacao in ordem:
            acao = pontuacao.acao
            pista = origens.origem(acao.chave)
            if pista is None:
                raise OrquestracaoInvalida("Action pendente sem pista de origem.")
            evidencias = {
                a.evidencia.evidence_id for a in arestas if a.para == acao.recurso
            }
            candidatas.append(Candidata(pontuacao, pista, tuple(sorted(evidencias))))
        return tuple(candidatas)

    def _reservar(self, acao: Action) -> Reserva:
        """A passagem pelo disjuntor e a reserva do orçamento; sem a segunda, devolve a primeira."""
        manifesto = self._manifestos[acao.adaptador]
        estimativa = self._estimador.estimar(acao, manifesto)
        passagem = None
        if self._disjuntor is not None:
            passagem = self._disjuntor.admitir(chave_da_fonte(manifesto, acao.recurso))
            if passagem is None:
                raise _FonteBloqueada
        try:
            reserva = self._orcamento.reservar(estimativa)
        except BaseException:
            self._devolver_passagem(passagem)
            raise
        self._passagem = passagem
        return reserva

    def _executar(self, pontuacao: Pontuacao, reserva: Reserva) -> None:
        acao = pontuacao.acao
        passagem, self._passagem = self._passagem, None
        concluido = False
        try:
            try:
                resultado = self._adaptadores[acao.adaptador].executar(acao)
            except Exception:
                self._fonte_falhou(passagem, acao)
                raise
            gasto = self._medidor.medir(acao, resultado)
            self._orcamento.confirmar(reserva, gasto)
            concluido = True
        finally:
            if not concluido:
                # O adaptador ou o medidor falhou: nada foi gasto de forma medida.
                self._orcamento.liberar(reserva)
                self._devolver_passagem(passagem)
        try:
            novas = self._roteador.receber(resultado)
        except ResultadoInvalido:
            self._fonte_falhou(passagem, acao)
            raise
        except Exception:
            self._devolver_passagem(passagem)
            raise
        self._passos.append(Passo(acao, pontuacao, gasto, resultado.falha))
        self._usos[acao.adaptador] += 1
        self._pendentes.extend(novas)
        self._contar_resposta(passagem, acao, resultado)

    # ------------------------------------------------------------------ disjuntor
    def _atomico(self) -> AbstractContextManager[None]:
        """A transação que junta o estado do disjuntor ao anúncio dele (na execução durável)."""
        return nullcontext()

    def _anunciar(self, evento: str, carga: Mapping[str, str]) -> None:
        """Ponto de extensão dos RunEvents; em memória não há o que registrar."""

    def _desviar_das_fontes_bloqueadas(self) -> None:
        """Troca de fonte, ou adia, cada pendente cuja fonte o disjuntor fechou."""
        disjuntor = self._disjuntor
        if disjuntor is None:
            return
        consultadas: dict[str, bool] = {}  # cada fonte é lida uma vez por volta

        def bloqueada(manifesto: Manifesto, recurso: Node) -> bool:
            fonte = chave_da_fonte(manifesto, recurso)
            if fonte not in consultadas:
                consultadas[fonte] = disjuntor.bloqueada(fonte)
            return consultadas[fonte]

        for acao in list(self._pendentes):
            recurso = acao.recurso
            if bloqueada(self._manifestos[acao.adaptador], recurso):
                self._desviar(
                    acao,
                    {
                        nome
                        for nome, m in self._manifestos.items()
                        if recurso.tipo in m.accepts and bloqueada(m, recurso)
                    },
                )

    def _desviar(self, acao: Action, indisponiveis: set[str]) -> None:
        """Troca o adaptador da Action por um de fonte livre para o recurso dela, ou a adia."""
        posicao = self._pendentes.index(acao)
        nova = (
            None
            if acao.chave in self._vinculadas
            else self._roteador.substituir(acao, indisponiveis=indisponiveis)
        )
        codigo = CodigoDoDisjuntor.FONTE_INDISPONIVEL.value
        with self._atomico():
            if nova is None:
                del self._pendentes[posicao]
                motivo = MotivoDoAdiamento.FONTE_INDISPONIVEL
                self._adiadas.append(Adiamento(acao, motivo))
                self._anunciar(EVENTO_DE_ADIAMENTO, _carga_da_adiada(codigo, acao))
            else:
                self._pendentes[posicao] = nova
                self._anunciar(
                    EVENTO_DE_TROCA,
                    {"codigo": codigo, "de": acao.adaptador, "para": nova.adaptador},
                )

    def _contar_resposta(
        self, passagem: Passagem | None, acao: Action, resultado: Result
    ) -> None:
        """O fim normal da Action no disjuntor: `falha` conta contra a fonte; sem ela, zera (#275)."""
        if resultado.falha is None:
            self._fonte_respondeu(passagem, acao)
        else:
            self._fonte_falhou(passagem, acao)

    def _fonte_falhou(self, passagem: Passagem | None, acao: Action) -> None:
        if self._disjuntor is None or passagem is None:
            return
        with self._atomico():
            codigo = self._disjuntor.falha(passagem)
            if codigo is not None:
                self._anunciar(
                    EVENTO_DE_ABERTURA,
                    {"codigo": codigo.value, "adaptador": acao.adaptador},
                )

    def _fonte_respondeu(self, passagem: Passagem | None, acao: Action) -> None:
        if self._disjuntor is None or passagem is None:
            return
        with self._atomico():
            if self._disjuntor.sucesso(passagem):
                self._anunciar(
                    EVENTO_DE_FECHAMENTO,
                    {
                        "codigo": CodigoDoDisjuntor.SONDA_BEM_SUCEDIDA.value,
                        "adaptador": acao.adaptador,
                    },
                )

    def _devolver_passagem(self, passagem: Passagem | None) -> None:
        if self._disjuntor is not None and passagem is not None:
            self._disjuntor.devolver(passagem)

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
            nao_executadas=tuple(
                sorted(
                    [
                        *self._pendentes,
                        *(a.acao for a in self._adiadas),
                        *self._abandonadas,
                    ],
                    key=lambda a: a.chave,
                )
            ),
            gasto=gasto,
            limites=self._orcamento.limites,
            violacoes=self._orcamento.violacoes,
            descartes=roteamento.descartes,
            lacunas=self._analisador.analisar(self._objetivo, sabidos),
            campos_conhecidos=tuple(sorted(sabidos)),
            versao_da_heuristica=self._agendador.versao,
            roteamento=roteamento,
            planejamento=tuple(self._planejamento),
            adiadas=tuple(self._adiadas),
        )
