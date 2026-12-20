"""Contrato da simulação. Todas as chaves são sintéticas."""

import json
import subprocess
import sys
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from busca.exemplo import simular
from busca.medicao import Gasto, Natureza, Rodada, comparar

ZERO = Decimal(0)
MARCADOR = 9876543
BASE = Rodada(
    amostra=(MARCADOR, 2, 3),
    referencia=((MARCADOR, 4), (2, 5), (3, 6)),
    janela=(1, 1),
    limite_consultas=3,
    natureza="observado",
    moeda="BRL",
    vinculos=(),
    consultas=0,
    sem_retorno=0,
    motores=(),
    gasto=Gasto(ZERO, ZERO, Decimal(7), Decimal(3), ZERO),
)
OPCAO = replace(
    BASE,
    vinculos=((MARCADOR, 4, True), (2, 4, True), (MARCADOR, 4, True), (3, 6, False)),
    consultas=3,
    sem_retorno=1,
    motores=((7, 3, 2), (8, 1, 0)),
    gasto=Gasto(Decimal("4.10"), Decimal("1.90"), Decimal(7), Decimal(4), Decimal(1)),
)


def test_pares_e_permutacao() -> None:
    antes = deepcopy((BASE, OPCAO))
    resultado = comparar(BASE, OPCAO)
    r = resultado.opcao
    assert (r.pares, r.corretos, r.dominios, r.cobertos, r.alvos) == (2, 1, 1, 2, 3)
    assert (r.precisao, r.cobertura) == (Fraction(1, 2), Fraction(2, 3))
    inversa = replace(
        OPCAO,
        amostra=OPCAO.amostra[::-1],
        referencia=OPCAO.referencia[::-1],
        motores=OPCAO.motores[::-1],
        vinculos=OPCAO.vinculos[::-1],
    )
    assert comparar(BASE, inversa) == comparar(BASE, OPCAO) == resultado
    assert antes == (BASE, OPCAO)


def test_dois_dominios_para_um_alvo() -> None:
    r = comparar(BASE, replace(OPCAO, vinculos=((2, 4, True), (2, 5, True))))
    assert (r.opcao.pares, r.opcao.cobertos, r.novos, r.por_dominio_novo) == (
        2,
        1,
        2,
        Fraction(3),
    )


@pytest.mark.parametrize("natureza", ["observado", "estimativa"])
def test_custo_e_motores(natureza: Natureza) -> None:
    base = replace(BASE, natureza=natureza)
    opcao = replace(OPCAO, natureza=natureza)
    r = comparar(base, opcao)
    assert r == comparar(base, opcao)
    assert (r.natureza, r.moeda) == (natureza, "BRL")
    assert (r.base.total, r.opcao.total, r.opcao.gasto.creditos) == (
        Decimal(10),
        Decimal(16),
        Decimal(1),
    )
    assert (r.opcao.consultas, r.opcao.sem_retorno, r.novos) == (3, 1, 1)
    assert (r.opcao.requisicoes, r.opcao.repeticoes) == (6, 2)
    assert r.opcao.por_motor == ((1, 0), (5, 2))
    assert (r.marginal, r.por_consulta, r.por_dominio_novo) == (
        Decimal(6),
        Fraction(2),
        Fraction(6),
    )


def test_economia_exata() -> None:
    opcao = replace(OPCAO, gasto=replace(OPCAO.gasto, creditos=Decimal("7.01")))
    with localcontext() as ctx:
        ctx.prec = 1
        r = comparar(BASE, opcao)
    assert r.opcao.total == Decimal("9.99")
    assert r.marginal == Decimal("-0.01")
    assert r.por_consulta == Fraction(-1, 300)
    assert r.por_dominio_novo == Fraction(-1, 100)


def test_limite_decimal() -> None:
    maior = Decimal("999999999999999999.99999999")
    r = comparar(BASE, replace(OPCAO, gasto=Gasto(maior, maior, maior, maior, ZERO)))
    assert r.opcao.total == Decimal("3999999999999999999.99999996")
    assert r.marginal == Decimal("3999999999999999989.99999996")


@pytest.mark.parametrize("consultas", [0, 3])
def test_sem_confirmacoes(consultas: int) -> None:
    opcao = replace(OPCAO, vinculos=(), sem_retorno=3) if consultas else BASE
    r = comparar(BASE, opcao)
    assert r == comparar(BASE, opcao)
    assert (r.base.total, r.opcao.total, r.marginal) == (
        Decimal(10),
        Decimal(16 if consultas else 10),
        Decimal(6 if consultas else 0),
    )
    assert (r.opcao.consultas, r.opcao.sem_retorno) == (consultas, consultas)
    assert (r.opcao.pares, r.opcao.corretos, r.opcao.cobertos, r.novos) == (0, 0, 0, 0)
    assert r.opcao.precisao is None and r.opcao.cobertura == 0
    assert r.por_dominio_novo is None
    assert r.por_consulta == (2 if consultas else None)


