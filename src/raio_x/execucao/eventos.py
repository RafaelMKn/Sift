"""RunEvent das InvestigationRun (#147): um evento por transição e por término de WorkItem.

Camada de Aplicação: não importa `raio_x.db`; recebe o adaptador pela porta. Cada evento é gravado
com a próxima sequência da execução, na MESMA transação da mudança que ele descreve, e a mesma
linha sai no log estruturado (logger `sift.execucao`) só depois que essa transação confirma: uma
mudança desfeita não deixa linha de log. O relógio e o gerador de ids são injetados.

Correlação (observabilidade.md): a `carga` leva `request_id` e `rodada_id` do contexto de log,
quando existem, e a linha de log sai com os mesmos ids, capturados no registro. A `carga` nunca leva segredo nem conteúdo coletado: só estados, ids de trabalho,
nomes de ação, contadores e, na falha, um motivo de vocabulário fechado (`motivo_seguro`).

Uso correto: quem muda o estado (ou o item) e registra o evento abre `with eventos.transacao():`
e chama as duas operações dentro dele (ou dentro de `armazenamento.transacao()`: a garantia é a
mesma). Um bloco aninhado que falha se desfaz sozinho (SAVEPOINT), então a transição e o evento
dela nunca ficam um sem o outro, mesmo que o chamador trate o erro e confirme a transação de
fora. A linha de log é agendada com `ao_confirmar` do adaptador e só sai depois do COMMIT real
dessa transação. Registrar fora de qualquer transação grava o evento e loga em seguida. Uma
transação aberta fora do adaptador (`transacao_unica`) é recusada antes de gravar.
"""

import logging
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime
from typing import Any, Protocol

from raio_x.erros import ExecucaoInvalida
from raio_x.execucao.modelo import RunEvent
from raio_x.observabilidade import NOME_LOGGER, contexto_log, ids_de_contexto

__all__ = [
    "EVENTOS_DE_ITEM",
    "EVENTOS_DE_TRANSICAO",
    "EVENTO_CRIADA",
    "MOTIVOS_DE_FALHA",
    "MOTIVO_NAO_CLASSIFICADO",
    "TIPO_EXECUCAO",
    "Eventos",
    "PortaEventos",
    "agora_utc",
    "instante_iso",
    "motivo_seguro",
    "novo_id",
]

_LOG = logging.getLogger(f"{NOME_LOGGER}.execucao")

TIPO_EXECUCAO = "investigation_run"
EVENTO_CRIADA = "execucao_criada"
# Nome do evento de cada transição, pelo estado de chegada. `na_fila` só se alcança retomando uma
# execução pausada (`pausada -> na_fila`); o estado de saída vai na carga.
EVENTOS_DE_TRANSICAO: Mapping[str, str] = {
    "rodando": "execucao_iniciada",
    "pausando": "execucao_pausa_pedida",
    "pausada": "execucao_pausada",
    "cancelando": "execucao_cancelamento_pedido",
    "cancelada": "execucao_cancelada",
    "na_fila": "execucao_retomada",
    "concluida": "execucao_concluida",
    "falhou": "execucao_falhou",
}
# Término de um WorkItem: só os estados em que o item deixa de ser trabalhado.
EVENTOS_DE_ITEM: Mapping[str, str] = {
    "concluido": "item_concluido",
    "falhou": "item_falhou",
    "cancelado": "item_cancelado",
}
_LIMITE_MOTIVO = 500
# Motivo da falha: um código de vocabulário fechado, nunca texto livre. O motivo é gravado na
# execução e no RunEvent, e o contrato (execucao.md) proíbe segredo e conteúdo coletado nos dois.
# O que não é um destes códigos é gravado como `MOTIVO_NAO_CLASSIFICADO`.
MOTIVO_NAO_CLASSIFICADO = "falha_nao_classificada"
MOTIVOS_DE_FALHA = frozenset(
    {
        "limite_de_tentativas",
        "fonte_indisponivel",
        "tempo_esgotado",
        "recusado_pela_politica",
        "erro_interno",
        MOTIVO_NAO_CLASSIFICADO,
    }
)


