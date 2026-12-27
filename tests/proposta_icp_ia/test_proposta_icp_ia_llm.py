"""Proposta de ICP contra a API real. Manual: `pytest -m llm` com `ANTHROPIC_API_KEY`."""

import os

import pytest
from test_proposta_icp_ia import WS, atendido, historico, observados

from raio_x.proposta_icp_ia import CodigoDaPropostaICP, propor_icp

pytestmark = [
    pytest.mark.llm,
    pytest.mark.enable_socket,
    pytest.mark.skipif(
        not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY não definida"
    ),
]


def test_resposta_real_passa_na_conferencia_por_regra():
    resultado = propor_icp(
        historico(),
        observados(),
        atendido=atendido,
        oferta=None,
        workspace_id=WS,
        minimo_amostra=4,
        limite_de_tokens=60_000,
        tentativas=2,
        prazo=90.0,
    )
    assert resultado.codigo is CodigoDaPropostaICP.PROPOSTA
