"""Os seis estados, as três naturezas e as quatro dimensões do Claim (#200, critérios 2 e 6)."""

from datetime import timedelta

import evidencias_sinteticas as sinteticas
import pytest
from evidencias_sinteticas import (
    ALVO,
    CAMPO_UNICO,
    INICIO,
    OUTRO_ALVO,
    PRAZO,
    TEL_1,
    TEL_2,
    TRECHO_HORARIO,
    TRECHO_TEL_1,
    TRECHO_TEL_2,
    WS_A,
    evidencia,
)

from raio_x.empresas import Alvo
from raio_x.erros import RegistroImutavel
from raio_x.evidencias import (
    Dimensao,
    EstadoClaim,
    EvidenciaInvalida,
    Natureza,
    Veredito,
)
from raio_x.evidencias.estado import derivar_estado, em_conflito
from raio_x.verificacao_evidencia import DIMENSOES


# `telefone` aceita vários valores (#264). Aqui os cenários usam um campo de valor único, para que
# os casos de conflito continuem valendo e os de "não conflita" exercitem a regra.
def montar():
    c = sinteticas.montar()
    for observacao in c.observacoes.observacoes.values():
        if observacao["campo"] == "telefone":
            observacao["campo"] = CAMPO_UNICO
    return c


def claim_telefone(c, ws=WS_A, valor=TEL_1, **extra):
    return sinteticas.claim_telefone(c, ws, valor, **({"campo": CAMPO_UNICO} | extra))


def _estado(c, claim, prazo=PRAZO):
    return c.servico.situacao(WS_A, claim.claim_id, prazo=prazo).estado


def test_desconhecido_sem_nenhuma_evidencia():
    c = montar()
    assert _estado(c, claim_telefone(c)) is EstadoClaim.DESCONHECIDO


def test_observado_com_evidencia_observada_que_sustenta():
    c = montar()
    claim = claim_telefone(c)
    c.servico.vincular(WS_A, claim.claim_id, evidencia(c).evidence_id)
    assert _estado(c, claim) is EstadoClaim.OBSERVADO


def test_estimado_so_com_evidencia_estimada():
    c = montar()
    claim = claim_telefone(c)
    c.servico.vincular(WS_A, claim.claim_id, evidencia(c, tipo="estimado").evidence_id)
    assert _estado(c, claim) is EstadoClaim.ESTIMADO


def test_uma_evidencia_observada_basta_para_observado_mesmo_com_uma_estimada():
    c = montar()
    claim = claim_telefone(c)
    for tipo in ("estimado", "observado"):
        c.servico.vincular(WS_A, claim.claim_id, evidencia(c, tipo=tipo).evidence_id)
    assert _estado(c, claim) is EstadoClaim.OBSERVADO


def test_conflitante_preserva_as_duas_evidencias_consultaveis():
    c = montar()
    claim = claim_telefone(c)
    primeira = evidencia(c, trecho=TRECHO_TEL_1, observation_id="obs-tel-1")
    segunda = evidencia(c, trecho=TRECHO_TEL_2, observation_id="obs-tel-2")
    c.servico.vincular(WS_A, claim.claim_id, primeira.evidence_id)
    c.servico.vincular(WS_A, claim.claim_id, segunda.evidence_id)
    situacao = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    assert situacao.estado is EstadoClaim.CONFLITANTE
    assert {e.evidencia.evidence_id for e in situacao.evidencias} == {
        primeira.evidence_id,
        segunda.evidence_id,
    }
    assert {e.ref.valor_evidenciado for e in situacao.evidencias} == {TEL_1, TEL_2}
    assert {e.evidencia.trecho for e in situacao.evidencias} == {
        TRECHO_TEL_1,
        TRECHO_TEL_2,
    }
    # Nada foi descartado nem reescrito: as duas continuam no armazenamento.
    assert c.servico.obter_evidencia(WS_A, primeira.evidence_id) == primeira
    assert c.servico.obter_evidencia(WS_A, segunda.evidence_id) == segunda


def test_claims_do_mesmo_alvo_e_campo_com_valores_diferentes_ficam_conflitantes():
    c = montar()
    a = claim_telefone(c, valor=TEL_1)
    b = claim_telefone(c, valor=TEL_2)
    c.servico.vincular(WS_A, a.claim_id, evidencia(c, trecho=TRECHO_TEL_1).evidence_id)
    assert _estado(c, a) is EstadoClaim.OBSERVADO
    c.servico.vincular(WS_A, b.claim_id, evidencia(c, trecho=TRECHO_TEL_2).evidence_id)
    assert _estado(c, a) is EstadoClaim.CONFLITANTE
    assert _estado(c, b) is EstadoClaim.CONFLITANTE


