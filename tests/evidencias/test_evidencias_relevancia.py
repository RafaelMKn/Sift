"""Relevância determinística e `ValidadorSemantico` injetado (#200, critério 1)."""

import pytest
from evidencias_sinteticas import (
    ALVO,
    OUTRO_ALVO,
    PRAZO,
    TEL_1,
    TEL_2,
    TRECHO_HORARIO,
    TRECHO_TEL_1,
    WS_A,
    ValidadorFalso,
    claim_telefone,
    evidencia,
    montar,
)

from raio_x.evidencias import EstadoClaim, Metodo, Veredito, VereditoInvalido
from raio_x.evidencias.relevancia import normalizar, valor_no_trecho


# --------------------------------------------------------------- critério 1
def test_trecho_irrelevante_nao_sustenta_e_o_claim_fica_desconhecido_sem_validador():
    c = montar()
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO)  # existe na página, mas é de outro campo
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.relevancia is Veredito.INCONCLUSIVO
    assert ref.metodo is Metodo.NENHUM
    assert c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.DESCONHECIDO
    )


def test_trecho_irrelevante_com_o_falso_nao_sustenta_e_o_claim_segue_desconhecido():
    validador = ValidadorFalso(Veredito.NAO_SUSTENTA)
    c = montar(validador=validador)
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO)
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.relevancia is Veredito.NAO_SUSTENTA
    assert ref.metodo is Metodo.VALIDADOR_SEMANTICO
    assert validador.chamadas == [
        {"alvo": ALVO, "campo": "telefone", "valor": TEL_1, "trecho": TRECHO_HORARIO}
    ]
    situacao = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    assert situacao.estado is EstadoClaim.DESCONHECIDO
    # A evidência e a decisão ficam consultáveis, mesmo sem sustentar.
    assert [e.ref.relevancia for e in situacao.evidencias] == [Veredito.NAO_SUSTENTA]


def test_o_falso_que_sustenta_torna_o_claim_observado():
    c = montar(validador=ValidadorFalso(Veredito.SUSTENTA))
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO)
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.OBSERVADO
    )


def test_o_falso_inconclusivo_mantem_o_claim_desconhecido():
    c = montar(validador=ValidadorFalso(Veredito.INCONCLUSIVO))
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO)
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.relevancia is Veredito.INCONCLUSIVO
    assert c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.DESCONHECIDO
    )


# --------------------------------------------------------------- o validador só decide o que a regra não decide
def test_o_validador_nao_e_chamado_quando_a_regra_determinística_decide():
    validador = ValidadorFalso(Veredito.NAO_SUSTENTA)
    c = montar(validador=validador)
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_TEL_1)  # o valor do Claim está no trecho
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert (ref.relevancia, ref.metodo) == (Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO)
    assert validador.chamadas == []


def test_o_mesmo_campo_pela_observacao_sustenta_sem_o_valor_no_trecho():
    validador = ValidadorFalso()
    c = montar(validador=validador)
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO, observation_id="obs-tel-1")
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert (ref.relevancia, ref.metodo) == (Veredito.SUSTENTA, Metodo.CAMPO)
    assert ref.valor_evidenciado == TEL_1
    assert validador.chamadas == []


def test_observacao_de_outro_campo_nao_sustenta():
    c = montar()
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO, observation_id="obs-horario")
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.relevancia is Veredito.INCONCLUSIVO


def test_observacao_atribuida_a_outro_alvo_nao_sustenta():
    c = montar()
    c.observacoes.adicionar_observacao(
        WS_A, "obs-outro-alvo", "snap-1", "telefone", TEL_1, alvo=OUTRO_ALVO
    )
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO, observation_id="obs-outro-alvo")
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.relevancia is Veredito.INCONCLUSIVO


def test_observacao_atribuida_ao_mesmo_alvo_sustenta():
    c = montar()
    c.observacoes.adicionar_observacao(
        WS_A, "obs-mesmo-alvo", "snap-1", "Telefone", TEL_1, alvo=ALVO
    )
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO, observation_id="obs-mesmo-alvo")
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.relevancia is Veredito.SUSTENTA


