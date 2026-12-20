"""Negação na decisão por presença do valor (#222)."""

import pytest
from evidencias_sinteticas import (
    ALVO,
    PRAZO,
    WS_A,
    ValidadorFalso,
    claim_telefone,
    evidencia,
    montar,
)

from raio_x.evidencias import EstadoClaim, Metodo, Veredito, VereditoInvalido
from raio_x.evidencias.relevancia import Decisao, relevancia_deterministica


def _decidir(
    trecho: str | None, valor: str = "24h", observacao: str | None = None
) -> Decisao:
    return relevancia_deterministica(
        alvo=ALVO,
        campo="horario",
        valor=valor,
        trecho=trecho,
        campo_da_observacao="horario",
        valor_da_observacao=observacao,
        alvo_da_observacao=ALVO,
    )


@pytest.mark.parametrize(
    "trecho",
    [
        "Não atendemos 24h.",
        "NAO ATENDEMOS 24H!",
        "O plantão 24h NÃO está disponível.",
        "24h? Nunca abrimos 24h.",
        "Atendimento 24h, nunca!",
        "Sem plantão 24h.",
        "Nenhum canal atende 24h.",
        "24h: nenhum horário disponível.",
        "A loja DEIXOU   DE funcionar 24h.",
        "O serviço 24h deixou de existir.",
        "Todos os planos, exceto 24h.",
        "Plantão 24h, exceto aos domingos.",
        "Antes atendíamos 24h. Hoje não atendemos 24h.",
        "Não atendemos 24h. Outra unidade atende 24h.",
    ],
)
def test_issue_222_negacao_na_frase_do_valor_e_inconclusiva(trecho: str) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


@pytest.mark.parametrize(
    ("trecho", "valor"),
    [
        ("Atendemos 24H.", "24h"),
        ("Atendemos 24h com suporte 24h", "24h"),
        ("Plantão 24h semanal, de segunda a domingo.", "24h"),
        ("Atendimento 24h. Não entregamos.", "24h"),
        ("SEM entregas! Atendimento 24h.", "24h"),
        ("Não encontrou a loja? Nosso suporte funciona 24h.", "24h"),
        ("Nunca oferecemos 24horas. Plantão 24h.", "24h"),
        ("O prazo é 1.200 dias.", "1.200"),
    ],
)
def test_afirmacao_ou_negacao_em_outra_frase_sustenta(trecho: str, valor: str) -> None:
    assert _decidir(trecho, valor) == Decisao(
        Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, valor
    )


@pytest.mark.parametrize("trecho", [None, "", "Plantão 24", "Plantão 24horas"])
def test_sem_valor_inteiro_nao_decide(trecho: str | None) -> None:
    assert _decidir(trecho) == Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)


def test_abaixo_do_minimo_nao_decide() -> None:
    assert _decidir("Abre às 9h", "9h") == Decisao(
        Veredito.INCONCLUSIVO, Metodo.NENHUM, None
    )


@pytest.mark.parametrize(
    ("observacao", "veredito"),
    [("24H", Veredito.SUSTENTA), ("12h", Veredito.NAO_SUSTENTA)],
)
def test_campo_tem_precedencia_sobre_negacao(
    observacao: str, veredito: Veredito
) -> None:
    assert _decidir("Não atendemos 24h.", observacao=observacao) == Decisao(
        veredito, Metodo.CAMPO, observacao
    )


@pytest.mark.parametrize(
    ("resposta", "esperado", "estado"),
    [
        (None, Veredito.INCONCLUSIVO, EstadoClaim.DESCONHECIDO),
        (Veredito.NAO_SUSTENTA, Veredito.NAO_SUSTENTA, EstadoClaim.DESCONHECIDO),
        (Veredito.SUSTENTA, Veredito.SUSTENTA, EstadoClaim.OBSERVADO),
    ],
)
def test_negacao_so_chega_ao_validador_injetado(
    resposta: Veredito | None, esperado: Veredito, estado: EstadoClaim
) -> None:
    falso = ValidadorFalso(resposta) if resposta is not None else None
    c = montar(validador=falso)
    trecho = "Não atendemos 24h."
    c.observacoes.adicionar_snapshot(WS_A, "plantao", trecho.encode())
    claim = claim_telefone(c, campo="horario", valor="24h")
    ev = evidencia(c, snapshot_id="plantao", trecho=trecho)
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.relevancia is esperado
    assert c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is estado
    assert c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade == ref
    if falso is None:
        assert ref.metodo is Metodo.NENHUM
    else:
        assert ref.metodo is Metodo.VALIDADOR_SEMANTICO
        assert falso.chamadas == [
            {"alvo": ALVO, "campo": "horario", "valor": "24h", "trecho": trecho}
        ]


def test_resposta_invalida_nao_grava_vinculo() -> None:
    c = montar(validador=ValidadorFalso("sustenta"))
    trecho = "Não atendemos 24h."
    c.observacoes.adicionar_snapshot(WS_A, "plantao", trecho.encode())
    claim = claim_telefone(c, campo="horario", valor="24h")
    ev = evidencia(c, snapshot_id="plantao", trecho=trecho)
    with pytest.raises(VereditoInvalido):
        c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert c.armazenamento.listar_refs(WS_A, claim.claim_id) == []
