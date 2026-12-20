"""Rodadas 3 a 6 do QA do #192, agora sobre o banco (#195): o lote ativo é um lote concluído no banco.

A transição `concluida`, o lote `concluido` e o ponteiro do lote ativo confirmam na MESMA transação.
Quem perde a corrida (um pedido de outro app, uma segunda instância que conclui a mesma execução, um
erro na transição) não grava nada: não há estado provisório para a rota de ativação ou para outra
instância lerem. Estes casos usam duas instâncias na mesma thread de teste; os mesmos cenários com
processos separados e sem janela estão em `test_lotes_processos.py`.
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
from raio_x.web import tarefas_duraveis  # noqa: E402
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


def _parar_antes_de_concluir(monkeypatch):
    """Para a primeira passada que chega ao fim dos itens, antes da transação de conclusão."""
    chegou, seguir = threading.Event(), threading.Event()
    original = tarefas_duraveis._Passada._concluir  # noqa: SLF001

    def parar(passada, *args, **kwargs):
        if not chegou.is_set():  # só a primeira, a do dono original
            chegou.set()
            assert seguir.wait(10), "o teste não liberou o dono original"
        return original(passada, *args, **kwargs)

    monkeypatch.setattr(tarefas_duraveis._Passada, "_concluir", parar)  # noqa: SLF001
    return chegou, seguir


@pytest.mark.parametrize("anterior", [False, True], ids=["sem_ativo", "com_ativo"])
def test_cancelamento_de_outro_app_antes_da_conclusao_nao_ativa_o_lote(
    tmp_path, monkeypatch, anterior
):
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    antigo = _lote_concluido(tmp_path, primeiro) if anterior else None
    chegou, seguir = _parar_antes_de_concluir(monkeypatch)
    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert chegou.wait(10)  # a conclusão está parada antes da transação
    assert segundo.cancelar(tarefa["id"])["estado"] == "cancelando"
    seguir.set()

    fim = esperar_estado(primeiro, tarefa["id"], ("cancelada",))
    assert fim["estado_execucao"] == "cancelada"
    assert _estados_dos_lotes(tmp_path)[tarefa["lote_id"]] == (
        "falhou",
        "Tarefa cancelada",
    )
    assert _ativo(tmp_path) == antigo  # nunca o lote cancelado
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def test_falha_na_transicao_nao_ativa_o_lote(tmp_path, monkeypatch):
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
def test_rota_de_ativacao_recusa_o_lote_ate_a_conclusao(tmp_path, apps):
    """Com a tarefa ainda rodando, o lote não está concluído no banco: a rota recusa."""
    relogio = Relogio()
    buscador = Buscador(parar_na=1)
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), buscador)
    segundo = (
        primeiro
        if apps == 1
        else montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    )
    with _cliente(tmp_path, segundo) as cliente:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        lote = tarefa["lote_id"]
        assert buscador.chegou.wait(10)  # o item está em curso
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "rodando"
        recusa = cliente.post(f"/api/lotes/{lote}/ativar")
        assert recusa.status_code == 409, recusa.text
        assert recusa.json()["detail"] == f"O lote {lote} ainda não está concluído."

        buscador.liberar.set()
        assert esperar_estado(primeiro, tarefa["id"])["estado"] == "concluida"
        aceita = cliente.post(f"/api/lotes/{lote}/ativar")
        assert aceita.status_code == 200, aceita.text
        assert cliente.get("/api/lotes").json()["ativo"] == lote
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def test_ativacao_durante_a_transacao_de_conclusao_espera_o_commit(
    tmp_path, monkeypatch
):
    """A conclusão está aberta (suspensa dentro da transação): quem ativa só enxerga o lote depois do COMMIT."""
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    chegou, soltar = threading.Event(), threading.Event()
    original = Ciclo.concluir

    def suspensa(self, *args, **kwargs):
        resultado = original(self, *args, **kwargs)
        chegou.set()
        assert soltar.wait(10), "o teste não liberou a transação"
        return resultado

    monkeypatch.setattr(Ciclo, "concluir", suspensa)
    with _cliente(tmp_path, segundo) as cliente:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        lote = tarefa["lote_id"]
        assert chegou.wait(10)  # a transição foi gravada, mas ainda não confirmada
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "rodando"
        assert cliente.get("/api/lotes").json()["ativo"] is None  # nada provisório
        resposta: list = []
        ativando = threading.Thread(
            target=lambda: resposta.append(cliente.post(f"/api/lotes/{lote}/ativar"))
        )
        ativando.start()
        soltar.set()
        ativando.join(30)
        assert resposta[0].status_code in (200, 409), resposta[0].text
        # O lote só é ativável depois do COMMIT: 200 se a ativação entrou depois dele; 409 se entrou antes.
        assert esperar_estado(primeiro, tarefa["id"])["estado"] == "concluida"
        if resposta[0].status_code == 409:
            assert cliente.post(f"/api/lotes/{lote}/ativar").status_code == 200
        assert cliente.get("/api/lotes").json()["ativo"] == lote
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


@pytest.mark.parametrize(
    ("ativacao", "ativo_final"),
    [(None, "novo"), ("rota", "antigo")],
    ids=[
        "outra_conclui_antes_e_ninguem_mexe",
        "outra_conclui_antes_e_ha_ativacao_manual",
    ],
)
def test_dupla_conclusao_nao_toma_o_ponteiro_de_volta_nem_apaga_a_ativacao_manual(
    tmp_path, monkeypatch, ativacao, ativo_final
):
    """Rodadas 5 e 6 do QA: as duas instâncias terminam a mesma execução; a que perde não grava nada.

    O dono original para antes da transação, o adotante conclui a execução, e o dono volta e recebe
    `TransicaoInvalida`: a execução está `concluida`, o lote segue `concluido` e o ponteiro fica onde
    estiver, inclusive sobre uma ativação manual feita no meio da corrida.
    """
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    buscador_adotante = Buscador()
    segundo = montar(tmp_path, ligar(tmp_path, relogio), buscador_adotante)
    antigo = _lote_concluido(tmp_path, primeiro)
    chegou, seguir = _parar_antes_de_concluir(monkeypatch)
    cliente = _cliente(tmp_path, segundo)
    try:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        novo = tarefa["lote_id"]
        assert chegou.wait(10)
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "rodando"
        assert tarefa["id"] in segundo.na_subida().retomadas
        segundo._exec.shutdown(wait=True)  # noqa: SLF001
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "concluida"
        assert not buscador_adotante.urls  # a adotante não repetiu a coleta
        assert _ativo(tmp_path) == novo
        if ativacao == "rota":
            assert cliente.post(f"/api/lotes/{antigo}/ativar").status_code == 200
            assert _ativo(tmp_path) == antigo
    finally:
        seguir.set()
        primeiro._exec.shutdown(wait=True)  # noqa: SLF001
        segundo._exec.shutdown(wait=True)  # noqa: SLF001
        cliente.close()

    assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "concluida"
    estados = _estados_dos_lotes(tmp_path)
    assert estados[novo][0] == "concluido"
    assert estados[antigo][0] == "concluido"
    assert _ativo(tmp_path) == {"novo": novo, "antigo": antigo}[ativo_final]
