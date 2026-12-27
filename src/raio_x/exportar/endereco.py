"""Endereço escondido em texto livre (#459): a mesma função para o dossiê e a exportação.

Na dúvida, o texto conta como endereço. Município, UF e bairro sozinhos não contam. Passa o
endereço escrito sem tipo de logradouro, sem CEP e diferente dos guardados.
"""

import re
import unicodedata
from collections.abc import Iterable

from raio_x.exportar.texto import legivel

# Abaixo disto, um valor guardado ("SP", "s/n") casaria com qualquer texto.
_MINIMO_DO_GUARDADO = 6
_CEP = re.compile(
    r"(?<![0-9])(?:[0-9]{5}|[0-9]{2}\.[0-9]{3}) ?- ?[0-9]{3}(?![0-9])"
    r"|\bcep\W{0,3}[0-9]{2}\.?[0-9]{3}[- ]?[0-9]{3}(?![0-9])",
    re.IGNORECASE,
)
# "r", "al" e "tv" são também outras coisas: só contam como abreviação com o ponto.
_TIPOS = (
    "rua|avenida|avda|av|travessa|trav|alameda|praca|pca|estrada|estr|rodovia|rod"
    "|largo|ladeira|viela|beco|servidao|boulevard|bulevar|esplanada"
)
_LOGRADOURO = re.compile(
    rf"(?<![^\W_])(?:(?:{_TIPOS})(?![^\W_])|(?:r|al|tv)(?=\.))"
    r"[\s.:\-_/+]+([^\W_]+)",
    re.IGNORECASE,
)
# Em minúsculas, depois do tipo, não começam nome: "loja de rua e site".
_NAO_E_NOME = frozenset(
    [
        "e",
        "ou",
        "que",
        "com",
        "sem",
        "para",
        "por",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "mas",
        "tambem",
    ]
)


def _sem_acento(texto: str) -> str:
    separado = unicodedata.normalize("NFKD", legivel(texto))
    return "".join(c for c in separado if not unicodedata.combining(c))


def _colado(texto: str) -> str:
    """Só letras e números, sem caixa: a grafia deixa de importar."""
    return "".join(c for c in texto.casefold() if c.isalnum())


def parece_endereco(texto: str | None, guardados: Iterable[str] = ()) -> bool:
    """O texto traz um dos endereços guardados, um CEP ou um logradouro com nome."""
    if not texto:
        return False
    lido = _sem_acento(texto)
    if _CEP.search(lido):
        return True
    if any(a[1] not in _NAO_E_NOME for a in _LOGRADOURO.finditer(lido)):
        return True
    colado = _colado(lido)
    formas = (_colado(_sem_acento(g)) for g in guardados)
    return any(len(f) >= _MINIMO_DO_GUARDADO and f in colado for f in formas)
