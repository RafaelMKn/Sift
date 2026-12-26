"""Candidatos sintéticos do ranking."""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from raio_x.empresas import Alvo
from raio_x.ranking import (
    Candidato,
    CodigoDeRecusa,
    EstadoDaQualificacao,
    Pesos,
    RankingPolicy,
    RankingRecusado,
    Referencia,
    TipoDeReferencia,
    Unidade,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
)

WS = "ws-sintetico"
PESOS = Pesos(fit=40, icp_opcional=25, forca_da_oportunidade=20, cobertura=15)
POLITICA = RankingPolicy(WS, "ranking-1", 1, PESOS)
ICP = VersaoDoIcp("icp-1", 1, True)
ICP_SEM_OPCIONAL = VersaoDoIcp("icp-1", 1, False)
QUALIFICACAO = VersaoDaQualificacao("politica-1", 1)


def valor(numero: str | None, *ids: str) -> ValorDoComponente | None:
    if numero is None:
        return None
    refs = tuple(Referencia(TipoDeReferencia.CLAIM, i) for i in ids)
    return ValorDoComponente(Decimal(numero), refs)


def unidade(
    nome: str = "a", *, ws: str = WS, tipo: str = "company", oferta: str = "oferta-1"
) -> Unidade:
    return Unidade(ws, Alvo(tipo, nome), oferta)


def candidato(
    nome: str = "a",
    valores: tuple[str | None, str | None, str | None, str | None] = (
        "70",
        "50",
        "60",
        "80",
    ),
    **troca: Any,
) -> Candidato:
    """`valores` na ordem Fit, ICP opcional, força da oportunidade e cobertura."""
    fit, icp_opcional, forca, cobertura = map(valor, valores)
    campos: dict[str, Any] = {
        "unidade": unidade(nome),
        "estado": EstadoDaQualificacao.ACTIONABLE,
        "icp": ICP,
        "qualificacao": QUALIFICACAO,
        "fit": fit,
        "icp_opcional": icp_opcional,
        "forca_da_oportunidade": forca,
        "cobertura": cobertura,
    }
    return Candidato(**{**campos, **troca})


def recusa(codigo: CodigoDeRecusa, chamada: Callable[[], object]) -> None:
    with pytest.raises(RankingRecusado) as erro:
        chamada()
    assert erro.value.codigo is codigo
    assert "segredo" not in str(erro.value)
    # Nem a causa encadeada pode levar o valor recebido.
    assert erro.value.__suppress_context__ or erro.value.__context__ is None