def test_claims_de_outro_alvo_ou_de_outro_campo_nao_geram_conflito():
    c = montar()
    a = claim_telefone(c, valor=TEL_1)
    c.servico.vincular(WS_A, a.claim_id, evidencia(c, trecho=TRECHO_TEL_1).evidence_id)
    outro_alvo = claim_telefone(c, valor=TEL_2, alvo=OUTRO_ALVO)
    c.servico.vincular(
        WS_A, outro_alvo.claim_id, evidencia(c, trecho=TRECHO_TEL_2).evidence_id
    )
    outro_campo = claim_telefone(c, campo="horario", valor="9h às 18h")
    c.servico.vincular(
        WS_A, outro_campo.claim_id, evidencia(c, trecho=TRECHO_HORARIO).evidence_id
    )
    assert _estado(c, a) is EstadoClaim.OBSERVADO
    assert _estado(c, outro_alvo) is EstadoClaim.OBSERVADO
    assert _estado(c, outro_campo) is EstadoClaim.OBSERVADO


def test_o_claim_irmao_sem_evidencia_que_sustenta_nao_gera_conflito():
    c = montar()
    a = claim_telefone(c, valor=TEL_1)
    claim_telefone(c, valor=TEL_2)  # sem evidência
    c.servico.vincular(WS_A, a.claim_id, evidencia(c, trecho=TRECHO_TEL_1).evidence_id)
    assert _estado(c, a) is EstadoClaim.OBSERVADO


def test_evidencia_do_mesmo_valor_nao_e_conflito():
    c = montar()
    claim = claim_telefone(c)
    for observation_id in (None, "obs-tel-1"):
        ev = evidencia(c, observation_id=observation_id)
        c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert _estado(c, claim) is EstadoClaim.OBSERVADO


def test_conflito_exige_duas_evidencias_validas_com_valores_distintos():
    """L-104 e L-107: zero, uma e duas evidências, sempre pelo serviço público."""
    c = montar()
    claim = claim_telefone(c, valor=TEL_1)
    assert _estado(c, claim) is EstadoClaim.DESCONHECIDO  # zero evidências

    # Uma só evidência, de valor diferente do Claim, não é conflito nem sustentação: o vínculo
    # fica `nao_sustenta` (a divergência é visível no EvidenceRef) e o Claim segue `desconhecido`.
    divergente = evidencia(c, trecho=TRECHO_TEL_2, observation_id="obs-tel-2")
    ref = c.servico.vincular(WS_A, claim.claim_id, divergente.evidence_id).entidade
    assert ref.relevancia is Veredito.NAO_SUSTENTA
    situacao = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    assert situacao.estado is EstadoClaim.DESCONHECIDO
    assert len(situacao.evidencias) == 1
    assert situacao.evidencias[0].ref.valor_evidenciado == TEL_2
    assert situacao.evidencias[0].ref.valor_evidenciado != claim.valor

    # A segunda evidência, distinta, que sustenta o valor do Claim, contra a que diverge: conflito.
    igual = evidencia(c, trecho=TRECHO_TEL_1, observation_id="obs-tel-1")
    c.servico.vincular(WS_A, claim.claim_id, igual.evidence_id)
    situacao = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    assert situacao.estado is EstadoClaim.CONFLITANTE
    assert {e.evidencia.evidence_id for e in situacao.evidencias} == {
        divergente.evidence_id,
        igual.evidence_id,
    }


def test_evidencia_que_sustenta_e_outra_distinta_que_diverge_ficam_conflitantes():
    c = montar()
    claim = claim_telefone(c, valor=TEL_1)
    a = evidencia(c, trecho=TRECHO_TEL_1, observation_id="obs-tel-1")
    b = evidencia(c, trecho=TRECHO_TEL_2, observation_id="obs-tel-2")
    ref_a = c.servico.vincular(WS_A, claim.claim_id, a.evidence_id).entidade
    ref_b = c.servico.vincular(WS_A, claim.claim_id, b.evidence_id).entidade
    assert (ref_a.relevancia, ref_b.relevancia) == (
        Veredito.SUSTENTA,
        Veredito.NAO_SUSTENTA,
    )
    situacao = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    assert situacao.estado is EstadoClaim.CONFLITANTE
    assert [e.ref.relevancia for e in situacao.evidencias] == [
        Veredito.SUSTENTA,
        Veredito.NAO_SUSTENTA,
    ]


