"""Oito gates, estado e recusas (#306). Só dados sintéticos."""

import inspect
from dataclasses import FrozenInstanceError, fields, replace
from itertools import product

import pytest
from qualificacao_sintetica import (
    ALVO,
    CRITERIOS,
    EM,
    ICP,
    OFERTA,
    POLITICA,
    WS,
    avaliar,
    criterio,
    entrada,
    ref,
    ruim,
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
    Icp,
    QualificacaoRecusada,
    Qualification,
    QualificationPolicy,
    Referencia,
    Resultado,
    TipoDeReferencia,
    qualificar,
)

ESPERADO = {
    "falhou": (Resultado.FALHOU, Estado.INELIGIBLE),
    "desconhecido": (Resultado.DESCONHECIDO, Estado.PENDING),
    "bloqueado": (Resultado.BLOQUEADO, Estado.BLOCKED),
}


def resultado(q: Qualification, gate: Gate) -> tuple[Resultado, CodigoDoGate]:
    achado = q.gates[list(Gate).index(gate)]
    return achado.resultado, achado.codigo


def recusa(codigo: CodigoDeRecusa, chamada) -> None:
    with pytest.raises(QualificacaoRecusada) as erro:
        chamada()
    assert erro.value.codigo is codigo
    assert "segredo" not in str(erro.value)


def test_issue_306_codigos_e_ordem_dos_gates_sao_os_do_contrato():
    assert [g.value for g in Gate] == [
        "identidade",
        "cadastro_ativo",
        "icp",
        "fit",
        "oportunidade",
        "contato",
        "abordagem",
        "bloqueios",
    ]


def test_issue_306_os_oito_passam_e_sai_actionable():
    q = avaliar()
    assert [g.gate for g in q.gates] == list(Gate)
    assert {g.resultado for g in q.gates} == {Resultado.PASSOU}
    assert q.estado is Estado.ACTIONABLE
    assert q.lacunas == ()


@pytest.mark.parametrize(("gate", "situacao"), list(product(Gate, ESPERADO)))
def test_issue_306_um_gate_ruim_impede_actionable(gate, situacao):
    q = avaliar(entrada(**{gate.value: ruim(gate, situacao)}))
    esperado, estado = ESPERADO[situacao]
    assert resultado(q, gate)[0] is esperado
    assert q.estado is estado
    outros = {g.resultado for g in q.gates if g.gate is not gate}
    assert outros == {Resultado.PASSOU}


@pytest.mark.parametrize(
    ("primeira", "segunda", "estado"),
    [
        ("bloqueado", "falhou", Estado.BLOCKED),
        ("bloqueado", "desconhecido", Estado.BLOCKED),
        ("falhou", "desconhecido", Estado.INELIGIBLE),
        ("desconhecido", "desconhecido", Estado.PENDING),
    ],
)
def test_issue_306_combinacoes_seguem_a_ordem_dos_estados(primeira, segunda, estado):
    for a, b in ((Gate.IDENTIDADE, Gate.CONTATO), (Gate.CONTATO, Gate.IDENTIDADE)):
        q = avaliar(entrada(**{a.value: ruim(a, primeira), b.value: ruim(b, segunda)}))
        assert q.estado is estado


@pytest.mark.parametrize("gate", Gate)
def test_issue_306_gate_sem_dado_e_desconhecido(gate):
    q = avaliar(entrada(**{gate.value: None}))
    assert resultado(q, gate) == (Resultado.DESCONHECIDO, CodigoDoGate.SEM_DADO)
    assert q.estado is Estado.PENDING
    assert q.lacunas == (gate,)


def test_issue_306_lacunas_saem_na_ordem_dos_gates():
    q = avaliar(entrada(contato=None, identidade=None, fit=None))
    assert q.lacunas == (Gate.IDENTIDADE, Gate.FIT, Gate.CONTATO)


@pytest.mark.parametrize(
    "gate", [g for g in Gate if g not in (Gate.ICP, Gate.FIT, Gate.BLOQUEIOS)]
)
def test_issue_306_atendido_sem_referencia_e_desconhecido(gate):
    q = avaliar(entrada(**{gate.value: Dado(OFERTA, True)}))
    assert resultado(q, gate) == (Resultado.DESCONHECIDO, CodigoDoGate.SEM_REFERENCIA)


def test_issue_306_sem_bloqueio_nao_exige_referencia():
    assert resultado(avaliar(), Gate.BLOQUEIOS)[0] is Resultado.PASSOU


