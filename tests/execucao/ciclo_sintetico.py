"""Apoio sintético do ciclo e dos eventos (#147): relógio injetado, a fila simulada e um executor mínimo.

Sem rede, sem `sleep` e sem dado real. A fila de verdade é da #146 (`test_ciclo_sobre_fila.py` roda o ciclo sobre ela); aqui `tomar` e
`terminar` fazem, por SQL, só o que ela faz (item `pendente -> em_execucao -> concluido`), para provar
o que o ciclo promete: nenhum item novo fora de `rodando` e nenhum item terminado é refeito.
"""

import json
import logging
from datetime import UTC, datetime, timedelta

from execucao_sintetica import WS_A

from raio_x.execucao.ciclo import Ciclo
from raio_x.observabilidade import FiltroRedacao, FormatadorJSON

INICIO = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)


class Relogio:
    """Cada leitura avança um segundo: instantes distintos e previsíveis, sem `sleep`."""

    def __init__(self, inicio: datetime = INICIO) -> None:
        self.agora = inicio

    def __call__(self) -> datetime:
        atual = self.agora
        self.agora += timedelta(seconds=1)
        return atual

    def avancar(self, **delta: float) -> None:
        self.agora += timedelta(**delta)


class Ids:
    """Ids sintéticos e distintos: `p-1`, `p-2`, ..."""

    def __init__(self, prefixo: str = "id") -> None:
        self._n = 0
        self._p = prefixo

    def __call__(self) -> str:
        self._n += 1
        return f"{self._p}-{self._n}"


def montar(arm, relogio=None, prefixo="id"):
    relogio = relogio or Relogio()
    return Ciclo(arm.execucao, agora=relogio, gerar_id=Ids(prefixo)), relogio


def eventos(arm, run_id, ws=WS_A):
    return arm.execucao.listar_eventos(ws, "investigation_run", run_id)


def nomes(arm, run_id, ws=WS_A):
    return [e["evento"] for e in eventos(arm, run_id, ws)]


def sequencias(arm, run_id, ws=WS_A):
    return [e["sequencia"] for e in eventos(arm, run_id, ws)]


def criar_itens(arm, run_id, quantos, ws=WS_A):
    for n in range(1, quantos + 1):
        arm.execucao.inserir_work_item(
            ws,
            f"{run_id}-i{n}",
            run_id,
            "coletar",
            f"recurso-{n}",
            "home",
            3,
            "2026-12-01T11:00:00+00:00",
        )
    return [f"{run_id}-i{n}" for n in range(1, quantos + 1)]


def _tomar_sql(arm, item_id, lease_ate, ws, dono="w1"):
    arm.tx.execute(
        "UPDATE work_item SET estado = 'em_execucao', dono = ?, lease_expira_em = ?,"
        " tentativas = tentativas + 1 WHERE workspace_id = ? AND work_item_id = ?",
        (dono, lease_ate, ws, item_id),
    )


def tomar(arm, item_id, lease_ate, ws=WS_A, dono="w1"):
    """O que a fila fará ao tomar: `pendente -> em_execucao`, com dono e lease."""
    with arm.execucao.transacao():
        _tomar_sql(arm, item_id, lease_ate, ws, dono)


def _terminar_sql(arm, item_id, estado, resultado, ws):
    arm.tx.execute(
        "UPDATE work_item SET estado = ?, dono = NULL, lease_expira_em = NULL,"
        " resultado_parcial = ? WHERE workspace_id = ? AND work_item_id = ?",
        (estado, json.dumps(resultado) if resultado is not None else None, ws, item_id),
    )


def terminar(arm, ciclo, item_id, estado="concluido", resultado=None, ws=WS_A):
    """O que a fila fará ao terminar: muda o item e registra o RunEvent na mesma transação."""
    item = arm.execucao.obter_work_item(ws, item_id)
    with ciclo.eventos.transacao():
        _terminar_sql(arm, item_id, estado, resultado, ws)
        return ciclo.eventos.registrar_termino_item(
            ws, item["investigation_run_id"], item_id
        )


def executar(arm, ciclo, run_id, *, durante=None, ws=WS_A):
    """Executor mínimo. Devolve os ids dos itens que tomou, em ordem.

    Entre os itens fecha o pedido de pausa ou de cancelamento (`fechar_pedido`); só toma item novo
    com a execução `rodando`. Sem item pendente, conclui. `durante(item_id)` roda no meio do item e
    é onde os testes pedem pausa ou cancelamento.
    """
    tomados = []
    while ciclo.fechar_pedido(ws, run_id).estado == "rodando":
        with ciclo.eventos.transacao():
            if not ciclo.pode_tomar_item(ws, run_id):
                break
            pendentes = [
                i
                for i in arm.execucao.listar_work_items(ws, run_id)
                if i["estado"] == "pendente"
            ]
            if not pendentes:
                ciclo.concluir(ws, run_id)
                break
            item_id = pendentes[0]["work_item_id"]
            _tomar_sql(arm, item_id, "2026-12-01T13:00:00+00:00", ws)
        tomados.append(item_id)
        if durante is not None:
            durante(item_id)
        terminar(arm, ciclo, item_id, resultado={"item": item_id}, ws=ws)
    return tomados


class CapturaLog:
    """Handler no logger `sift.execucao` que formata como a produção (JSON, com redação)."""

    def __init__(self) -> None:
        self.linhas: list[dict] = []
        outer = self

        class _H(logging.Handler):
            def emit(self, record):
                outer.linhas.append(json.loads(outer._formatador.format(record)))

        self._formatador = FormatadorJSON()
        self._handler = _H()
        self._handler.addFilter(FiltroRedacao())
        self._logger = logging.getLogger("sift.execucao")

    def __enter__(self):
        self._nivel = self._logger.level
        self._logger.setLevel(logging.INFO)
        self._logger.addHandler(self._handler)
        return self

    def __exit__(self, *_):
        self._logger.removeHandler(self._handler)
        self._logger.setLevel(self._nivel)