def test_duas_evidencias_que_divergem_do_claim_no_mesmo_valor_nao_sao_conflito():
    c = montar()
    claim = claim_telefone(c, valor=TEL_1)
    for observation_id in ("obs-tel-2", "obs-tel-2"):
        c.servico.vincular(
            WS_A,
            claim.claim_id,
            evidencia(
                c, trecho=TRECHO_TEL_2, observation_id=observation_id
            ).evidence_id,
        )
    assert _estado(c, claim) is EstadoClaim.DESCONHECIDO


def test_a_mesma_evidencia_que_diverge_de_um_claim_e_sustenta_o_irmao_nao_e_conflito():
    c = montar()
    a = claim_telefone(c, valor=TEL_1)
    b = claim_telefone(c, valor=TEL_2)
    unica = evidencia(c, trecho=TRECHO_TEL_2, observation_id="obs-tel-2")
    ref_a = c.servico.vincular(WS_A, a.claim_id, unica.evidence_id).entidade
    ref_b = c.servico.vincular(WS_A, b.claim_id, unica.evidence_id).entidade
    assert (ref_a.relevancia, ref_b.relevancia) == (
        Veredito.NAO_SUSTENTA,
        Veredito.SUSTENTA,
    )
    assert _estado(c, a) is EstadoClaim.DESCONHECIDO
    assert _estado(c, b) is EstadoClaim.OBSERVADO


def test_o_valor_do_proprio_claim_nao_conta_como_evidencia_no_conflito():
    c = montar()
    claim = claim_telefone(c, valor=TEL_1)
    # O trecho traz o valor do Claim; a observação só confirma o mesmo campo e valor.
    ev = evidencia(c, trecho=TRECHO_TEL_1, observation_id="obs-tel-1")
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert _estado(c, claim) is EstadoClaim.OBSERVADO


def test_evidencia_que_nao_sustenta_nao_entra_na_conta_do_conflito():
    c = montar()
    claim = claim_telefone(c, valor=TEL_1)
    c.servico.vincular(
        WS_A, claim.claim_id, evidencia(c, trecho=TRECHO_TEL_1).evidence_id
    )
    # Mesmo campo e outro valor no trecho, mas sem observação nem valor do Claim: inconclusivo.
    c.servico.vincular(
        WS_A, claim.claim_id, evidencia(c, trecho=TRECHO_HORARIO).evidence_id
    )
    assert _estado(c, claim) is EstadoClaim.OBSERVADO


def test_conflito_entre_fonte_restrita_e_fonte_livre_compara_pelo_hash():
    c = montar()
    claim = claim_telefone(c, valor=TEL_1)
    restrita = evidencia(
        c, snapshot_id="snap-restrito", observation_id="obs-tel-restrito"
    )  # mostra TEL_1, mas só o hash fica guardado
    livre = evidencia(c, trecho=TRECHO_TEL_2, observation_id="obs-tel-2")
    c.servico.vincular(WS_A, claim.claim_id, restrita.evidence_id)
    assert _estado(c, claim) is EstadoClaim.RESTRITO
    c.servico.vincular(WS_A, claim.claim_id, livre.evidence_id)
    assert _estado(c, claim) is EstadoClaim.CONFLITANTE


TRECHO_DOIS_TELEFONES = f"Telefones: {TEL_1} e {TEL_2}"


def _snapshot_com_dois_telefones(c):
    pagina = f"<html><body><p>{TRECHO_DOIS_TELEFONES}</p></body></html>".encode()
    c.observacoes.adicionar_snapshot(WS_A, "snap-dois", pagina)


def test_uma_evidencia_com_dois_valores_ligada_a_claims_irmaos_nao_e_conflito():
    """L-104: o mesmo evidence_id em dois vinculos nao vira duas evidencias."""
    c = montar()
    _snapshot_com_dois_telefones(c)
    a = claim_telefone(c, valor=TEL_1)
    b = claim_telefone(c, valor=TEL_2)
    unica = evidencia(c, snapshot_id="snap-dois", trecho=TRECHO_DOIS_TELEFONES)
    ref_a = c.servico.vincular(WS_A, a.claim_id, unica.evidence_id).entidade
    ref_b = c.servico.vincular(WS_A, b.claim_id, unica.evidence_id).entidade
    # Os dois vinculos levam valores diferentes (o do proprio Claim), sobre a mesma Evidence.
    assert ref_a.valor_sha256 != ref_b.valor_sha256
    assert ref_a.evidence_id == ref_b.evidence_id == unica.evidence_id
    for claim in (a, b):
        situacao = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
        assert situacao.estado is EstadoClaim.OBSERVADO
        # A resposta traz uma Evidence so, nunca duas.
        assert [e.evidencia.evidence_id for e in situacao.evidencias] == [
            unica.evidence_id
        ]