class PortaEventos(Protocol):
    """O que o registro de eventos usa do armazenamento (subconjunto de `ArmazenamentoExecucao`)."""

    def transacao_atomica(self) -> AbstractContextManager[None]: ...

    def ao_confirmar(self, acao: Callable[[], None]) -> None: ...

    def acrescentar_evento(
        self,
        workspace_id: str,
        tipo_execucao: str,
        execucao_id: str,
        event_id: str,
        ts: str,
        evento: str,
        carga: Mapping[str, Any],
    ) -> dict[str, Any]: ...

    def obter_work_item(
        self, workspace_id: str, work_item_id: str
    ) -> dict[str, Any] | None: ...


def agora_utc() -> datetime:
    return datetime.now(UTC)


def novo_id() -> str:
    return uuid.uuid4().hex


def instante_iso(instante: datetime) -> str:
    """Instante UTC em texto ISO 8601, como o resto do banco. Exige instante com fuso."""
    if not isinstance(instante, datetime) or instante.tzinfo is None:
        raise ExecucaoInvalida("O relógio deve devolver um instante com fuso.")
    return instante.astimezone(UTC).isoformat(timespec="milliseconds")


def motivo_seguro(motivo: str | None) -> str | None:
    """O motivo como pode ser gravado: um código de `MOTIVOS_DE_FALHA` ou `MOTIVO_NAO_CLASSIFICADO`.

    Recusa o que não é texto de 1 a 500 caracteres (`ExecucaoInvalida`) e deixa `None` passar; o
    banco e o ciclo decidem se o estado exige motivo. O texto livre nunca é gravado.
    """
    if motivo is None:
        return None
    if not isinstance(motivo, str) or not 1 <= len(motivo) <= _LIMITE_MOTIVO:
        raise ExecucaoInvalida(f"O motivo deve ter de 1 a {_LIMITE_MOTIVO} caracteres.")
    return motivo if motivo in MOTIVOS_DE_FALHA else MOTIVO_NAO_CLASSIFICADO


