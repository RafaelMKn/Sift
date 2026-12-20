"""O serviço sobre o armazenamento SQLite real de `observacoes`, só para leitura (#200).

Prova que `LeituraDeObservacoes` bate com o `ArmazenamentoObservacoes` verdadeiro: Snapshot,
conteúdo, ocorrência e FieldObservation vêm do banco, e a Evidence é validada contra eles.
"""

from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from evidencias_sinteticas import (
    ALVO,
    PRAZO,
    TEL_1,
    TRECHO_HORARIO,
    TRECHO_TEL_1,
    URL,
    WS_A,
    WS_B,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import ServicoEmpresas
from raio_x.erros import ReferenciaInexistente
from raio_x.evidencias import (
    ArmazenamentoEmMemoria,
    EstadoClaim,
    ServicoEvidencias,
    TrechoNaoEncontrado,
)
from raio_x.observacoes import ServicoObservacoes

INICIO = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
PAGINA = (
    f"<html><body><p>{TRECHO_TEL_1}</p><p>{TRECHO_HORARIO}</p></body></html>".encode()
)


@pytest.fixture
def banco(tmp_path):
    relogio = count()
    ids = count(1)

    def agora() -> datetime:
        return INICIO + timedelta(seconds=next(relogio))

    def novo_id() -> str:
        return f"id{next(ids):04d}"

    armazenamento = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    empresas = ServicoEmpresas(armazenamento.empresas, agora=agora, novo_id=novo_id)
    observacoes = ServicoObservacoes(
        armazenamento.observacoes, agora=agora, novo_id=novo_id
    )
    recurso = empresas.registrar_recurso(WS_A, "dominio", "example.com").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        recurso,
        fonte="site",
        referencia_de_origem=URL,
        execucao="exec-1",
        politica_fonte="politica-livre",
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A, ocorrencia, PAGINA, capturado_em=INICIO
    ).entidade
    observacao = observacoes.registrar_observacao(
        WS_A,
        snapshot=snapshot,
        ocorrencia=ocorrencia,
        recurso=recurso,
        campo="telefone",
        valor=TEL_1,
        versao_extracao="1",
        lido_em=INICIO,
    ).entidade
    servico = ServicoEvidencias(
        ArmazenamentoEmMemoria(),
        armazenamento.observacoes,
        fonte_restrita=lambda politica: politica == "politica-restrita",
        agora=lambda: INICIO + timedelta(days=1),
    )
    yield servico, snapshot, observacao
    armazenamento.fechar()


def test_evidence_validada_contra_o_snapshot_gravado_no_sqlite(banco):
    servico, snapshot, observacao = banco
    claim = servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo="telefone",
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
    ).entidade
    ev = servico.registrar_evidencia(
        WS_A,
        snapshot_id=snapshot.snapshot_id,
        trecho=TRECHO_HORARIO,
        url_origem=URL,
        tipo="observado",
        observation_id=observacao.observation_id,
    ).entidade
    assert ev.coletada_em == INICIO.isoformat()
    servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.OBSERVADO
    )


def test_trecho_que_nao_esta_no_snapshot_real_falha_fechado(banco):
    servico, snapshot, _ = banco
    with pytest.raises(TrechoNaoEncontrado):
        servico.registrar_evidencia(
            WS_A,
            snapshot_id=snapshot.snapshot_id,
            trecho="Texto que não está na página",
            url_origem=URL,
            tipo="observado",
        )


def test_snapshot_de_outro_workspace_nao_existe_para_o_servico(banco):
    servico, snapshot, observacao = banco
    for argumentos in (
        {"snapshot_id": snapshot.snapshot_id},
        {
            "snapshot_id": snapshot.snapshot_id,
            "observation_id": observacao.observation_id,
        },
    ):
        with pytest.raises(ReferenciaInexistente):
            servico.registrar_evidencia(
                WS_B,
                trecho=TRECHO_TEL_1,
                url_origem=URL,
                tipo="observado",
                **argumentos,
            )
