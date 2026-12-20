"""A API da prospecção (#154) liga pelo ponto de entrada suportado: `raio-x web` (L-094).

O app que o comando entrega ao servidor é capturado no lugar do uvicorn; o banco e o catálogo são
sintéticos. Sem catálogo configurado, o 503 explicativo continua.
"""

import pytest
from fastapi.testclient import TestClient
from prospeccao_sintetica import (
    CONFIRMACAO,
    PLANO,
    identidade,
    preparar_workspace,
    publicar_catalogo,
)

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco

pytestmark = pytest.mark.integracao
CANDIDATOS = sorted(identidade(n) for n in (1, 3, 4, 5, 6))
CRIAR = {"plano": PLANO, "confirmacao_orcamento": CONFIRMACAO}


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    """`saida/banco` com o Workspace `beta` preparado e um catálogo publicado."""
    monkeypatch.delenv("SIFT_CATALOGO_RAIZ", raising=False)
    saida = tmp_path / "saida"
    arm = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    preparar_workspace(arm, "beta")
    arm.fechar()
    catalogo = tmp_path / "catalogo"
    publicar_catalogo(catalogo)
    return saida, catalogo


def _app_do_comando(monkeypatch, *argv):
    uvicorn = pytest.importorskip("uvicorn")
    entregues = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **opcoes: entregues.append(app))
    assert cli.main(["web", *argv]) == 0
    (app,) = entregues
    return app


def _percorrer(app):
    """Criar, ler a prévia e selecionar, tudo pelo app que o comando montou."""
    with TestClient(app) as c:
        r = c.post("/api/prospeccoes", json=CRIAR)
        assert r.status_code == 201, r.text
        run = r.json()["prospecting_run_id"]
        previa = c.get(f"/api/prospeccoes/{run}/previa", params={"tamanho": 100})
        assert previa.status_code == 200, previa.text
        assert sorted(i["identidade"] for i in previa.json()["itens"]) == CANDIDATOS
        s = c.post(f"/api/prospeccoes/{run}/selecao", json={"modo": "automatica"})
        assert s.status_code == 201, s.text
        assert sorted(s.json()["identidades"]) == CANDIDATOS


def test_o_comando_com_a_opcao_catalogo_liga_a_api(ambiente, monkeypatch):
    saida, catalogo = ambiente
    app = _app_do_comando(
        monkeypatch, "--saida", str(saida), "--catalogo", str(catalogo)
    )
    _percorrer(app)


def test_o_comando_com_a_variavel_de_ambiente_liga_a_api(ambiente, monkeypatch):
    saida, catalogo = ambiente
    monkeypatch.setenv("SIFT_CATALOGO_RAIZ", str(catalogo))
    _percorrer(_app_do_comando(monkeypatch, "--saida", str(saida)))


def test_a_opcao_vence_a_variavel_de_ambiente(ambiente, monkeypatch, tmp_path):
    saida, catalogo = ambiente
    monkeypatch.setenv("SIFT_CATALOGO_RAIZ", str(tmp_path / "nao-existe"))
    _percorrer(
        _app_do_comando(monkeypatch, "--saida", str(saida), "--catalogo", str(catalogo))
    )


def test_sem_catalogo_configurado_o_503_diz_como_configurar(ambiente, monkeypatch):
    saida, _ = ambiente
    app = _app_do_comando(monkeypatch, "--saida", str(saida))
    with TestClient(app) as c:
        r = c.post("/api/prospeccoes", json=CRIAR)
    assert r.status_code == 503
    detalhe = r.json()["detail"]
    assert detalhe["codigo"] == "prospeccao_indisponivel"
    assert "--catalogo" in detalhe["mensagem"]
    assert "SIFT_CATALOGO_RAIZ" in detalhe["mensagem"]


def test_catalogo_configurado_sem_versao_publicada_e_fonte_indisponivel(
    ambiente, monkeypatch, tmp_path
):
    saida, _ = ambiente
    app = _app_do_comando(
        monkeypatch, "--saida", str(saida), "--catalogo", str(tmp_path / "vazio")
    )
    with TestClient(app) as c:
        r = c.post("/api/prospeccoes", json=CRIAR)
    assert r.status_code == 503
    assert r.json()["detail"]["codigo"] == "fonte_indisponivel"
    assert "vazio" not in r.text  # nem o caminho volta na resposta


def test_o_banco_da_prospeccao_e_o_de_saida_banco(ambiente, monkeypatch):
    saida, catalogo = ambiente
    app = _app_do_comando(
        monkeypatch, "--saida", str(saida), "--catalogo", str(catalogo)
    )
    with TestClient(app) as c:
        assert c.post("/api/prospeccoes", json=CRIAR).status_code == 201
    arm = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    try:
        assert arm.tx.execute("SELECT count(*) FROM prospecting_run").fetchone()[0] == 1
    finally:
        arm.fechar()
