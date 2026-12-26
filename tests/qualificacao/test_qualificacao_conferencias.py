"""O que a criação de uma `Qualification` confere (#319, ressalvas do laudo da #306)."""

from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta, timezone
from itertools import product
from zoneinfo import ZoneInfo

import pytest
from qualificacao_sintetica import (
    CRITERIOS,
    EM,
    ICP,
    OFERTA,
    POLITICA,
    VENCE,
    WS,
    avaliar,
    criterio,
    entrada,
    ref,
)

from raio_x.empresas import Alvo
from raio_x.qualificacao import (
    CodigoDeRecusa,
    CodigoDoGate,
    CriterioAvaliado,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    EntradaDaQualificacao,
    Estado,
    Gate,
    GateResult,
    MotivoDeStale,
    QualificacaoRecusada,
    Qualification,
    Resultado,
    StaleQualification,
    conferir_validade,
    qualificar,
)

INVALIDA = CodigoDeRecusa.ENTRADA_INVALIDA
UM_MICROSSEGUNDO = timedelta(microseconds=1)


def recusa(codigo: CodigoDeRecusa, chamada) -> None:
    with pytest.raises(QualificacaoRecusada) as erro:
        chamada()
    assert erro.value.codigo is codigo


def com_gate(q: Qualification, gate: Gate, **trocas: object) -> Qualification:
    """A qualificação com um GateResult trocado, como numa linha errada do banco."""
    gates = tuple(replace(g, **trocas) if g.gate is gate else g for g in q.gates)
    return replace(q, gates=gates)


# ------------------------------------------------------------------ Workspace, tipos e alvo
@pytest.mark.parametrize(
    ("trocas", "codigo"),
    [
        ({"icp": replace(ICP, workspace_id="b")}, CodigoDeRecusa.WORKSPACE_DIVERGENTE),
        (
            {"politica": replace(POLITICA, workspace_id="b")},
            CodigoDeRecusa.WORKSPACE_DIVERGENTE,
        ),
        ({"workspace_id": "b"}, CodigoDeRecusa.WORKSPACE_DIVERGENTE),
        ({"icp": None}, CodigoDeRecusa.ICP_INVALIDO),
        ({"icp": POLITICA}, CodigoDeRecusa.ICP_INVALIDO),
        ({"politica": None}, CodigoDeRecusa.POLITICA_INVALIDA),
        ({"politica": ICP}, CodigoDeRecusa.POLITICA_INVALIDA),
        ({"workspace_id": None}, INVALIDA),
        ({"workspace_id": ""}, INVALIDA),
        ({"qualification_id": None}, INVALIDA),
        ({"qualification_id": " "}, INVALIDA),
        ({"oferta_id": None}, INVALIDA),
        ({"oferta_id": ""}, INVALIDA),
        ({"alvo": None}, INVALIDA),
        ({"alvo": ("company", "empresa-1")}, INVALIDA),
        ({"alvo": Alvo(None, None)}, INVALIDA),
        ({"alvo": Alvo("company", None)}, INVALIDA),
        ({"alvo": Alvo("company", " ")}, INVALIDA),
        ({"alvo": Alvo("pessoa", "p-1")}, INVALIDA),
        ({"gates": None}, INVALIDA),
        ({"criada_em": "2026-01-10"}, CodigoDeRecusa.DATA_INVALIDA),
        ({"valida_ate": "2026-01-10"}, CodigoDeRecusa.DATA_INVALIDA),
    ],
)
def test_issue_319_criar_uma_qualificacao_confere_cada_campo(trocas, codigo):
    q = avaliar()
    recusa(codigo, lambda: replace(q, **trocas))
    # Par oposto: a cópia com os mesmos valores é aceita.
    assert replace(q, **{nome: getattr(q, nome) for nome in trocas}) == q


@pytest.mark.parametrize("campo", ["workspace_id", "oferta_id"])
def test_issue_319_entrada_sem_workspace_ou_oferta_e_recusada(campo):
    dados = {"workspace_id": WS, "alvo": Alvo("company", "e"), "oferta_id": OFERTA}
    assert EntradaDaQualificacao(**dados)
    recusa(INVALIDA, lambda: EntradaDaQualificacao(**(dados | {campo: ""})))