# --------------------------------------------------------------- L-012: o tipo do retorno, não só a igualdade
@pytest.mark.parametrize(
    "resposta",
    [None, "sustenta", "nao_sustenta", True, 1, {"veredito": "sustenta"}, object()],
)
def test_resposta_do_validador_que_nao_e_veredito_falha_fechado_sem_gravar(resposta):
    c = montar(validador=ValidadorFalso(resposta))
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO)
    with pytest.raises(VereditoInvalido) as erro:
        c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert TRECHO_HORARIO not in str(erro.value)
    assert c.armazenamento.listar_refs(WS_A, claim.claim_id) == []


def test_excecao_do_validador_sobe_e_nada_e_gravado():
    class Quebrado:
        def avaliar(self, **_: object) -> Veredito:
            raise TimeoutError("sem resposta")

    c = montar()
    c.servico._validador = Quebrado()  # type: ignore[assignment]
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO)
    with pytest.raises(TimeoutError):
        c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert c.armazenamento.listar_refs(WS_A, claim.claim_id) == []


def test_o_validador_nunca_recebe_o_trecho_de_fonte_restrita():
    validador = ValidadorFalso(Veredito.SUSTENTA)
    c = montar(validador=validador)
    claim = claim_telefone(c, campo="horario", valor="9h às 18h")
    ev = evidencia(c, snapshot_id="snap-restrito", trecho=TRECHO_HORARIO)
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert validador.chamadas == []
    assert ref.relevancia is Veredito.INCONCLUSIVO


def test_religar_o_mesmo_par_devolve_a_decisao_gravada_sem_chamar_o_validador_de_novo():
    validador = ValidadorFalso(Veredito.NAO_SUSTENTA)
    c = montar(validador=validador)
    claim = claim_telefone(c)
    ev = evidencia(c, trecho=TRECHO_HORARIO)
    primeira = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    validador.resposta = Veredito.SUSTENTA
    segunda = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert (primeira.criada, segunda.criada) == (True, False)
    assert segunda.entidade == primeira.entidade
    assert len(validador.chamadas) == 1


# --------------------------------------------------------------- matriz da regra determinística (L-005)
@pytest.mark.parametrize(
    ("valor", "trecho", "esperado"),
    [
        (TEL_1, TRECHO_TEL_1, True),
        (TEL_1, f"x{TEL_1}", True),  # a borda do valor é pontuação
        ("São Paulo", "ESTAMOS EM SÃO PAULO, SP", True),  # caixa
        ("Área  útil", "a área útil é de 40 m²", True),  # espaços
        ("５５５５", "tel 5555", True),  # largura plena (NFKC)
        ("123", "pedido 1234", False),  # colado a dígito
        ("123", "pedido 0123", False),
        ("ana", "banana", False),  # colado a letra
        ("ana", "falar com ana.", True),
        ("5", "são 5 dias", False),  # curto demais para decidir por presença
        ("sim", "sim", True),
        ("sim", "assim", False),
        ("", "qualquer coisa", False),
        ("valor ausente", "outro texto qualquer", False),
        (TEL_2, TRECHO_TEL_1, False),  # número parecido, outro número
        ("24h", "Atendemos 24h por dia", True),
        # Limite documentado: a regra é só de presença do texto e não lê negação.
        ("24h", "Não atendemos 24h", True),
    ],
)
def test_matriz_do_valor_no_trecho(valor, trecho, esperado):
    assert valor_no_trecho(valor, trecho) is esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("  Olá   Mundo ", "olá mundo"),
        ("ÉÉ", "éé"),
        ("ＡＢＣ", "abc"),
        ("a\tb\nc", "a b c"),
        ("ß", "ss"),
    ],
)
def test_normalizar(texto, esperado):
    assert normalizar(texto) == esperado
