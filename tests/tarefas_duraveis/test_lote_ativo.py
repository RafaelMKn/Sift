"""Rodada 3 do QA: o lote ativo é sempre um lote concluído cuja execução está concluída no banco.

A conclusão guarda o lote `concluido` sem ativá-lo, a transição durável decide e só então o lote é
ativado. Se a transição perde (um pedido de outro app) ou falha, o ponteiro ativo não anda.
"""

import threading

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    URL_A,
    Buscador,
    Relogio,
    csv_de,
    esperar_estado,
    ligar,
    montar,
)

from raio_x.execucao.ciclo import Ciclo  # noqa: E402
from raio_x.lotes import HistoricoLotes  # noqa: E402


def _lote_concluido(tmp_path, tarefas):
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert esperar_estado(tarefas, tarefa["id"])["estado"] == "concluida"
    return tarefa["lote_id"]


def _ativo(tmp_path):
    ativo = HistoricoLotes(tmp_path / "saida").ativo()
    return None if ativo is None else ativo["lote_id"]


def _estados_dos_lotes(tmp_path):
    return {
        lote["lote_id"]: (lote["estado"], lote["erro"])
        for lote in HistoricoLotes(tmp_path / "saida").listar()
    }


@pytest.mark.parametrize("anterior", [False, True], ids=["sem_ativo", "com_ativo"])
def test_cancelamento_de_outro_app_antes_da_transicao_nao_ativa_o_lote(
    tmp_path, monkeypatch, anterior
):
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    antigo = _lote_concluido(tmp_path, primeiro) if anterior else None

    chegou, soltar = threading.Event(), threading.Event()
    original = HistoricoLotes.concluir

    def suspensa(self, lote_id):
        if self._saida != (tmp_path / "saida").resolve():  # noqa: SLF001 — só a saída deste teste
            return original(self, lote_id)
        chegou.set()
        assert soltar.wait(10), "o teste não liberou a conclusão"
        return original(self, lote_id)

    monkeypatch.setattr(HistoricoLotes, "concluir", suspensa)
    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert chegou.wait(10)  # a conclusão está parada antes da transição no banco
    assert segundo.cancelar(tarefa["id"])["estado"] == "cancelando"
    soltar.set()

    fim = esperar_estado(primeiro, tarefa["id"], ("cancelada",))
    assert fim["estado_execucao"] == "cancelada"
    assert _estados_dos_lotes(tmp_path)[tarefa["lote_id"]] == (
        "falhou",
        "Tarefa cancelada",
    )
    assert _ativo(tmp_path) == antigo  # nunca o lote cancelado
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def test_falha_na_transicao_depois_do_historico_nao_ativa_o_lote(tmp_path, monkeypatch):
    tarefas = montar(tmp_path)
    antigo = _lote_concluido(tmp_path, tarefas)

    def transicao_que_falha(self, *_args, **_kwargs):
        raise RuntimeError("falha simulada na transição")

    monkeypatch.setattr(Ciclo, "concluir", transicao_que_falha)
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    fim = esperar_estado(tarefas, tarefa["id"])
    assert fim["estado"] == "falhou"
    assert fim["erro"] == "RuntimeError: falha simulada na transição"
    assert _estados_dos_lotes(tmp_path)[tarefa["lote_id"]] == (
        "falhou",
        "RuntimeError: falha simulada na transição",
    )
    assert _ativo(tmp_path) == antigo  # o ponteiro segue no lote anterior
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_lote_so_e_ativado_depois_da_transicao_duravel(tmp_path, monkeypatch):
    tarefas = montar(tmp_path)
    visto = {}
    original = Ciclo.concluir

    def espiar(self, *args, **kwargs):
        visto["ativo_antes"] = _ativo(tmp_path)
        resultado = original(self, *args, **kwargs)
        visto["ativo_logo_depois"] = _ativo(tmp_path)
        return resultado

    monkeypatch.setattr(Ciclo, "concluir", espiar)
    lote = _lote_concluido(tmp_path, tarefas)
    assert visto == {"ativo_antes": None, "ativo_logo_depois": None}
    assert _ativo(tmp_path) == lote
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
