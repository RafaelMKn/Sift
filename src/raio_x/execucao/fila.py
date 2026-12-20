"""Fila durável de WorkItems (ADR 0010, #146): leases, checkpoint, retry limitado e idempotência.

Camada de Aplicação: decide o que a fila promete e deixa o armazenamento fazer cada passo como uma
transação curta em `BEGIN IMMEDIATE` (a porta `ArmazenamentoFila`; o adaptador SQLite está em
`raio_x.db.sqlite_execucao` e não é importado aqui). Nenhuma transação atravessa trabalho de rede
ou de IA: o consumidor toma o item, trabalha fora de qualquer transação e volta com `renovar`,
`gravar_checkpoint`, `concluir` ou `falhar`, cada um uma transação própria.

O que a fila garante, e como:

- Idempotência: `enfileirar` com a mesma `(ação, recurso, escopo)` na mesma execução devolve o item
  que já existe, qualquer que seja o estado dele, e não grava nada.
- Um só dono: `tomar` escolhe e grava sob a mesma trava de escrita; item com lease válido nunca é
  entregue. Quem age depois (renovar, checkpoint, concluir, falhar) é conferido na própria
  transação que grava: precisa ser o dono vigente (item deste Workspace, mesmo `dono`, mesma
  `tentativa`, lease ainda válido). Quem não é recebe `LeaseInvalido` e nada é gravado.
- Relógio sob a trava: o armazenamento lê o relógio depois de obter a trava de escrita, então
  esperar por ela não deixa um lease vencido valer. Lease ilegível ou sem fuso conta como vencido.
- Retry limitado: cada tomada soma uma tentativa. `falhar`, e também um lease que venceu, devolvem
  o item à fila se ainda sobra tentativa e o dão por `falhou` quando as tentativas chegam ao
  `limite_tentativas` do item. O checkpoint e o resultado parcial ficam no item, então a retomada
  continua de onde parou.
- Tempo: o relógio é injetado (`relogio`) e os instantes gravados são texto UTC canônico.

O que a fila não faz: não confere o contrato do trabalho (`ação`, `recurso`, `escopo` são texto
livre de quem produz), não pausa nem cancela a execução (ciclo, #147) e não espera entre as
tentativas: um item que falhou volta a ser elegível na hora.
"""

import math
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from raio_x.erros import (
    ConflitoDeIdentidade,
    ExecucaoInvalida,
    LeaseInvalido,
    ReferenciaInexistente,
)
from raio_x.execucao.modelo import ArmazenamentoExecucao, Linha, WorkItem

__all__ = [
    "DURACAO_MAXIMA_LEASE_S",
    "ESTADOS_QUE_A_FILA_USA",
    "EXECUCAO_QUE_ENTREGA_ITENS",
    "EXECUCAO_SEM_ITEM_NOVO",
    "LIMITE_TENTATIVAS_PADRAO",
    "ArmazenamentoFila",
    "Fila",
]

LIMITE_TENTATIVAS_PADRAO = 3
# Um lease longo demais adia a recuperação de um consumidor que morreu; quem precisa de mais
# tempo renova. O teto também evita estouro de data.
DURACAO_MAXIMA_LEASE_S = 3600
LIMITE_DO_DONO = 200
ESTADOS_QUE_A_FILA_USA = ("pendente", "em_execucao", "concluido", "falhou")
# Só uma execução `rodando` entrega itens; `pausando`, `pausada`, `na_fila` e as terminais não.
EXECUCAO_QUE_ENTREGA_ITENS = frozenset({"rodando"})
# Item novo não entra numa execução que terminou nem numa que está sendo cancelada. Item que já
# existe é devolvido mesmo assim: repetir o pedido não grava nada.
EXECUCAO_SEM_ITEM_NOVO = frozenset({"cancelando", "cancelada", "concluida", "falhou"})


