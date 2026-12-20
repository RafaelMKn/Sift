"""Critério (c) da #148: pausar, cancelar e retomar uma tarefa pelas rotas, e as recusas no padrão da API."""

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    URL_A,
    URL_B,
    URL_C,
    Buscador,
    esperar,
    eventos_do_banco,
    itens_do_banco,
    ligar,
)
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402
from test_web import _buscador_falso, _esperar  # noqa: E402

CSV = f"id,url\n1,{URL_A}\n2,{URL_B}\n3,{URL_C}\n".encode()


def _upload(cliente, conteudo=CSV):
    return cliente.post(
        "/api/tarefas/lote/upload", files={"arquivo": ("leads.csv", conteudo)}
    )


def _estado(cliente, id_):
    return cliente.get(f"/api/tarefas/{id_}").json()["estado_execucao"]


def _terminar(cliente, id_, estados):
    esperar(lambda: _estado(cliente, id_) in estados)
    return cliente.get(f"/api/tarefas/{id_}").json()


@pytest.fixture
def buscador():
    b = Buscador(parar_na=1)
    yield b
    b.liberar.set()  # nada fica preso se o teste falhar antes de liberar


@pytest.fixture
def cliente(tmp_path, buscador):
    tarefas = Tarefas(
        tmp_path / "saida",
        fabrica_buscador=buscador,
        verificar_fn=VerificadorFalso(),
        execucao=ligar(tmp_path),
    )
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as c:
        yield c


def test_cancelar_em_andamento_impede_novas_coletas(cliente, buscador, tmp_path):
    tarefa = _upload(cliente).json()
    assert buscador.chegou.wait(10)

    resposta = cliente.post(f"/api/tarefas/{tarefa['id']}/cancelar")
    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["estado"] == "cancelando"
    assert resposta.json()["id"] == tarefa["id"]
    buscador.liberar.set()

    fim = _terminar(cliente, tarefa["id"], ("cancelada",))
    # As rotas de sempre mostram a cancelada como falha do contrato legado; o estado real vai ao lado.
    assert fim["estado"] == "falhou" and fim["estado_execucao"] == "cancelada"
    assert fim["terminada_em"] is not None and fim["erro"] == "Tarefa cancelada"
    assert buscador.urls == [URL_A]  # a coleta em curso terminou; nenhuma outra começou
    estados = [i["estado"] for i in itens_do_banco(tmp_path, tarefa["id"])]
    assert estados.count("concluido") == 2  # preparar + a coleta em curso
    assert estados.count("pendente") == 5  # 2 coletas e 3 verificações
    lote = cliente.get("/api/lotes").json()["lotes"][0]
    assert lote["estado"] == "falhou" and lote["erro"] == "Tarefa cancelada"
    assert cliente.get("/api/lotes").json()["ativo"] is None
    assert cliente.get("/api/fila").json()["lojas"] == []

    repetido = cliente.post(f"/api/tarefas/{tarefa['id']}/cancelar")
    assert repetido.status_code == 409, repetido.text
    assert "cancelada" in repetido.json()["detail"]
    assert buscador.urls == [URL_A]


def test_cancelada_libera_o_lote_para_um_novo_envio(cliente, buscador):
    tarefa = _upload(cliente).json()
    assert buscador.chegou.wait(10)
    assert _upload(cliente).status_code == 409
    cliente.post(f"/api/tarefas/{tarefa['id']}/cancelar")
    buscador.liberar.set()
    _terminar(cliente, tarefa["id"], ("cancelada",))
    assert _upload(cliente).status_code == 202


def test_pausar_e_retomar_nao_repete_itens_concluidos(cliente, buscador, tmp_path):
    tarefa = _upload(cliente).json()
    assert buscador.chegou.wait(10)

    pausada = cliente.post(f"/api/tarefas/{tarefa['id']}/pausar")
    assert pausada.status_code == 200, pausada.text
    assert pausada.json()["estado"] == "pausando"
    buscador.liberar.set()
    parada = _terminar(cliente, tarefa["id"], ("pausada",))
    assert parada["etapa"] == "Pausada" and parada["terminada_em"] is None
    assert buscador.urls == [URL_A]
    # Uma tarefa pausada ainda segura o lote: não se pode começar outro.
    assert _upload(cliente).status_code == 409
    assert cliente.get("/api/lotes").json()["lotes"][0]["estado"] == "rodando"

    retomada = cliente.post(f"/api/tarefas/{tarefa['id']}/retomar")
    assert retomada.status_code == 200, retomada.text
    fim = _esperar(cliente, tarefa["id"])
    assert fim["estado"] == "concluida", fim
    assert buscador.urls == [URL_A, URL_B, URL_C]  # a primeira não foi repetida
    assert (fim["feitos"], fim["total"]) == (6, 6)
    nomes = [e["evento"] for e in eventos_do_banco(tmp_path, tarefa["id"])]
    assert nomes.count("execucao_pausa_pedida") == nomes.count("execucao_pausada") == 1
    assert nomes.count("execucao_retomada") == 1 and nomes[-1] == "execucao_concluida"
    assert nomes.count("item_concluido") == 7  # cada item termina uma vez só


