"""tarefas_duraveis.py — As tarefas da web sobre as execuções duráveis (#148, parte 4 da #34).

Uma tarefa da web é uma InvestigationRun avulsa com WorkItems (ADR 0010; contrato em
`docs/engenharia/execucao-tarefas.md`). A consulta avulsa e o lote criam a mesma forma de execução:

- `preparar`: um item por execução; guarda o tipo (`recurso`: `lote` ou `consulta`) e a referência
  (`escopo`: o `lote_id` ou o id da consulta) e, ao concluir, o portfólio ativo e a rodada;
- `coletar`: um item por linha da planilha (`recurso`: a URL; `escopo`: `<n>:<id da linha>`);
- `verificar`: um item por linha, depois de todas as coletas.

O progresso legado (`feitos`, `total`) sai da contagem desses itens: `total` é duas vezes as linhas.
O banco guarda só o que o contrato permite: nenhum texto de falha, só um código do vocabulário
fechado (`MOTIVOS_DE_FALHA`). O texto da exceção fica na memória do processo, como era.

Quem executa é uma thread só (uma tarefa pesada por vez, um navegador). Entre dois itens ela
chama `fechar_pedido`: pausar e cancelar são cooperativos e nenhuma ação nova começa depois do
pedido. Nada aqui agenda trabalho recorrente: a subida recupera as execuções uma vez
(`na_subida`) e o executor só roda o que um pedido do usuário, ou essa recuperação, pôs na fila.
A única thread extra é a do lease, que existe só enquanto um item roda e renova o lease dele.
"""

import copy
import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, Protocol

from raio_x.erros import (
    ErroSift,
    EstadoAnteriorDivergente,
    ExecucaoInvalida,
    LeaseInvalido,
    ReferenciaInexistente,
    TransicaoInvalida,
)
from raio_x.execucao.ciclo import ArmazenamentoCiclo, Ciclo
from raio_x.execucao.eventos import agora_utc
from raio_x.execucao.fila import ArmazenamentoFila, Fila
from raio_x.lotes import HistoricoLotes, LoteNaoAtivavel
from raio_x.observabilidade import rodada_medida
from raio_x.pipeline import _gravar, salvar_coleta
from raio_x.web.processamento import (
    ConfigVerificacao,
    EtapaIA,
    Registro,
    avaliar_itens,
    configurar_verificacao,
    preparar_processamento,
    verificar_linha,
)
from raio_x.web.tarefas_erros import AcaoRecusada, LoteEmAndamento, TarefaNaoEncontrada

_LOG = logging.getLogger("sift.tarefas")

ACAO_PREPARAR = "preparar"
ACAO_COLETAR = "coletar"
ACAO_VERIFICAR = "verificar"
TIPO_LOTE = "lote"
TIPO_CONSULTA = "consulta"
# Uma tentativa a mais por item (a fila conta cada tomada, e um lease que vence gasta uma).
LIMITE_TENTATIVAS_ITEM = 2
# A tarefa ainda tem o que fazer, ou está parada à espera de um pedido: nenhum desses é terminal.
ESTADOS_EM_ABERTO = ("na_fila", "rodando", "pausando", "pausada", "cancelando")
ESTADOS_DE_RETOMADA = ("na_fila", "rodando", "pausando", "cancelando")
ESTADOS_TERMINAIS = ("cancelada", "concluida", "falhou")
# Pedidos cooperativos que o executor ainda fecha entre dois itens.
_PEDIDOS_ABERTOS = ("pausando", "cancelando")
PAGINA_LISTAGEM = 500
PASSO_DE_ESPERA_S = 1.0
MENSAGEM_LOTE_EM_ANDAMENTO = "Já existe um processamento da planilha em andamento"
MENSAGEM_NAO_ENCONTRADA = "Tarefa não encontrada"
MENSAGEM_SEM_EXECUCAO = "Pausar, cancelar e retomar exigem a execução durável, que não está ligada neste servidor."
_ETAPA_DO_ESTADO = {
    "na_fila": "Na fila",
    "rodando": "Em execução",
    "pausando": "Pausando",
    "pausada": "Pausada",
    "cancelando": "Cancelando",
    "cancelada": "Cancelada",
    "concluida": "Concluída",
    "falhou": "Falhou",
}
# O cliente de hoje (`web/src/api.ts`, tipo `Tarefa`) só conhece quatro estados. As rotas de sempre
# mostram o estado durável traduzido para eles; o estado completo vai em `estado_execucao`.
_ESTADO_LEGADO = {
    "na_fila": "na_fila",
    "rodando": "rodando",
    "pausando": "rodando",  # ainda termina o item em curso
    "cancelando": "rodando",
    "pausada": "na_fila",  # parada, à espera de `retomar`: não é terminal, o cliente segue consultando
    "cancelada": "falhou",  # o histórico do lote já a registra como falha ("Tarefa cancelada")
    "concluida": "concluida",
    "falhou": "falhou",
}
ERRO_DA_CANCELADA = "Tarefa cancelada"
_ETAPA_AO_VIVO = frozenset({"rodando", "pausando", "cancelando", "falhou"})
_PEDIDOS = {
    "pausar": "pedir_pausa",
    "cancelar": "pedir_cancelamento",
    "retomar": "retomar",
}


