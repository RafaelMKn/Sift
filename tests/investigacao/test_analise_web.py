"""Jornada da #414 pela ligação da `cli`: a investigação conclui e a análise sai na API."""

import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from prospeccao_sintetica import identidade, publicar_catalogo
from test_analise_duravel import PAGINA
from test_investigacao_servico import Servidor
from test_investigacao_web import pedido, selecionar

from raio_x import cli
from raio_x.db.sqlite import pasta_do_banco
from raio_x.execucao.investigacao import TransporteDeTeste
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao


def test_investigacao_concluida_chega_a_analise_pela_api(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    raiz = tmp_path / "catalogo"
    publicar_catalogo(raiz)
    args = SimpleNamespace(saida=tmp_path)
    app = criar_app(
        args.saida,
        prospeccao=cli.ligar_prospeccao(pasta_do_banco(tmp_path), raiz),
        investigacao=cli.ligar_investigacao(
            tmp_path,
            catalogo=str(raiz),
            transporte=TransporteDeTeste(Servidor(**{"example.com": PAGINA})),
        ),
        execucao=cli.ligar_execucao_web(tmp_path),
        empresas=cli.ligar_empresas(tmp_path),
    )
    with TestClient(app) as c:
        base, ids = selecionar(c)
        assert c.get("/api/empresas").json()["itens"] == []  # nada antes da análise
        rota = base + "/investigacao"
        limites = c.get(rota).json()["sugestao"]
        candidato, run = next(iter(ids.items()))
        assert candidato == identidade(3)
        r = c.post(rota, json=pedido(limites, (candidato, "example.com")))
        assert r.status_code == 201
        limite = time.monotonic() + 20
        while True:
            analise = c.get("/api/tarefas/" + run).json()["investigacao"]["analise"]
            if analise and analise["estado"] in ("concluida", "falhou"):
                break
            assert time.monotonic() < limite, analise
            time.sleep(0.05)
        assert analise["estado"] == "concluida", analise
        assert analise["ofertas"]
        assert {o["codigo_da_ia"] for o in analise["ofertas"]} == {"ia_nao_configurada"}
        assert len(c.get("/api/empresas").json()["itens"]) == 1
