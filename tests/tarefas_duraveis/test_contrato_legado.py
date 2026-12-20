"""Critério (a) da #148, rodada 2 do QA: o que as rotas de sempre devolvem continua dentro do contrato legado.

O cliente de hoje (`web/src/api.ts`) só conhece quatro estados de tarefa, e a listagem não tinha teto.
As rotas novas (pausar, cancelar, retomar) podem trazer o estado durável completo.
"""

import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    URL_A,
    URL_B,
    Buscador,
    esperar,
    ligar,
    montar,
)
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.execucao.ciclo import Ciclo  # noqa: E402
from raio_x.execucao.fila import Fila  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402

API_TS = Path(__file__).resolve().parents[2] / "web" / "src" / "api.ts"
CSV = f"id,url\n1,{URL_A}\n2,{URL_B}\n".encode()


def _estados_do_cliente() -> set[str]:
    """Os estados que `interface Tarefa` de `api.ts` aceita."""
    fonte = API_TS.read_text(encoding="utf-8")
    bloco = fonte[fonte.index("export interface Tarefa {") :]
    uniao = re.search(r"estado:\s*((?:\"\w+\"\s*\|?\s*)+);", bloco)
    assert uniao, "não achei a união de estados de Tarefa em api.ts"
    return set(re.findall(r"\"(\w+)\"", uniao.group(1)))


@pytest.fixture
def buscador():
    b = Buscador(parar_na=1)
    yield b
    b.liberar.set()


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


def _lido(cliente, id_):
    """O que o cliente vê no detalhe; a mesma tarefa na listagem também só traz estados dele."""
    detalhe = cliente.get(f"/api/tarefas/{id_}").json()
    assert detalhe["estado"] in _estados_do_cliente()
    for t in cliente.get("/api/tarefas").json():
        assert t["estado"] in _estados_do_cliente(), t
    return detalhe


def test_o_contrato_do_cliente_tem_quatro_estados():
    assert _estados_do_cliente() == {"na_fila", "rodando", "concluida", "falhou"}


def test_rotas_de_sempre_so_trazem_estados_que_o_cliente_conhece(cliente, buscador):
    aceitos = _estados_do_cliente()
    tarefa = cliente.post(
        "/api/tarefas/lote/upload", files={"arquivo": ("leads.csv", CSV)}
    ).json()
    id_ = tarefa["id"]
    assert buscador.chegou.wait(10)
    vistos = {}

    def ver(rotulo, esperado_legado, esperado_real):
        t = _lido(cliente, id_)
        vistos[rotulo] = (t["estado"], t["estado_execucao"])
        assert t["estado"] in aceitos
        assert (t["estado"], t["estado_execucao"]) == (esperado_legado, esperado_real)
        return t

    ver("rodando", "rodando", "rodando")
    pausando = cliente.post(f"/api/tarefas/{id_}/pausar").json()
    assert pausando["estado"] == "pausando"  # rota nova: estado durável completo
    ver("pausando", "rodando", "pausando")
    buscador.liberar.set()
    esperar(lambda: _lido(cliente, id_)["estado_execucao"] == "pausada")
    pausada = ver(
        "pausada", "na_fila", "pausada"
    )  # não terminal: o cliente segue consultando
    assert pausada["terminada_em"] is None and pausada["erro"] is None
    cliente.post(f"/api/tarefas/{id_}/retomar")
    esperar(lambda: _lido(cliente, id_)["estado_execucao"] == "concluida")
    ver("concluida", "concluida", "concluida")
    assert set(vistos) == {"rodando", "pausando", "pausada", "concluida"}


def test_cancelada_aparece_como_falha_terminal_com_o_motivo(cliente, buscador):
    aceitos = _estados_do_cliente()
    tarefa = cliente.post("/api/tarefas/consulta", json={"url": URL_A}).json()
    assert buscador.chegou.wait(10)
    cancelando = cliente.post(f"/api/tarefas/{tarefa['id']}/cancelar").json()
    assert cancelando["estado"] == "cancelando"  # rota nova: estado durável completo
    assert _lido(cliente, tarefa["id"])["estado"] == "rodando"
    # A cancelada na fila (nunca rodou) também sai como falha terminal.
    segunda = cliente.post("/api/tarefas/consulta", json={"url": URL_B}).json()
    resposta = cliente.post(f"/api/tarefas/{segunda['id']}/cancelar").json()
    assert resposta["estado"] == "cancelada"
    buscador.liberar.set()
    esperar(lambda: _lido(cliente, tarefa["id"])["estado_execucao"] == "cancelada")
    fim = _lido(cliente, tarefa["id"])
    assert fim["estado"] == "falhou" and fim["estado"] in aceitos
    assert fim["erro"] == "Tarefa cancelada" and fim["terminada_em"] is not None
    assert fim["resultado_id"] is None
    visto = _lido(cliente, segunda["id"])
    assert visto["estado"] == "falhou" and visto["erro"] == "Tarefa cancelada"


def _semear_consultas(tmp_path, total):
    """`total` tarefas de consulta na fila, criadas numa só transação (sem executor)."""
    execucao = ligar(tmp_path)
    ids = [f"semente{n:05d}" for n in range(total)]
    with execucao.abrir() as porta:
        ciclo = Ciclo(porta, agora=execucao.relogio)
        fila = Fila(porta, execucao.workspace_id, relogio=execucao.relogio)
        with ciclo.eventos.transacao():
            for n, id_ in enumerate(ids):
                ciclo.criar_avulsa(execucao.workspace_id, investigation_run_id=id_)
                fila.enfileirar(
                    id_, "preparar", "consulta", f"C{n}", limite_tentativas=2
                )
    return execucao, ids


@pytest.mark.parametrize("total", [1, 499, 500, 501, 1000, 1001])
def test_listagem_legada_traz_todas_as_tarefas_sem_teto(tmp_path, total):
    execucao, ids = _semear_consultas(tmp_path, total)
    tarefas = montar(tmp_path, execucao)
    listadas = tarefas.listar()
    assert len(listadas) == total and {t["id"] for t in listadas} == set(ids)
    chaves = [(t["criada_em"], t["id"]) for t in listadas]
    assert chaves == sorted(
        chaves, reverse=True
    )  # da mais nova para a mais antiga, sem repetir
    assert {t["estado"] for t in listadas} == {"na_fila"}
    assert (
        tarefas.obter(ids[0])["id"] == ids[0]
    )  # a mais antiga também abre pelo detalhe
    tarefas._exec.shutdown(wait=False, cancel_futures=True)  # noqa: SLF001
