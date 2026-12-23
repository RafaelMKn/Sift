"""Estados, sinais, lacunas e recusas da oportunidade (#292)."""

from dataclasses import replace

import pytest
from oportunidades_sinteticas import (
    AGORA,
    ALVO,
    OFERTA,
    PROPOSICAO,
    WS,
    entrada,
    fit,
    oportunidade,
    situacao,
    vinculo,
)

from raio_x.empresas import Alvo
from raio_x.evidencias import EstadoClaim, Natureza
from raio_x.oportunidades import (
    CodigoDeRecusa,
    Contraindicacao,
    EstadoDaOportunidade,
    MotivoDaLacuna,
    MotivoDoEstado,
    OportunidadeRecusada,
    Proposicao,
    montar_oportunidade,
)

PENDENTE = EstadoDaOportunidade.PENDENTE
FUNDAMENTADA = EstadoDaOportunidade.FUNDAMENTADA
CONTRAINDICADA = EstadoDaOportunidade.CONTRAINDICADA

# A decisão esperada para cada valor. Valor novo sem linha aqui derruba o teste.
FUNDAMENTA_PELO_ESTADO = {
    EstadoClaim.OBSERVADO: True,
    EstadoClaim.ESTIMADO: False,
    EstadoClaim.DESCONHECIDO: False,
    EstadoClaim.CONFLITANTE: False,
    EstadoClaim.RESTRITO: False,
    EstadoClaim.DESATUALIZADO: False,
}
FUNDAMENTA_PELA_NATUREZA = {
    Natureza.FATO: True,
    Natureza.RELATO_DE_TERCEIRO: False,
    Natureza.HIPOTESE: False,
}


def test_todo_estado_e_natureza_tem_decisao():
    assert set(FUNDAMENTA_PELO_ESTADO) == set(EstadoClaim)
    assert set(FUNDAMENTA_PELA_NATUREZA) == set(Natureza)


@pytest.mark.parametrize("natureza", list(Natureza))
@pytest.mark.parametrize("estado", list(EstadoClaim))
def test_so_fato_observado_fundamenta(estado, natureza):
    resultado = oportunidade(entrada(situacao(estado=estado, natureza=natureza)))
    if FUNDAMENTA_PELO_ESTADO[estado] and FUNDAMENTA_PELA_NATUREZA[natureza]:
        assert resultado.estado is FUNDAMENTADA
        assert resultado.motivos == (MotivoDoEstado.COMPLETA,)
        assert [(s.claim_id, s.evidence_ids) for s in resultado.sinais] == [
            ("claim-a", ("ev-claim-a",))
        ]
        assert resultado.lacunas == ()
    else:
        assert resultado.estado is PENDENTE
        assert resultado.motivos == (MotivoDoEstado.SEM_SINAL,)
        assert resultado.sinais == ()
        esperado = (
            estado.value if estado is not EstadoClaim.OBSERVADO else natureza.value
        )
        assert [x.motivo for x in resultado.lacunas] == [MotivoDaLacuna(esperado)]


def test_campo_conflitante_derruba_o_irmao_observado():
    resultado = oportunidade(
        entrada(
            situacao("a", campo="automacao"),
            situacao("b", EstadoClaim.CONFLITANTE, campo="Automacao"),
        )
    )
    assert resultado.sinais == ()
    assert {x.motivo for x in resultado.lacunas} == {MotivoDaLacuna.CONFLITANTE}


def test_fit_nulo_e_fit_zero_tem_motivos_diferentes():
    nulo = oportunidade(entrada(situacao(), nota=None))
    zero = oportunidade(entrada(situacao(), nota=0))
    assert (nulo.estado, nulo.motivos) == (PENDENTE, (MotivoDoEstado.FIT_NULO,))
    assert (zero.estado, zero.motivos) == (
        CONTRAINDICADA,
        (MotivoDoEstado.FIT_PROIBIDO,),
    )
    assert (nulo.fit_nota, zero.fit_nota) == (None, 0)