def test_dominio_conhecido_para_outro_alvo() -> None:
    base = replace(BASE, vinculos=((3, 4, True),))
    r = comparar(base, OPCAO)
    assert (r.base.total, r.opcao.total, r.marginal, r.por_consulta) == (
        Decimal(10),
        Decimal(16),
        Decimal(6),
        Fraction(2),
    )
    assert (r.base.dominios, r.opcao.dominios, r.novos) == (1, 1, 0)
    assert r.base.precisao == 0 and r.por_dominio_novo is None


@pytest.mark.parametrize(
    ("mudanca", "motivo"),
    [
        ({"amostra": ()}, "amostra inválida"),
        ({"amostra": (MARCADOR, 2, 2)}, "alvo duplicado"),
        (
            {
                "amostra": (MARCADOR, 2),
                "referencia": BASE.referencia[:2],
                "vinculos": (),
            },
            "não comparáveis",
        ),
        ({"referencia": BASE.referencia[:-1]}, "referência incompleta"),
        ({"referencia": ((2, 5), (2, 4), (3, 6))}, "ambígua"),
        ({"referencia": ((MARCADOR, 9), (2, 5), (3, 6))}, "não comparáveis"),
        ({"janela": (1, 2)}, "não comparáveis"),
        ({"janela": (2, 1)}, "janela inválida"),
        ({"limite_consultas": 4}, "não comparáveis"),
        ({"limite_consultas": -1}, "limite inválido"),
        ({"moeda": "USD"}, "não comparáveis"),
        ({"moeda": ""}, "moeda inválida"),
        ({"natureza": "estimativa"}, "não comparáveis"),
        ({"natureza": None}, "natureza inválida"),
        ({"vinculos": None}, "vínculos ausentes"),
        ({"vinculos": ((2, 4),)}, "vínculo incompleto"),
        ({"vinculos": ((2, 5, True), (9, MARCADOR, True))}, "vínculo inválido"),
        ({"vinculos": ((9, 4, False),)}, "vínculo inválido"),
        ({"vinculos": ((2, MARCADOR, 1),)}, "vínculo inválido"),
        ({"vinculos": ((2, 0, True),)}, "vínculo inválido"),
        ({"consultas": -1}, "quantidade inválida"),
        ({"consultas": True}, "quantidade inválida"),
        ({"consultas": 4}, "consultas fora"),
        ({"sem_retorno": 4}, "consultas fora"),
        ({"motores": ((7, 2, 0), (7, 3, 1))}, "motor inválido ou duplicado"),
        ({"motores": ((7, 3, -1),)}, "requisições inválidas"),
        ({"motores": ((7, 3),)}, "motor incompleto"),
        ({"motores": ((7, 2, 1),)}, "faltam requisições"),
        ({"gasto": None}, "rodada incompleta"),
        ({"gasto": replace(OPCAO.gasto, creditos=Decimal(18))}, "créditos acima"),
    ],
)
def test_recusa_atomica(
    mudanca: dict[str, Any],
    motivo: str,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    invalida = replace(OPCAO, **mudanca)
    antes = deepcopy((BASE, invalida))
    valido = comparar(BASE, OPCAO)
    for _ in range(2):
        with pytest.raises(ValueError, match=motivo) as erro:
            comparar(BASE, invalida)
        assert str(MARCADOR) not in str(erro.value)
    assert (BASE, invalida) == antes
    assert comparar(BASE, OPCAO) == valido
    assert str(MARCADOR) not in repr(valido)
    assert capsys.readouterr() == ("", "")
    assert not caplog.records


@pytest.mark.parametrize("valor", ["NaN", "sNaN", "Infinity", "-1", "1E18", "1E-9"])
def test_gasto_invalido(valor: str) -> None:
    with pytest.raises(ValueError, match="componente de gasto"):
        comparar(
            BASE, replace(OPCAO, gasto=replace(OPCAO.gasto, verificacao=Decimal(valor)))
        )


def test_campo_ausente() -> None:
    campos: dict[str, Any] = {"amostra": (MARCADOR,)}
    with pytest.raises(TypeError, match="referencia") as erro:
        Rodada(**campos)
    assert str(MARCADOR) not in str(erro.value)


def test_base_com_busca() -> None:
    with pytest.raises(ValueError, match="base com busca"):
        comparar(OPCAO, OPCAO)


def test_exemplo_duas_vezes() -> None:
    def executar() -> str:
        return subprocess.run(  # noqa: S603
            [sys.executable, "-B", "-m", "experiments.busca.exemplo"],
            env={"PYTHONUTF8": "1"},
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            check=True,
            encoding="utf-8",
            timeout=10,
        ).stdout

    saida = executar()
    assert saida == executar() == simular() + "\n"
    dados = json.loads(saida)["simulação"]
    assert dados["opcao"]["precisao"] == "1/2"
    assert dados["opcao"]["cobertura"] == "2/3"
    assert [dados[k] for k in ("marginal", "por_consulta", "por_dominio_novo")] == [
        "6",
        "2",
        "6",
    ]
    assert all(
        str(chave) not in saida for chave in (101, 102, 103, 201, 202, 203, 301, 302)
    )
