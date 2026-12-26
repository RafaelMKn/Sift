"""Proposição contra a API real. Manual: `pytest -m llm` com `ANTHROPIC_API_KEY`."""

import os

import pytest
from oportunidades_sinteticas import entrada, situacao

from raio_x.proposicao_ia import CodigoDaProposicao, propor

pytestmark = [
    pytest.mark.llm,
    pytest.mark.enable_socket,
    pytest.mark.skipif(
        not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY não definida"
    ),
]


def test_resposta_real_cita_so_o_claim_da_entrada():
    dados = entrada(
        situacao(
            campo="horario", valor="Atendimento somente por telefone, das 9h às 12h."
        )
    )
    resultado = propor(dados, limite_de_tokens=60_000, tentativas=2, prazo=90.0)
    assert resultado.codigo is CodigoDaProposicao.PROPOSTA
    assert resultado.claim_ids == ("claim-a",)
