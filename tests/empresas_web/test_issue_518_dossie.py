"""#518: entrada numérica muito longa não pode derrubar a leitura do dossiê.

Só dado sintético. A edição do briefing é ligada apenas neste teste.
"""

import sys

import pytest
from base_sintetica import AGORA, Base, company
from dossie_sintetico import semear_completa
from fastapi.testclient import TestClient

from raio_x.cli import ligar_empresas
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

ID = "empresa-dossie"
OCULTO = "Texto oculto: pode conter o endereço."


def test_issue_518_edicao_com_entrada_longa_nao_derruba_o_dossie(tmp_path, monkeypatch):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    ids = semear_completa(tmp_path / "saida")
    # A razão social de fonte restrita liga a regra de endereço no dossiê.
    with Base(tmp_path / "saida", _ids=iter(range(9000, 9999))) as base:
        base.ler(
            company(ID),
            "rfb",
            ha_dias=1,
            politica="Busca web",
            pagina="https://example.com/",
            razao_social="Comercio Exemplo Ltda",
        )
    empresas = ligar_empresas(tmp_path / "saida")
    assert empresas.dossie is not None
    object.__setattr__(empresas.dossie, "edicao_habilitada", True)
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", empresas=empresas)
    rota = (
        f"/api/empresas/{ids['company']}/oportunidades/{ids['oportunidade']}/briefing"
    )
    longa = "Loja &#" + "1" * (sys.get_int_max_str_digits() + 1) + "; modelo"

    with TestClient(app, raise_server_exceptions=False) as cliente:
        for texto in ("Retornar em 15 dias.", longa):
            pedido = {"autor": "Ana Teste", "motivo": "conferido", "texto": texto}
            gravado = cliente.post(rota, json=pedido)
            assert gravado.status_code == 200, gravado.text
        lido = cliente.get(f"/api/empresas/{ID}/dossie")

    assert lido.status_code == 200, lido.text
    (oferta,) = lido.json()["ofertas"]
    edicoes = oferta["analises"][-1]["briefing"]["edicoes"]
    assert [e["texto"] for e in edicoes] == ["Retornar em 15 dias.", OCULTO]
    assert longa not in lido.text
