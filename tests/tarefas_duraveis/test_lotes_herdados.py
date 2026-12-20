"""Lotes herdados do JSON (#195, rodada 2): ativação provisória, `tarefa_id` vazio e arquivo apagado.

Cada caso parte de um `historico.json` escrito pela classe que sempre o escreveu (`HistoricoLotes`),
sobre um banco real. Só dados sintéticos (domínios e nomes reservados), sem rede.
"""

import json
from contextlib import closing

import pytest

pytest.importorskip("fastapi")
from apoio import URL_A, WS, csv_de, esperar_estado, montar  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.db.sqlite import ArmazenamentoSqlite  # noqa: E402
from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402

AGORA = "2026-12-20T09:00:00+00:00"


def _arquivo(tmp_path):
    return tmp_path / "saida" / "lotes" / "historico.json"


def _cliente(tmp_path, tarefas):
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    return TestClient(app)


def _execucao_na_fila(tmp_path, run_id):
    with ArmazenamentoSqlite.abrir(tmp_path / "saida" / "banco") as arm:
        assert arm.execucao.inserir_execucao(WS, run_id, "avulsa", None, AGORA)


def _lote_provisorio_herdado(tmp_path):
    """O que a versão anterior deixava na janela entre gravar o histórico e confirmar a tarefa.

    O lote está `concluido` no JSON e ativo, mas a execução ligada a ele (`tarefa_id`) ainda está
    `na_fila` no banco. Devolve o id do lote.
    """
    antigo = HistoricoLotes(tmp_path / "saida")
    base = antigo.registrar("base.csv", 1, 0, "url")
    antigo.concluir(base["lote_id"])
    lote = antigo.registrar("provisorio.csv", 1, 0, "url")
    antigo.atualizar(lote["lote_id"], tarefa_id="exec-herdada-1", estado="rodando")
    antigo.concluir(lote["lote_id"])
    antigo.ativar(base["lote_id"])
    _execucao_na_fila(tmp_path, "exec-herdada-1")
    return lote["lote_id"], base["lote_id"]


# ------------------------------------------------ achado 2: ativação do lote provisório herdado


@pytest.mark.parametrize(
    "com_subida", [False, True], ids=["so_a_rota", "depois_da_subida"]
)
def test_lote_concluido_no_json_com_execucao_nao_terminada_nao_e_ativavel(
    tmp_path, com_subida
):
    provisorio, base = _lote_provisorio_herdado(tmp_path)
    tarefas = montar(tmp_path)
    if com_subida:
        tarefas.na_subida()
    cliente = _cliente(tmp_path, tarefas)
    with closing(
        cliente
    ):  # sem `with`: o lifespan (e a subida) só roda se o teste a chamou
        resposta = cliente.post(f"/api/lotes/{provisorio}/ativar")
        assert resposta.status_code == 409, resposta.text
        assert resposta.json() == {
            "detail": f"O lote {provisorio} ainda não está concluído."
        }
        assert cliente.get("/api/lotes").json()["ativo"] == base  # o ponteiro não mexeu
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_lote_herdado_sem_execucao_no_banco_continua_ativavel_pelo_estado_do_lote(
    tmp_path,
):
    """Lote de antes da execução durável: a tarefa nunca existiu aqui, vale o estado do lote."""
    antigo = HistoricoLotes(tmp_path / "saida")
    a = antigo.registrar("a.csv", 1, 0, "url")
    antigo.atualizar(a["lote_id"], tarefa_id="tarefa-de-antes", estado="rodando")
    antigo.concluir(a["lote_id"])
    b = antigo.registrar("b.csv", 1, 0, "url")
    antigo.atualizar(b["lote_id"], tarefa_id="outra-de-antes", estado="rodando")
    antigo.concluir(b["lote_id"])
    tarefas = montar(tmp_path)
    cliente = _cliente(tmp_path, tarefas)
    with closing(cliente):
        assert cliente.post(f"/api/lotes/{a['lote_id']}/ativar").status_code == 200
        assert cliente.get("/api/lotes").json()["ativo"] == a["lote_id"]
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_lote_herdado_volta_a_ser_ativavel_quando_a_execucao_conclui(tmp_path):
    """Lote concluído herdado, execução concluída de verdade: o caminho normal segue aberto."""
    primeiro = montar(tmp_path)
    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert esperar_estado(primeiro, tarefa["id"])["estado"] == "concluida"
    segundo = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert esperar_estado(primeiro, segundo["id"])["estado"] == "concluida"
    cliente = _cliente(tmp_path, primeiro)
    with closing(cliente):
        resposta = cliente.post(f"/api/lotes/{tarefa['lote_id']}/ativar")
        assert resposta.status_code == 200, resposta.text
        assert cliente.get("/api/lotes").json()["ativo"] == tarefa["lote_id"]
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001