@pytest.mark.parametrize(
    ("nota", "limiar", "esperado"),
    [
        (7, 7, (Resultado.PASSOU, CodigoDoGate.ATENDIDO)),
        (10, 7, (Resultado.PASSOU, CodigoDoGate.ATENDIDO)),
        (3, 7, (Resultado.FALHOU, CodigoDoGate.FIT_ABAIXO_DO_LIMIAR)),
        (0, 1, (Resultado.FALHOU, CodigoDoGate.FIT_ABAIXO_DO_LIMIAR)),
        (3, 3, (Resultado.PASSOU, CodigoDoGate.ATENDIDO)),
        (7, 10, (Resultado.FALHOU, CodigoDoGate.FIT_ABAIXO_DO_LIMIAR)),
        (5, 5, (Resultado.PASSOU, CodigoDoGate.ATENDIDO)),
        (4, 5, (Resultado.FALHOU, CodigoDoGate.FIT_ABAIXO_DO_LIMIAR)),
        (None, 1, (Resultado.DESCONHECIDO, CodigoDoGate.FIT_NULO)),
    ],
)
def test_issue_306_fit_segue_o_limiar_da_politica(nota, limiar, esperado):
    politica = replace(POLITICA, limiar_de_fit=limiar)
    q = avaliar(entrada(fit=DadoDeFit(OFERTA, nota, (ref("fit"),))), politica=politica)
    assert resultado(q, Gate.FIT) == esperado


def test_issue_306_fit_sem_referencia_e_desconhecido():
    q = avaliar(entrada(fit=DadoDeFit(OFERTA, 10)))
    assert resultado(q, Gate.FIT)[1] is CodigoDoGate.SEM_REFERENCIA


@pytest.mark.parametrize("nota", [11, -1, 7.0, True, "segredo"])
def test_issue_306_fit_fora_da_escala_e_recusado(nota):
    recusa(CodigoDeRecusa.FIT_INVALIDO, lambda: DadoDeFit(OFERTA, nota))


@pytest.mark.parametrize("limiar", [0, 11, None, True, 7.0])
def test_issue_306_limiar_fora_da_escala_e_recusado(limiar):
    recusa(
        CodigoDeRecusa.POLITICA_INVALIDA,
        lambda: QualificationPolicy(WS, "p", 1, limiar),
    )


@pytest.mark.parametrize("versao", [0, -1, None, "1", True, 1.0])
def test_issue_306_politica_e_icp_exigem_versao(versao):
    recusa(
        CodigoDeRecusa.POLITICA_INVALIDA,
        lambda: QualificationPolicy(WS, "p", versao, 7),
    )
    recusa(CodigoDeRecusa.ICP_INVALIDO, lambda: Icp(WS, "i", versao, ("a",)))


def test_issue_306_politica_nao_tem_limiar_nem_versao_padrao():
    parametros = inspect.signature(QualificationPolicy).parameters
    assert all(p.default is inspect.Parameter.empty for p in parametros.values())


@pytest.mark.parametrize(
    ("obrigatorios", "impeditivos", "opcionais"),
    [
        ((), (), ()),
        (("a", "a"), (), ()),
        (("a",), ("a",), ()),
        (("a",), (), ("a",)),
        (("",), (), ()),
        (["a"], (), ()),
        (("a",), None, ()),
    ],
)
def test_issue_306_icp_invalido_e_recusado(obrigatorios, impeditivos, opcionais):
    recusa(
        CodigoDeRecusa.ICP_INVALIDO,
        lambda: Icp(WS, "i", 1, obrigatorios, impeditivos, opcionais),
    )


def com_criterios(*criterios: CriterioAvaliado) -> tuple[Resultado, CodigoDoGate]:
    return resultado(avaliar(entrada(icp=DadoDeIcp(OFERTA, criterios))), Gate.ICP)


def test_issue_306_impeditivo_atendido_impede_com_obrigatorios_atendidos():
    assert com_criterios(*CRITERIOS[:2], criterio("impede", True)) == (
        Resultado.FALHOU,
        CodigoDoGate.CRITERIO_IMPEDITIVO,
    )


@pytest.mark.parametrize("extra", [(), (False,), (None,), (True,)])
def test_issue_306_criterio_opcional_nao_impede(extra):
    opcionais = tuple(criterio("extra", valor) for valor in extra)
    assert com_criterios(*CRITERIOS, *opcionais)[0] is Resultado.PASSOU


@pytest.mark.parametrize("fora", ["obrigatorio-1", "impede"])
def test_issue_306_criterio_sem_avaliacao_e_desconhecido(fora):
    resto = tuple(c for c in CRITERIOS if c.criterio_id != fora)
    assert com_criterios(*resto) == (
        Resultado.DESCONHECIDO,
        CodigoDoGate.CRITERIO_SEM_AVALIACAO,
    )


