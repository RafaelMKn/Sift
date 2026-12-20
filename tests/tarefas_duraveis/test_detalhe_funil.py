"""Critério 3 da #211: o campo opcional `funil` de `GET /api/tarefas/{id}`, igual ao banco."""

import pytest

pytest.importorskip("fastapi")
from apoio import URL_A, URL_B, URL_C, Buscador, esperar, ligar  # noqa: E402
from apoio_detalhe import linhas, portas, semear, todos_os_estados  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.execucao.modelo import ESTADOS_DO_ITEM  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402

CSV = f"id,url\n1,{URL_A}\n2,{URL_B}\n3,{URL_C}\n".encode()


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


def _funil_do_banco(tmp_path, run_id):
    """A contagem por estado dos itens `coletar` e `verificar`, direto do banco (sem o `preparar`)."""
    contagem = dict.fromkeys(ESTADOS_DO_ITEM, 0)
    for estado, quantidade in linhas(
        tmp_path,
        "SELECT estado, COUNT(*) FROM work_item WHERE investigation_run_id = ?"
        " AND acao IN ('coletar', 'verificar') GROUP BY estado",
        (run_id,),
    ):
        contagem[estado] = quantidade
    return contagem


def test_funil_e_igual_ao_banco_nos_cinco_estados_e_soma_o_total(cliente, tmp_path):
    semear(tmp_path, "run-a", todos_os_estados())
    tarefa = cliente.get("/api/tarefas/run-a").json()
    assert tarefa["funil"] == _funil_do_banco(tmp_path, "run-a")
    assert tarefa["funil"] == {
        "pendente": 2,
        "em_execucao": 1,
        "concluido": 2,
        "falhou": 1,
        "cancelado": 1,
    }
    assert list(tarefa["funil"]) == list(
        ESTADOS_DO_ITEM
    )  # os cinco, sempre, nesta ordem
    assert sum(tarefa["funil"].values()) == tarefa["total"] == 7
    assert tarefa["funil"]["concluido"] == tarefa["feitos"] == 2


def test_o_preparar_nao_entra_no_funil(cliente, tmp_path):
    semear(tmp_path, "run-a", [("coletar", URL_A, "1:L1", "pendente")])
    tarefa = cliente.get("/api/tarefas/run-a").json()
    # O preparar está concluído no banco e ficou de fora, como em `feitos` e `total`.
    assert linhas(
        tmp_path,
        "SELECT COUNT(*) FROM work_item WHERE investigation_run_id = 'run-a' AND estado = 'concluido'",
    ) == [(1,)]
    assert tarefa["funil"]["concluido"] == tarefa["feitos"] == 0
    assert tarefa["funil"]["pendente"] == tarefa["total"] == 1


def test_funil_de_uma_execucao_nao_conta_itens_de_outra(cliente, tmp_path):
    semear(tmp_path, "run-a", todos_os_estados())
    semear(tmp_path, "run-b", [("coletar", URL_B, "1:L1", "falhou")])
    assert cliente.get("/api/tarefas/run-a").json()["funil"]["falhou"] == 1
    funil_b = cliente.get("/api/tarefas/run-b").json()["funil"]
    assert funil_b == {
        "pendente": 0,
        "em_execucao": 0,
        "concluido": 0,
        "falhou": 1,
        "cancelado": 0,
    }


def test_funil_de_um_lote_real_acompanha_o_banco_e_fecha_em_total(cliente, tmp_path):
    id_ = cliente.post(
        "/api/tarefas/lote/upload", files={"arquivo": ("leads.csv", CSV)}
    ).json()["id"]
    esperar(
        lambda: (
            cliente.get(f"/api/tarefas/{id_}").json()["estado_execucao"] == "concluida"
        )
    )
    tarefa = cliente.get(f"/api/tarefas/{id_}").json()
    assert tarefa["funil"] == _funil_do_banco(tmp_path, id_)
    assert tarefa["funil"]["concluido"] == 6 == tarefa["total"] == tarefa["feitos"]
    assert sum(tarefa["funil"].values()) == tarefa["total"]


def test_funil_ausente_enquanto_a_execucao_nao_saiu_da_fila(cliente, tmp_path):
    """Antes de iniciar, `total` é 0 (contrato legado) e a soma do funil não poderia igualá-lo: o campo some."""
    semear(tmp_path, "run-fila", todos_os_estados(), iniciar=False)
    tarefa = cliente.get("/api/tarefas/run-fila").json()
    assert tarefa["estado_execucao"] == "na_fila" and tarefa["total"] == 0
    assert "funil" not in tarefa


def test_funil_so_no_detalhe_e_a_listagem_e_as_rotas_de_controle_nao_mudam(
    cliente, tmp_path
):
    semear(tmp_path, "run-a", todos_os_estados())
    assert all("funil" not in t for t in cliente.get("/api/tarefas").json())
    pausada = cliente.post("/api/tarefas/run-a/pausar")
    assert pausada.status_code == 200 and "funil" not in pausada.json()


def test_funil_acompanha_um_item_que_muda_de_estado(cliente, tmp_path):
    semear(tmp_path, "run-a", todos_os_estados())
    antes = cliente.get("/api/tarefas/run-a").json()["funil"]
    with portas(tmp_path) as (_, _, fila):
        item = fila.tomar("outro", investigation_run_id="run-a")
        assert item is not None
        fila.concluir(item, resultado={})
    depois = cliente.get("/api/tarefas/run-a").json()
    assert depois["funil"]["pendente"] == antes["pendente"] - 1
    assert depois["funil"]["concluido"] == antes["concluido"] + 1
    assert sum(depois["funil"].values()) == depois["total"]


def test_sem_execucao_duravel_nao_ha_funil(tmp_path):
    tarefas = Tarefas(
        tmp_path / "saida", fabrica_buscador=Buscador(), verificar_fn=VerificadorFalso()
    )
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as c:
        id_ = c.post("/api/tarefas/consulta", json={"url": URL_A}).json()["id"]
        esperar(
            lambda: (
                c.get(f"/api/tarefas/{id_}").json()["estado"] in ("concluida", "falhou")
            )
        )
        assert "funil" not in c.get(f"/api/tarefas/{id_}").json()