class PortaTarefas(ArmazenamentoCiclo, ArmazenamentoFila, Protocol):
    """O que as tarefas usam do armazenamento: o ciclo, a fila e três leituras (parte 4)."""

    def listar_execucoes(
        self,
        workspace_id: str,
        *,
        tipo_origem: str | None = None,
        limite: int = ...,
        antes_de: tuple[str, str] | None = None,
    ) -> list[dict[str, Any]]: ...

    def contar_work_items(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[dict[str, Any]]: ...

    def listar_work_items_por_acao(
        self, workspace_id: str, investigation_run_id: str, acao: str
    ) -> list[dict[str, Any]]: ...


@dataclass(frozen=True, slots=True)
class ExecucaoDuravel:
    """A ligação das tarefas ao armazenamento, montada na raiz de composição (`cli`).

    `abrir` entrega uma conexão nova a cada uso e a fecha ao sair: a conexão do SQLite não passa
    de uma thread para outra. `relogio`, `lease_s`, `pulso_s` e `esperar` existem para o teste
    controlar o tempo; o servidor usa os padrões.
    """

    workspace_id: str
    abrir: Callable[[], AbstractContextManager[PortaTarefas]]
    relogio: Callable[[], datetime] = agora_utc
    lease_s: float = 60.0
    pulso_s: float = 20.0
    esperar: Callable[[float], None] = time.sleep


@dataclass(frozen=True, slots=True)
class RelatorioSubida:
    """O que a subida fez: as execuções de web que recuperou ou encontrou e pôs para correr."""

    recuperadas: tuple[str, ...] = ()
    retomadas: tuple[str, ...] = ()
    lotes_reconciliados: tuple[str, ...] = ()


def _novo_id() -> str:
    return uuid.uuid4().hex[:10]


def _segundos(instante: str | None) -> str | None:
    """O instante com precisão de segundos, como as tarefas sempre o mostraram."""
    if instante is None:
        return None
    return datetime.fromisoformat(instante).isoformat(timespec="seconds")


def _escopo_da_linha(escopo: str) -> tuple[int, str]:
    numero, _, id_ = escopo.partition(":")
    return int(numero), id_


def _por_estado(
    contagens: list[dict[str, Any]], *, com_preparo: bool
) -> dict[str, int]:
    """Quantos itens há em cada estado. O preparo não é trabalho do usuário: o progresso o deixa de fora."""
    soma: dict[str, int] = {}
    for c in contagens:
        if com_preparo or c["acao"] != ACAO_PREPARAR:
            soma[c["estado"]] = soma.get(c["estado"], 0) + c["quantidade"]
    return soma


class _Pulso:
    """Renova o lease do item enquanto ele é processado. Uma thread por item em andamento."""

    def __init__(self, dono: "TarefasDuraveis", item: Any) -> None:
        self._dono = dono
        self._item = item
        self._parar = threading.Event()
        self._thread = threading.Thread(
            target=self._bater, name="raio-x-lease", daemon=True
        )
        self.perdido = False

    def __enter__(self) -> "_Pulso":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._parar.set()
        self._thread.join()

    def _bater(self) -> None:
        while not self._parar.wait(self._dono.execucao.pulso_s):
            try:
                self._dono.renovar(self._item)
            except LeaseInvalido:
                self.perdido = True
                return
            except Exception:  # noqa: BLE001 — a renovação falha de novo no próximo pulso; o item segue.
                _LOG.exception("lease_nao_renovado")


@dataclass(slots=True)
class _Plano:
    """Tipo e referência de uma tarefa, lidos do item `preparar`."""

    tipo: str
    ref: str


class _Passada:
    """Uma passada do executor sobre uma execução: uma conexão, os itens um a um, até parar.

    Para quando a execução deixa de estar `rodando` (pausa, cancelamento, fim ou falha). Os
    resultados dos itens ficam no banco; o que a passada guarda em memória (guardrails, coletas,
    configuração da IA) é só cache dela e se refaz na passada seguinte.
    """

    def __init__(
        self, dono: "TarefasDuraveis", porta: PortaTarefas, run_id: str, plano: _Plano
    ) -> None:
        relogio = dono.execucao.relogio
        self.dono = dono
        self.porta = porta
        self.run_id = run_id
        self.plano = plano
        self.ciclo = Ciclo(porta, agora=relogio)
        self.fila = Fila(porta, dono.ws, relogio=relogio)
        self.pasta = dono.pasta_de(plano)
        self.rodada: Registro | None = None
        self.produtos: list[dict[str, str]] = []
        self._medida = ExitStack()
        self._medida_aberta = False
        self._navegador = ExitStack()
        self._buscar: Callable[[str], Registro] | None = None
        self._avaliados: dict[str, Registro] | None = None
        self._coletas: dict[str, Registro] | None = None
        self._config: ConfigVerificacao | None = None
        self._coleta_salva = False

    # ------------------------------------------------------------------ passada
    def executar(self) -> None:
        if not self._iniciar():
            return
        self._carregar_preparo()
        with self._medida, self._navegador:
            self._laco()

    def _iniciar(self) -> bool:
        """Põe a execução em `rodando`, ou fecha o pedido que ela já tinha. Falso se não há o que fazer."""
        ws = self.dono.ws
        # Antes de fechar um pedido ou iniciar: nenhum item da execução pode ter lease vivo de outro dono.
        self._aguardar_leases()
        estado = self._fechar_pedido()
        if estado == "na_fila":
            try:
                estado = self.ciclo.iniciar(ws, self.run_id).estado
            except (TransicaoInvalida, EstadoAnteriorDivergente):
                return False  # um pedido de pausa ou cancelamento chegou antes
        if estado == "rodando":
            self.dono.ao_iniciar(self.plano)
        return estado == "rodando"

    def _fechar_pedido(self) -> str:
        """Fecha o pedido pendente, mas só sem item de outro dono com lease vivo (L-092).

        Se um item de outro dono ainda está em curso, o pedido segue aberto e a passada espera um
        passo: quem termina o item (ou o vencimento do lease) é que deixa fechar. Um cancelamento
        fechado grava o histórico antes de ficar visível.
        """
        while True:
            with self.dono.fechamento():
                estado = self._tentar_fechar_pedido()
                if estado == "cancelada":
                    self.dono.ao_cancelar(self.plano)
            if estado is not None:
                return estado
            self.dono.execucao.esperar(PASSO_DE_ESPERA_S)

    def _tentar_fechar_pedido(self) -> str | None:
        """O estado depois do fechamento, ou `None` se um item de outro dono ainda tem lease vivo.

        A conferência dos leases e o fechamento ficam na mesma transação de escrita: com dois
        executores, nenhum fecha o pedido entre a tomada do item do outro e o término dele.
        """
        with self.ciclo.eventos.transacao():
            atual = self.porta.obter_execucao(self.dono.ws, self.run_id)
            if atual is not None and atual["estado"] in _PEDIDOS_ABERTOS:
                self.fila.liberar_vencidos(self.run_id)
                if self._contagens().get("em_execucao"):
                    return None
            return self.ciclo.fechar_pedido(self.dono.ws, self.run_id).estado

    def _aguardar_leases(self) -> None:
        """Uma execução já `rodando` (adotada na subida) só segue quando nenhum item dela tem lease vivo."""
        while True:
            self.fila.liberar_vencidos(self.run_id)
            if not self._contagens().get("em_execucao"):
                return
            self.dono.execucao.esperar(PASSO_DE_ESPERA_S)

    def _carregar_preparo(self) -> None:
        itens = self.porta.listar_work_items_por_acao(
            self.dono.ws, self.run_id, ACAO_PREPARAR
        )
        if itens and itens[0]["estado"] == "concluido":
            resultado = itens[0]["resultado_parcial"]
            self.rodada, self.produtos = resultado["rodada"], resultado["produtos"]

    def _contagens(self) -> dict[str, int]:
        return _por_estado(
            self.porta.contar_work_items(self.dono.ws, self.run_id), com_preparo=True
        )

    # ------------------------------------------------------------------ laço
    def _laco(self) -> None:
        while True:
            if self._fechar_pedido() != "rodando":
                return
            item = self._tomar()
            if item is None:
                if self._sem_itens():
                    return
            elif not self._processar(item):
                return

    def _tomar(self) -> Any | None:
        """Toma o próximo item, só se ninguém mais tem item da execução em curso (L-092).

        A conferência e a tomada ficam na mesma transação de escrita: com dois executores sobre a
        mesma execução (dois apps no mesmo banco), um só tem item em execução por vez, em toda
        tomada e não só na entrada da passada. Os leases vencidos se soltam antes de contar.
        """
        with self.ciclo.eventos.transacao():
            if not self.ciclo.pode_tomar_item(self.dono.ws, self.run_id):
                return None
            self.fila.liberar_vencidos(self.run_id)
            if self._contagens().get("em_execucao"):
                return None  # item de outro dono com lease vivo: `_sem_itens` espera um passo
            return self.fila.tomar(
                self.dono.consumidor,
                duracao_lease_s=self.dono.execucao.lease_s,
                investigation_run_id=self.run_id,
            )

    def _sem_itens(self) -> bool:
        """Sem item para tomar: conclui, falha, ou espera. Verdadeiro quando a passada acabou."""
        contagens = self._contagens()
        if contagens.get("falhou"):
            return self._falhar("limite_de_tentativas")
        if contagens.get("pendente") or contagens.get("em_execucao"):
            self.dono.execucao.esperar(
                PASSO_DE_ESPERA_S
            )  # lease de outro dono, ou um pedido a fechar
            return False
        return self._concluir()

    # ------------------------------------------------------------------ itens
    def _processar(self, item: Any) -> bool:
        """Roda um item e grava o término dele. Falso quando a execução falhou e a passada acaba."""
        manipuladores = {
            ACAO_PREPARAR: self._preparar,
            ACAO_COLETAR: self._coletar,
            ACAO_VERIFICAR: self._verificar,
        }
        try:
            manipulador = manipuladores[item.acao]
            with self.dono.pulso(item):
                resultado = manipulador(item)
            self._terminar_item(item, resultado)
        except LeaseInvalido:
            _LOG.warning("item_sem_posse", extra={"tarefa_id": self.run_id})
            return True  # o lease venceu: o item volta à fila e o laço o toma de novo
        except Exception as erro:  # noqa: BLE001 — fronteira do item: a fila decide a nova tentativa.
            return self._item_falhou(item, erro)
        return True

    def _terminar_item(self, item: Any, resultado: Any) -> None:
        with self.ciclo.eventos.transacao():
            self.fila.concluir(item, resultado=resultado)
            self.ciclo.eventos.registrar_termino_item(
                self.dono.ws, self.run_id, item.work_item_id
            )

    def _item_falhou(self, item: Any, erro: Exception) -> bool:
        self.dono.registrar_erro(self.run_id, erro)
        _LOG.exception("tarefa_falhou", extra={"tarefa_id": self.run_id})
        try:
            with self.ciclo.eventos.transacao():
                novo = self.fila.falhar(item)
                if novo.estado == "falhou":
                    self.ciclo.eventos.registrar_termino_item(
                        self.dono.ws, self.run_id, item.work_item_id
                    )
        except LeaseInvalido:
            return True
        if novo.estado != "falhou":
            return True  # sobra tentativa: o laço toma o item de novo
        return not self._falhar("limite_de_tentativas")

    def _preparar(self, item: Any) -> Registro:
        self.produtos, self.rodada = preparar_processamento(
            self.dono.saida, self.pasta, self.dono.verificar_fn
        )
        return {"rodada": self.rodada, "produtos": self.produtos}

    def _entrar_na_rodada(self) -> Registro:
        if self.rodada is None:
            raise ExecucaoInvalida("A tarefa não tem a rodada do preparo.")
        if not self._medida_aberta:
            self._medida.enter_context(
                rodada_medida(self.pasta, self.rodada["rodada_id"])
            )
            self._medida_aberta = True
        return self.rodada

    def _avaliar(self) -> dict[str, Registro]:
        """Guardrails G1–G6 sobre todas as linhas, uma vez por passada: a duplicata exige o conjunto."""
        if self._avaliados is None:
            self.dono.etapa(self.run_id, "Guardrails de URL (G1–G6)")
            itens = self.porta.listar_work_items_por_acao(
                self.dono.ws, self.run_id, ACAO_COLETAR
            )
            linhas = [
                {"id": _escopo_da_linha(i["escopo"])[1], "url_bruta": i["recurso"]}
                for i in itens
            ]
            avaliados = avaliar_itens(linhas)
            self._avaliados = {
                i["escopo"]: a for i, a in zip(itens, avaliados, strict=True)
            }
        return self._avaliados

    def _coletar(self, item: Any) -> Registro:
        from raio_x.coleta import coletar_linha

        rodada = self._entrar_na_rodada()
        aval = self._avaliar()[item.escopo]
        if self._buscar is None:
            self._buscar = self._navegador.enter_context(self.dono.fabrica_buscador())
        self.dono.etapa(self.run_id, f"Coletando {aval['url_bruta']}")
        registro = {**coletar_linha(aval, self._buscar), "rodada": rodada}
        salvar_coleta(
            [registro], self.pasta
        )  # o markdown vai para md/, o item guarda o resto
        return registro

    def _resultados(self, acao: str) -> dict[str, Registro]:
        itens = self.porta.listar_work_items_por_acao(self.dono.ws, self.run_id, acao)
        return {i["escopo"]: i["resultado_parcial"] for i in itens}

    def _fechar_coleta(self) -> dict[str, Registro]:
        """Fim da coleta: fecha o navegador e grava, como antes, o `resultado.json` só com a coleta."""
        self._navegador.close()
        if self._coletas is None:
            self._coletas = self._resultados(ACAO_COLETAR)
        if not self._coleta_salva:
            _gravar(self.pasta / "resultado.json", list(self._coletas.values()))
            self._coleta_salva = True
        return self._coletas

    def _verificar(self, item: Any) -> Registro:
        self._entrar_na_rodada()
        coleta = self._fechar_coleta()[item.escopo]
        if self._config is None:
            self._config = configurar_verificacao(
                self.dono.saida,
                self.dono.host,
                self.dono.verificar_fn,
                self.dono.analisar_fn,
            )
        self.dono.etapa(self.run_id, f"Verificando evidência {item.recurso}")
        analisando = partial(
            self.dono.etapa,
            self.run_id,
            f"Analisando potencial, segmento, porte e fit {item.recurso}",
        )
        return verificar_linha(
            self._config, copy.deepcopy(coleta), self.pasta, self.produtos, analisando
        )

    # ------------------------------------------------------------------ fim da execução
    def _concluir(self) -> bool:
        """Todos os itens terminaram: grava o resultado e conclui. Falso se um pedido chegou antes."""
        resultados = list(self._resultados(ACAO_VERIFICAR).values())
        _gravar(self.pasta / "resultado.json", resultados)
        with self.dono.fechamento():
            if not self.ciclo.pode_tomar_item(self.dono.ws, self.run_id):
                return False  # pausa ou cancelamento pedidos: o laço os fecha
            # O histórico grava o lote `concluido` e o ponteiro ativo antes da transição, como no
            # legado: se a gravação falha, a tarefa falha com o erro dela. Se a transição falha ou
            # perde para um pedido de outro app, a conclusão e o ponteiro são desfeitos.
            anterior = self.dono.ao_concluir(self.plano)
            try:
                self.ciclo.concluir(self.dono.ws, self.run_id)
            except (TransicaoInvalida, EstadoAnteriorDivergente):
                return self._perdeu_a_transicao(anterior)
            except BaseException:
                self.dono.ao_desfazer_conclusao(self.plano, anterior)
                raise
        return True

    def _perdeu_a_transicao(self, anterior: str | None) -> bool:
        """A transição `concluida` não saiu: vê por quê, no banco, antes de mexer no histórico.

        Se a execução já está `concluida`, outra instância venceu a mesma conclusão: o lote segue
        `concluido` e o ponteiro fica onde está, inclusive sobre uma ativação manual feita no meio da
        corrida (só se refaz o lote se alguém o desfez) e a passada acaba.
        Em qualquer outro estado (cancelando, cancelada, pausada, falhou) o pedido ganhou a corrida:
        a conclusão e o ponteiro são desfeitos e o laço fecha o pedido.
        """
        linha = self.porta.obter_execucao(self.dono.ws, self.run_id)
        if linha is not None and linha["estado"] == "concluida":
            self.dono.ao_garantir_conclusao(self.plano)
            return True
        self.dono.ao_desfazer_conclusao(self.plano, anterior)
        return False

    def _falhar(self, motivo: str) -> bool:
        """Falha a execução com um código do vocabulário. Falso se um pedido chegou antes."""
        with self.dono.fechamento():
            try:
                self.ciclo.falhar(self.dono.ws, self.run_id, motivo)
            except (TransicaoInvalida, EstadoAnteriorDivergente):
                return False
            self.dono.ao_falhar(self.run_id, self.plano)
        return True


class TarefasDuraveis:
    """As tarefas da web de um Workspace, sobre a fila durável. Veja o módulo."""

    def __init__(
        self,
        *,
        saida: Path,
        host: str,
        execucao: ExecucaoDuravel,
        fabrica_buscador: Callable[
            [], AbstractContextManager[Callable[[str], Registro]]
        ],
        verificar_fn: EtapaIA | None,
        analisar_fn: EtapaIA | None,
        submeter: Callable[[Callable[[], None]], None],
    ) -> None:
        self.saida = saida
        self.host = host
        self.execucao = execucao
        self.ws = execucao.workspace_id
        self.fabrica_buscador = fabrica_buscador
        self.verificar_fn = verificar_fn
        self.analisar_fn = analisar_fn
        self._submeter = submeter
        self.consumidor = f"web-{uuid.uuid4().hex}"
        self._trava = threading.RLock()
        # Estado terminal e histórico do lote mudam juntos: quem lê a tarefa nunca vê o
        # estado novo com o histórico antigo (o legado gravava o histórico antes).
        self._fechamento = threading.RLock()
        self._etapas: dict[str, str] = {}
        self._erros: dict[str, str] = {}
        self._subida: RelatorioSubida | None = None

    # ------------------------------------------------------------------ ligação
    @contextmanager
    def _abrir(self) -> Iterator[PortaTarefas]:
        with self.execucao.abrir() as porta:
            yield porta

    def _ciclo(self, porta: PortaTarefas) -> Ciclo:
        return Ciclo(porta, agora=self.execucao.relogio)

    def pasta_de(self, plano: _Plano) -> Path:
        if plano.tipo == TIPO_LOTE:
            return HistoricoLotes(self.saida).pasta(plano.ref)
        return self.saida / "consultas" / plano.ref

    def etapa(self, run_id: str, texto: str) -> None:
        with self._trava:
            self._etapas[run_id] = texto

    def registrar_erro(self, run_id: str, erro: BaseException) -> None:
        with self._trava:
            self._erros[run_id] = f"{type(erro).__name__}: {erro}"

    def renovar(self, item: Any) -> None:
        """Estende o lease do item (a thread do lease; uma conexão própria)."""
        with self._abrir() as porta:
            Fila(porta, self.ws, relogio=self.execucao.relogio).renovar(
                item, duracao_lease_s=self.execucao.lease_s
            )

    def pulso(self, item: Any) -> _Pulso:
        return _Pulso(self, item)

    # ------------------------------------------------------------------ leitura
    def _item_preparar(self, porta: PortaTarefas, run_id: str) -> dict[str, Any] | None:
        itens = porta.listar_work_items_por_acao(self.ws, run_id, ACAO_PREPARAR)
        return itens[0] if itens else None

    def _plano_de(self, porta: PortaTarefas, run_id: str) -> _Plano | None:
        preparar = self._item_preparar(porta, run_id)
        return (
            None
            if preparar is None
            else _Plano(preparar["recurso"], preparar["escopo"])
        )

    def _arquivos(self) -> dict[str, str]:
        """Nome do arquivo de cada lote, do histórico; sem ele a tarefa só perde esse campo."""
        try:
            return {
                lote["lote_id"]: lote["arquivo_original"]
                for lote in HistoricoLotes(self.saida).listar()
            }
        except (ErroSift, OSError):
            return {}

    def _etapa_de(self, run_id: str, estado: str) -> str:
        with self._trava:
            ao_vivo = self._etapas.get(run_id)
        if ao_vivo is not None and estado in _ETAPA_AO_VIVO:
            return ao_vivo
        return _ETAPA_DO_ESTADO[estado]

    def _erro_de(
        self, run_id: str, linha: dict[str, Any], *, legado: bool
    ) -> str | None:
        if legado and linha["estado"] == "cancelada":
            return ERRO_DA_CANCELADA
        if linha["estado"] != "falhou":
            return None
        with self._trava:
            return self._erros.get(run_id) or linha["motivo"]

    def _campos_do_tipo(
        self,
        porta: PortaTarefas,
        linha: dict[str, Any],
        plano: _Plano,
        arquivos: dict[str, str],
    ) -> Registro:
        if plano.tipo == TIPO_LOTE:
            return {"arquivo": arquivos.get(plano.ref), "lote_id": plano.ref}
        coletas = porta.listar_work_items_por_acao(
            self.ws, linha["investigation_run_id"], ACAO_COLETAR
        )
        return {
            "url": coletas[0]["recurso"] if coletas else None,
            "resultado_id": plano.ref if linha["estado"] == "concluida" else None,
        }

    def _visao(
        self,
        porta: PortaTarefas,
        linha: dict[str, Any],
        arquivos: dict[str, str],
        *,
        legado: bool = False,
    ) -> Registro | None:
        """A tarefa no formato de sempre (`/api/tarefas`), mais os campos novos da execução.

        `legado` (as rotas de sempre): `estado` traduzido para os quatro que o cliente conhece.
        As rotas novas (pausar, cancelar, retomar) trazem o estado durável completo.
        """
        run_id = linha["investigation_run_id"]
        plano = self._plano_de(porta, run_id)
        if plano is None:
            return None  # execução que não é tarefa da web
        contagens = _por_estado(
            porta.contar_work_items(self.ws, run_id), com_preparo=False
        )
        total = sum(contagens.values()) if linha["iniciada_em"] else 0
        return {
            "id": run_id,
            "tipo": plano.tipo,
            "estado": _ESTADO_LEGADO[linha["estado"]] if legado else linha["estado"],
            "etapa": self._etapa_de(run_id, linha["estado"]),
            "feitos": contagens.get("concluido", 0),
            "total": total,
            "criada_em": _segundos(linha["criada_em"]),
            "terminada_em": _segundos(linha["terminada_em"]),
            "erro": self._erro_de(run_id, linha, legado=legado),
            **self._campos_do_tipo(porta, linha, plano, arquivos),
            "estado_execucao": linha["estado"],
            "investigation_run_id": run_id,
            "tipo_origem": linha["tipo_origem"],
            "prospecting_run_id": linha["prospecting_run_id"],
            "iniciada_em": _segundos(linha["iniciada_em"]),
            "motivo": linha["motivo"],
        }

    def fechamento(self) -> AbstractContextManager[object]:
        return self._fechamento

    def listar(self) -> list[Registro]:
        """Todas as tarefas da web, da mais nova para a mais antiga, sem teto (como a memória)."""
        with self._fechamento, self._abrir() as porta:
            arquivos = self._arquivos()
            visoes: list[Registro | None] = []
            cursor: tuple[str, str] | None = None
            while True:
                linhas = porta.listar_execucoes(
                    self.ws,
                    tipo_origem="avulsa",
                    limite=PAGINA_LISTAGEM,
                    antes_de=cursor,
                )
                visoes.extend(
                    self._visao(porta, linha, arquivos, legado=True) for linha in linhas
                )
                if len(linhas) < PAGINA_LISTAGEM:
                    break
                cursor = (linhas[-1]["criada_em"], linhas[-1]["investigation_run_id"])
        return [v for v in visoes if v is not None]

    def obter(self, id_: str) -> Registro | None:
        with self._fechamento, self._abrir() as porta:
            return self._obter(porta, id_, legado=True)

    def _obter(
        self, porta: PortaTarefas, id_: str, *, legado: bool = False
    ) -> Registro | None:
        linha = porta.obter_execucao(self.ws, id_)
        if linha is None:
            return None
        return self._visao(porta, linha, self._arquivos(), legado=legado)

    # ------------------------------------------------------------------ criação
    def _lote_em_aberto(self, porta: PortaTarefas) -> bool:
        for linha in porta.listar_execucoes_por_estado(self.ws, ESTADOS_EM_ABERTO):
            plano = self._plano_de(porta, str(linha["investigation_run_id"]))
            if plano is not None and plano.tipo == TIPO_LOTE:
                return True
        return False

    def exigir_lote_disponivel(self) -> None:
        with self._abrir() as porta:
            if self._lote_em_aberto(porta):
                raise LoteEmAndamento(MENSAGEM_LOTE_EM_ANDAMENTO)

    def _criar_execucao(self, run_id: str, plano: _Plano, itens: list[Registro]) -> str:
        """Cria a execução, o preparo e os itens de coleta e verificação numa só transação.

        A conferência de que não há outro lote em aberto e a criação ficam sob a mesma trava de
        escrita: ou a execução nasce inteira, ou nada é gravado.
        """
        linhas = [
            (f"{n}:{i['id'] or n}", i["url_bruta"]) for n, i in enumerate(itens, 1)
        ]
        with self._abrir() as porta:
            ciclo = self._ciclo(porta)
            fila = Fila(porta, self.ws, relogio=self.execucao.relogio)
            with ciclo.eventos.transacao():
                if plano.tipo == TIPO_LOTE and self._lote_em_aberto(porta):
                    raise LoteEmAndamento(MENSAGEM_LOTE_EM_ANDAMENTO)
                if porta.obter_execucao(self.ws, run_id) is not None:
                    raise ExecucaoInvalida("O identificador da tarefa já está em uso.")
                ciclo.criar_avulsa(self.ws, investigation_run_id=run_id)
                self._enfileirar(fila, run_id, ACAO_PREPARAR, plano.tipo, plano.ref)
                for acao in (ACAO_COLETAR, ACAO_VERIFICAR):
                    for escopo, url in linhas:
                        self._enfileirar(fila, run_id, acao, url, escopo)
        return run_id

    @staticmethod
    def _enfileirar(
        fila: Fila, run_id: str, acao: str, recurso: str, escopo: str
    ) -> None:
        fila.enfileirar(
            run_id, acao, recurso, escopo, limite_tentativas=LIMITE_TENTATIVAS_ITEM
        )

    def criar_lote(
        self, historico: HistoricoLotes, lote_id: str, itens: list[Registro]
    ) -> Registro:
        """A tarefa do lote já registrado no histórico: cria a execução e a põe na fila do executor."""
        try:
            run_id = self._criar_execucao(_novo_id(), _Plano(TIPO_LOTE, lote_id), itens)
        except BaseException as erro:
            # O lote já está no histórico: sem execução, ele não pode ficar `na_fila` para sempre.
            texto = f"{type(erro).__name__}: {erro}"
            self._historico(lambda h: h.falhar(lote_id, texto))
            raise
        try:
            historico.atualizar(lote_id, tarefa_id=run_id)
        except BaseException:
            self._desfazer_criacao(run_id)
            raise
        return self._despachar(run_id)

    def criar_consulta(self, url: str) -> Registro:
        run_id = _novo_id()
        cid = f"C{datetime.now():%Y%m%d%H%M%S}{run_id[:4]}"
        self._criar_execucao(
            run_id, _Plano(TIPO_CONSULTA, cid), [{"id": cid, "url_bruta": url}]
        )
        return self._despachar(run_id)

    def _despachar(self, run_id: str) -> Registro:
        visao = self.obter(run_id)
        if visao is None:  # recém-criada: só falta a leitura falhar
            raise TarefaNaoEncontrada(MENSAGEM_NAO_ENCONTRADA)
        self._agendar(run_id)
        return visao

    def _desfazer_criacao(self, run_id: str) -> None:
        """A execução nasceu mas o lote não a registrou: cancela-a para nada a pegar depois."""
        try:
            with self._abrir() as porta:
                self._ciclo(porta).pedir_cancelamento(self.ws, run_id)
        except Exception:  # noqa: BLE001 — a falha original é a que sobe.
            _LOG.exception("criacao_nao_desfeita", extra={"tarefa_id": run_id})

    # ------------------------------------------------------------------ pedidos
    def pausar(self, id_: str) -> Registro:
        return self._pedir(id_, "pausar")

    def cancelar(self, id_: str) -> Registro:
        return self._pedir(id_, "cancelar")

    def retomar(self, id_: str) -> Registro:
        return self._pedir(id_, "retomar")

    def _pedir(self, id_: str, pedido: str) -> Registro:
        with self._fechamento:
            with self._abrir() as porta:
                plano = self._plano_de(porta, id_)
                if plano is None:
                    raise TarefaNaoEncontrada(MENSAGEM_NAO_ENCONTRADA)
                try:
                    getattr(self._ciclo(porta), _PEDIDOS[pedido])(self.ws, id_)
                except ReferenciaInexistente as erro:
                    raise TarefaNaoEncontrada(MENSAGEM_NAO_ENCONTRADA) from erro
                except TransicaoInvalida as erro:
                    raise AcaoRecusada(self._recusa(porta, id_, pedido)) from erro
                visao = self._obter(porta, id_)
            if visao is None:
                raise TarefaNaoEncontrada(MENSAGEM_NAO_ENCONTRADA)
            if pedido != "retomar" and visao["estado"] == "cancelada":
                self.ao_cancelar(plano)
        if pedido == "retomar":
            self._agendar(id_)
        return visao

    def _recusa(self, porta: PortaTarefas, id_: str, pedido: str) -> str:
        linha = porta.obter_execucao(self.ws, id_)
        estado = "desconhecido" if linha is None else linha["estado"]
        return f"Não é possível {pedido} a tarefa: ela está {estado}."

    # ------------------------------------------------------------------ executor
    def _agendar(self, id_: str) -> None:
        self._submeter(partial(self._rodar, id_))

    def _rodar(self, run_id: str) -> None:
        """Uma passada do executor. Idempotente: sem o que fazer (pausada, terminada), não faz nada."""
        try:
            with self._abrir() as porta:
                plano = self._plano_de(porta, run_id)
                if plano is not None:
                    _Passada(self, porta, run_id, plano).executar()
        except Exception as erro:  # noqa: BLE001 — fronteira da execução: marca a tarefa como falha e preserva a fila.
            self.registrar_erro(run_id, erro)
            _LOG.exception("tarefa_falhou", extra={"tarefa_id": run_id})
            self._falha_inesperada(run_id)

    def _falha_inesperada(self, run_id: str) -> None:
        with self._fechamento:
            try:
                with self._abrir() as porta:
                    plano = self._plano_de(porta, run_id)
                    self._ciclo(porta).falhar(self.ws, run_id, "erro_interno")
            except (TransicaoInvalida, EstadoAnteriorDivergente):
                return  # a execução já não está rodando (pausada, cancelada ou terminada): o estado vale
            except Exception:  # noqa: BLE001 — sem banco não há como registrar; a falha já foi logada.
                _LOG.exception("falha_nao_registrada", extra={"tarefa_id": run_id})
                return
            if plano is not None:
                self.ao_falhar(run_id, plano)

    # ------------------------------------------------------------------ histórico de lotes
    def ao_iniciar(self, plano: _Plano) -> None:
        """Sem engolir o erro, como o legado: histórico que não grava derruba a tarefa."""
        if plano.tipo == TIPO_LOTE:
            HistoricoLotes(self.saida).atualizar(
                plano.ref, estado="rodando", terminado_em=None
            )

    def ao_concluir(self, plano: _Plano) -> str | None:
        """Idem: marca o lote `concluido` e o torna o ativo. Devolve o lote que era o ativo antes.

        Roda antes da transição durável (`ao_desfazer_conclusao` a desfaz). A rota de ativação não
        confia neste histórico: só aceita lote cuja execução está `concluida` no banco. O ativo de
        antes vem da mesma escrita que concluiu o lote. Se outra instância já o concluiu, a escrita
        não muda nada (o ponteiro de quem concluiu primeiro, ou da ativação manual que veio depois,
        fica) e o ativo de antes é o que estava lá.
        """
        if plano.tipo != TIPO_LOTE:
            return None
        historico = HistoricoLotes(self.saida)
        historico.concluir(plano.ref)
        return historico.ativo_encontrado

    def ao_garantir_conclusao(self, plano: _Plano) -> None:
        """A execução já está `concluida` (outra instância a concluiu): o lote tem de estar `concluido`.

        `HistoricoLotes.concluir` é idempotente: um lote já `concluido` fica como está, com o ponteiro
        onde estiver (quem o moveu depois, por exemplo na ativação manual de outro lote, tinha
        direito). Só um lote que alguém devolveu a `rodando` é concluído de novo, e então volta a ser
        o ativo.
        """
        if plano.tipo == TIPO_LOTE:
            self._historico(lambda h: h.concluir(plano.ref))

    def ao_desfazer_conclusao(self, plano: _Plano, anterior: str | None) -> None:
        """A transição perdeu para um pedido ou falhou: o lote volta a `rodando` e o ponteiro ao que era."""
        if plano.tipo == TIPO_LOTE:
            self._historico(lambda h: h.desfazer_conclusao(plano.ref, anterior))

    def exigir_lote_ativavel(self, historico: HistoricoLotes, lote_id: str) -> None:
        """Só o lote cuja execução está `concluida` no banco pode ser ativado (a rota de ativação).

        O histórico em JSON guarda `concluido` um instante antes da transição durável: quem decide é
        a execução, lida pela `tarefa_id` do lote. Lote sem execução no banco (de antes da execução
        durável) segue o que o histórico diz.
        """
        lote = historico.obter(lote_id)
        if lote is None or not lote["tarefa_id"]:
            return
        with self._abrir() as porta:
            linha = porta.obter_execucao(self.ws, lote["tarefa_id"])
        if linha is not None and linha["estado"] != "concluida":
            raise LoteNaoAtivavel(f"O lote {lote_id} ainda não está concluído.")

    def ao_cancelar(self, plano: _Plano) -> None:
        if plano.tipo == TIPO_LOTE:
            self._historico(lambda h: h.falhar(plano.ref, "Tarefa cancelada"))

    def ao_falhar(self, run_id: str, plano: _Plano) -> None:
        if plano.tipo == TIPO_LOTE:
            with self._trava:
                texto = self._erros.get(run_id) or "A tarefa falhou"
            self._historico(lambda h: h.falhar(plano.ref, texto))

    def _historico(self, acao: Callable[[HistoricoLotes], object]) -> None:
        try:
            acao(HistoricoLotes(self.saida))
        except Exception:  # noqa: BLE001 — falha ao gravar histórico não pode substituir o estado da tarefa.
            _LOG.exception("historico_do_lote_nao_gravado")

    # ------------------------------------------------------------------ subida
    def na_subida(self) -> RelatorioSubida:
        """Recupera as execuções do Workspace uma vez e põe no executor as que ficaram a meio.

        Idempotente: a segunda chamada devolve o relatório da primeira e não faz nada. Nenhum
        agendamento recorrente: a recuperação do ciclo roda aqui, uma vez, e o executor só segue o
        que ela devolveu.
        """
        with self._trava:
            if self._subida is None:
                self._subida = self._recuperar()
            return self._subida

    def _recuperar(self) -> RelatorioSubida:
        with self._abrir() as porta:
            relatorio = self._ciclo(porta).recuperar_apos_reinicio([self.ws])
            reconciliados = self._reconciliar_lotes_seguro(porta)
            retomadas = self._a_retomar(porta)
        for run_id in retomadas:
            self._agendar(run_id)
        return RelatorioSubida(
            recuperadas=tuple(r.investigation_run_id for r in relatorio.recuperadas),
            retomadas=tuple(retomadas),
            lotes_reconciliados=tuple(reconciliados),
        )

    def _a_retomar(self, porta: PortaTarefas) -> list[str]:
        """As tarefas da web que ainda têm trabalho (na fila, ou a meio por um executor que sumiu)."""
        linhas = porta.listar_execucoes_por_estado(self.ws, ESTADOS_DE_RETOMADA)
        return [
            str(linha["investigation_run_id"])
            for linha in linhas
            if self._plano_de(porta, str(linha["investigation_run_id"])) is not None
        ]

    def _reconciliar_lotes_seguro(self, porta: PortaTarefas) -> list[str]:
        try:
            return self._reconciliar_lotes(porta)
        except (
            ErroSift,
            OSError,
        ):  # histórico ilegível: a API de lotes já o recusa por conta própria
            _LOG.exception("lotes_nao_reconciliados")
            return []

    def _reconciliar_lotes(self, porta: PortaTarefas) -> list[str]:
        """Alinha o histórico de lotes à execução que terminou sem que o processo o tenha gravado."""
        historico = HistoricoLotes(self.saida)
        feitos = []
        for lote in historico.listar():
            if lote["estado"] in ("na_fila", "rodando") and lote["tarefa_id"]:
                linha = porta.obter_execucao(self.ws, lote["tarefa_id"])
                if linha is not None and linha["estado"] in ESTADOS_TERMINAIS:
                    self._fechar_lote(historico, lote["lote_id"], linha)
                    feitos.append(lote["lote_id"])
        return feitos

    @staticmethod
    def _fechar_lote(
        historico: HistoricoLotes, lote_id: str, linha: dict[str, Any]
    ) -> None:
        if linha["estado"] == "concluida":
            historico.concluir(lote_id)
        elif linha["estado"] == "cancelada":
            historico.falhar(lote_id, "Tarefa cancelada")
        else:
            historico.falhar(lote_id, f"A tarefa falhou: {linha['motivo']}")
