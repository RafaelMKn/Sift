"""Critério 9 da #414: a base de empresas não envia valor de fonte restrita ou desconhecida."""

import pytest
from base_sintetica import AGORA, company
from fastapi.testclient import TestClient

from raio_x.cli import ligar_empresas
from raio_x.execucao.analise import fonte_restrita_por_politica
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao


@pytest.fixture
def cliente_com_a_politica(tmp_path, monkeypatch):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        empresas=ligar_empresas(tmp_path / "saida"),
    )
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize(
    ("politica", "restrita"),
    [
        ("Dados abertos RFB/CNPJ", False),
        ("Sites das empresas (HTTPX + lxml, Extruct)", False),
        ("legado-beta", False),
        ("Busca web", True),
        ("Agregadores de links", True),
        ("politica-que-ninguem-conhece", True),
    ],
)
def test_a_politica_responde_se_a_fonte_e_restrita(politica, restrita):
    assert fonte_restrita_por_politica(politica) is restrita


@pytest.mark.parametrize(
    ("politica", "estado"),
    [
        ("Dados abertos RFB/CNPJ", "presente"),
        ("Busca web", "restrito"),
        ("politica-que-ninguem-conhece", "restrito"),
    ],
)
def test_sem_evidence_a_politica_decide_o_que_a_api_envia(
    base, cliente_com_a_politica, politica, estado
):
    id_ = base.empresa("Politica Exemplo")
    base.ler(company(id_), "osm", politica=politica, municipio_nome="Marcador Sul")
    r = cliente_com_a_politica.get("/api/empresas")
    assert r.json()["itens"][0]["municipio"]["estado"] == estado
    assert ("Marcador Sul" in r.text) is (estado == "presente")
    detalhe = cliente_com_a_politica.get(f"/api/empresas/{id_}")
    assert ("Marcador Sul" in detalhe.text) is (estado == "presente")
