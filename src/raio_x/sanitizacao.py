"""Extrai objetos JSON de respostas do modelo."""

import json
import re
from typing import Any

_RE_CERCA = re.compile(r"```[a-zA-Z]*")


def sanitizar(texto: str) -> dict[str, Any]:
    """Remove cercas Markdown e devolve o primeiro objeto JSON, sem validar seu esquema."""
    limpo = _RE_CERCA.sub("", texto or "")
    decoder = json.JSONDecoder()
    inicio = limpo.find("{")
    while inicio != -1:
        try:
            obj, _ = decoder.raw_decode(limpo, inicio)
        except json.JSONDecodeError:
            inicio = limpo.find("{", inicio + 1)
            continue
        if isinstance(obj, dict):
            return obj
        inicio = limpo.find("{", inicio + 1)
    raise ValueError("Resposta do modelo sem objeto JSON")


_CANARIO_23: int = "texto"
