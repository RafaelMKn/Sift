"""Exportação no app montado pela `cli`, sobre uma qualificação de verdade (#504).

Todos os dados são inventados para o teste.
"""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_acionaveis_api import (  # noqa: F401 — fixtures
    arm,
    cliente_com_lista,
    montar,
    ofertas_do_cenario,
    saida,
)
from duravel_sintetico import WS

from raio_x.cli import ligar_exportacoes, ligar_listas
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.qualificacao import Estado
from raio_x.web.app import criar_app

ROTA, PREVIA = "/api/exportacoes", "/api/exportacoes/previa"


def cliente_da_exportacao(saida, c) -> TestClient:  # noqa: F811
    cliente_com_lista(saida, c)
    return TestClient(
        criar_app(
            saida,
            dist=saida / "dist",
            listas=ligar_listas(saida, WS),
            exportacoes=ligar_exportacoes(saida, WS, agora=c.agora),
        )
    )


def test_issue_504_previa_e_geracao_no_app_da_cli(saida, montar):  # noqa: F811
    c = montar()
    c.ativar_icp()
    c.qualificar()
    cliente = cliente_da_exportacao(saida, c)

    previa = cliente.post(PREVIA, json={"list_id": "lista-1", "leads": None})

    assert previa.status_code == 200, previa.text
    [item] = previa.json()["itens"]
    assert item["incluido"], item["motivo"]
    pedido = {
        "list_id": "lista-1",
        "finalidade": "prospeccao_comercial",
        "confirmado": True,
        "leads": [
            {k: item[k] for k in ("alvo_tipo", "alvo_id", "oferta_id", "assinatura")}
        ],
        "marcar_entregue": True,
    }
    gerada = cliente.post(ROTA, json=pedido)
    assert gerada.status_code == 200, gerada.text
    assert gerada.json()["arquivo"] is not None
    assert gerada.json()["entrega"] == {"pedida": True, "marcados": 1, "falha": None}
    export_id = gerada.json()["exportacao"]["export_id"]
    assert cliente.get(ROTA).json()["itens"][0]["export_id"] == export_id
    assert cliente.post(f"{ROTA}/{export_id}/repetir").status_code == 200


def test_issue_504_icp_novo_deixa_o_lead_fora(saida, montar):  # noqa: F811
    c = montar()
    c.ativar_icp()
    c.qualificar()
    cliente = cliente_da_exportacao(saida, c)
    c.ativar_icp("uf:um_de:RJ", "uf:um_de:RJ,SP", versao=2)

    previa = cliente.post(PREVIA, json={"list_id": "lista-1", "leads": None}).json()

    [item] = previa["itens"]
    assert (item["incluido"], item["motivo"]) == (False, "qualificacao_desatualizada")


@pytest.mark.parametrize("estado", [Estado.STALE, Estado.BLOCKED])
def test_issue_504_o_que_so_se_ve_no_instante_tambem_deixa_o_lead_fora(
    saida,  # noqa: F811
    montar,  # noqa: F811
    monkeypatch,
    estado,
):
    c = montar()
    c.ativar_icp()
    c.qualificar()
    cliente = cliente_da_exportacao(saida, c)
    # A gravada continua acionável; a conferência dos acionáveis diz outra coisa.
    conferir = ServicoQualificacao._situacao
    monkeypatch.setattr(
        ServicoQualificacao,
        "_situacao",
        lambda *a: replace(conferir(*a), estado=estado),
    )

    previa = cliente.post(PREVIA, json={"list_id": "lista-1", "leads": None}).json()

    [item] = previa["itens"]
    assert (item["incluido"], item["motivo"]) == (False, "qualificacao_desatualizada")
