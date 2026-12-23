"""Conferências comuns das listas."""

from datetime import datetime

from raio_x.empresas import Alvo, IdentidadeInvalida, alvo_valido
from raio_x.listas.erros import CodigoDeRecusa, ListaRecusada


def recusar(codigo: CodigoDeRecusa) -> ListaRecusada:
    return ListaRecusada(codigo)


def exigir(
    vale: bool, codigo: CodigoDeRecusa = CodigoDeRecusa.ENTRADA_INVALIDA
) -> None:
    if not vale:
        raise recusar(codigo)


def exigir_texto(*valores: object) -> None:
    exigir(all(isinstance(v, str) and v.strip() for v in valores))


def exigir_alvo(alvo: object) -> None:
    if not isinstance(alvo, Alvo) or not isinstance(alvo.id, str):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    try:
        alvo_valido(alvo)
    except IdentidadeInvalida:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA) from None


def exigir_data(valor: object, desde: datetime | None = None) -> None:
    """Data com fuso, não anterior a `desde`."""
    if not isinstance(valor, datetime) or valor.utcoffset() is None:
        raise recusar(CodigoDeRecusa.DATA_INVALIDA)
    exigir(desde is None or valor >= desde, CodigoDeRecusa.DATA_INVALIDA)