class ArmazenamentoFila(ArmazenamentoExecucao, Protocol):
    """A porta da fila: a da execução (parte 1) mais as operações de lease.

    `relogio` devolve o instante UTC canônico (`AAAA-MM-DDTHH:MM:SS.ffffff+00:00`) e é chamado
    pelo armazenamento DEPOIS de obter a trava de escrita: a validade do lease e o prazo de uma
    tomada contam desse instante, não de um lido antes de uma espera pela trava.
    """

    def tomar_work_item(
        self,
        workspace_id: str,
        consumidor: str,
        *,
        relogio: Callable[[], str],
        duracao_lease_s: float,
        investigation_run_id: str | None = None,
    ) -> Linha | None:
        """Solta os leases vencidos e entrega o item pendente mais antigo, ou `None`."""
        ...

    def renovar_lease(
        self,
        workspace_id: str,
        work_item_id: str,
        *,
        dono: str,
        tentativa: int,
        relogio: Callable[[], str],
        duracao_lease_s: float,
    ) -> Linha:
        """Estende (nunca encurta) o lease do dono vigente; senão `LeaseInvalido`."""
        ...

    def gravar_checkpoint(
        self,
        workspace_id: str,
        work_item_id: str,
        *,
        dono: str,
        tentativa: int,
        relogio: Callable[[], str],
        checkpoint: Any,
        resultado_parcial: Any,
    ) -> Linha:
        """Substitui o checkpoint e o resultado parcial do dono vigente."""
        ...

    def concluir_work_item(
        self,
        workspace_id: str,
        work_item_id: str,
        *,
        dono: str,
        tentativa: int,
        relogio: Callable[[], str],
        resultado: Any,
    ) -> Linha:
        """Conclui o item do dono vigente; o resultado substitui o parcial."""
        ...

    def falhar_work_item(
        self,
        workspace_id: str,
        work_item_id: str,
        *,
        dono: str,
        tentativa: int,
        relogio: Callable[[], str],
    ) -> Linha:
        """`pendente` se sobra tentativa, senão `falhou`; só o dono vigente."""
        ...

    def liberar_leases_vencidos(
        self,
        workspace_id: str,
        *,
        relogio: Callable[[], str],
        investigation_run_id: str | None = None,
    ) -> list[Linha]:
        """Devolve à fila (ou dá por `falhou`) os itens de lease vencido; devolve os alterados."""
        ...


def _relogio_utc() -> datetime:
    return datetime.now(UTC)


def _novo_id() -> str:
    return f"wi-{uuid.uuid4().hex}"


def _texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not valor:
        raise ExecucaoInvalida(f"O campo {campo} é obrigatório e não pode ser vazio.")
    return valor


def _duracao(valor: object) -> None:
    if (
        isinstance(valor, bool)
        or not isinstance(valor, int | float)
        or not math.isfinite(valor)
        or not 0 < valor <= DURACAO_MAXIMA_LEASE_S
    ):
        raise ExecucaoInvalida(
            f"A duração do lease deve ser um número de segundos maior que 0 e até {DURACAO_MAXIMA_LEASE_S}."
        )


def _consumidor(valor: object) -> str:
    if not isinstance(valor, str) or not valor or len(valor) > LIMITE_DO_DONO:
        raise ExecucaoInvalida(
            f"O consumidor deve ser um texto de 1 a {LIMITE_DO_DONO} caracteres."
        )
    return valor


