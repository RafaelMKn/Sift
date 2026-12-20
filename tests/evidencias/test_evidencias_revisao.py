"""Revisão humana auditada: só de acréscimo, histórico consultável, Snapshot intacto (#200, critério 4)."""

from copy import deepcopy
from datetime import timedelta

import pytest
from evidencias_sinteticas import (
    PRAZO,
    TEL_1,
    TEL_2,
    WS_A,
    WS_B,
    claim_telefone,
    evidencia,
    montar,
)

from raio_x.erros import ConflitoDeIdentidade, ReferenciaInexistente
from raio_x.evidencias import EstadoClaim, EvidenciaInvalida


def test_historico_tem_o_original_e_cada_revisao_em_ordem():
    c = montar()
    claim = claim_telefone(c)
    c.relogio.avancar(timedelta(hours=1))
    r1 = c.servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="revisora-1",
        motivo="Número trocado",
        valor_corrigido=TEL_2,
    )
    c.relogio.avancar(timedelta(hours=1))
    r2 = c.servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="revisor-2",
        motivo="Voltou ao anterior",
        valor_corrigido=TEL_1 + " ramal 2",
    )
    assert (r1.versao, r2.versao) == (2, 3)
    historico = c.servico.historico(WS_A, claim.claim_id)
    assert [(v.versao, v.valor, v.revisor, v.motivo) for v in historico] == [
        (1, TEL_1, None, None),
        (2, TEL_2, "revisora-1", "Número trocado"),
        (3, TEL_1 + " ramal 2", "revisor-2", "Voltou ao anterior"),
    ]
    assert [v.em for v in historico] == sorted(v.em for v in historico)
    assert len({v.em for v in historico}) == 3


def test_o_valor_vigente_e_o_da_ultima_revisao():
    c = montar()
    claim = claim_telefone(c)
    assert c.servico.valor_vigente(WS_A, claim.claim_id) == TEL_1
    c.servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="revisora-1",
        motivo="Número trocado",
        valor_corrigido=TEL_2,
    )
    assert c.servico.valor_vigente(WS_A, claim.claim_id) == TEL_2
    assert c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).valor_vigente == TEL_2


def test_a_revisao_nao_altera_snapshot_observacao_evidencia_nem_o_claim():
    c = montar()
    claim = claim_telefone(c)
    ev = evidencia(c, observation_id="obs-tel-1")
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    antes = deepcopy(
        (
            c.observacoes.snapshots,
            c.observacoes.observacoes,
            c.observacoes.conteudos,
            c.observacoes.ocorrencias,
        )
    )
    evidencia_antes = c.servico.obter_evidencia(WS_A, ev.evidence_id)
    situacao_antes = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)

    c.servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="revisora-1",
        motivo="Número trocado",
        valor_corrigido=TEL_2,
    )

    depois = (
        c.observacoes.snapshots,
        c.observacoes.observacoes,
        c.observacoes.conteudos,
        c.observacoes.ocorrencias,
    )
    assert depois == antes
    assert c.servico.obter_evidencia(WS_A, ev.evidence_id) == evidencia_antes
    assert (
        c.servico.obter_claim(WS_A, claim.claim_id) == claim
    )  # o original segue igual
    situacao_depois = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    assert situacao_depois.evidencias == situacao_antes.evidencias
    assert situacao_depois.estado is situacao_antes.estado is EstadoClaim.OBSERVADO


@pytest.mark.parametrize(
    "extra",
    [
        {"revisor": ""},
        {"revisor": None},
        {"motivo": "  "},
        {"motivo": None},
        {"valor_corrigido": ""},
        {"valor_corrigido": None},
        {"valor_corrigido": TEL_1},  # igual ao vigente
        {"motivo": "x" * 3000},
    ],
)
def test_revisao_invalida_falha_fechado_e_o_historico_nao_muda(extra):
    c = montar()
    claim = claim_telefone(c)
    argumentos = {
        "revisor": "revisora-1",
        "motivo": "Número trocado",
        "valor_corrigido": TEL_2,
    } | extra
    with pytest.raises(EvidenciaInvalida):
        c.servico.registrar_revisao(WS_A, claim.claim_id, **argumentos)
    assert len(c.servico.historico(WS_A, claim.claim_id)) == 1


def test_revisao_do_mesmo_valor_vigente_da_ultima_revisao_e_recusada():
    c = montar()
    claim = claim_telefone(c)
    c.servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="revisora-1",
        motivo="Número trocado",
        valor_corrigido=TEL_2,
    )
    with pytest.raises(EvidenciaInvalida):
        c.servico.registrar_revisao(
            WS_A,
            claim.claim_id,
            revisor="revisora-1",
            motivo="De novo",
            valor_corrigido=TEL_2,
        )
    # Voltar ao valor original é uma correção válida, desde que não seja o vigente.
    c.servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="revisora-1",
        motivo="Voltou",
        valor_corrigido=TEL_1,
    )
    assert [v.valor for v in c.servico.historico(WS_A, claim.claim_id)] == [
        TEL_1,
        TEL_2,
        TEL_1,
    ]


def test_duas_revisoes_simultaneas_nao_se_sobrepoem():
    c = montar()
    claim = claim_telefone(c)
    # Simula a corrida: outra sessão gravou a versão 2 entre a leitura e a gravação.
    original = c.armazenamento.inserir_revisao

    def corrida(ws, claim_id, versao, dados):
        original(
            ws,
            claim_id,
            versao,
            {**dados, "revisor": "outra-sessao", "valor_corrigido": "x"},
        )
        return original(ws, claim_id, versao, dados)

    c.armazenamento.inserir_revisao = corrida  # type: ignore[method-assign]
    with pytest.raises(ConflitoDeIdentidade):
        c.servico.registrar_revisao(
            WS_A,
            claim.claim_id,
            revisor="revisora-1",
            motivo="Número trocado",
            valor_corrigido=TEL_2,
        )
    historico = c.servico.historico(WS_A, claim.claim_id)
    assert [(v.versao, v.revisor) for v in historico] == [
        (1, None),
        (2, "outra-sessao"),
    ]


def test_claim_inexistente_ou_de_outro_workspace_falha_fechado_na_revisao_e_no_historico():
    c = montar()
    claim = claim_telefone(c, ws=WS_A)
    for ws, claim_id in ((WS_A, "nao-existe"), (WS_B, claim.claim_id)):
        with pytest.raises(ReferenciaInexistente) as erro:
            c.servico.registrar_revisao(
                ws,
                claim_id,
                revisor="revisora-1",
                motivo="Número trocado",
                valor_corrigido=TEL_2,
            )
        assert claim_id not in str(erro.value)
        with pytest.raises(ReferenciaInexistente):
            c.servico.historico(ws, claim_id)
        with pytest.raises(ReferenciaInexistente):
            c.servico.valor_vigente(ws, claim_id)
