"""Ciclo da InvestigationRun (#147): criar, iniciar, pausar, cancelar, retomar, concluir, falhar e recuperar.

Camada de Aplicação: usa só a porta de persistência e as transições do contrato da parte 1
(`raio_x.execucao.modelo.TRANSICOES`); nenhuma transição nova. Cada operação lê o estado, decide e grava
a transição e o RunEvent dela sob a MESMA transação (`BEGIN IMMEDIATE`): uma recusa não grava nada,
nem evento. Relógio e gerador de ids são injetados; nada aqui dorme nem agenda trabalho recorrente.

Pausa e cancelamento são cooperativos. O pedido muda o estado para `pausando` ou `cancelando`
(ou fecha direto em `pausada`/`cancelada` quando a execução ainda está na fila e nada roda). Quem
executa chama `fechar_pedido` entre os itens: ele fecha o pedido em `pausada` ou `cancelada` e só
continua se o estado voltado for `rodando`. Quem executa consulta `pode_tomar_item` na mesma
transação em que toma um item da fila (#146): só a execução `rodando` entrega item novo.

Recuperação após reinício (`recuperar_apos_reinicio`). A execução não tem lease próprio; o lease é do
WorkItem (`dono` e `lease_expira_em`, só em `em_execucao`). Premissa desta parte: uma execução em
`rodando`, `pausando` ou `cancelando` tem "lease válido" se algum item seu está `em_execucao` com
`lease_expira_em` ainda no futuro; sem isso nada a executa e ela é recuperada. Um lease ilegível ou
sem fuso conta como vencido. O contrato não tem `rodando -> na_fila`, então `rodando` volta à fila
pelo caminho que ele permite, `rodando -> pausando -> pausada -> na_fila`, em três transições e três
eventos numa só transação; `pausando` fecha em `pausada` e `cancelando` em `cancelada`. Itens
`em_execucao` com lease vencido são da fila (#146) liberar; itens já terminados não se tocam, então
nada que terminou é refeito.

Com `posse_de` (#288), a execução cuja posse do orquestrador ainda está no prazo também é mantida,
mesmo sem item em execução. Vencida a posse, a recuperação assume uma geração nova (o dono antigo não
grava mais) e a solta na mesma transação. Sem `posse_de`, só o lease do item conta.

Uma transição direta `rodando -> na_fila` pediria migração nova e não
foi feita.
"""

from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from raio_x.erros import ExecucaoInvalida, ReferenciaInexistente
from raio_x.execucao.eventos import (
    MOTIVO_NAO_CLASSIFICADO,
    MOTIVOS_DE_FALHA,
    Eventos,
    agora_utc,
    instante_iso,
    motivo_seguro,
    novo_id,
)
from raio_x.execucao.modelo import ArmazenamentoExecucao, Execucao, validar_transicao

__all__ = [
    "ESTADOS_A_RECUPERAR",
    "MOTIVOS_DE_FALHA",
    "MOTIVO_NAO_CLASSIFICADO",
    "ArmazenamentoCiclo",
    "Ciclo",
    "PosseDaExecucao",
    "Recuperacao",
    "RelatorioRecuperacao",
]

ESTADOS_A_RECUPERAR = ("rodando", "pausando", "cancelando")
# Caminho de cada estado a recuperar, pelas transições do contrato: os estados seguintes, em ordem.
_CAMINHO_DA_RECUPERACAO: dict[str, tuple[str, ...]] = {
    "rodando": ("pausando", "pausada", "na_fila"),
    "pausando": ("pausada",),
    "cancelando": ("cancelada",),
}


class ArmazenamentoCiclo(ArmazenamentoExecucao, Protocol):
    """A porta da parte 1 mais o que o ciclo e os eventos usam (adaptador, bloco #147).

    Duas garantias de transação (`transacao_atomica`, `ao_confirmar`) e as duas leituras da
    recuperação.
    """

    def transacao_atomica(self) -> AbstractContextManager[None]: ...

    def ao_confirmar(self, acao: Callable[[], None]) -> None: ...

    def listar_execucoes_por_estado(
        self, workspace_id: str, estados: tuple[str, ...]
    ) -> list[dict[str, object]]: ...

    def listar_workspaces_com_execucao_em(
        self, estados: tuple[str, ...]
    ) -> list[str]: ...


