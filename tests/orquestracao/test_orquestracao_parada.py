"""StopEvaluator: motivos enumerados e a ordem em que valem (#196)."""

from dataclasses import replace

import pytest

from raio_x.orquestracao import MotivoDeParada, Situacao, StopEvaluator

SEGUE = Situacao(
    cancelada=False,
    gates_reprovados=0,
    meta_atingida=False,
    orcamento_bloqueia=False,
    passos=0,
    limite_de_passos=10,
    pendentes=3,
    roteador_completo=True,
)


def avaliar(**trocas: object) -> MotivoDeParada | None:
    return StopEvaluator().avaliar(replace(SEGUE, **trocas))  # type: ignore[arg-type]


def test_os_motivos_sao_exatamente_os_seis_da_especificacao() -> None:
    assert {m.value for m in MotivoDeParada} == {
        "meta_atingida",
        "pistas_esgotadas",
        "orcamento_esgotado",
        "cancelada",
        "limite_de_passos",
        "gate_impeditivo",
    }


def test_sem_nenhum_motivo_a_investigacao_segue() -> None:
    assert avaliar() is None


@pytest.mark.parametrize(
    ("trocas", "esperado"),
    [
        ({"cancelada": True}, MotivoDeParada.CANCELADA),
        ({"gates_reprovados": 1}, MotivoDeParada.GATE_IMPEDITIVO),
        ({"meta_atingida": True}, MotivoDeParada.META_ATINGIDA),
        ({"orcamento_bloqueia": True}, MotivoDeParada.ORCAMENTO_ESGOTADO),
        ({"passos": 10}, MotivoDeParada.LIMITE_DE_PASSOS),
        ({"passos": 11}, MotivoDeParada.LIMITE_DE_PASSOS),
        ({"pendentes": 0}, MotivoDeParada.PISTAS_ESGOTADAS),
        # Fila vazia porque o roteador cortou Actions por limite: não é falta de pistas.
        ({"pendentes": 0, "roteador_completo": False}, MotivoDeParada.LIMITE_DE_PASSOS),
        # Com pendentes, o roteador incompleto não para o orquestrador sozinho.
        ({"roteador_completo": False}, None),
        ({"passos": 9}, None),
    ],
)
def test_cada_motivo_isolado(
    trocas: dict[str, object], esperado: MotivoDeParada | None
) -> None:
    assert avaliar(**trocas) is esperado


@pytest.mark.parametrize(
    ("acima", "abaixo"),
    [
        ({"cancelada": True}, {"gates_reprovados": 1, "meta_atingida": True}),
        ({"gates_reprovados": 2}, {"meta_atingida": True, "orcamento_bloqueia": True}),
        ({"meta_atingida": True}, {"orcamento_bloqueia": True, "passos": 10}),
        ({"orcamento_bloqueia": True}, {"passos": 10, "pendentes": 0}),
        ({"passos": 10}, {"pendentes": 0}),
    ],
)
def test_a_ordem_de_precedencia(
    acima: dict[str, object], abaixo: dict[str, object]
) -> None:
    assert avaliar(**acima, **abaixo) is avaliar(**acima)
    assert avaliar(**acima) is not avaliar(**abaixo)


def test_pistas_esgotadas_nao_e_reprovacao() -> None:
    motivo = avaliar(pendentes=0)
    assert motivo is MotivoDeParada.PISTAS_ESGOTADAS
    assert motivo is not MotivoDeParada.GATE_IMPEDITIVO
