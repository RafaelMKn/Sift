"""tarefas_erros.py — Recusas das tarefas da web, traduzidas para HTTP em `raio_x.web.erros`."""

from raio_x.erros import ErroSift


class LoteEmAndamento(ErroSift):
    """Já existe uma tarefa de lote pendente, em execução ou pausada."""


class TarefaNaoEncontrada(ErroSift):
    """Nenhuma tarefa da web tem esse identificador neste Workspace."""


class AcaoRecusada(ErroSift):
    """A tarefa não pode receber o pedido agora (estado incompatível, ou execução durável desligada).

    A mensagem só cita o estado, que é do vocabulário do contrato, nunca um valor da tarefa.
    """
