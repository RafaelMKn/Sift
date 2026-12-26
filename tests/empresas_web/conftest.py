"""Fixtures da base de empresas (#322): o app com a ligação da `cli`, sobre um banco sintético."""

import pytest
from base_sintetica import AGORA, Base
from fastapi.testclient import TestClient

from raio_x.cli import ligar_empresas
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app


@pytest.fixture
def base(tmp_path):
    with Base(tmp_path / "saida") as aberta:
        yield aberta


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    # O app usa o relógio do servidor; aqui ele fica parado no instante dos dados sintéticos.
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        empresas=ligar_empresas(
            tmp_path / "saida",
            # Políticas sintéticas: aqui só a Evidence restrita restringe (#414 testa a política).
            fonte_restrita=lambda _politica: False,
        ),
    )
    with TestClient(app) as c:
        yield c