@pytest.mark.parametrize("campo", ["workspace_id", "icp_id"])
def test_issue_319_icp_e_politica_sem_chave_sao_recusados(campo):
    recusa(CodigoDeRecusa.ICP_INVALIDO, lambda: replace(ICP, **{campo: ""}))
    da_politica = campo.replace("icp", "policy")
    recusa(
        CodigoDeRecusa.POLITICA_INVALIDA,
        lambda: replace(POLITICA, **{da_politica: ""}),
    )


# ------------------------------------------------------------------ resultado e código
COMBINAM = {
    *product(Gate, [Resultado.PASSOU], [CodigoDoGate.ATENDIDO]),
    *product(Gate, [Resultado.FALHOU], [CodigoDoGate.NAO_ATENDIDO]),
    *product(Gate, [Resultado.BLOQUEADO], [CodigoDoGate.BLOQUEADO]),
    *product(
        Gate,
        [Resultado.DESCONHECIDO],
        [CodigoDoGate.SEM_DADO, CodigoDoGate.SEM_REFERENCIA],
    ),
    (Gate.FIT, Resultado.DESCONHECIDO, CodigoDoGate.FIT_NULO),
    (Gate.FIT, Resultado.FALHOU, CodigoDoGate.FIT_ABAIXO_DO_LIMIAR),
    (Gate.ICP, Resultado.FALHOU, CodigoDoGate.CRITERIO_IMPEDITIVO),
    (Gate.ICP, Resultado.FALHOU, CodigoDoGate.CRITERIO_NAO_ATENDIDO),
    (Gate.ICP, Resultado.DESCONHECIDO, CodigoDoGate.CRITERIO_SEM_AVALIACAO),
}


@pytest.mark.parametrize("gate", Gate)
def test_issue_319_resultado_que_nao_combina_com_o_codigo_e_recusado(gate):
    for resultado, codigo in product(Resultado, CodigoDoGate):
        if (gate, resultado, codigo) in COMBINAM:
            assert GateResult(gate, resultado, codigo, (ref("a"),)).codigo is codigo
        else:
            recusa(INVALIDA, lambda r=resultado, c=codigo: GateResult(gate, r, c))


@pytest.mark.parametrize("gate", Gate)
def test_issue_319_gate_que_passou_sem_referencia_e_recusado(gate):
    q = avaliar()
    if gate is Gate.BLOQUEIOS:
        assert com_gate(q, gate, referencias=()) == q
    else:
        recusa(INVALIDA, lambda: com_gate(q, gate, referencias=()))


def test_issue_319_mesma_referencia_com_duas_marcas_e_recusada_na_criacao():
    q = avaliar()
    outra = (ref("identidade", "m2"),)
    recusa(
        CodigoDeRecusa.REFERENCIA_DIVERGENTE,
        lambda: com_gate(q, Gate.CONTATO, referencias=outra),
    )
    igual = com_gate(q, Gate.CONTATO, referencias=(ref("identidade"),))
    assert igual.estado is Estado.ACTIONABLE


# ------------------------------------------------------------------ `replace` e stale
def vencida() -> Qualification:
    q = avaliar()
    return conferir_validade(
        q,
        icp=ICP,
        politica=POLITICA,
        referencias=q.referencias,
        em=VENCE + UM_MICROSSEGUNDO,
    )


def test_issue_319_replace_nao_apaga_os_motivos_de_stale():
    velha = vencida()
    assert isinstance(velha, StaleQualification)
    assert velha.motivos_de_stale == (MotivoDeStale.VENCIDA,)
    for motivos in ((), None, [MotivoDeStale.VENCIDA], ("vencida",)):
        recusa(INVALIDA, lambda m=motivos: replace(velha, motivos_de_stale=m))
    copia = replace(velha, oferta_id="oferta-b", valida_ate=VENCE + timedelta(days=9))
    assert copia.estado is Estado.STALE
    assert copia.motivos_de_stale == (MotivoDeStale.VENCIDA,)