class Fila:
    """A fila de uma Workspace. Use um `consumidor` único por processo (por exemplo, com um UUID):
    o `dono` identifica quem tem o lease, e a tentativa do item protege de um dono antigo de mesmo nome."""

    def __init__(
        self,
        armazenamento: ArmazenamentoFila,
        workspace_id: str,
        *,
        relogio: Callable[[], datetime] | None = None,
        gerar_id: Callable[[], str] | None = None,
    ) -> None:
        self._arm = armazenamento
        self._ws = _texto(workspace_id, "workspace_id")
        self._relogio = relogio or _relogio_utc
        self._gerar_id = gerar_id or _novo_id

    # ------------------------------------------------------------------ tempo
    def _agora(self) -> datetime:
        agora = self._relogio()
        if not isinstance(agora, datetime) or agora.utcoffset() is None:
            raise ExecucaoInvalida(
                "O relógio da fila deve devolver um instante com fuso."
            )
        return agora.astimezone(UTC)

    def _agora_canonico(self) -> str:
        """O instante de agora em UTC canônico. É o `relogio` que o armazenamento chama sob a trava."""
        return self._agora().isoformat(timespec="microseconds")

    # ------------------------------------------------------------------ enfileirar
    def enfileirar(
        self,
        investigation_run_id: str,
        acao: str,
        recurso: str,
        escopo: str,
        *,
        limite_tentativas: int = LIMITE_TENTATIVAS_PADRAO,
        work_item_id: str | None = None,
    ) -> tuple[WorkItem, bool]:
        """Cria o item `pendente` ou devolve o que já existe para a mesma chave: `(item, criado)`.

        Repetir a mesma `(ação, recurso, escopo)` na mesma execução não cria item nem reabre um
        concluído, que falhou ou que está em andamento: devolve a linha como está e não grava. Item
        novo só entra em execução que existe e que não terminou nem está cancelando.
        """
        for campo, valor in (
            ("investigation_run_id", investigation_run_id),
            ("acao", acao),
            ("recurso", recurso),
            ("escopo", escopo),
        ):
            _texto(valor, campo)
        if work_item_id is not None:
            _texto(work_item_id, "work_item_id")
        if (
            not isinstance(limite_tentativas, int)
            or isinstance(limite_tentativas, bool)
            or limite_tentativas < 1
        ):
            raise ExecucaoInvalida(
                "O limite de tentativas deve ser um inteiro de 1 em diante."
            )
        with self._arm.transacao():  # a decisão e a gravação sob a mesma trava
            existente = self._arm.obter_work_item_por_chave(
                self._ws, investigation_run_id, acao, recurso, escopo
            )
            if existente is not None:
                if (
                    work_item_id is not None
                    and work_item_id != existente["work_item_id"]
                    and self._arm.obter_work_item(self._ws, work_item_id) is not None
                ):
                    raise ConflitoDeIdentidade(
                        "O id do item já pertence a outro trabalho; nada foi alterado."
                    )
                return WorkItem.de_linha(existente), False
            execucao = self._arm.obter_execucao(self._ws, investigation_run_id)
            if execucao is None:
                raise ReferenciaInexistente(
                    "A execução não existe neste Workspace; nada foi gravado."
                )
            if execucao["estado"] in EXECUCAO_SEM_ITEM_NOVO:
                raise ExecucaoInvalida(
                    "A execução terminou ou está sendo cancelada; nenhum item novo entra."
                )
            linha, criado = self._arm.inserir_work_item(
                self._ws,
                work_item_id or self._gerar_id(),
                investigation_run_id,
                acao,
                recurso,
                escopo,
                limite_tentativas,
                self._agora_canonico(),  # lido sob a trava
            )
            return WorkItem.de_linha(linha), criado

    # ------------------------------------------------------------------ tomar e agir como dono
    def tomar(
        self,
        consumidor: str,
        *,
        duracao_lease_s: float = 60,
        investigation_run_id: str | None = None,
    ) -> WorkItem | None:
        """Entrega o item pronto mais antigo com lease de `duracao_lease_s` segundos, ou `None`.

        Pronto é pendente, de execução `rodando`, ou com lease vencido que ainda tem tentativa. Os
        leases vencidos são soltos na mesma transação. O item devolvido traz o checkpoint e o
        resultado parcial gravados antes, para o consumidor retomar sem repetir o que já fez. O
        relógio é lido sob a trava de escrita: a espera por ela não encurta nem vence o lease.
        """
        _consumidor(consumidor)
        _duracao(duracao_lease_s)
        linha = self._arm.tomar_work_item(
            self._ws,
            consumidor,
            relogio=self._agora_canonico,
            duracao_lease_s=duracao_lease_s,
            investigation_run_id=investigation_run_id,
        )
        return None if linha is None else WorkItem.de_linha(linha)

    def _posse(self, item: WorkItem) -> dict[str, Any]:
        """Quem age sobre o item: o dono, a tentativa e o Workspace de origem (chave composta do item)."""
        if not isinstance(item, WorkItem):
            raise ExecucaoInvalida("O item deve ser o que a fila entregou.")
        if item.workspace_id != self._ws:
            raise LeaseInvalido("O item é de outro Workspace; nada foi gravado.")
        return {
            "work_item_id": item.work_item_id,
            "dono": item.dono,
            "tentativa": item.tentativas,
        }

    def renovar(self, item: WorkItem, *, duracao_lease_s: float = 60) -> WorkItem:
        """Estende o lease do item por `duracao_lease_s` a partir de agora; nunca o encurta."""
        _duracao(duracao_lease_s)
        return WorkItem.de_linha(
            self._arm.renovar_lease(
                self._ws,
                **self._posse(item),
                relogio=self._agora_canonico,
                duracao_lease_s=duracao_lease_s,
            )
        )

    def gravar_checkpoint(
        self, item: WorkItem, *, checkpoint: Any, resultado_parcial: Any
    ) -> WorkItem:
        """Grava o ponto de retomada (JSON, não nulo) e o resultado parcial (`None` o limpa).

        Os dois substituem os anteriores, não se acumulam: quem chama passa o estado inteiro. Não
        estende o lease.
        """
        return WorkItem.de_linha(
            self._arm.gravar_checkpoint(
                self._ws,
                **self._posse(item),
                relogio=self._agora_canonico,
                checkpoint=checkpoint,
                resultado_parcial=resultado_parcial,
            )
        )

    def concluir(self, item: WorkItem, *, resultado: Any) -> WorkItem:
        """Conclui o item. O `resultado` substitui o parcial (`None` o limpa): um só valor por item."""
        return WorkItem.de_linha(
            self._arm.concluir_work_item(
                self._ws,
                **self._posse(item),
                relogio=self._agora_canonico,
                resultado=resultado,
            )
        )

    def falhar(self, item: WorkItem) -> WorkItem:
        """Registra a falha desta tentativa: `pendente` se sobra tentativa, senão `falhou`."""
        return WorkItem.de_linha(
            self._arm.falhar_work_item(
                self._ws,
                **self._posse(item),
                relogio=self._agora_canonico,
            )
        )

    def liberar_vencidos(
        self, investigation_run_id: str | None = None
    ) -> list[WorkItem]:
        """Solta os leases vencidos e devolve os itens alterados. `tomar` já faz isto antes de escolher."""
        return [
            WorkItem.de_linha(linha)
            for linha in self._arm.liberar_leases_vencidos(
                self._ws,
                relogio=self._agora_canonico,
                investigation_run_id=investigation_run_id,
            )
        ]
