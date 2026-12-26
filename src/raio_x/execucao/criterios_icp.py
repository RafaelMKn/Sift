"""Critério do ICP na forma `campo:operador:valor` (#428).

A lista de campos e a de operadores são fechadas. Texto fora da forma não tem avaliação: o
resultado é desconhecido, nunca "não atendido". A tela de estratégia valida com `ler`.
"""

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum

from raio_x.evidencias.estado import aceita_varios_valores

__all__ = ["CAMPOS", "Criterio", "Operador", "avaliar", "ler"]

CAMPOS = frozenset(
    {
        "uf",
        "municipio_codigo",
        "cnae_principal",
        "perfil_social",
        "telefone",
        "email",
        "tipo_negocio",
    }
)


class Operador(StrEnum):
    UM_DE = "um_de"
    COMECA_COM = "comeca_com"
    PRESENTE = "presente"


@dataclass(frozen=True, slots=True)
class Criterio:
    """`valores`: a lista de `um_de`, o prefixo de `comeca_com` ou nada em `presente`."""

    campo: str
    operador: Operador
    valores: tuple[str, ...] = ()


def ler(texto: object) -> Criterio | None:
    """O critério escrito em `texto`, ou `None` quando ele está fora da forma."""
    if not isinstance(texto, str):
        return None
    campo, separador, resto = texto.partition(":")
    if not separador or campo not in CAMPOS:
        return None
    operador, separador, valor = resto.partition(":")
    if operador == Operador.PRESENTE:
        return None if separador else Criterio(campo, Operador.PRESENTE)
    valores = _valores(operador, valor)
    return None if valores is None else Criterio(campo, Operador(operador), valores)


def _valores(operador: str, valor: str) -> tuple[str, ...] | None:
    if operador == Operador.UM_DE:
        valores = tuple(valor.split(","))
    elif operador == Operador.COMECA_COM:
        valores = (valor,)
    else:
        return None
    # Item vazio ou com espaço nas pontas nunca bateria com o valor observado.
    return valores if all(v and v == v.strip() for v in valores) else None


def avaliar(criterio: Criterio, observados: Collection[str]) -> bool | None:
    """Atendido, não atendido ou desconhecido, a partir dos valores observados do campo.

    Sem valor observado, é desconhecido: ausência não é fato. Em campo de um só valor, valores
    que dão respostas diferentes também são desconhecido.
    """
    if not observados:
        return None
    if criterio.operador is Operador.PRESENTE:
        return True
    respostas = {_confere(criterio, valor) for valor in observados}
    if aceita_varios_valores(criterio.campo):
        return True in respostas
    return respostas.pop() if len(respostas) == 1 else None


def _confere(criterio: Criterio, valor: str) -> bool:
    if criterio.operador is Operador.UM_DE:
        return valor in criterio.valores
    return valor.startswith(criterio.valores[0])
