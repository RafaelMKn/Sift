"""Validação dos tipos de entrada do ranking (#316)."""

from dataclasses import FrozenInstanceError
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest
from ranking_sintetico import PESOS, POLITICA, WS, candidato, recusa, unidade, valor

from raio_x.empresas import Alvo
from raio_x.ranking import (
    CodigoDeRecusa,
    Componente,
    Pesos,
    RankingPolicy,
    Referencia,
    TipoDeReferencia,
    Unidade,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
)


def pesos(*valores: Any) -> Pesos:
    return Pesos(**dict(zip([c.value for c in Componente], valores, strict=True)))


# ------------------------------------------------------------------ pesos
@pytest.mark.parametrize(
    "valores",
    [
        (40, 25, 20, 14),  # 99
        (40, 25, 20, 16),  # 101
        (0, 0, 0, 0),
        (-10, 50, 40, 20),  # soma 100
        (101, -1, 0, 0),  # soma 100
        (40.0, 25, 20, 15),
        (39.5, 25.5, 20, 15),
        (Decimal(40), 25, 20, 15),
        ("40", 25, 20, 15),
        (None, 45, 40, 15),
        (True, 64, 20, 15),  # `True` vale 1 na soma
        (False, 65, 20, 15),
    ],
)
def test_issue_316_pesos_invalidos_sao_recusados(valores: tuple[Any, ...]) -> None:
    recusa(CodigoDeRecusa.PESOS_INVALIDOS, lambda: pesos(*valores))


@pytest.mark.parametrize(
    "valores", [(40, 25, 20, 15), (100, 0, 0, 0), (0, 0, 0, 100), (25, 25, 25, 25)]
)
def test_issue_316_pesos_inteiros_que_somam_100_sao_aceitos(
    valores: tuple[int, ...],
) -> None:
    aceitos = pesos(*valores)
    assert tuple(aceitos.de(c) for c in Componente) == valores


def test_issue_316_politica_nao_tem_peso_padrao_nem_muda() -> None:
    with pytest.raises(TypeError):
        RankingPolicy(WS, "ranking-1", 1)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        Pesos()  # type: ignore[call-arg]
    with pytest.raises(FrozenInstanceError):
        POLITICA.versao = 2  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        PESOS.fit = 50  # type: ignore[misc]


@pytest.mark.parametrize(
    "campos",
    [
        ("", "ranking-1", 1, PESOS),
        (WS, " ", 1, PESOS),
        (WS, None, 1, PESOS),
        (WS, "ranking-1", 0, PESOS),
        (WS, "ranking-1", True, PESOS),
        (WS, "ranking-1", "1", PESOS),
        (WS, "ranking-1", None, PESOS),
        (WS, "ranking-1", 1, None),
        (WS, "ranking-1", 1, {"fit": 100}),
    ],
)
def test_issue_316_politica_invalida_e_recusada(campos: tuple[Any, ...]) -> None:
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: RankingPolicy(*campos))


# ------------------------------------------------------------------ valor
@pytest.mark.parametrize(
    "numero",
    [
        None,
        70,
        70.0,
        "70",
        True,
        Fraction(2, 3),
        Decimal("-0.0001"),
        Decimal("100.0001"),
        Decimal("70.00001"),
        Decimal(200 / 3),  # float disfarçado: 66,66666666666667140362...
        Decimal("1E-1000"),
        Decimal("1E+1000"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_issue_316_valor_fora_do_contrato_e_recusado(numero: Any) -> None:
    recusa(CodigoDeRecusa.VALOR_INVALIDO, lambda: ValorDoComponente(numero))


@pytest.mark.parametrize("numero", ["0", "0.0001", "66.6667", "70.00000", "1E+2"])
def test_issue_316_valor_do_contrato_e_aceito(numero: str) -> None:
    assert ValorDoComponente(Decimal(numero)).valor == Decimal(numero)


@pytest.mark.parametrize("referencias", [None, [], ("c-1",), (None,)])
def test_issue_316_referencias_invalidas_sao_recusadas(referencias: Any) -> None:
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA,
        lambda: ValorDoComponente(Decimal(1), referencias),
    )


@pytest.mark.parametrize(
    ("tipo", "identificador"),
    [("claim", "c-1"), (TipoDeReferencia.CLAIM, " "), (TipoDeReferencia.CLAIM, None)],
)
def test_issue_316_referencia_invalida_e_recusada(
    tipo: Any, identificador: Any
) -> None:
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: Referencia(tipo, identificador))


# ------------------------------------------------------------------ candidato
@pytest.mark.parametrize(
    "troca",
    [
        {"unidade": None},
        {"estado": "actionable"},  # texto igual ao código não é o estado
        {"estado": "segredo"},
        {"estado": None},
        {"estado": True},
        {"icp": None},
        {"icp": VersaoDaQualificacao("politica-1", 1)},
        {"qualificacao": None},
        {"fit": Decimal(70)},
        {"icp_opcional": 0},
        {"forca_da_oportunidade": False},
        {"cobertura": "segredo"},
    ],
)
def test_issue_316_candidato_invalido_e_recusado(troca: dict[str, Any]) -> None:
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: candidato("a", **troca))


@pytest.mark.parametrize("tem_opcional", ["False", "false", "", 0, 1, None])
def test_issue_316_tem_opcional_so_aceita_booleano(tem_opcional: Any) -> None:
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA, lambda: VersaoDoIcp("icp-1", 1, tem_opcional)
    )


@pytest.mark.parametrize(
    ("identificador", "versao"),
    [("", 1), (None, 1), ("x", 0), ("x", -1), ("x", True), ("x", "1"), ("x", None)],
)
def test_issue_316_versao_ausente_ou_invalida_e_recusada(
    identificador: Any, versao: Any
) -> None:
    for criar in (
        lambda: VersaoDoIcp(identificador, versao, True),
        lambda: VersaoDaQualificacao(identificador, versao),
    ):
        recusa(CodigoDeRecusa.ENTRADA_INVALIDA, criar)


@pytest.mark.parametrize(
    ("ws", "alvo", "oferta"),
    [
        (" ", Alvo("company", "a"), "oferta-1"),
        (WS, None, "oferta-1"),
        (WS, Alvo("segredo", "a"), "oferta-1"),
        (WS, Alvo("company", " "), "oferta-1"),
        (WS, Alvo("company", None), "oferta-1"),  # type: ignore[arg-type]
        (WS, Alvo("company", "a"), ""),
        (WS, Alvo("company", "a"), None),
    ],
)
def test_issue_316_unidade_invalida_e_recusada(ws: Any, alvo: Any, oferta: Any) -> None:
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: Unidade(ws, alvo, oferta))


def test_issue_316_escrita_do_valor_e_ordem_das_referencias_nao_contam() -> None:
    assert valor("70", "c-1", "c-2") == valor("70.0", "c-2", "c-1", "c-2")
    assert valor("70", "c-1") != valor("70", "c-2")
    assert unidade("a") != unidade("a", tipo="establishment")