class PosseDaExecucao(Protocol):
    """O que a recuperação usa da posse do orquestrador (`raio_x.db.sqlite_posse.PosseSqlite`)."""

    @property
    def workspace_id(self) -> str: ...

    def marcar(self) -> None: ...

    def marca_desfeita(self) -> bool: ...

    def assumir(self, investigation_run_id: str, validade_s: float) -> int | None: ...

    def soltar(self, investigation_run_id: str, geracao: int) -> None: ...


class _DesfazerSonda(Exception):
    pass


# A geração assumida na recuperação é solta na mesma transação: o prazo não chega a ser visto.
_VALIDADE_NA_RECUPERACAO_S = 1.0


@dataclass(frozen=True, slots=True)
class Recuperacao:
    workspace_id: str
    investigation_run_id: str
    estado_anterior: str
    estado_final: str


@dataclass(frozen=True, slots=True)
class RelatorioRecuperacao:
    recuperadas: tuple[Recuperacao, ...]
    # Em andamento por outro executor: lease ou posse válidos, ou outro processo recuperou antes.
    mantidas: tuple[tuple[str, str], ...]


def _exigir_texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not valor:
        raise ExecucaoInvalida(f"O campo {campo} é obrigatório e não pode ser vazio.")
    return valor


def _lease_vale(lease: object, agora: datetime) -> bool:
    if not isinstance(lease, str):
        return False
    try:
        expira = datetime.fromisoformat(lease)
    except ValueError:
        return False
    return expira.tzinfo is not None and expira > agora