@pytest.mark.parametrize(
    ("proposicao", "motivos"),
    [
        (None, ("sem_hipotese", "sem_pergunta")),
        (Proposicao(hipotese="Só hipótese."), ("sem_pergunta",)),
        (Proposicao(pergunta="Só pergunta?"), ("sem_hipotese",)),
    ],
)
def test_sem_hipotese_ou_pergunta_fica_pendente(proposicao, motivos):
    resultado = oportunidade(entrada(situacao(), nota=10), proposicao)
    assert (resultado.estado, resultado.motivos) == (PENDENTE, motivos)


def test_sem_claims_lista_tudo_o_que_falta():
    resultado = oportunidade(entrada(nota=None), None)
    assert resultado.motivos == (
        "fit_nulo",
        "sem_sinal",
        "sem_hipotese",
        "sem_pergunta",
    )


def _com_contraindicacao(*claim_ids: str) -> Proposicao:
    return replace(
        PROPOSICAO,
        contraindicacoes=(Contraindicacao("Já automatizado.", claim_ids),),
    )


def test_contraindicacao_sustentada_vence_fit_dez():
    dados = entrada(situacao("a"), situacao("b"), nota=10)
    resultado = oportunidade(dados, _com_contraindicacao("b", "b"))
    assert resultado.estado is CONTRAINDICADA
    assert resultado.motivos == (MotivoDoEstado.CONTRAINDICACAO_SUSTENTADA,)
    assert [s.claim_id for s in resultado.sinais] == ["a"]
    assert [s.claim_id for c in resultado.contraindicacoes for s in c.citacoes] == ["b"]


def test_contraindicacao_so_com_desconhecido_vira_lacuna():
    dados = entrada(situacao("a"), situacao("b", EstadoClaim.DESCONHECIDO), nota=10)
    resultado = oportunidade(dados, _com_contraindicacao("b"))
    assert resultado.estado is FUNDAMENTADA
    assert resultado.contraindicacoes == ()
    assert [(x.claim_id, x.motivo) for x in resultado.lacunas] == [
        ("b", MotivoDaLacuna.DESCONHECIDO)
    ]


@pytest.mark.parametrize(
    ("proposicao", "codigo"),
    [
        (_com_contraindicacao("fora"), "claim_fora_da_entrada"),
        (_com_contraindicacao(), "entrada_invalida"),
        (Proposicao(hipotese=""), "texto_invalido"),
        (Proposicao(pergunta="  "), "texto_invalido"),
        (Proposicao(condicoes=("\ud800",)), "texto_invalido"),
        (Proposicao(condicoes=["lista"]), "entrada_invalida"),
        ("texto", "entrada_invalida"),
    ],
)
def test_proposicao_invalida_e_recusada(proposicao, codigo):
    with pytest.raises(OportunidadeRecusada) as erro:
        oportunidade(entrada(situacao()), proposicao)
    assert erro.value.codigo == codigo


def test_textos_no_limite():
    assert oportunidade(entrada(situacao()), Proposicao(hipotese="x" * 20_000))
    with pytest.raises(OportunidadeRecusada):
        oportunidade(entrada(situacao()), Proposicao(hipotese="x" * 20_001))


SEGREDO = "marcador-que-nao-pode-aparecer"
OUTRO_ALVO = Alvo("company", SEGREDO)


def _trocar(**campos):
    return lambda: replace(entrada(situacao()), **campos)