def test_issue_319_qualificacao_valida_nao_tem_motivos_nem_os_recebe():
    q = avaliar()
    assert q.motivos_de_stale == ()
    assert replace(q, oferta_id="oferta-b").estado is Estado.ACTIONABLE
    assert "motivos_de_stale" not in {f.name for f in fields(Qualification)}
    with pytest.raises(TypeError):
        replace(q, motivos_de_stale=(MotivoDeStale.VENCIDA,))


# ------------------------------------------------------------------ datas em UTC
SAO_PAULO = timezone(timedelta(hours=-3))
NOVA_YORK = ZoneInfo("America/New_York")


def test_issue_319_hora_repetida_do_fim_do_horario_de_verao_vence():
    """1h50 vale antes de 1h30 "de novo": no relógio da parede a ordem se inverte."""
    vence = datetime(2026, 11, 1, 1, 50, tzinfo=NOVA_YORK, fold=0)
    depois = datetime(2026, 11, 1, 1, 30, tzinfo=NOVA_YORK, fold=1)
    assert depois.astimezone(UTC) - vence.astimezone(UTC) == timedelta(minutes=40)
    q = qualificar(
        entrada(), ICP, POLITICA, qualification_id="q", em=EM, valida_ate=vence
    )

    def em(instante: datetime) -> Estado:
        return conferir_validade(
            q, icp=ICP, politica=POLITICA, referencias=q.referencias, em=instante
        ).estado

    assert em(depois) is Estado.STALE
    assert em(vence) is Estado.ACTIONABLE


def test_issue_319_validade_anterior_a_criacao_na_hora_repetida_e_recusada():
    criada = datetime(2026, 11, 1, 1, 30, tzinfo=NOVA_YORK, fold=1)
    antes = datetime(2026, 11, 1, 1, 50, tzinfo=NOVA_YORK, fold=0)

    def criar(em: datetime, valida_ate: datetime) -> Qualification:
        return qualificar(
            entrada(),
            ICP,
            POLITICA,
            qualification_id="q",
            em=em,
            valida_ate=valida_ate,
        )

    recusa(CodigoDeRecusa.DATA_INVALIDA, lambda: criar(criada, antes))
    assert criar(antes, criada).valida_ate == criada.astimezone(UTC)


def test_issue_319_as_datas_da_qualificacao_ficam_em_utc():
    q = replace(avaliar(), criada_em=EM.astimezone(SAO_PAULO))
    assert q == avaliar()
    assert (q.criada_em.tzinfo, q.valida_ate.tzinfo) == (UTC, UTC)


@pytest.mark.parametrize("extremo", [datetime.min, datetime.max])
def test_issue_319_data_que_nao_cabe_em_utc_e_recusada(extremo):
    fuso = timezone(timedelta(hours=3 if extremo is datetime.min else -3))
    recusa(
        CodigoDeRecusa.DATA_INVALIDA,
        lambda: replace(
            avaliar(), criada_em=extremo.replace(tzinfo=fuso), valida_ate=None
        ),
    )


# ------------------------------------------------------------------ `referencias` da conferência
@pytest.mark.parametrize("referencias", [None, 5, object(), "", "claim-a", b"", ref])
def test_issue_319_referencias_que_nao_sao_colecao_sao_recusadas(referencias):
    recusa(
        INVALIDA,
        lambda: conferir_validade(
            avaliar(), icp=ICP, politica=POLITICA, referencias=referencias, em=EM
        ),
    )


@pytest.mark.parametrize("colecao", [tuple, list, set, iter])
def test_issue_319_referencias_em_qualquer_colecao_valem(colecao):
    q = avaliar()
    assert (
        conferir_validade(
            q,
            icp=ICP,
            politica=POLITICA,
            referencias=colecao(q.referencias),
            em=EM,
        )
        is q
    )


# ------------------------------------------------------------------ conferências de tipo
@pytest.mark.parametrize("valor", ["False", 0, 1, "segredo"])
def test_issue_319_atendido_que_nao_e_booleano_e_recusado(valor):
    recusa(INVALIDA, lambda: Dado(OFERTA, valor, (ref("a"),)))
    recusa(INVALIDA, lambda: CriterioAvaliado("c", valor, (ref("a"),)))


