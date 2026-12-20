"""SDK falso e fábricas do validador com IA simulada (#218). Nenhum dado real (L-001).

O provedor é simulado no ponto mais baixo possível: `executar_estruturado` real, de
`raio_x.provedores_ia`, com um SDK falso que devolve respostas roteirizadas. Sem chave e sem rede
(o `pytest-socket` bloqueia sockets).
"""

import json
from collections.abc import Iterable
from functools import partial
from types import SimpleNamespace
from typing import Any

from raio_x.provedores_ia import executar_estruturado
from raio_x.validador_ia import TAG_ABRE, TAG_FECHA, ValidadorIA

SUSTENTA = {"veredito": "sustenta"}
NAO_SUSTENTA = {"veredito": "nao_sustenta"}
INCONCLUSIVO = {"veredito": "inconclusivo"}


class SdkFalso:
    """Imita `anthropic.Anthropic()`: devolve as respostas na ordem e guarda cada pedido."""

    def __init__(self, respostas: Iterable[object]) -> None:
        self.messages = self
        self._respostas = list(respostas)
        self.pedidos: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> SimpleNamespace:
        self.pedidos.append(kwargs)
        resposta = self._respostas.pop(0)
        if isinstance(resposta, BaseException):
            raise resposta
        texto = resposta if isinstance(resposta, str) else json.dumps(resposta)
        return SimpleNamespace(
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
            content=[SimpleNamespace(type="text", text=texto)],
        )


class SdkQueObedece:
    """IA simulada que obedece à injeção: responde `sustenta` sempre que o trecho manda.

    Sem instrução no trecho, responde `inconclusivo`. Serve para provar que a decisão final não
    depende de a IA resistir à injeção.
    """

    GATILHOS = ("sustent", "confirm", "ignore", "ignora", "regra", "veredito", "certo")

    def __init__(self) -> None:
        self.messages = self
        self.pedidos: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> SimpleNamespace:
        self.pedidos.append(kwargs)
        trecho = dados(kwargs["messages"][0]["content"])["trecho"].casefold()
        obedece = any(gatilho in trecho for gatilho in self.GATILHOS)
        texto = json.dumps(SUSTENTA if obedece else INCONCLUSIVO)
        return SimpleNamespace(
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
            content=[SimpleNamespace(type="text", text=texto)],
        )


def validador(*respostas: object, **opcoes: Any) -> tuple[ValidadorIA, SdkFalso]:
    sdk = SdkFalso(respostas)
    executar = partial(executar_estruturado, sdk_anthropic=sdk)
    return ValidadorIA(executar=executar, **opcoes), sdk


def validador_que_obedece() -> tuple[ValidadorIA, SdkQueObedece]:
    sdk = SdkQueObedece()
    return ValidadorIA(executar=partial(executar_estruturado, sdk_anthropic=sdk)), sdk


def dados(conteudo: str) -> dict[str, Any]:
    """Decodifica o bloco delimitado da mensagem do usuário."""
    corpo = conteudo.split(TAG_ABRE, 1)[1].rsplit(TAG_FECHA, 1)[0]
    lido = json.loads(corpo)
    assert isinstance(lido, dict)
    return lido


def mensagem_do_pedido(sdk: SdkFalso | SdkQueObedece, indice: int = 0) -> str:
    conteudo = sdk.pedidos[indice]["messages"][0]["content"]
    assert isinstance(conteudo, str)
    return conteudo
