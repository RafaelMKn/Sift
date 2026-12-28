"""Parâmetros do cliente ideal, lidos de `parametros.json`. São hipótese sem medição (#542)."""

import json
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from .leitura import ErroHistorico

CAMINHO_DOS_PARAMETROS = Path(__file__).with_name("parametros.json")

_CHAVES = {"versao", "hipotese", "fonte", "parametros"}
_CODIGO = "configuracao_invalida"


@dataclass(frozen=True, slots=True)
class ParametrosDoICP:
    """Todos inteiros a partir de 1."""

    minimo_amostra: int
    topo: int
    limite_de_tokens: int
    tentativas: int
    prazo_s: int
    maximo_de_linhas: int

    def __post_init__(self) -> None:
        # `type` e não `isinstance`: `true` é um `int` para o Python.
        valores = (getattr(self, campo.name) for campo in fields(self))
        if not all(type(v) is int and v >= 1 for v in valores):
            raise ErroHistorico(_CODIGO)


@dataclass(frozen=True, slots=True)
class ParametrosIniciais:
    """`hipotese` diz que os valores não foram medidos. `versao` é a do arquivo."""

    versao: str
    hipotese: bool
    fonte: str
    parametros: ParametrosDoICP

    def __post_init__(self) -> None:
        textos = (self.versao, self.fonte)
        if not (
            all(isinstance(t, str) and t.strip() for t in textos)
            and type(self.hipotese) is bool
            and isinstance(self.parametros, ParametrosDoICP)
        ):
            raise ErroHistorico(_CODIGO)


def _sem_repeticao(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ErroHistorico(_CODIGO)
    return objeto


def _objeto(valor: object, chaves: set[str]) -> dict[str, Any]:
    if not isinstance(valor, dict) or valor.keys() != chaves:
        raise ErroHistorico(_CODIGO)
    return valor


def ler_parametros(caminho: Path = CAMINHO_DOS_PARAMETROS) -> ParametrosIniciais:
    """Lê o arquivo versionado com o pacote ou outro no mesmo formato."""
    try:
        texto = caminho.read_text(encoding="utf-8")
        bruto = json.loads(texto, object_pairs_hook=_sem_repeticao)
    except ErroHistorico:
        raise
    except (OSError, ValueError, RecursionError):
        # `from None`: a mensagem original pode citar o caminho ou o conteúdo.
        raise ErroHistorico(_CODIGO) from None
    dados = _objeto(bruto, _CHAVES)
    nomes = {campo.name for campo in fields(ParametrosDoICP)}
    parametros = ParametrosDoICP(**_objeto(dados["parametros"], nomes))
    return ParametrosIniciais(
        dados["versao"], dados["hipotese"], dados["fonte"], parametros
    )