@pytest.mark.parametrize("valor", [None, 0, "True"])
def test_issue_319_bloqueado_que_nao_e_booleano_e_recusado(valor):
    recusa(INVALIDA, lambda: Dado(OFERTA, True, bloqueado=valor))
    recusa(INVALIDA, lambda: DadoDeFit(OFERTA, 7, bloqueado=valor))
    recusa(INVALIDA, lambda: DadoDeIcp(OFERTA, CRITERIOS, bloqueado=valor))


@pytest.mark.parametrize("valor", [None, [], "claim-a", (None,), ("claim-a",)])
def test_issue_319_referencias_de_um_dado_sao_uma_tupla_de_referencia(valor):
    recusa(INVALIDA, lambda: Dado(OFERTA, True, valor))
    recusa(INVALIDA, lambda: DadoDeFit(OFERTA, 7, valor))
    recusa(INVALIDA, lambda: CriterioAvaliado("c", True, valor))
    recusa(
        INVALIDA,
        lambda: GateResult(
            Gate.FIT, Resultado.DESCONHECIDO, CodigoDoGate.SEM_DADO, valor
        ),
    )


@pytest.mark.parametrize("valor", [None, list(CRITERIOS), (None,), ("c",)])
def test_issue_319_criterios_sao_uma_tupla_de_avaliacoes(valor):
    recusa(INVALIDA, lambda: DadoDeIcp(OFERTA, valor))


@pytest.mark.parametrize("valor", [None, "", 7])
def test_issue_319_dado_sem_oferta_ou_criterio_e_recusado(valor):
    recusa(INVALIDA, lambda: Dado(valor, True))
    recusa(INVALIDA, lambda: DadoDeFit(valor, 7))
    recusa(INVALIDA, lambda: DadoDeIcp(valor, CRITERIOS))
    recusa(INVALIDA, lambda: CriterioAvaliado(valor, True))


# ------------------------------------------------------------------ regras sem teste na #306
@pytest.mark.parametrize(
    ("trocas", "motivo"),
    [
        (
            {"icp": replace(ICP, impeditivos=("outro",))},
            MotivoDeStale.ICP_MUDOU,
        ),
        (
            {"politica": replace(POLITICA, limiar_de_fit=3)},
            MotivoDeStale.POLITICA_MUDOU,
        ),
    ],
)
def test_issue_319_conteudo_novo_na_mesma_versao_deixa_stale(trocas, motivo):
    q = avaliar()
    atuais: dict[str, object] = {"icp": ICP, "politica": POLITICA} | trocas
    velha = conferir_validade(q, referencias=q.referencias, em=EM, **atuais)
    assert velha.motivos_de_stale == (motivo,)


def test_issue_319_referencia_do_opcional_nao_entra_no_gate():
    extra = CriterioAvaliado("extra", True, (ref("extra"),))
    q = avaliar(entrada(icp=DadoDeIcp(OFERTA, (*CRITERIOS, extra))))
    assert ref("extra") not in q.referencias
    assert ref("obrigatorio-1") in q.referencias


def test_issue_319_impeditivo_vem_antes_do_obrigatorio_no_codigo():
    criterios = (
        criterio("obrigatorio-1", False),
        CRITERIOS[1],
        criterio("impede", True),
    )
    q = avaliar(entrada(icp=DadoDeIcp(OFERTA, criterios)))
    assert q.gates[2].codigo is CodigoDoGate.CRITERIO_IMPEDITIVO


def test_issue_319_icp_e_politica_do_tipo_errado_sao_recusados_pelas_regras():
    q = avaliar()
    for chamada in (
        lambda **t: qualificar(
            entrada(), **({"icp": ICP, "politica": POLITICA} | t), **_FIXOS
        ),
        lambda **t: conferir_validade(
            q,
            **({"icp": ICP, "politica": POLITICA} | t),
            referencias=q.referencias,
            em=EM,
        ),
    ):
        recusa(CodigoDeRecusa.ICP_INVALIDO, lambda c=chamada: c(icp=None))
        recusa(CodigoDeRecusa.POLITICA_INVALIDA, lambda c=chamada: c(politica=None))
    recusa(
        INVALIDA,
        lambda: conferir_validade(
            None, icp=ICP, politica=POLITICA, referencias=(), em=EM
        ),
    )


_FIXOS = {"qualification_id": "q", "em": EM}