class Ciclo:
    def __init__(
        self,
        armazenamento: ArmazenamentoCiclo,
        *,
        agora: Callable[[], datetime] = agora_utc,
        gerar_id: Callable[[], str] = novo_id,
        eventos: Eventos | None = None,
        posse_de: Callable[[str], PosseDaExecucao] | None = None,
    ) -> None:
        self._arm = armazenamento
        self._posse_de = posse_de
        self._agora = agora
        self._gerar_id = gerar_id
        self.eventos = eventos or Eventos(armazenamento, agora=agora, gerar_id=gerar_id)

    # ------------------------------------------------------------------ criar e duplicar
    def criar_avulsa(
        self, workspace_id: str, *, investigation_run_id: str | None = None
    ) -> Execucao:
        """Cria a InvestigationRun avulsa em `na_fila`, com o evento `execucao_criada`.

        Sem id, gera um novo. Repetir um id já criado com os mesmos dados não duplica nem acrescenta
        evento; com dados diferentes é `ConflitoDeIdentidade`.
        """
        _exigir_texto(workspace_id, "workspace_id")
        run_id = (
            self._gerar_id()
            if investigation_run_id is None
            else _exigir_texto(investigation_run_id, "investigation_run_id")
        )
        return self._criar(workspace_id, run_id, None)

    def duplicar(
        self,
        workspace_id: str,
        investigation_run_id: str,
        *,
        novo_id: str | None = None,
    ) -> Execucao:
        """Cria uma InvestigationRun avulsa NOVA, com id novo, a partir de uma pesquisa existente.

        A origem pode estar em qualquer estado e não é alterada: nem o estado, nem os itens, nem os
        eventos dela. A nova começa em `na_fila`, sem itens, e o evento de criação dela cita o id de
        origem (`duplicada_de`). Duplicar nunca reaproveita o id: `novo_id` (#211) deixa quem chama
        escolher o id novo, no formato que ele já usa (as tarefas da web), e o id da origem é recusado.
        """
        _exigir_texto(workspace_id, "workspace_id")
        _exigir_texto(investigation_run_id, "investigation_run_id")
        if (
            novo_id is not None
            and _exigir_texto(novo_id, "novo_id") == investigation_run_id
        ):
            raise ExecucaoInvalida("Duplicar não reaproveita o id da origem.")
        with self.eventos.transacao():
            if self._arm.obter_execucao(workspace_id, investigation_run_id) is None:
                raise ReferenciaInexistente(
                    "A execução não existe neste Workspace; nada foi gravado."
                )
            return self._criar(
                workspace_id,
                self._gerar_id() if novo_id is None else novo_id,
                {"duplicada_de": investigation_run_id},
            )

    def _criar(
        self, workspace_id: str, run_id: str, extra: dict[str, str] | None
    ) -> Execucao:
        with self.eventos.transacao():
            if self._arm.inserir_execucao(
                workspace_id, run_id, "avulsa", None, instante_iso(self._agora())
            ):
                self.eventos.registrar_criacao(workspace_id, run_id, extra)
            return self._ler(workspace_id, run_id)

    # ------------------------------------------------------------------ transições
    def iniciar(self, workspace_id: str, investigation_run_id: str) -> Execucao:
        """`na_fila -> rodando`. Quem executa chama ao tomar a execução da fila."""
        return self._transitar(
            workspace_id, investigation_run_id, lambda _: "rodando", origem="executor"
        )

    def pedir_pausa(self, workspace_id: str, investigation_run_id: str) -> Execucao:
        """`rodando -> pausando` (cooperativo) ou, na fila, direto `na_fila -> pausada`."""
        return self._transitar(
            workspace_id,
            investigation_run_id,
            lambda atual: "pausada" if atual == "na_fila" else "pausando",
            origem="pedido",
        )

    def pedir_cancelamento(
        self, workspace_id: str, investigation_run_id: str
    ) -> Execucao:
        """`rodando`/`pausando -> cancelando` (cooperativo); `na_fila`/`pausada -> cancelada`."""
        return self._transitar(
            workspace_id,
            investigation_run_id,
            lambda atual: (
                "cancelada" if atual in {"na_fila", "pausada"} else "cancelando"
            ),
            origem="pedido",
        )

    def retomar(self, workspace_id: str, investigation_run_id: str) -> Execucao:
        """`pausada -> na_fila`. O estado `rodando` só se alcança saindo da fila."""
        return self._transitar(
            workspace_id, investigation_run_id, lambda _: "na_fila", origem="pedido"
        )

    def concluir(self, workspace_id: str, investigation_run_id: str) -> Execucao:
        """`rodando`/`pausando -> concluida`."""
        return self._transitar(
            workspace_id, investigation_run_id, lambda _: "concluida", origem="executor"
        )

    def falhar(
        self, workspace_id: str, investigation_run_id: str, motivo: str
    ) -> Execucao:
        """`rodando`/`pausando -> falhou`, com um motivo de 1 a 500 caracteres.

        O motivo é gravado na execução e no RunEvent, que não levam segredo nem conteúdo coletado;
        por isso só um código de `MOTIVOS_DE_FALHA` é gravado como veio. Qualquer outro texto,
        pedido o motivo que for, vira `MOTIVO_NAO_CLASSIFICADO`: a falha é registrada, o texto
        livre não.
        """
        return self._transitar(
            workspace_id,
            investigation_run_id,
            lambda _: "falhou",
            origem="executor",
            motivo=motivo,
        )

    def fechar_pedido(self, workspace_id: str, investigation_run_id: str) -> Execucao:
        """Chamado pelo executor entre os itens: fecha o pedido de pausa ou de cancelamento.

        `pausando -> pausada` e `cancelando -> cancelada`. Em `rodando` não faz nada e não grava
        evento. O executor só pode pegar outro item se o estado devolvido for `rodando`.
        """
        _exigir_texto(workspace_id, "workspace_id")
        _exigir_texto(investigation_run_id, "investigation_run_id")
        fechamentos = {"pausando": "pausada", "cancelando": "cancelada"}
        with self.eventos.transacao():
            atual = self._ler(workspace_id, investigation_run_id)
            if atual.estado not in fechamentos:
                return atual
            return self._gravar(
                workspace_id,
                atual,
                fechamentos[atual.estado],
                origem="executor",
                motivo=None,
            )

    def pode_tomar_item(self, workspace_id: str, investigation_run_id: str) -> bool:
        """True só para a execução `rodando`: pausada, cancelada, na fila ou terminada não entrega item.

        Para a decisão valer, o executor chama isto na mesma transação (`eventos.transacao()`) em que
        toma o item da fila; fora dela o estado pode mudar logo depois.
        """
        return (
            self._ler(
                _exigir_texto(workspace_id, "workspace_id"),
                _exigir_texto(investigation_run_id, "investigation_run_id"),
            ).estado
            == "rodando"
        )

    def _transitar(
        self,
        workspace_id: str,
        run_id: str,
        alvo: Callable[[str], str],
        *,
        origem: str,
        motivo: str | None = None,
    ) -> Execucao:
        _exigir_texto(workspace_id, "workspace_id")
        _exigir_texto(run_id, "investigation_run_id")
        with self.eventos.transacao():
            atual = self._ler(workspace_id, run_id)
            return self._gravar(
                workspace_id, atual, alvo(atual.estado), origem=origem, motivo=motivo
            )

    def _gravar(
        self,
        workspace_id: str,
        atual: Execucao,
        estado_novo: str,
        *,
        origem: str,
        motivo: str | None,
    ) -> Execucao:
        """Decide e grava sob a transação aberta pelo chamador: valida, transiciona e registra."""
        validar_transicao(atual.estado, estado_novo)
        motivo = motivo_seguro(motivo)
        nova = self._arm.transicionar_execucao(
            workspace_id,
            atual.investigation_run_id,
            estado_anterior=atual.estado,
            estado_novo=estado_novo,
            em=instante_iso(self._agora()),
            motivo=motivo,
        )
        self.eventos.registrar_transicao(
            workspace_id,
            atual.investigation_run_id,
            estado_anterior=atual.estado,
            estado_novo=estado_novo,
            origem=origem,
            motivo=motivo,
        )
        return Execucao.de_linha(nova)

    def _ler(self, workspace_id: str, run_id: str) -> Execucao:
        linha = self._arm.obter_execucao(workspace_id, run_id)
        if linha is None:
            raise ReferenciaInexistente(
                "A execução não existe neste Workspace; nada foi gravado."
            )
        return Execucao.de_linha(linha)

    # ------------------------------------------------------------------ recuperação
    def recuperar_apos_reinicio(
        self, workspace_ids: Iterable[str] | None = None
    ) -> RelatorioRecuperacao:
        """Na subida: tira de `rodando`, `pausando` e `cancelando` as execuções sem lease nem posse
        válidos (a posse, só com `posse_de`).

        Sem `workspace_ids`, olha todos os Workspaces que têm execução nesses estados. Cada
        execução é recuperada numa transação própria, relendo o estado sob a trava: a que outro
        processo já mudou, ou que tem lease ou posse válidos, fica como está. Rodar de novo não faz nada
        (idempotente). Não toca em itens.
        """
        ids = (
            self._arm.listar_workspaces_com_execucao_em(ESTADOS_A_RECUPERAR)
            if workspace_ids is None
            else [_exigir_texto(w, "workspace_id") for w in workspace_ids]
        )
        recuperadas: list[Recuperacao] = []
        mantidas: list[tuple[str, str]] = []
        for workspace_id in ids:
            for linha in self._arm.listar_execucoes_por_estado(
                workspace_id, ESTADOS_A_RECUPERAR
            ):
                run_id = str(linha["investigation_run_id"])
                feita = self._recuperar_uma(workspace_id, run_id)
                if feita is None:
                    mantidas.append((workspace_id, run_id))
                else:
                    recuperadas.append(feita)
        return RelatorioRecuperacao(tuple(recuperadas), tuple(mantidas))

    def _recuperar_uma(self, workspace_id: str, run_id: str) -> Recuperacao | None:
        with self.eventos.transacao():
            atual = self._ler(workspace_id, run_id)
            if atual.estado not in ESTADOS_A_RECUPERAR:
                return None
            agora = self._agora()
            if any(
                item["estado"] == "em_execucao"
                and _lease_vale(item["lease_expira_em"], agora)
                for item in self._arm.listar_work_items(workspace_id, run_id)
            ):
                return None
            posse = geracao = None
            if self._posse_de is not None:  # por último: assumir grava
                posse = self._posse_conferida(self._posse_de, workspace_id)
                geracao = posse.assumir(run_id, _VALIDADE_NA_RECUPERACAO_S)
                if geracao is None:
                    return None
            estado = atual
            for proximo in _CAMINHO_DA_RECUPERACAO[atual.estado]:
                estado = self._gravar(
                    workspace_id, estado, proximo, origem="recuperacao", motivo=None
                )
            if posse is not None and geracao is not None:
                posse.soltar(run_id, geracao)
            return Recuperacao(workspace_id, run_id, atual.estado, estado.estado)

    def _posse_conferida(
        self, posse_de: Callable[[str], PosseDaExecucao], workspace_id: str
    ) -> PosseDaExecucao:
        """A posse do Workspace, gravada na mesma conexão dos RunEvents; senão nada é recuperado."""
        posse = posse_de(workspace_id)
        if posse.workspace_id != workspace_id:
            raise ExecucaoInvalida("A posse é de outro Workspace que o da execução.")
        with suppress(_DesfazerSonda), self.eventos.transacao():
            posse.marcar()
            raise _DesfazerSonda
        if not posse.marca_desfeita():
            raise ExecucaoInvalida("A posse deve usar a mesma conexão dos RunEvents.")
        return posse
