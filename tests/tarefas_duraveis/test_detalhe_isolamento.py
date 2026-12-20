"""Critério 5 da #211: isolamento por Workspace e recusas das rotas de detalhe, uma a uma."""

import pytest

pytest.importorskip("fastapi")
from apoio import URL_A, Buscador, esperar, ligar  # noqa: E402
from apoio_detalhe import contar_tabelas, portas, semear, todos_os_estados  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402
from raio_x.web.tarefas_duraveis import MENSAGEM_NAO_ENCONTRADA, MENSAGEM_SEM_DETALHE  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402

ROTAS = [
    ("GET", "/api/tarefas/{id}"),
    ("GET", "/api/tarefas/{id}/eventos"),
    ("GET", "/api/tarefas/{id}/itens"),
    ("POST", "/api/tarefas/{id}/duplicar"),
]


def _contar(tmp_path):
    return contar_tabelas(tmp_path)


@pytest.fixture
def cliente(tmp_path):
    tarefas = Tarefas(
        tmp_path / "saida",
        fabrica_buscador=Buscador(),
        verificar_fn=VerificadorFalso(),
        execucao=ligar(tmp_path),
    )
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize(("metodo", "rota"), ROTAS)
def test_id_de_outro_workspace_e_404_nas_quatro_rotas(cliente, tmp_path, metodo, rota):
    semear(tmp_path, "run-alheia", todos_os_estados(), ws="outro")
    antes = _contar(tmp_path)
    resposta = cliente.request(metodo, rota.format(id="run-alheia"))
    assert resposta.status_code == 404, resposta.text
    assert resposta.json() == {"detail": MENSAGEM_NAO_ENCONTRADA}
    assert _contar(tmp_path) == antes  # a recusa não grava nada


@pytest.mark.parametrize(("metodo", "rota"), ROTAS)
def test_id_inexistente_e_404_nas_quatro_rotas(cliente, tmp_path, metodo, rota):
    antes = _contar(tmp_path)
    resposta = cliente.request(metodo, rota.format(id="nao-existe"))
    assert resposta.status_code == 404, resposta.text
    assert resposta.json() == {"detail": MENSAGEM_NAO_ENCONTRADA}
    assert _contar(tmp_path) == antes


@pytest.mark.parametrize(("metodo", "rota"), ROTAS[1:])
def test_execucao_que_nao_e_tarefa_da_web_e_404(cliente, tmp_path, metodo, rota):
    with portas(tmp_path) as (_, ciclo, _):
        ciclo.criar_avulsa("beta", investigation_run_id="run-sem-preparo")
    resposta = cliente.request(metodo, rota.format(id="run-sem-preparo"))
    assert resposta.status_code == 404, resposta.text


def test_os_itens_e_eventos_do_id_alheio_nao_vazam_nem_com_a_mesma_chave(
    cliente, tmp_path
):
    """Dois Workspaces com o mesmo id de execução: cada um vê só os itens e eventos dele."""
    semear(tmp_path, "run-comum", todos_os_estados(), ws="outro")
    semear(tmp_path, "run-comum", [("coletar", URL_A, "1:L1", "pendente")])
    itens = cliente.get("/api/tarefas/run-comum/itens").json()["itens"]
    assert [i["acao"] for i in itens] == ["preparar", "coletar"]
    eventos = cliente.get("/api/tarefas/run-comum/eventos").json()["eventos"]
    assert [e["evento"] for e in eventos] == ["execucao_criada", "execucao_iniciada"]


@pytest.fixture
def cliente_em_memoria(tmp_path):
    """Sem execução durável (`criar_app` sem `execucao`): as tarefas moram na memória."""
    tarefas = Tarefas(
        tmp_path / "saida", fabrica_buscador=Buscador(), verificar_fn=VerificadorFalso()
    )
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize(("metodo", "rota"), ROTAS[1:])
def test_execucao_duravel_desligada_e_409_e_id_desconhecido_segue_404(
    cliente_em_memoria, metodo, rota
):
    c = cliente_em_memoria
    id_ = c.post("/api/tarefas/consulta", json={"url": URL_A}).json()["id"]
    esperar(
        lambda: c.get(f"/api/tarefas/{id_}").json()["estado"] in ("concluida", "falhou")
    )
    resposta = c.request(metodo, rota.format(id=id_))
    assert resposta.status_code == 409, resposta.text
    assert resposta.json() == {"detail": MENSAGEM_SEM_DETALHE}
    assert c.request(metodo, rota.format(id="nao-existe")).status_code == 404
    assert len(c.get("/api/tarefas").json()) == 1  # o 409 do duplicar não criou tarefa
