"""A raiz de composição da web (#148): o servidor liga as tarefas ao banco da saída, ou se recusa a subir."""

import pytest

pytest.importorskip("fastapi")
uvicorn = pytest.importorskip("uvicorn")

from raio_x import cli  # noqa: E402
from raio_x.migracao_beta import WORKSPACE_BETA  # noqa: E402
from raio_x.web import app  # noqa: E402
from raio_x.web.tarefas import ExecucaoDuravel  # noqa: E402


def test_ligar_execucao_web_cria_o_banco_na_saida_e_usa_o_workspace_do_beta(tmp_path):
    execucao = cli.ligar_execucao_web(tmp_path / "saida")
    assert isinstance(execucao, ExecucaoDuravel)
    assert execucao.workspace_id == WORKSPACE_BETA
    assert (tmp_path / "saida" / "banco" / "sift.sqlite3").is_file()
    with execucao.abrir() as porta:
        assert porta.listar_execucoes(WORKSPACE_BETA) == []
    with execucao.abrir() as segunda:  # cada uso abre a sua conexão
        assert segunda is not porta


def test_web_entrega_a_ligacao_ao_criar_o_app(monkeypatch, tmp_path):
    recebidos = {}

    def criar_app(saida, **ligacoes):
        recebidos.update(ligacoes, saida=saida)
        return object()

    monkeypatch.setattr(app, "criar_app", criar_app)
    monkeypatch.setattr(uvicorn, "run", lambda *_a, **_o: None)
    assert cli.main(["web", "--saida", str(tmp_path / "saida")]) == 0
    assert isinstance(recebidos["execucao"], ExecucaoDuravel)
    assert recebidos["host"] == "127.0.0.1"


def test_web_recusa_subir_com_o_banco_ilegivel_e_nao_vaza_o_caminho_da_pilha(
    monkeypatch, tmp_path, capsys
):
    saida = tmp_path / "saida"
    saida.mkdir()
    (saida / "banco").write_text(
        "isto não é uma pasta"
    )  # o destino do banco é um arquivo
    chamadas = []
    monkeypatch.setattr(app, "criar_app", lambda *a, **k: chamadas.append("app"))
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: chamadas.append("uvicorn"))
    assert cli.main(["web", "--saida", str(saida)]) == 1
    erro = capsys.readouterr().err
    assert erro.startswith("Servidor recusado:")
    assert "Traceback" not in erro
    assert chamadas == []