# ------------------------------------------------ achado 3: `tarefa_id` vazio no histórico legado


def test_historico_legado_com_tarefa_id_vazio_importa_igual_junto_dos_outros(tmp_path):
    antigo = HistoricoLotes(tmp_path / "saida")
    a = antigo.registrar("a.csv", 3, 1, "url")
    antigo.atualizar(a["lote_id"], tarefa_id="tarefa-de-antes", estado="rodando")
    antigo.concluir(a["lote_id"])
    vazio = antigo.registrar("vazio.csv", 2, 0, "url")
    antigo.atualizar(vazio["lote_id"], tarefa_id="")
    c = antigo.registrar("c.csv", 1, 0, "website")
    antes = antigo.listar()
    assert {x["lote_id"]: x["tarefa_id"] for x in antes} == {
        a["lote_id"]: "tarefa-de-antes",
        vazio["lote_id"]: "",
        c["lote_id"]: None,
    }
    assert [x["lote_id"] for x in antes if x["ativo"]] == [a["lote_id"]]

    tarefas = montar(tmp_path)
    cliente = _cliente(tmp_path, tarefas)
    with closing(cliente):
        resposta = cliente.get("/api/lotes")
        assert resposta.status_code == 200, resposta.text
        depois = tarefas.historico.listar()
    assert resposta.json() == {"ativo": a["lote_id"], "lotes": antes}
    assert len(depois) == len(antes) == 3
    for lote_antes, lote_depois in zip(antes, depois, strict=True):
        assert list(lote_depois) == list(
            lote_antes
        )  # os onze campos e `ativo`, na ordem
        for campo in lote_antes:
            assert lote_depois[campo] == lote_antes[campo], campo
    assert {x["lote_id"]: x["tarefa_id"] for x in depois}[vazio["lote_id"]] == ""
    assert all("importado" not in x for x in depois)  # a marca da importação não vaza
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


# ------------------------------------------------ achado 4: arquivo apagado com histórico vazio


def test_historico_vazio_e_arquivo_apagado_sao_regenerados_na_subida(tmp_path):
    primeira = montar(tmp_path)
    primeira.na_subida()  # importa o histórico vazio (nenhum arquivo existia)
    primeira._exec.shutdown(wait=True)  # noqa: SLF001
    arquivo = _arquivo(tmp_path)
    assert json.loads(arquivo.read_text(encoding="utf-8")) == {
        "ativo": None,
        "lotes": [],
        "versao_esquema": 1,
    }
    arquivo.unlink()  # só o arquivo some; o banco segue com a importação feita

    reiniciada = montar(tmp_path)  # um processo novo, sobre o mesmo banco
    reiniciada.na_subida()
    assert arquivo.is_file()  # no disco, não só pela rota
    assert json.loads(arquivo.read_text(encoding="utf-8")) == {
        "ativo": None,
        "lotes": [],
        "versao_esquema": 1,
    }
    assert HistoricoLotes(tmp_path / "saida").listar() == []
    cliente = _cliente(tmp_path, reiniciada)
    with closing(cliente):
        assert cliente.get("/api/lotes").json() == {"ativo": None, "lotes": []}
    reiniciada._exec.shutdown(wait=True)  # noqa: SLF001
