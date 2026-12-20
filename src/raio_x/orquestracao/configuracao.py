"""Leitura validada de números de calibração (#196).

Os números ficam num arquivo JSON versionado (`calibracao.json`), nunca no código. Aqui só há
auxiliares de validação: toda mensagem nomeia o campo (`pesos.custo`) e não repete o valor
recebido, porque o valor pode ser qualquer coisa que veio de fora.
"""

import math
import re
from collections.abc import Mapping
from typing import Any

from raio_x.orquestracao.erros import ConfiguracaoInvalida

_NOME_DE_CAMPO = re.compile(r"[a-z][a-z0-9_]{0,63}")


def nome_seguro(valor: object) -> bool:
    """Texto no formato dos nomes do contrato (`[a-z][a-z0-9_]{0,63}`)."""
    return isinstance(valor, str) and _NOME_DE_CAMPO.fullmatch(valor) is not None


def secao(caminho: str, valor: object) -> Mapping[str, Any]:
    """Exige um objeto JSON (mapa com chaves de texto) na posição `caminho`."""
    if not isinstance(valor, Mapping) or not all(isinstance(k, str) for k in valor):
        raise ConfiguracaoInvalida(f"{caminho} deve ser um objeto com campos nomeados.")
    return valor


def conferir_campos(
    caminho: str, dados: Mapping[str, Any], esperados: tuple[str, ...]
) -> None:
    """Exige exatamente os campos `esperados`, nomeando o que falta ou sobra.

    Um campo desconhecido só aparece pelo nome se o nome tem o formato seguro; senão a mensagem
    diz apenas que há um campo desconhecido.
    """
    ausentes = [c for c in esperados if c not in dados]
    if ausentes:
        raise ConfiguracaoInvalida(
            f"Campos ausentes em {caminho}: {', '.join(ausentes)}."
        )
    extras = sorted(c for c in dados if c not in esperados)
    if extras:
        nomes = [c for c in extras if nome_seguro(c)]
        sobra = len(extras) - len(nomes)
        detalhe = ", ".join(nomes + (["outro de nome inválido"] if sobra else []))
        raise ConfiguracaoInvalida(f"Campos desconhecidos em {caminho}: {detalhe}.")


def numero(caminho: str, valor: object, *, maximo: float | None = None) -> float:
    """Número finito, maior ou igual a 0 (e até `maximo`, se houver). Booleano não vale."""
    convertido = -1.0
    if not isinstance(valor, bool) and isinstance(valor, int | float):
        try:
            convertido = float(valor)
        except OverflowError:  # inteiro grande demais para um float
            convertido = math.inf
    if (
        not math.isfinite(convertido)
        or convertido < 0
        or (maximo is not None and convertido > maximo)
    ):
        faixa = "maior ou igual a 0" if maximo is None else f"entre 0 e {maximo:g}"
        raise ConfiguracaoInvalida(f"{caminho} deve ser um número {faixa}.")
    return convertido


def inteiro_positivo(caminho: str, valor: object) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        raise ConfiguracaoInvalida(f"{caminho} deve ser um inteiro maior ou igual a 1.")
    return valor