def test_duas_evidencias_distintas_com_valores_distintos_continuam_conflitantes():
    c = montar()
    a = claim_telefone(c, valor=TEL_1)
    b = claim_telefone(c, valor=TEL_2)
    c.servico.vincular(WS_A, a.claim_id, evidencia(c, trecho=TRECHO_TEL_1).evidence_id)
    c.servico.vincular(WS_A, b.claim_id, evidencia(c, trecho=TRECHO_TEL_2).evidence_id)
    assert _estado(c, a) is EstadoClaim.CONFLITANTE
    assert _estado(c, b) is EstadoClaim.CONFLITANTE


def test_duas_evidencias_distintas_com_o_mesmo_valor_nao_sao_conflito():
    c = montar()
    a = claim_telefone(c, valor=TEL_1)
    irmao = claim_telefone(c, valor=TEL_1)
    c.servico.vincular(WS_A, a.claim_id, evidencia(c, trecho=TRECHO_TEL_1).evidence_id)
    c.servico.vincular(
        WS_A,
        irmao.claim_id,
        evidencia(c, trecho=TRECHO_TEL_1, observation_id="obs-tel-1").evidence_id,
    )
    assert _estado(c, a) is EstadoClaim.OBSERVADO
    assert _estado(c, irmao) is EstadoClaim.OBSERVADO


def test_restrito_quando_toda_evidencia_que_sustenta_e_de_fonte_restrita():
    c = montar()
    claim = claim_telefone(c)
    ev = evidencia(c, snapshot_id="snap-restrito", observation_id="obs-tel-restrito")
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    situacao = c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    assert situacao.estado is EstadoClaim.RESTRITO
    assert situacao.evidencias[0].evidencia.trecho is None


def test_uma_evidencia_livre_junto_da_restrita_tira_o_claim_de_restrito():
    c = montar()
    claim = claim_telefone(c)
    restrita = evidencia(
        c, snapshot_id="snap-restrito", observation_id="obs-tel-restrito"
    )
    c.servico.vincular(WS_A, claim.claim_id, restrita.evidence_id)
    c.servico.vincular(WS_A, claim.claim_id, evidencia(c).evidence_id)
    assert _estado(c, claim) is EstadoClaim.OBSERVADO


def test_desatualizado_quando_a_mais_recente_passou_do_prazo_com_o_relogio_injetado():
    c = montar()
    claim = claim_telefone(c)
    c.servico.vincular(WS_A, claim.claim_id, evidencia(c).evidence_id)
    c.relogio.avancar(PRAZO)  # exatamente no prazo ainda vale
    assert _estado(c, claim) is EstadoClaim.OBSERVADO
    c.relogio.avancar(timedelta(seconds=1))
    assert _estado(c, claim) is EstadoClaim.DESATUALIZADO
    # O prazo é parâmetro: com um prazo maior, a mesma evidência volta a valer.
    assert _estado(c, claim, prazo=PRAZO * 2) is EstadoClaim.OBSERVADO


def test_a_evidencia_mais_recente_decide_o_frescor():
    c = montar()
    c.observacoes.adicionar_snapshot(
        WS_A, "snap-novo", capturado_em=INICIO + timedelta(days=40)
    )
    claim = claim_telefone(c)
    c.servico.vincular(WS_A, claim.claim_id, evidencia(c).evidence_id)
    c.servico.vincular(
        WS_A, claim.claim_id, evidencia(c, snapshot_id="snap-novo").evidence_id
    )
    c.relogio.avancar(timedelta(days=45))
    assert _estado(c, claim) is EstadoClaim.OBSERVADO


@pytest.mark.parametrize(
    "prazo", [None, 30, "30d", timedelta(0), -PRAZO, 2.5, float("nan")]
)
def test_prazo_ausente_ou_invalido_falha_fechado(prazo):
    c = montar()
    claim = claim_telefone(c)
    with pytest.raises(EvidenciaInvalida):
        c.servico.situacao(WS_A, claim.claim_id, prazo=prazo)