class Eventos:
    def __init__(
        self,
        armazenamento: PortaEventos,
        *,
        agora: Callable[[], datetime] = agora_utc,
        gerar_id: Callable[[], str] = novo_id,
    ) -> None:
        self._arm = armazenamento
        self._agora = agora
        self._gerar_id = gerar_id

    @contextmanager
    def transacao(self) -> Iterator[None]:
        """Transação do adaptador, com SAVEPOINT quando já há uma aberta.

        Erro dentro do bloco desfaz o que o bloco gravou e descarta as linhas de log dele; quem
        trata o erro numa transação de fora ainda confirma o resto. A linha de log de cada evento
        sai só depois do COMMIT real da transação de fora.
        """
        with self._arm.transacao_atomica():
            yield

    def registrar(
        self,
        workspace_id: str,
        execucao_id: str,
        evento: str,
        carga: Mapping[str, Any] | None = None,
        *,
        tipo_execucao: str = TIPO_EXECUCAO,
    ) -> RunEvent:
        """Acrescenta o evento com a próxima sequência e o devolve.

        `tipo_execucao` é `investigation_run` (o padrão) ou `prospecting_run` (#154): a sequência é
        por execução, então cada tipo e cada id tem a sua.

        `request_id` e `rodada_id` do contexto de log entram na carga, quando existem. Nada é
        gravado se a entrada for inválida (a recusa não consome sequência). A linha de log sai
        depois do COMMIT real, com os identificadores do contexto em que o evento foi registrado
        (não os de quem confirmar a transação de fora). Com uma transação aberta fora do
        adaptador (como a `transacao_unica`), o adaptador recusa antes de gravar.
        """
        ids = ids_de_contexto()
        corpo: dict[str, Any] = dict(carga or {})
        for nome, valor in ids.items():
            if nome != "lote_id" and valor is not None:
                corpo.setdefault(nome, valor)
        with self._arm.transacao_atomica():
            gravado = RunEvent.de_linha(
                self._arm.acrescentar_evento(
                    workspace_id,
                    tipo_execucao,
                    execucao_id,
                    self._gerar_id(),
                    instante_iso(self._agora()),
                    evento,
                    corpo,
                )
            )
            self._arm.ao_confirmar(lambda: self._logar(gravado, ids))
        return gravado

    def registrar_criacao(
        self,
        workspace_id: str,
        execucao_id: str,
        extra: Mapping[str, Any] | None = None,
    ) -> RunEvent:
        return self.registrar(
            workspace_id,
            execucao_id,
            EVENTO_CRIADA,
            {"estado_novo": "na_fila", **(extra or {})},
        )

    def registrar_transicao(
        self,
        workspace_id: str,
        execucao_id: str,
        *,
        estado_anterior: str,
        estado_novo: str,
        origem: str,
        motivo: str | None = None,
    ) -> RunEvent:
        """Evento de uma transição já gravada na mesma transação. `origem`: quem a causou.

        O motivo vai para a `carga` como `motivo_seguro` o devolve, nunca como texto livre.
        """
        if estado_novo not in EVENTOS_DE_TRANSICAO:
            raise ExecucaoInvalida("Estado de execução desconhecido.")
        motivo = motivo_seguro(motivo)
        carga: dict[str, Any] = {
            "estado_anterior": estado_anterior,
            "estado_novo": estado_novo,
            "origem": origem,
        }
        if motivo is not None:
            carga["motivo"] = motivo
        return self.registrar(
            workspace_id, execucao_id, EVENTOS_DE_TRANSICAO[estado_novo], carga
        )

    def registrar_termino_item(
        self, workspace_id: str, execucao_id: str, work_item_id: str
    ) -> RunEvent:
        """Evento do término de um WorkItem, lido do banco na mesma transação em que ele terminou.

        Recusa, sem gravar nada, o item que não existe, que é de outra execução ou que ainda não
        terminou. Quem termina o item (o executor, que o conclui pela `Fila`, #146) chama isto uma vez por
        término, dentro do mesmo `with eventos.transacao():`. A carga não leva `recurso`, `checkpoint` nem
        `resultado_parcial`: só ids, a ação, o estado e as tentativas.
        """
        if not isinstance(work_item_id, str) or not work_item_id:
            raise ExecucaoInvalida("O campo work_item_id é obrigatório.")
        item = self._arm.obter_work_item(workspace_id, work_item_id)
        if item is None or item["investigation_run_id"] != execucao_id:
            raise ExecucaoInvalida("O item não pertence a esta execução.")
        if item["estado"] not in EVENTOS_DE_ITEM:
            raise ExecucaoInvalida("O item ainda não terminou.")
        return self.registrar(
            workspace_id,
            execucao_id,
            EVENTOS_DE_ITEM[item["estado"]],
            {
                "work_item_id": work_item_id,
                "acao": item["acao"],
                "estado": item["estado"],
                "tentativas": item["tentativas"],
            },
        )

    @staticmethod
    def _logar(evento: RunEvent, ids: Mapping[str, str | None]) -> None:
        # A mesma linha do RunEvent: o nome do evento é a mensagem e a `carga` vai inteira. `ts`
        # é o do formatador; o instante gravado no banco vai em `ts_evento`. O formatador lê o
        # contexto de log na hora de emitir, e isto roda depois do COMMIT, talvez fora do contexto
        # em que o evento nasceu: restaura os ids capturados no registro.
        with contexto_log(**ids):
            _LOG.info(
                evento.evento,
                extra={
                    "workspace_id": evento.workspace_id,
                    "tipo_execucao": evento.tipo_execucao,
                    "execucao_id": evento.execucao_id,
                    "event_id": evento.event_id,
                    "sequencia": evento.sequencia,
                    "ts_evento": evento.ts,
                    "carga": evento.carga,
                },
            )
