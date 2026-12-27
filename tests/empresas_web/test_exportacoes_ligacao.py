"""O app que o `raio-x web` monta responde às exportações, com e sem catálogo (#332)."""

from argparse import Namespace

import pytest
from fastapi.testclient import TestClient

from raio_x import cli

pytestmark = pytest.mark.integracao


@pytest.mark.parametrize("com_catalogo", [False, True])
def test_issue_332_o_app_instalado_liga_as_exportacoes(
    tmp_path, monkeypatch, com_catalogo
):
    """Falha se as exportações saírem de um dos dois ramos de `_app_da_web`."""
    monkeypatch.delenv("SIFT_CATALOGO_RAIZ", raising=False)
    catalogo = str(tmp_path / "catalogo") if com_catalogo else None
    a = Namespace(saida=tmp_path / "saida", host="127.0.0.1", catalogo=catalogo)
    lista = {"list_id": "lista-1", "nome": "Lista sintética", "oferta_id": "oferta"}

    with TestClient(cli._app_da_web(a, None)) as cliente:
        assert cliente.post("/api/listas", json=lista).status_code == 200
        historico = cliente.get("/api/exportacoes")
        previa = cliente.post(
            "/api/exportacoes/previa", json={"list_id": "lista-1", "leads": None}
        )

    # Sem a ligação, as rotas existem e respondem 503 `exportacoes_indisponiveis`.
    assert historico.status_code == 200, historico.text
    assert historico.json() == {"itens": [], "proxima": None}
    # Lista sem Lead: a recusa que a tela de exportação traduz.
    assert previa.status_code == 422, previa.text
    assert previa.json()["detail"]["codigo"] == "pedido_invalido"