# --------------------------------------------------------------- precedência (função pura)
def test_precedencia_dos_estados():
    c = montar()
    claim = claim_telefone(c)
    sust = [
        _evidencia_do_claim(c, claim, snapshot_id="snap-restrito"),
    ]
    agora = INICIO + timedelta(days=400)
    assert derivar_estado([], conflito=True, agora=agora, prazo=PRAZO) is (
        EstadoClaim.DESCONHECIDO
    )
    assert derivar_estado(sust, conflito=True, agora=agora, prazo=PRAZO) is (
        EstadoClaim.CONFLITANTE
    )
    assert derivar_estado(sust, conflito=False, agora=agora, prazo=PRAZO) is (
        EstadoClaim.RESTRITO
    )


def _evidencia_do_claim(c, claim, **extra):
    ev = evidencia(c, observation_id="obs-tel-restrito", **extra)
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    return c.servico.evidencias_do_claim(WS_A, claim.claim_id)[-1]


def test_conflito_compara_valores_normalizados_de_evidencias_distintas():
    assert em_conflito([("e1", "Sim"), ("e2", "sim "), ("e3", "SIM")]) is False
    assert em_conflito([("e1", "sim"), ("e2", "não")]) is True
    assert em_conflito([]) is False


def test_conflito_exige_evidencias_distintas():
    # A mesma Evidence com dois valores (dois Claims irmãos) não é conflito.
    assert em_conflito([("e1", "sim"), ("e1", "não")]) is False
    assert em_conflito([("e1", "sim"), ("e1", "não"), ("e2", "sim")]) is True


# --------------------------------------------------------------- naturezas e dimensões
@pytest.mark.parametrize("natureza", ["fato", "relato_de_terceiro", "hipotese"])
def test_as_tres_naturezas(natureza):
    c = montar()
    claim = claim_telefone(c, natureza=natureza)
    assert claim.natureza is Natureza(natureza)
    assert c.servico.obter_claim(WS_A, claim.claim_id).natureza.value == natureza


def test_so_existem_tres_naturezas():
    assert [n.value for n in Natureza] == ["fato", "relato_de_terceiro", "hipotese"]


def test_as_quatro_dimensoes_sao_as_do_validador_literal():
    assert tuple(d.value for d in Dimensao) == DIMENSOES


def test_os_seis_estados():
    assert {e.value for e in EstadoClaim} == {
        "observado",
        "estimado",
        "desconhecido",
        "conflitante",
        "restrito",
        "desatualizado",
    }


@pytest.mark.parametrize(
    "extra",
    [
        {"natureza": "certeza"},
        {"natureza": None},
        {"natureza": 1},
        {"dimensao": "financeiro"},
        {"dimensao": None},
        {"campo": ""},
        {"campo": "   "},
        {"campo": "x" * 500},
        {"valor": ""},
        {"valor": None},
        {"valor": 5},
        {"valor": "x" * 5000},
        {"alvo": None},
        {"alvo": ("company", "x")},
        {"alvo": Alvo("loja", "x")},
        {"alvo": Alvo("company", " ")},
    ],
)
def test_claim_invalido_falha_antes_de_gravar(extra):
    c = montar()
    with pytest.raises(Exception) as erro:  # noqa: B017,PT011 - o tipo é conferido abaixo
        claim_telefone(c, **extra)
    assert isinstance(erro.value, ValueError)
    assert c.armazenamento.listar_claims_do_alvo(WS_A, ALVO.tipo, ALVO.id) == []


def test_o_mesmo_claim_id_e_idempotente_e_nao_reescreve_outro_conteudo():
    c = montar()
    primeiro = c.servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo="telefone",
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
        claim_id="cl-fixo",
    )
    repetido = c.servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo="telefone",
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
        claim_id="cl-fixo",
    )
    assert (primeiro.criada, repetido.criada) == (True, False)
    with pytest.raises(RegistroImutavel):
        c.servico.registrar_claim(
            WS_A,
            alvo=ALVO,
            campo="telefone",
            valor=TEL_2,
            dimensao="comercial",
            natureza="fato",
            claim_id="cl-fixo",
        )
    assert c.servico.obter_claim(WS_A, "cl-fixo").valor == TEL_1


def test_veredito_so_tem_tres_valores():
    assert {v.value for v in Veredito} == {"sustenta", "nao_sustenta", "inconclusivo"}


@pytest.mark.parametrize("dimensao", list(Dimensao))
def test_as_quatro_dimensoes_aceitam_o_enum_e_o_texto(dimensao):
    c = montar()
    por_enum = claim_telefone(c, dimensao=dimensao, natureza=Natureza.HIPOTESE)
    por_texto = claim_telefone(c, dimensao=dimensao.value)
    assert por_enum.dimensao is por_texto.dimensao is dimensao
    assert por_enum.natureza is Natureza.HIPOTESE