def test_cancelar_tarefa_na_fila_nao_chega_a_coletar(tmp_path, buscador):
    tarefas = Tarefas(
        tmp_path / "saida",
        fabrica_buscador=buscador,
        verificar_fn=VerificadorFalso(),
        execucao=ligar(tmp_path),
    )
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as cliente:
        primeira = cliente.post("/api/tarefas/consulta", json={"url": URL_A}).json()
        assert buscador.chegou.wait(10)
        segunda = cliente.post("/api/tarefas/consulta", json={"url": URL_B}).json()
        assert segunda["estado"] == "na_fila"

        resposta = cliente.post(f"/api/tarefas/{segunda['id']}/cancelar")
        assert resposta.status_code == 200, resposta.text
        assert resposta.json()["estado"] == "cancelada"
        buscador.liberar.set()
        assert _terminar(cliente, primeira["id"], ("concluida",))["erro"] is None
        esperar(lambda: not tarefas._exec._work_queue.qsize())  # noqa: SLF001
        assert buscador.urls == [URL_A]
        assert _estado(cliente, segunda["id"]) == "cancelada"


def test_recusas_nao_mudam_nada_no_banco(cliente, buscador, tmp_path):
    tarefa = _upload(cliente).json()
    assert buscador.chegou.wait(10)
    antes = (
        eventos_do_banco(tmp_path, tarefa["id"]),
        itens_do_banco(tmp_path, tarefa["id"]),
    )
    # `retomar` só vale para uma tarefa pausada.
    recusada = cliente.post(f"/api/tarefas/{tarefa['id']}/retomar")
    assert recusada.status_code == 409, recusada.text
    assert set(recusada.json()) == {"detail"} and "rodando" in recusada.json()["detail"]
    assert (
        eventos_do_banco(tmp_path, tarefa["id"]),
        itens_do_banco(tmp_path, tarefa["id"]),
    ) == antes
    buscador.liberar.set()
    fim = _esperar(cliente, tarefa["id"])
    assert fim["estado"] == "concluida"
    for acao in ("pausar", "cancelar", "retomar"):
        resposta = cliente.post(f"/api/tarefas/{tarefa['id']}/{acao}")
        assert resposta.status_code == 409, (acao, resposta.text)
        assert "concluida" in resposta.json()["detail"]
    assert _estado(cliente, tarefa["id"]) == "concluida"


@pytest.mark.parametrize("acao", ["pausar", "cancelar", "retomar"])
def test_tarefa_desconhecida_retorna_404(cliente, acao):
    resposta = cliente.post(f"/api/tarefas/naoexiste/{acao}")
    assert resposta.status_code == 404, resposta.text
    assert resposta.json() == {"detail": "Tarefa não encontrada"}


@pytest.mark.parametrize("acao", ["pausar", "cancelar", "retomar"])
def test_sem_execucao_duravel_recusa_com_409_e_desconhecida_com_404(tmp_path, acao):
    tarefas = Tarefas(
        tmp_path, fabrica_buscador=_buscador_falso, verificar_fn=VerificadorFalso()
    )
    app = criar_app(tmp_path, dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as cliente:
        assert cliente.post(f"/api/tarefas/naoexiste/{acao}").status_code == 404
        criada = cliente.post("/api/tarefas/consulta", json={"url": URL_A}).json()
        resposta = cliente.post(f"/api/tarefas/{criada['id']}/{acao}")
        assert resposta.status_code == 409, resposta.text
        assert "execução durável" in resposta.json()["detail"]
        assert _esperar(cliente, criada["id"])["estado"] == "concluida"


def test_rotas_novas_aceitam_so_post(cliente):
    for acao in ("pausar", "cancelar", "retomar"):
        assert cliente.get(f"/api/tarefas/abc/{acao}").status_code == 405
