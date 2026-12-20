"""Rodadas 3 e 4 do QA: o lote ativo só passa a ser um lote cuja execução termina `concluida` no banco.

O histórico grava a conclusão e o ponteiro numa escrita só, logo antes da transição durável; se a
transição perde (um pedido de outro app) ou falha, a conclusão e o ponteiro são desfeitos. Enquanto a
transição não confirma, a rota de ativação recusa o lote: ela decide pelo banco, não pelo histórico.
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
    execucao_do_banco,
    ligar,
    montar,
)
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.execucao.ciclo import Ciclo  # noqa: E402
from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402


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


def _cliente(tmp_path, tarefas):
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    return TestClient(app)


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


@pytest.mark.parametrize("apps", [1, 2], ids=["uma_instancia", "duas_instancias"])
def test_rota_de_ativacao_recusa_o_lote_ate_a_transicao_duravel(
    tmp_path, monkeypatch, apps
):
    """O histórico já diz `concluido`, mas a execução ainda está `rodando`: a rota decide pelo banco."""
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = (
        primeiro
        if apps == 1
        else montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    )
    chegou, soltar = threading.Event(), threading.Event()
    original = Ciclo.concluir

    def suspensa(self, *args, **kwargs):
        chegou.set()
        assert soltar.wait(10), "o teste não liberou a transição"
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Ciclo, "concluir", suspensa)
    with _cliente(tmp_path, segundo) as cliente:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        lote = tarefa["lote_id"]
        assert chegou.wait(10)  # o histórico foi gravado; a transição ainda não
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "rodando"
        recusa = cliente.post(f"/api/lotes/{lote}/ativar")
        assert recusa.status_code == 409, recusa.text
        assert recusa.json()["detail"] == f"O lote {lote} ainda não está concluído."

        soltar.set()
        assert esperar_estado(primeiro, tarefa["id"])["estado"] == "concluida"
        aceita = cliente.post(f"/api/lotes/{lote}/ativar")
        assert aceita.status_code == 200, aceita.text
        assert cliente.get("/api/lotes").json()["ativo"] == lote
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def test_transicao_que_perde_desfaz_o_lote_e_recusa_a_ativacao(tmp_path, monkeypatch):
    """Com a transição suspensa, outro app cancela: o lote volta a `rodando` e termina `falhou`."""
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    antigo = _lote_concluido(tmp_path, primeiro)
    chegou, soltar = threading.Event(), threading.Event()
    original = Ciclo.concluir

    def suspensa(self, *args, **kwargs):
        chegou.set()
        assert soltar.wait(10), "o teste não liberou a transição"
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Ciclo, "concluir", suspensa)
    with _cliente(tmp_path, segundo) as cliente:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        assert chegou.wait(10)
        assert segundo.cancelar(tarefa["id"])["estado"] == "cancelando"
        soltar.set()
        esperar_estado(primeiro, tarefa["id"], ("cancelada",))
        assert _estados_dos_lotes(tmp_path)[tarefa["lote_id"]] == (
            "falhou",
            "Tarefa cancelada",
        )
        assert _ativo(tmp_path) == antigo
        assert cliente.get("/api/lotes").json()["ativo"] == antigo
        assert cliente.post(f"/api/lotes/{tarefa['lote_id']}/ativar").status_code == 409
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001
