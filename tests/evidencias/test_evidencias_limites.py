"""Limites máximos de tamanho: o tamanho exato passa e o exato + 1 falha fechado (#200, caso de borda e)."""

import pytest
from evidencias_sinteticas import (
    ALVO,
    TEL_1,
    TEL_2,
    WS_A,
    claim_telefone,
    evidencia,
    montar,
)

from raio_x.evidencias import EvidenciaInvalida

LIMITE_CAMPO = 200
LIMITE_VALOR = 2000
LIMITE_TRECHO = 4000
LIMITE_URL = 2048
LIMITE_MOTIVO = 2000

# Texto de exatamente 4000 caracteres, em palavras, sem espaço nas pontas.
TEXTO_4000 = "abcdefg " * 499 + "abcdefgh"


def _claims_do_alvo(c):
    return c.armazenamento.listar_claims_do_alvo(WS_A, ALVO.tipo, ALVO.id)


def _snapshot_com_trecho(c, snapshot_id: str, trecho: str) -> None:
    pagina = f"<html><body><p>{trecho}</p></body></html>".encode()
    c.observacoes.adicionar_snapshot(WS_A, snapshot_id, pagina)


def _url_com(tamanho: int) -> str:
    base = "https://www.example.com/"
    return base + "a" * (tamanho - len(base))


def test_o_texto_de_teste_tem_o_tamanho_exato():
    assert len(TEXTO_4000) == LIMITE_TRECHO
    assert len(_url_com(LIMITE_URL)) == LIMITE_URL


# ---------------------------------------------------------------- campo (200)
def test_campo_no_limite_exato_de_200_caracteres_e_aceito():
    c = montar()
    claim = claim_telefone(c, campo="c" * LIMITE_CAMPO)
    assert len(claim.campo) == LIMITE_CAMPO
    assert c.servico.obter_claim(WS_A, claim.claim_id) == claim


def test_campo_com_201_caracteres_falha_fechado_e_nada_e_gravado():
    c = montar()
    with pytest.raises(EvidenciaInvalida, match="limite de 200") as erro:
        claim_telefone(c, campo="c" * (LIMITE_CAMPO + 1))
    assert type(erro.value) is EvidenciaInvalida
    assert _claims_do_alvo(c) == []


# ---------------------------------------------------------------- valor (2000)
def test_valor_no_limite_exato_de_2000_caracteres_e_aceito():
    c = montar()
    claim = claim_telefone(c, valor="v" * LIMITE_VALOR)
    assert len(claim.valor) == LIMITE_VALOR
    assert c.servico.obter_claim(WS_A, claim.claim_id) == claim


def test_valor_com_2001_caracteres_falha_fechado_e_nada_e_gravado():
    c = montar()
    with pytest.raises(EvidenciaInvalida, match="limite de 2000") as erro:
        claim_telefone(c, valor="v" * (LIMITE_VALOR + 1))
    assert type(erro.value) is EvidenciaInvalida
    assert _claims_do_alvo(c) == []


# ---------------------------------------------------------------- trecho (4000)
def test_trecho_no_limite_exato_de_4000_caracteres_e_aceito():
    c = montar()
    _snapshot_com_trecho(c, "snap-4000", TEXTO_4000)
    ev = evidencia(c, snapshot_id="snap-4000", trecho=TEXTO_4000)
    assert len(ev.trecho) == LIMITE_TRECHO
    assert c.servico.obter_evidencia(WS_A, ev.evidence_id) == ev


def test_trecho_com_4001_caracteres_falha_fechado_e_nada_e_gravado():
    c = montar()
    longo = TEXTO_4000 + "i"  # está literalmente na página: só o limite o recusa
    _snapshot_com_trecho(c, "snap-4001", longo)
    with pytest.raises(EvidenciaInvalida, match="limite de 4000") as erro:
        evidencia(c, snapshot_id="snap-4001", trecho=longo)
    assert type(erro.value) is EvidenciaInvalida
    assert c.armazenamento.obter_evidencia(WS_A, "id0001") is None


# ---------------------------------------------------------------- url_origem (2048)
def test_url_origem_no_limite_exato_de_2048_caracteres_e_aceita():
    c = montar()
    ev = evidencia(c, url_origem=_url_com(LIMITE_URL))
    assert len(ev.url_origem) == LIMITE_URL
    assert c.servico.obter_evidencia(WS_A, ev.evidence_id) == ev


def test_url_origem_com_2049_caracteres_falha_fechado_e_nada_e_gravado():
    c = montar()
    with pytest.raises(EvidenciaInvalida, match="limite de 2048") as erro:
        evidencia(c, url_origem=_url_com(LIMITE_URL + 1))
    assert type(erro.value) is EvidenciaInvalida
    assert c.armazenamento.obter_evidencia(WS_A, "id0001") is None


# ---------------------------------------------------------------- motivo da revisão (2000)
def test_motivo_no_limite_exato_de_2000_caracteres_e_aceito():
    c = montar()
    claim = claim_telefone(c, valor=TEL_1)
    revisao = c.servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="revisora-1",
        motivo="m" * LIMITE_MOTIVO,
        valor_corrigido=TEL_2,
    )
    assert len(revisao.motivo) == LIMITE_MOTIVO
    assert len(c.servico.historico(WS_A, claim.claim_id)) == 2


def test_motivo_com_2001_caracteres_falha_fechado_e_o_historico_nao_muda():
    c = montar()
    claim = claim_telefone(c, valor=TEL_1)
    with pytest.raises(EvidenciaInvalida, match="limite de 2000") as erro:
        c.servico.registrar_revisao(
            WS_A,
            claim.claim_id,
            revisor="revisora-1",
            motivo="m" * (LIMITE_MOTIVO + 1),
            valor_corrigido=TEL_2,
        )
    assert type(erro.value) is EvidenciaInvalida
    assert len(c.servico.historico(WS_A, claim.claim_id)) == 1
    assert c.servico.valor_vigente(WS_A, claim.claim_id) == TEL_1
