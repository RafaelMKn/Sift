"""Calibração versionada do orquestrador (#196): heurística, mapa de capacidades, execução durável (#215) e disjuntor (#216).

Os números ficam em `calibracao.json`, ao lado deste módulo, e nunca no código. A leitura recusa
JSON inválido, campo repetido, campo ausente ou desconhecido e número fora da faixa, nomeando o
campo e sem repetir o valor. Mudar um número é um PR que altera o JSON e a `versao`.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from raio_x.orquestracao.configuracao import conferir_campos, secao
from raio_x.orquestracao.disjuntor import CalibracaoDoDisjuntor
from raio_x.orquestracao.duravel import CalibracaoDuravel
from raio_x.orquestracao.erros import ConfiguracaoInvalida
from raio_x.orquestracao.lacunas import Capacidades
from raio_x.orquestracao.prioridade import Heuristica

CAMINHO_PADRAO = Path(__file__).with_name("calibracao.json")


@dataclass(frozen=True, slots=True)
class Calibracao:
    heuristica: Heuristica
    capacidades: Capacidades
    duravel: CalibracaoDuravel
    disjuntor: CalibracaoDoDisjuntor

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "Calibracao":
        dados = secao("calibracao", dados)
        campos = ("heuristica", "capacidades", "execucao_duravel", "disjuntor")
        conferir_campos("calibracao", dados, campos)
        return cls(
            Heuristica.carregar(dados["heuristica"]),
            Capacidades.carregar(dados["capacidades"]),
            CalibracaoDuravel.carregar(dados["execucao_duravel"]),
            CalibracaoDoDisjuntor.carregar(dados["disjuntor"]),
        )

    @classmethod
    def ler(cls, caminho: Path = CAMINHO_PADRAO) -> "Calibracao":
        """Lê a calibração de um arquivo JSON (o versionado, por padrão)."""
        try:
            texto = caminho.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise ConfiguracaoInvalida(
                "Não foi possível ler o arquivo de calibração."
            ) from None
        try:
            dados = json.loads(texto, object_pairs_hook=_sem_repeticao)
        except ValueError:
            raise ConfiguracaoInvalida(
                "O arquivo de calibração não é um JSON válido ou repete um campo."
            ) from None
        return cls.carregar(dados)


def _sem_repeticao(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ValueError("campo repetido")
    return objeto
