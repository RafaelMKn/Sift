"""Medição da exportação de ponta a ponta, com a ligação real da `cli` (#509). Só roda quando pedida.

`SIFT_MEDIR_EXPORTACAO=100 uv run pytest -n0 -s tests/investigacao/test_issue_509_medicao.py`

Acima do limite por pedido, só esta medição o levanta: 2.000 é o número que decidiu o limite.

Investiga, analisa e qualifica os Leads de verdade, com a IA simulada, e põe todos na lista. Mede a
prévia e a geração com a marcação, pela rota HTTP, e o tempo que um escritor de outra conexão ficaria
sem gravar em cada uma. Os números saem do cenário conferido: todos entram e todos são marcados.
"""

import gc
import os
import sqlite3
import threading
import time

import pytest
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from test_acionaveis_api import (
    app_ligada,
    ofertas_do_cenario,  # noqa: F401 — fixture
)
from test_issue_471_leitura_em_lote import muitos

from raio_x.cli import ligar_exportacoes, ligar_listas
from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite, pasta_do_banco
from raio_x.exportar import servico as exportar
from raio_x.web.app import criar_app
from raio_x.web.listas import MAXIMO_DE_LEADS

LEADS = int(os.environ.get("SIFT_MEDIR_EXPORTACAO", "0"))
pytestmark = [
    pytest.mark.integracao,
    pytest.mark.skipif(not LEADS, reason="medição sob pedido (SIFT_MEDIR_EXPORTACAO)"),
]


class Sonda(threading.Thread):
    """Tenta abrir uma transação de escrita sem parar e guarda quanto durou cada recusa seguida."""

    def __init__(self, arquivo):
        super().__init__(daemon=True)
        self.arquivo, self.parar, self.presas = arquivo, threading.Event(), []

    def run(self):
        conexao = sqlite3.connect(self.arquivo, isolation_level=None, timeout=0)
        desde = None
        while not self.parar.is_set():
            try:
                conexao.execute("BEGIN IMMEDIATE")
                conexao.execute("ROLLBACK")
                if desde is not None:
                    self.presas.append(time.perf_counter() - desde)
                    desde = None
            except sqlite3.OperationalError:
                desde = desde if desde is not None else time.perf_counter()
            time.sleep(0.001)
        conexao.close()


def medir(nome, arquivo, operacao):
    """O tempo de relógio e de CPU, e o maior trecho com a escrita presa."""
    # O cenário fica vivo neste processo e um servidor não o teria: fora da coleta de lixo.
    gc.collect()
    gc.freeze()
    coletas: list[float] = []

    def cronometrar(fase, info):
        coletas.append(time.perf_counter() if fase == "start" else -time.perf_counter())

    gc.callbacks.append(cronometrar)
    sonda = Sonda(arquivo)
    sonda.start()
    relogio, cpu = time.perf_counter(), time.process_time()
    try:
        resultado = operacao()
    finally:
        relogio, cpu = time.perf_counter() - relogio, time.process_time() - cpu
        gc.callbacks.remove(cronometrar)
        gc.unfreeze()
        sonda.parar.set()
        sonda.join()
    print(
        f"MEDIDA {nome}: relógio {relogio:.2f}s, CPU {cpu:.2f}s, coleta de lixo "
        f"{-sum(coletas):.2f}s, escrita presa: maior {max(sonda.presas, default=0):.2f}s, "
        f"{len(sonda.presas)} trecho(s), carga {os.getloadavg()[0]:.2f}"
    )
    return resultado


def test_issue_509_medicao_da_previa_e_da_geracao(
    tmp_path,
    monkeypatch,
    ofertas_do_cenario,  # noqa: F811
):
    saida = tmp_path / "saida"
    arquivo = pasta_do_banco(saida) / ARQUIVO_TRANSACIONAL
    monkeypatch.setattr(exportar, "LIMITE", max(LEADS, exportar.LIMITE))
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        inicio = time.perf_counter()
        c = muitos(arm, monkeypatch, ofertas_do_cenario, LEADS)
        print(f"MEDIDA cenário com {LEADS}: {time.perf_counter() - inicio:.1f}s")
    cliente = TestClient(app_ligada(saida, c))
    nova = {"list_id": "lista-1", "nome": "Lista sintética", "oferta_id": "oferta"}
    assert cliente.post("/api/listas", json=nova).status_code == 200
    for i in range(0, LEADS, MAXIMO_DE_LEADS):
        leads = [
            {"alvo_tipo": a.tipo, "alvo_id": a.id, "escopo": "geral"}
            for a in c.alvos[i : i + MAXIMO_DE_LEADS]
        ]
        pedido = {"motivo": "selecao", "leads": leads}
        assert cliente.post("/api/listas/lista-1/leads", json=pedido).status_code == 200
    app = criar_app(
        saida,
        dist=saida / "dist",
        listas=ligar_listas(saida, WS),
        exportacoes=ligar_exportacoes(saida, WS, agora=c.agora),
    )
    cliente = TestClient(app)

    previa = medir(
        f"prévia de {LEADS}",
        arquivo,
        lambda: cliente.post(
            "/api/exportacoes/previa", json={"list_id": "lista-1", "leads": None}
        ),
    )
    assert previa.status_code == 200, previa.text
    itens = previa.json()["itens"]
    assert [x["incluido"] for x in itens] == [True] * LEADS
    assert all(x["celulas"]["telefones"] for x in itens), "todo Lead sai com contato"
    assert len({x["celulas"]["telefones"] for x in itens}) == LEADS
    pedido = {
        "list_id": "lista-1",
        "finalidade": "prospeccao_comercial",
        "confirmado": True,
        "leads": [
            {k: x[k] for k in ("alvo_tipo", "alvo_id", "oferta_id", "assinatura")}
            for x in itens
        ],
        "marcar_entregue": True,
    }
    gerada = medir(
        f"geração de {LEADS}",
        arquivo,
        lambda: cliente.post("/api/exportacoes", json=pedido),
    )
    assert gerada.status_code == 200, gerada.text
    corpo = gerada.json()
    assert corpo["entrega"] == {"pedida": True, "marcados": LEADS, "falha": None}
    assert len(corpo["arquivo"]["conteudo"].splitlines()) == LEADS + 1