def test_issue_306_obrigatorio_atendido_sem_referencia_e_desconhecido():
    sem = CriterioAvaliado("obrigatorio-1", True)
    assert com_criterios(sem, *CRITERIOS[1:])[1] is CodigoDoGate.SEM_REFERENCIA


def test_issue_306_criterio_repetido_igual_vale_uma_vez_e_diferente_e_recusado():
    assert com_criterios(*CRITERIOS, CRITERIOS[0])[0] is Resultado.PASSOU
    recusa(
        CodigoDeRecusa.CRITERIO_DIVERGENTE,
        lambda: com_criterios(*CRITERIOS, criterio("obrigatorio-1", False)),
    )
    recusa(
        CodigoDeRecusa.CRITERIO_FORA_DO_ICP,
        lambda: com_criterios(*CRITERIOS, criterio("segredo", True)),
    )


@pytest.mark.parametrize("gate", Gate)
def test_issue_306_dado_de_outra_oferta_e_recusado(gate):
    dado = getattr(entrada(), gate.value)
    recusa(
        CodigoDeRecusa.OFERTA_DIVERGENTE,
        lambda: entrada(**{gate.value: replace(dado, oferta_id="segredo")}),
    )


@pytest.mark.parametrize(
    "trocas",
    [
        {"icp": Dado(OFERTA, True)},
        {"fit": Dado(OFERTA, True)},
        {"contato": DadoDeFit(OFERTA, 7)},
        {"identidade": True},
    ],
)
def test_issue_306_dado_do_tipo_errado_e_recusado(trocas):
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: entrada(**trocas))


@pytest.mark.parametrize("outro", ["icp", "politica"])
def test_issue_306_workspace_divergente_e_recusado(outro):
    trocado = replace(ICP if outro == "icp" else POLITICA, workspace_id="segredo")
    recusa(CodigoDeRecusa.WORKSPACE_DIVERGENTE, lambda: avaliar(**{outro: trocado}))


def test_issue_306_mesma_referencia_com_duas_marcas_e_recusada():
    recusa(
        CodigoDeRecusa.REFERENCIA_DIVERGENTE,
        lambda: avaliar(
            entrada(
                identidade=Dado(OFERTA, True, (ref("x"),)),
                contato=Dado(OFERTA, True, (ref("x", "segredo"),)),
            )
        ),
    )


def test_issue_306_a_ordem_da_entrada_nao_muda_o_resultado():
    refs = (ref("b"), ref("a"), ref("a"))
    uma = entrada(contato=Dado(OFERTA, True, refs), icp=DadoDeIcp(OFERTA, CRITERIOS))
    outra = entrada(
        contato=Dado(OFERTA, True, refs[::-1]), icp=DadoDeIcp(OFERTA, CRITERIOS[::-1])
    )
    invertido = Icp(WS, "icp-1", 1, ICP.obrigatorios[::-1], ("impede",), ("extra",))
    assert avaliar(uma) == avaliar(outra, icp=invertido)


def test_issue_306_nenhum_parametro_forca_o_estado():
    for chamavel in (qualificar, Qualification):
        assert "estado" not in inspect.signature(chamavel).parameters
    assert "estado" not in {f.name for f in fields(Qualification)}
    q = avaliar(entrada(fit=None))
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        q.estado = Estado.ACTIONABLE  # type: ignore[misc]
    with pytest.raises(TypeError):
        replace(q, estado=Estado.ACTIONABLE)


@pytest.mark.parametrize("gates", [slice(0, 7), slice(1, None), slice(None, None, -1)])
def test_issue_306_qualificacao_sem_os_oito_gates_e_recusada(gates):
    q = avaliar()
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: replace(q, gates=q.gates[gates]))


def test_issue_306_sem_entrada_nao_ha_qualificacao():
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA,
        lambda: qualificar(None, ICP, POLITICA, qualification_id="q", em=EM),
    )
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA,
        lambda: EntradaDaQualificacao(workspace_id=WS, alvo=ALVO, oferta_id=" "),
    )


@pytest.mark.parametrize(
    ("tipo", "identificador", "marca"),
    [
        ("claim", "c-1", "m"),
        (TipoDeReferencia.CLAIM, " ", "m"),
        (TipoDeReferencia.CLAIM, "c-1", None),
    ],
)
def test_issue_306_referencia_invalida_e_recusada(tipo, identificador, marca):
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA,
        lambda: Referencia(tipo, identificador, marca),
    )


@pytest.mark.parametrize(
    "alvo", [None, Alvo("segredo", "a"), Alvo("company", " "), Alvo("company", None)]
)
def test_issue_306_alvo_invalido_e_recusado(alvo):
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA,
        lambda: EntradaDaQualificacao(workspace_id=WS, alvo=alvo, oferta_id=OFERTA),
    )