RECUSAS = {
    "ws_da_entrada": (_trocar(workspace_id=SEGREDO), "workspace_divergente"),
    "ws_da_oferta": (
        _trocar(oferta=replace(OFERTA, workspace_id=SEGREDO)),
        "workspace_divergente",
    ),
    "ws_do_fit": (
        _trocar(fit=replace(fit(), workspace_id=SEGREDO)),
        "workspace_divergente",
    ),
    "ws_do_claim": (_trocar(claims=(situacao(ws=SEGREDO),)), "workspace_divergente"),
    "ws_da_evidencia": (
        _trocar(
            claims=(
                replace(situacao(), evidencias=(vinculo("claim-a", "e", SEGREDO),)),
            )
        ),
        "workspace_divergente",
    ),
    "alvo_do_fit": (_trocar(fit=replace(fit(), alvo=OUTRO_ALVO)), "alvo_divergente"),
    "alvo_do_claim": (
        _trocar(claims=(situacao(alvo=OUTRO_ALVO),)),
        "alvo_divergente",
    ),
    "alvo_de_tipo_desconhecido": (
        _trocar(alvo=Alvo(SEGREDO, "x")),
        "entrada_invalida",
    ),
    "outra_oferta": (
        _trocar(fit=replace(fit(), oferta_id=SEGREDO)),
        "oferta_divergente",
    ),
    "nota_fora_da_escala": (_trocar(fit=fit(5)), "fit_invalido"),
    "nota_float": (_trocar(fit=fit(7.0)), "fit_invalido"),
    "nota_booleana": (_trocar(fit=fit(True, "pontuado")), "fit_invalido"),
    "pontuado_zero": (_trocar(fit=fit(0, "pontuado")), "fit_invalido"),
    "proibido_dez": (_trocar(fit=fit(10, "proibido")), "fit_invalido"),
    "estado_de_fit": (_trocar(fit=fit(7, SEGREDO)), "fit_invalido"),
    "oferta_sem_descricao": (
        _trocar(oferta=replace(OFERTA, descricao="")),
        "texto_invalido",
    ),
    "oferta_ausente": (_trocar(oferta=None), "entrada_invalida"),
    "fit_ausente": (_trocar(fit=None), "entrada_invalida"),
    "claims_ausentes": (_trocar(claims=None), "entrada_invalida"),
    "claim_de_outro_tipo": (_trocar(claims=(SEGREDO,)), "claim_invalido"),
    "estado_como_texto": (
        _trocar(claims=(replace(situacao(), estado="observado"),)),
        "claim_invalido",
    ),
    "evidencia_de_outro_claim": (
        _trocar(claims=(replace(situacao(), evidencias=(vinculo(SEGREDO, "e"),)),)),
        "claim_invalido",
    ),
    "observado_sem_evidencia": (
        _trocar(claims=(replace(situacao(), evidencias=()),)),
        "claim_sem_evidencia",
    ),
    "valor_vazio": (
        _trocar(claims=(replace(situacao(), valor_vigente=""),)),
        "texto_invalido",
    ),
    "claim_repetido_divergente": (
        _trocar(claims=(situacao(), situacao(valor=SEGREDO))),
        "claim_divergente",
    ),
}


@pytest.mark.parametrize("caso", RECUSAS)
def test_recusa_com_codigo_fixo_e_sem_eco(caso):
    montar, codigo = RECUSAS[caso]
    with pytest.raises(OportunidadeRecusada) as erro:
        oportunidade(montar())
    assert erro.value.codigo == CodigoDeRecusa(codigo)
    assert SEGREDO not in str(erro.value) and SEGREDO not in repr(erro.value)
    assert erro.value.__suppress_context__ or erro.value.__context__ is None


def test_claim_repetido_igual_conta_uma_vez():
    resultado = oportunidade(entrada(situacao(), situacao()))
    assert len(resultado.sinais) == 1


@pytest.mark.parametrize("em", [None, AGORA.replace(tzinfo=None), "2026-01-03"])
def test_data_sem_fuso_e_recusada(em):
    with pytest.raises(OportunidadeRecusada) as erro:
        montar_oportunidade(entrada(), oportunidade_id="op", em=em)
    assert erro.value.codigo == CodigoDeRecusa.DATA_INVALIDA


def test_chave_da_oportunidade_vem_dos_parametros():
    resultado = oportunidade(entrada(situacao()))
    assert (resultado.workspace_id, resultado.oportunidade_id) == (WS, "op-sintetica")
    assert (resultado.alvo, resultado.oferta_id) == (ALVO, OFERTA.oferta_id)
    assert resultado.criada_em == AGORA.isoformat()
