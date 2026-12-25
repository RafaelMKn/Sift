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
   execução com o código `erro`, salvo a perda do lease após o vínculo (#358), que pausa.
4. Na parada, a última transição da execução e o RunEvent `orquestracao_parada`, com um
   `CodigoDeParada`, são gravados na mesma transação.

Retomada e posse (#257). Cada execução tem no máximo um orquestrador: `executar` toma a posse dela
(porta `ArmazenamentoPosse`) antes de gravar qualquer coisa, renova o prazo a cada gravação e, se
outro a assumiu depois do prazo, para sem gravar. Conferir a posse, gravar o WorkItem, tomar o lease
dele e vincular a reserva são uma transação só (#288); se o vínculo é recusado porque a reserva ou o
lease venceu, o passo inteiro é desfeito e tentado de novo, até `TENTATIVAS_DO_VINCULO` seguidas
(#309). Numa execução com itens já gravados, o roteador é reconstruído a partir do grafo persistido:
item concluído não roda nem é cobrado de novo, e item com lease vencido volta à fila e é o primeiro
a rodar. Se um nome deixa de resolver na retomada, a execução para `pausada` (`nome_nao_resolvido`),
sem rodar nada, a menos que a política negue uma Action gravada por outro motivo (#288, #309).
"""

import hashlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Literal, Protocol

from raio_x.erros import LeaseInvalido
from raio_x.orquestracao.configuracao import conferir_campos, secao
from raio_x.orquestracao.disjuntor import Disjuntor, Passagem
from raio_x.orquestracao.erros import (
    AguardandoVez,
    ExecucaoComOrquestrador,
    OrquestracaoInvalida,
    PosseDoOrquestradorPerdida,
    ReservaInvalida,
    RetomadaDivergente,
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
from raio_x.orquestracao.parada import MotivoDeParada, Situacao
from raio_x.orquestracao.planejamento import Chave, PlanejadorSemantico
from raio_x.orquestracao.posse import ArmazenamentoPosse
from raio_x.orquestracao.prioridade import Heuristica, Pontuacao
from raio_x.pistas import (
    ESCOPO_PADRAO,
    Action,
    Adaptador,
    AvaliadorPolitica,
    Clue,
    Edge,
    FalhaDaFonte,
    Motivo,
    MotivoNegacao,
    Node,
    Relacao,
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
# Recusas seguidas do vínculo por prazo vencido até a execução pausar (`reserva_expirada`).
TENTATIVAS_DO_VINCULO = 3
# As mesmas de `raio_x.pistas.tipos.RELACOES_QUE_AMPLIAM`, que `raio_x.pistas` não exporta.
_RELACOES_DE_PISTA = frozenset({Relacao.DECLARA, Relacao.LINKS_TO})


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
    FONTE_INDISPONIVEL = "fonte_indisponivel"
    NOME_NAO_RESOLVIDO = "nome_nao_resolvido"
    RESERVA_EXPIRADA = "reserva_expirada"
    LEASE_EXPIRADO = "lease_expirado"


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

    def liberar_vencidos(self, investigation_run_id: str | None = None) -> list[I]: ...


class AcaoNoGrafo(Protocol):
    """Uma Action gravada no grafo e o WorkItem dela (`raio_x.execucao.grafo.AcaoGravada`)."""

    @property
    def acao(self) -> Action: ...

    @property
    def work_item_id(self) -> str: ...


class DescarteLido(Protocol):
    """Um descarte persistido (`raio_x.execucao.grafo.DescarteGravado`): só código e hash."""

    @property
    def decisao(self) -> str: ...

    @property
    def codigo(self) -> str: ...

    @property
    def recurso_tipo(self) -> str: ...

    @property
    def recurso_sha256(self) -> str: ...


class GrafoLido(Protocol):
    """O que a retomada lê do grafo persistido (`raio_x.execucao.grafo.GrafoGravado`)."""

    @property
    def arestas(self) -> tuple[Edge, ...]: ...

    @property
    def acoes(self) -> tuple[AcaoNoGrafo, ...]: ...

    @property
    def descartes(self) -> tuple[DescarteLido, ...]: ...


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

    def ler(self, investigation_run_id: str) -> GrafoLido: ...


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

    def pedir_pausa(self, workspace_id: str, investigation_run_id: str) -> object: ...


class LeitorDeExecucao(Protocol):
    """Leituras da execução e dos itens dela (`ArmazenamentoExecucao`)."""

    def obter_execucao(
        self, workspace_id: str, investigation_run_id: str
    ) -> Mapping[str, Any] | None: ...

    def listar_work_items(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[dict[str, Any]]:
        """Os itens da execução, na ordem em que foram criados."""
        ...

    def listar_eventos(
        self, workspace_id: str, tipo_execucao: str, execucao_id: str
    ) -> list[dict[str, Any]]:
        """Os RunEvents da execução, em ordem de sequência."""
        ...


# ---------------------------------------------------------------------- calibração
@dataclass(frozen=True, slots=True)
class CalibracaoDuravel:
    """Seção `execucao_duravel` de `calibracao.json`: o lease de cada Action, o compartilhamento do
    orçamento e o prazo da posse do orquestrador."""

    duracao_do_lease_s: float
    compartilhamento: Compartilhamento
    validade_da_posse_s: float

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "CalibracaoDuravel":
        dados = secao("execucao_duravel", dados)
        campos = ("duracao_do_lease_s", "compartilhamento", "validade_da_posse_s")
        conferir_campos("execucao_duravel", dados, campos)
        return cls(
            segundos(
                "execucao_duravel.duracao_do_lease_s", dados["duracao_do_lease_s"]
            ),
            Compartilhamento.carregar(dados["compartilhamento"]),
            segundos(
                "execucao_duravel.validade_da_posse_s", dados["validade_da_posse_s"]
            ),
        )


def _texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not 1 <= len(valor) <= 200:
        raise OrquestracaoInvalida(f"{campo} deve ser um texto de 1 a 200 caracteres.")
    return valor


class _ComConexao(Protocol):
    def marcar(self) -> None:
        """Deixa uma marca (um SAVEPOINT) na conexão em que este armazenamento grava."""
        ...

    def marca_desfeita(self) -> bool:
        """`True` se a marca sumiu com um rollback; senão a solta e devolve `False`."""
        ...


class _DesfazerSonda(Exception):
    pass


def _conferir_conexao(peca: _ComConexao, nome: str, eventos: RegistroDeEventos) -> None:
    """A peça grava na mesma conexão dos RunEvents.

    Em outra conexão, o estado não confirma junto do evento: sobre o mesmo arquivo a escrita dá
    `BancoOcupado`; sobre outro arquivo, ele muda sem o evento. A marca é feita dentro de uma
    transação dos eventos que é desfeita: só some se as duas conexões são a mesma. Perguntar se a
    conexão está em transação não basta, porque outra conexão pode estar numa transação própria.
    """
    with suppress(_DesfazerSonda), eventos.transacao():
        peca.marcar()
        raise _DesfazerSonda
    if not peca.marca_desfeita():
        raise OrquestracaoInvalida(f"{nome} na mesma conexão dos RunEvents.")


def _conferir_disjuntor(
    disjuntor: Disjuntor, workspace_id: str, eventos: RegistroDeEventos
) -> None:
    """O disjuntor é do mesmo Workspace e grava na mesma conexão dos RunEvents."""
    if disjuntor.workspace_id != workspace_id:
        raise OrquestracaoInvalida(
            "O disjuntor é de outro Workspace que o da execução."
        )
    _conferir_conexao(disjuntor, "O disjuntor deve gravar", eventos)


def _conferir_posse(
    posse: ArmazenamentoPosse, workspace_id: str, eventos: RegistroDeEventos
) -> None:
    if posse.workspace_id != workspace_id:
        raise OrquestracaoInvalida("A posse é de outro Workspace que o da execução.")
    _conferir_conexao(posse, "A posse deve ser gravada", eventos)


class _ItemPreso(Exception):
    """O item que a retomada tem de rodar primeiro não pode rodar agora (fonte bloqueada)."""


class _PrazoVencido(Exception):
    """O vínculo foi recusado porque a reserva ou o lease venceu: desfazer o passo inteiro."""


def _gasto_gravado(item: Mapping[str, Any]) -> Dimensoes:
    """O gasto que o item concluído guardou no resultado (`_resumo`)."""
    try:
        gasto = item["resultado_parcial"]["gasto"]
        return Dimensoes(**{n: gasto[n] for n in DIMENSOES})
    except (KeyError, TypeError):
        raise RetomadaDivergente("Um item concluído não tem o gasto gravado.") from None


def _falha_gravada(item: Mapping[str, Any]) -> FalhaDaFonte | None:
    """A falha da fonte que o item concluído guardou no resultado (`_resumo`), se houve (#275)."""
    codigo = item["resultado_parcial"].get("falha")
    try:
        return None if codigo is None else FalhaDaFonte(codigo)
    except ValueError:
        raise RetomadaDivergente(
            "Um item concluído tem um código de falha desconhecido."
        ) from None


def _sha256_do_no(no: Node) -> str:
    """O mesmo hash de `raio_x.execucao.grafo.sha256_do_recurso`, que o pacote não importa."""
    return hashlib.sha256(f"{no.tipo}:{no.valor}".encode()).hexdigest()


def _resumo(resultado: Result, gasto: Dimensoes) -> dict[str, Any]:
    """O resultado gravado no WorkItem: contadores e código, nunca o recurso nem o conteúdo."""
    resumo: dict[str, Any] = {
        "arestas": len(resultado.arestas),
        "gasto": {n: getattr(gasto, n) for n in DIMENSOES},
    }
    if resultado.falha is not None:
        resumo["falha"] = resultado.falha.value
    return resumo


# ---------------------------------------------------------------------- orquestrador
class OrquestradorDuravel[I: ItemDaFila](Orquestrador):
    """O `Orquestrador` de uma InvestigationRun persistida, sobre a fila, o grafo e os eventos.

    `orcamento` é o `BudgetLedger` compartilhado cujo `dono` é a própria execução. `consumidor`
    identifica este processo na fila (único por processo). `posse` garante um orquestrador por
    execução: o segundo recebe `ExecucaoComOrquestrador` e não grava nada.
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
        posse: ArmazenamentoPosse,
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
        _conferir_posse(posse, self._ws, eventos)
        self._posse = posse
        self._validade_da_posse_s = calibracao.validade_da_posse_s
        self._geracao: int | None = None  # a da posse, enquanto `executar` roda
        self._retomada = False
        self._antes_do_passo: Roteamento
        self._lease_expirado = False  # a tentativa vinculada perdeu o lease
        self._sem_nome = False  # um nome deixou de resolver na retomada
        self._vinculos_vencidos = 0  # recusas seguidas do vínculo por prazo vencido
        self._politica = avaliador_de_politica
        self._devolvidos: set[str] = set()  # itens que este orquestrador já largou
        self._a_retomar: list[Chave] = []  # itens já gravados e ainda pendentes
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
        em qualquer outro estado nada é gravado. Com outro orquestrador ativo nela, ou com um item
        sob lease válido, levanta `ExecucaoComOrquestrador` sem gravar nada. Um erro no laço grava
        a falha e é levantado de novo.
        """
        self._assumir()
        try:
            return self._conduzir(sementes)
        finally:
            self._soltar()

    def _conduzir(self, sementes: Iterable[Node]) -> Retrato:
        try:
            with self._atomico():
                if self._estado() == "na_fila":
                    self._ciclo.iniciar(self._ws, self._run)
            try:
                retrato = super().executar(sementes)
            except PosseDoOrquestradorPerdida:
                raise  # quem assumiu grava a parada
            except Exception:
                self._registrar_parada(None)
                raise
        finally:
            self._encerrar_rodizio()
        self._registrar_parada(retrato.motivo)
        return retrato

    # ------------------------------------------------------------------ posse
    def _assumir(self) -> None:
        """Numa transação só: confere o estado, toma a posse e devolve os leases vencidos.

        Uma recusa desfaz tudo, então o segundo orquestrador não deixa nada gravado.
        """
        with self._eventos.transacao():
            if self._estado() not in _ESTADOS_DE_PARTIDA:
                raise OrquestracaoInvalida(
                    "A execução terminou ou está pausada; nada foi executado."
                )
            geracao = self._posse.assumir(self._run, self._validade_da_posse_s)
            if geracao is None or self._ha_lease_valido():
                raise ExecucaoComOrquestrador
            itens = self._execucoes.listar_work_items(self._ws, self._run)
        self._geracao = geracao
        self._retomada = geracao > 1 or bool(itens)

    def _ha_lease_valido(self) -> bool:
        """Devolve à fila os itens de lease vencido e diz se ainda resta item em execução."""
        for item in self._fila.liberar_vencidos(self._run):
            if item.estado == "falhou":
                self._eventos.registrar_termino_item(
                    self._ws, self._run, item.work_item_id
                )
        itens = self._execucoes.listar_work_items(self._ws, self._run)
        return any(
            i["estado"] == "em_execucao"
            # Só o que este largou e ainda é dele: vencido o lease, outro pode tê-lo tomado.
            and not (
                i["work_item_id"] in self._devolvidos and i["dono"] == self._consumidor
            )
            for i in itens
        )

    def _renovar_posse(self) -> None:
        """Estende o prazo; se outro orquestrador assumiu, levanta sem gravar."""
        if self._geracao is None:
            return
        if not self._posse.renovar(self._run, self._geracao, self._validade_da_posse_s):
            raise PosseDoOrquestradorPerdida

    def _soltar(self) -> None:
        if self._geracao is not None:
            self._posse.soltar(self._run, self._geracao)
            self._geracao = None

    def _encerrar_rodizio(self) -> None:
        """Sai do rodízio do orçamento, a menos que a execução já seja de outro orquestrador."""
        with suppress(PosseDoOrquestradorPerdida), self._atomico():
            self._orcamento.encerrar()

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

    # ------------------------------------------------------------------ retomada
    def _iniciar(self, sementes: Iterable[Node]) -> Iterable[Action]:
        """As pistas pendentes: as sementes mais o que o grafo persistido já alcançou."""
        sementes = tuple(sementes)
        novas = tuple(super()._iniciar(sementes))
        if not self._execucoes.listar_work_items(self._ws, self._run):
            # Sem histórico de itens, não há como distinguir um nome novo de um que
            # nunca resolveu. Se outra semente gerou trabalho, ele pode seguir.
            if novas or not (self._ha_falha_de_nome() and self._ja_foi_retomada()):
                return novas
        else:
            gravado = self._grafo.ler(self._run)
            try:
                pendentes = self._reconstruir(novas, gravado)
            except RetomadaDivergente:
                if not self._nome_deixou_de_resolver(gravado):
                    raise
            else:
                if not self._nome_deixou_de_resolver(gravado):
                    return pendentes
            if self._politica_nega_gravada(sementes, gravado):
                raise RetomadaDivergente(
                    "A política passou a negar uma Action gravada."
                )
        # Sem pendentes o laço para sem rodar nem gravar item, e a parada pausa a execução.
        self._sem_nome = True
        return []

    def _ha_falha_de_nome(self) -> bool:
        falha = MotivoNegacao.DNS_NAO_RESOLVEU.value
        return any(
            d.motivo is Motivo.POLITICA_NEGADA and d.detalhe == falha
            for d in self._roteador.instantaneo().descartes
        )

    def _ja_foi_retomada(self) -> bool:
        """Outro orquestrador já a conduziu, ou o `Ciclo` a retomou de uma pausa (#309)."""
        return self._retomada or any(
            e["evento"] == "execucao_retomada"
            for e in self._execucoes.listar_eventos(
                self._ws, "investigation_run", self._run
            )
        )

    def _politica_nega_gravada(
        self, sementes: tuple[Node, ...], gravado: GrafoLido
    ) -> bool:
        """Se a política nega, por outro motivo que não o nome, alguma Action gravada.

        A reconstrução para no primeiro recurso que o roteador não emite, e o que vinha depois dele
        não passa pela política; por isso cada Action gravada é conferida aqui, com a pista dela.
        """
        falha = MotivoNegacao.DNS_NAO_RESOLVEU.value
        for acao in (g.acao for g in gravado.acoes):
            manifesto = self._manifestos.get(acao.adaptador)
            pistas = [
                Clue(acao.recurso, a.escopo, a)
                for a in gravado.arestas
                if (a.para, a.escopo) == (acao.recurso, acao.escopo)
                and a.relacao in _RELACOES_DE_PISTA
            ]
            if acao.recurso in sementes and acao.escopo == ESCOPO_PADRAO:
                pistas.append(Clue(acao.recurso, acao.escopo))
            if manifesto is None or not pistas:
                continue
            decisoes = (self._politica.avaliar(acao, manifesto, p) for p in pistas)
            if all(not d.aprovada and d.motivo != falha for d in decisoes):
                return True
        return False

    def _nome_deixou_de_resolver(self, gravado: GrafoLido) -> bool:
        """Se o roteador negou por `dns_nao_resolveu` algo que antes não era negado assim.

        Vale para o recurso de uma Action gravada (ela já foi aprovada) e para o que o grafo não
        registrou como negado por esse motivo. Um nome que já não resolvia continua descartado.
        """
        falha = MotivoNegacao.DNS_NAO_RESOLVEU.value
        gravadas = {g.acao.recurso for g in gravado.acoes}
        conhecidas = {
            (d.recurso_tipo, d.recurso_sha256)
            for d in gravado.descartes
            if d.decisao == "negada" and d.codigo == falha
        }
        return any(
            d.motivo is Motivo.POLITICA_NEGADA
            and d.detalhe == falha
            and (
                d.recurso in gravadas
                or (d.recurso.tipo, _sha256_do_no(d.recurso)) not in conhecidas
            )
            for d in self._roteador.instantaneo().descartes
        )

    def _reconstruir(self, novas: Iterable[Action], gravado: GrafoLido) -> list[Action]:
        """Refaz o roteador com os itens já gravados, na ordem em que rodaram, sem chamar adaptador."""
        por_item = {g.work_item_id: g.acao for g in gravado.acoes}
        fontes = {g.acao.chave: g.acao.adaptador for g in gravado.acoes}
        self._vinculadas.update(fontes)
        pendentes: dict[Chave, Action] = {}

        def acrescentar(acoes: Iterable[Action]) -> None:
            for acao in acoes:
                pendentes[acao.chave] = self._no_adaptador_gravado(acao, fontes)

        acrescentar(novas)
        for item in self._execucoes.listar_work_items(self._ws, self._run):
            gravada = por_item.get(item["work_item_id"])
            if gravada is None:
                continue
            acao = pendentes.get(gravada.chave)
            if acao is None:
                raise RetomadaDivergente(
                    "Uma Action gravada já não é emitida pelo roteador."
                )
            if item["estado"] == "pendente":
                self._a_retomar.append(acao.chave)
                continue
            del pendentes[acao.chave]
            if item["estado"] == "falhou":
                self._abandonadas.append(acao)
            else:
                acrescentar(self._repor(acao, item, gravado.arestas))
        return list(pendentes.values())

    def _no_adaptador_gravado(
        self, acao: Action, fontes: Mapping[Chave, str]
    ) -> Action:
        """A Action gravada no grafo mantém o adaptador com que foi gravada."""
        nome = fontes.get(acao.chave, acao.adaptador)
        if nome == acao.adaptador:
            return acao
        nova = self._roteador.substituir(
            acao, indisponiveis=set(self._manifestos) - {nome}
        )
        if nova is None:
            raise RetomadaDivergente(
                "O adaptador gravado de uma Action já não pode ser usado."
            )
        return nova

    def _repor(
        self, acao: Action, item: Mapping[str, Any], arestas: tuple[Edge, ...]
    ) -> tuple[Action, ...]:
        """Recoloca um item concluído no roteador e no retrato, sem rodar nem cobrar."""
        gasto, falha = _gasto_gravado(item), _falha_gravada(item)
        (pontuacao,) = self._agendador.ordenar(
            [acao],
            manifestos=self._manifestos,
            lacunas=self._lacunas(),
            usos=self._usos,
        )
        fonte = self._manifestos[acao.adaptador].politica
        proprias = tuple(
            a
            for a in arestas
            if (a.origem.adaptador, a.origem.fonte, a.origem.recurso)
            == (acao.adaptador, fonte, acao.recurso)
        )
        if falha is not None:  # o que há no grafo veio de outra Action sobre o recurso.
            proprias = ()
        novas = self._roteador.receber(Result(acao, proprias, falha))
        self._passos.append(Passo(acao, pontuacao, gasto, falha))
        self._usos[acao.adaptador] += 1
        return novas

    # ------------------------------------------------------------------ disjuntor
    @contextmanager
    def _atomico(self) -> Iterator[None]:
        """Transação dos eventos que só grava se a posse ainda é deste orquestrador."""
        with self._eventos.transacao():
            self._renovar_posse()
            yield

    def _anunciar(self, evento: str, carga: Mapping[str, str]) -> None:
        self._eventos.registrar(self._ws, self._run, evento, carga)

    # ------------------------------------------------------------------ admissão
    def _reservar_a_melhor(
        self,
    ) -> tuple[Pontuacao, Reserva] | Literal[MotivoDeParada.CANCELADA] | None:
        """A reserva da parte 1, esperando a vez no rodízio; o cancelamento é conferido a cada volta."""
        while True:
            self._renovar_posse()
            try:
                return super()._reservar_a_melhor()
            except AguardandoVez:
                if self._fora_de_rodando():
                    return MotivoDeParada.CANCELADA
                self._esperar()

    def _admitir_uma(self, situacao: Situacao) -> MotivoDeParada | None:
        consultas, vencidos = len(self._planejamento), self._vinculos_vencidos
        try:
            motivo = super()._admitir_uma(situacao)
        except _ItemPreso:
            # Nada mais pode rodar antes do item gravado: a fila entrega o mais antigo primeiro.
            return self._parada.avaliar(replace(situacao, pendentes=0))
        if self._lease_expirado:
            return self._parada.avaliar(replace(situacao, pendentes=0))
        if self._vinculos_vencidos > vencidos:
            del self._planejamento[consultas:]  # o passo foi desfeito
            if self._vinculos_vencidos >= TENTATIVAS_DO_VINCULO:
                return self._parada.avaliar(replace(situacao, pendentes=0))
        return motivo

    def _escolher_e_reservar(
        self,
    ) -> tuple[Pontuacao, Reserva] | Literal[MotivoDeParada.CANCELADA] | None:
        """Com item gravado e pendente, só ele pode ser escolhido."""
        if not self._a_retomar:
            return super()._escolher_e_reservar()
        presas = [a for a in self._pendentes if a.chave == self._a_retomar[0]]
        if not presas:
            raise _ItemPreso
        todas, self._pendentes = self._pendentes, presas
        try:
            return super()._escolher_e_reservar()
        finally:
            self._pendentes = todas

    def _executar(self, pontuacao: Pontuacao, reserva: Reserva) -> None:
        acao = pontuacao.acao
        passagem, self._passagem = self._passagem, None
        try:
            item = self._tomar(acao, reserva)
        except _PrazoVencido:
            self._vinculos_vencidos += 1
            item = None
        except Exception:
            self._liberar(reserva)
            self._devolver_passagem(passagem)
            raise
        if item is None:  # fora de `rodando` ou prazo vencido: a Action não começa
            self._liberar(reserva)
            self._devolver_passagem(passagem)
            self._pendentes.append(acao)
            return
        self._vinculos_vencidos = 0
        if self._a_retomar[:1] == [acao.chave]:
            del self._a_retomar[0]
        self._rodar(pontuacao, reserva, item, passagem)

    def _tomar(self, acao: Action, reserva: Reserva) -> I | None:
        """Grava a Action como WorkItem, toma o lease dele e vincula a reserva a esse lease.

        Tudo numa transação que começa conferindo a posse: quem a perdeu não toma nem grava, e
        outro processo só assume antes ou depois do passo inteiro (#288). `_PrazoVencido` sai daqui
        com o passo inteiro desfeito (#309).
        """
        ja_vinculada = acao.chave in self._vinculadas
        try:
            with self._atomico():
                if self._fora_de_rodando():
                    return None
                self._antes_do_passo = self._roteador.instantaneo()
                gravacao = self._grafo.gravar(
                    self._run, replace(self._antes_do_passo, acoes=(acao,))
                )
                self._vinculadas.add(acao.chave)
                if len(gravacao.itens) != 1 or gravacao.itens[0].estado != "pendente":
                    raise OrquestracaoInvalida(
                        "O item da Action escolhida já foi trabalhado; nada foi executado."
                    )
                item = self._fila.tomar(
                    self._consumidor,
                    duracao_lease_s=self._lease_s,
                    investigation_run_id=self._run,
                )
                if item is None:
                    if self._fora_de_rodando():  # o item fica gravado, sem tomar
                        return None
                    raise OrquestracaoInvalida(
                        "O item da Action escolhida não pôde ser tomado."
                    )
                recusa = self._vincular(reserva, item, gravacao.itens[0].work_item_id)
        except _PrazoVencido:
            if not ja_vinculada:
                self._vinculadas.discard(acao.chave)
            raise
        if recusa is not None:  # fora da transação: o item devolvido fica gravado
            raise recusa
        return item

    def _vincular(
        self, reserva: Reserva, item: I, esperado: str
    ) -> OrquestracaoInvalida | None:
        """Vincula a reserva ao lease; na recusa, devolve o item à fila e devolve o erro."""
        if item.work_item_id != esperado:
            self._falhar_item(item)
            return OrquestracaoInvalida(
                "A fila entregou outro item da execução; nada foi executado."
            )
        try:
            self._orcamento.vincular(
                reserva,
                work_item_id=item.work_item_id,
                dono_do_lease=self._consumidor,
                tentativa=item.tentativas,
            )
        except ReservaInvalida as erro:
            if self._prazo_vencido(reserva, item):
                raise _PrazoVencido from None
            self._falhar_item(item)
            return erro
        return None

    def _prazo_vencido(self, reserva: Reserva, item: I) -> bool:
        """Se a recusa do vínculo veio do lease ou da reserva vencidos.

        Liberar a reserva que ainda vale não muda o resultado: a recusa por outro motivo a libera.
        """
        if any(
            vencido.work_item_id == item.work_item_id
            for vencido in self._fila.liberar_vencidos(self._run)
        ):
            return True
        try:
            self._orcamento.liberar(reserva)
        except ReservaInvalida:
            return True
        return False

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
            with self._atomico():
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
            with self._atomico():
                item = self._fila.renovar(item, duracao_lease_s=self._lease_s)
            try:
                novas = self._roteador.receber(resultado)
            except ResultadoInvalido:
                fonte_falhou = True
                raise
            with self._atomico():
                self._concluir(item, reserva, gasto, resultado)
                self._contar_resposta(passagem, acao, resultado)
        except PosseDoOrquestradorPerdida:
            raise  # o sucessor já recuperou o item
        except Exception as erro:
            if isinstance(
                erro, (LeaseInvalido, ReservaInvalida)
            ) and self._venceu_apos_vinculo(item):
                self._liberar(reserva)
                self._devolver_passagem(passagem)
                self._pendentes.append(acao)
                self._lease_expirado = True
                return
            self._falhar_item(item)
            self._liberar(reserva)
            if fonte_falhou:
                self._fonte_falhou(passagem, acao)
            else:
                self._devolver_passagem(passagem)
            raise
        self._passos.append(Passo(acao, pontuacao, gasto, resultado.falha))
        self._usos[acao.adaptador] += 1
        self._pendentes.extend(novas)

    def _venceu_apos_vinculo(self, item: I) -> bool:
        """Confirma a perda desta tentativa, sem confundir outra recusa com suspensão."""
        with self._atomico():
            if self._ha_lease_valido():
                return False
            return any(
                i["work_item_id"] == item.work_item_id
                and i["tentativas"] == item.tentativas
                and i["estado"] in {"pendente", "falhou"}
                for i in self._execucoes.listar_work_items(self._ws, self._run)
            )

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
        # Devolvido, ou o lease já não era deste: nos dois casos ele não roda mais aqui.
        self._devolvidos.add(item.work_item_id)

    def _liberar(self, reserva: Reserva) -> None:
        """Libera a reserva; a que já não vale (lease perdido, item falhado) não precisa de mais nada."""
        with suppress(ReservaInvalida):
            self._orcamento.liberar(reserva)

    # ------------------------------------------------------------------ parada
    def _retrato(self, motivo: MotivoDeParada) -> Retrato:
        retrato = super()._retrato(motivo)
        if not self._lease_expirado:
            return retrato
        # O roteador pode já ter recebido o resultado quando a conclusão foi desfeita.
        anterior = self._antes_do_passo
        sabidos = self._conhecidos(anterior)
        return replace(
            retrato,
            roteamento=anterior,
            descartes=anterior.descartes,
            campos_conhecidos=tuple(sorted(sabidos)),
            lacunas=self._analisador.analisar(self._objetivo, sabidos),
        )

    def _registrar_parada(self, motivo: MotivoDeParada | None) -> None:
        """A última transição e o `orquestracao_parada` na mesma transação. `None` é parada por erro.

        Com um item ainda sob lease válido, nenhum estado final é gravado.
        """
        with self._atomico():
            if self._ha_lease_valido():
                if motivo is None:
                    return
                raise OrquestracaoInvalida(
                    "Há um item sob lease válido; a parada não foi registrada."
                )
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
        espera = self._codigo_de_espera(motivo)
        if espera is not None:
            # Concluir encerraria a execução sem tentar de novo o que ficou por fazer.
            self._ciclo.pedir_pausa(self._ws, self._run)
            self._ciclo.fechar_pedido(self._ws, self._run)
            return espera, "pausada"
        self._ciclo.concluir(self._ws, self._run)
        return codigo_da_parada(motivo), "concluida"

    def _codigo_de_espera(self, motivo: MotivoDeParada) -> CodigoDeParada | None:
        """O código da parada em que o próprio orquestrador pausa, ou `None`."""
        if self._lease_expirado:
            return CodigoDeParada.LEASE_EXPIRADO
        if self._sem_nome:
            return CodigoDeParada.NOME_NAO_RESOLVIDO
        if self._vinculos_vencidos >= TENTATIVAS_DO_VINCULO:
            return CodigoDeParada.RESERVA_EXPIRADA
        if (
            motivo is MotivoDeParada.PISTAS_ESGOTADAS
            and self._retomada
            and self._adiadas
        ):
            return CodigoDeParada.FONTE_INDISPONIVEL
        return None
