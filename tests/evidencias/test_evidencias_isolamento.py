"""Isolamento por Workspace (#200, critério 7)."""

import pytest
from evidencias_sinteticas import (
    ALVO,
    CAMPO_UNICO,
    PRAZO,
    TEL_1,
    TRECHO_TEL_1,
    WS_A,
    WS_B,
    claim_telefone,
    evidencia,
    montar,
)

from raio_x.erros import ReferenciaInexistente
from raio_x.evidencias import EstadoClaim


def test_cada_workspace_ve_so_o_que_e_seu():
    c = montar()
    claim_a = claim_telefone(c, WS_A)
    claim_b = claim_telefone(c, WS_B)
    ev_a = evidencia(c, WS_A)
    ev_b = evidencia(c, WS_B)
    c.servico.vincular(WS_A, claim_a.claim_id, ev_a.evidence_id)

    assert c.servico.obter_claim(WS_A, claim_b.claim_id) is None
    assert c.servico.obter_claim(WS_B, claim_a.claim_id) is None
    assert c.servico.obter_evidencia(WS_A, ev_b.evidence_id) is None
    assert c.servico.obter_evidencia(WS_B, ev_a.evidence_id) is None
    assert c.servico.situacao(WS_A, claim_a.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.OBSERVADO
    )
    assert c.servico.situacao(WS_B, claim_b.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.DESCONHECIDO
    )
    assert c.servico.evidencias_do_claim(WS_B, claim_b.claim_id) == ()


@pytest.mark.parametrize(
    ("ws_do_claim", "ws_da_evidencia", "ws_da_chamada"),
    [(WS_A, WS_B, WS_A), (WS_B, WS_A, WS_A), (WS_A, WS_A, WS_B)],
)
def test_vincular_claim_e_evidencia_de_workspaces_diferentes_falha_fechado(
    ws_do_claim, ws_da_evidencia, ws_da_chamada
):
    c = montar()
    claim = claim_telefone(c, ws_do_claim)
    ev = evidencia(c, ws_da_evidencia)
    with pytest.raises(ReferenciaInexistente) as erro:
        c.servico.vincular(ws_da_chamada, claim.claim_id, ev.evidence_id)
    assert claim.claim_id not in str(erro.value)
    assert ev.evidence_id not in str(erro.value)
    for ws in (WS_A, WS_B):
        assert c.armazenamento.listar_refs(ws, claim.claim_id) == []


def test_ids_iguais_em_workspaces_diferentes_nao_se_misturam():
    c = montar()
    for ws, valor in ((WS_A, TEL_1), (WS_B, "(11) 5555-0199")):
        c.servico.registrar_claim(
            ws,
            alvo=ALVO,
            campo="telefone",
            valor=valor,
            dimensao="comercial",
            natureza="fato",
            claim_id="cl-1",
        )
        c.servico.registrar_evidencia(
            ws,
            snapshot_id="snap-1",
            trecho=TRECHO_TEL_1,
            url_origem="https://www.example.com/",
            tipo="observado",
            evidence_id="ev-1",
        )
    c.servico.vincular(WS_A, "cl-1", "ev-1")
    assert c.servico.obter_claim(WS_A, "cl-1").valor == TEL_1
    assert c.servico.obter_claim(WS_B, "cl-1").valor == "(11) 5555-0199"
    assert len(c.servico.evidencias_do_claim(WS_A, "cl-1")) == 1
    assert c.servico.evidencias_do_claim(WS_B, "cl-1") == ()


def test_conflito_nao_atravessa_workspaces():
    c = montar()
    # Campo de valor único: em `telefone` (#264) não haveria conflito nem dentro do Workspace.
    a = claim_telefone(c, WS_A, valor=TEL_1, campo=CAMPO_UNICO)
    b = claim_telefone(c, WS_B, valor="(11) 5555-0102", campo=CAMPO_UNICO)
    c.servico.vincular(WS_A, a.claim_id, evidencia(c, WS_A).evidence_id)
    c.servico.vincular(
        WS_B,
        b.claim_id,
        evidencia(c, WS_B, trecho="Telefone alternativo: (11) 5555-0102").evidence_id,
    )
    assert (
        c.servico.situacao(WS_A, a.claim_id, prazo=PRAZO).estado
        is EstadoClaim.OBSERVADO
    )
    assert (
        c.servico.situacao(WS_B, b.claim_id, prazo=PRAZO).estado
        is EstadoClaim.OBSERVADO
    )


@pytest.mark.parametrize("workspace", ["", " ", "ws com espaço", "ws/../x", None, 3])
def test_workspace_invalido_falha_fechado_em_toda_porta_de_entrada(workspace):
    c = montar()
    with pytest.raises(ValueError):  # noqa: PT011 - IdentidadeInvalida é um ValueError
        c.servico.obter_claim(workspace, "x")
    with pytest.raises(ValueError):  # noqa: PT011
        c.servico.registrar_evidencia(
            workspace,
            snapshot_id="snap-1",
            trecho=TRECHO_TEL_1,
            url_origem="https://www.example.com/",
            tipo="observado",
        )
