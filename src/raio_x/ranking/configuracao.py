"""Pesos iniciais do ranking, lidos de `pesos.json`. São hipótese sem medição (ADR 0009)."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from raio_x.ranking.erros import CodigoDeRecusa, RankingRecusado, exigir
from raio_x.ranking.tipos import Componente, Pesos

CAMINHO_PADRAO = Path(__file__).with_name("pesos.json")

_CHAVES = {"versao", "hipotese", "fonte", "pesos"}


@dataclass(frozen=True, slots=True)
class PesosIniciais:
    """`hipotese` diz que os pesos não foram medidos. `versao` é a do arquivo, não a da política."""

    versao: str
    hipotese: bool
    fonte: str
    pesos: Pesos

    def __post_init__(self) -> None:
        # `type` e não valor de verdade: o texto "false" contaria como verdadeiro.
        exigir(
            all(isinstance(t, str) and t.strip() for t in (self.versao, self.fonte))
            and type(self.hipotese) is bool
            and isinstance(self.pesos, Pesos),
            CodigoDeRecusa.CONFIGURACAO_INVALIDA,
        )


def _sem_repeticao(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    objeto = dict(pares)
    exigir(len(objeto) == len(pares), CodigoDeRecusa.CONFIGURACAO_INVALIDA)
    return objeto


def _objeto(valor: object, chaves: set[str]) -> dict[str, Any]:
    if not isinstance(valor, dict) or valor.keys() != chaves:
        raise RankingRecusado(CodigoDeRecusa.CONFIGURACAO_INVALIDA)
    return valor


def ler_pesos_iniciais(caminho: Path = CAMINHO_PADRAO) -> PesosIniciais:
    """Lê o arquivo versionado com o pacote ou outro no mesmo formato."""
    try:
        texto = caminho.read_text(encoding="utf-8")
        bruto = json.loads(texto, object_pairs_hook=_sem_repeticao)
    except RankingRecusado:
        raise
    except (OSError, ValueError, RecursionError):
        # `from None`: a mensagem original pode citar o caminho ou o conteúdo.
        raise RankingRecusado(CodigoDeRecusa.CONFIGURACAO_INVALIDA) from None
    dados = _objeto(bruto, _CHAVES)
    pesos = _objeto(dados["pesos"], {c.value for c in Componente})
    return PesosIniciais(
        dados["versao"], dados["hipotese"], dados["fonte"], Pesos(**pesos)
    )
