"""Forma comparável de telefone, e-mail e domínio. Erra para o lado de bloquear.

O domínio usa a regra de `raio_x.empresas` (ADR 0010): o domínio registrável.
"""

import re

from raio_x.empresas import IdentidadeInvalida, normalizar_recurso
from raio_x.listas.base import exigir, recusar
from raio_x.listas.erros import CodigoDeRecusa

_MASCARA = re.compile(r"[\s().\-]")
_TELEFONE = re.compile(r"\+?[0-9]{8,15}")
_LOCAL_DE_EMAIL = re.compile(r"[^\s@<>,;:\"()\[\]]+")


def telefone_sem_mascara(valor: object) -> str:
    """Só os dígitos, com o `+` se veio."""
    texto = _MASCARA.sub("", valor) if isinstance(valor, str) else ""
    exigir(bool(_TELEFONE.fullmatch(texto)), CodigoDeRecusa.TELEFONE_INVALIDO)
    return texto


def chaves_de_telefone(valor: object) -> frozenset[str]:
    """Formas pelas quais o número bate. Dois números batem se tiverem uma em comum.

    Sem `+`, um número de 10 ou 11 dígitos vale como brasileiro e também como internacional,
    porque a extração do site entrega os dois jeitos sem o `+`.
    """
    texto = telefone_sem_mascara(valor)
    digitos = texto.removeprefix("+")
    # Código do país antes de 0800 ou do zero de tronco.
    if digitos.startswith("550"):
        digitos = digitos[2:]
    if digitos.startswith("0800"):
        return frozenset({digitos})
    if digitos.startswith("0"):
        return frozenset({f"+55{digitos[1:]}"})
    if texto.startswith("+"):
        return frozenset({texto})
    chaves = {f"+{digitos}"}
    if len(digitos) in (10, 11):
        chaves.add(f"+55{digitos}")
    return frozenset(chaves)


def normalizar_dominio(valor: object) -> str:
    try:
        return normalizar_recurso("dominio", valor)  # type: ignore[arg-type]
    except IdentidadeInvalida:
        raise recusar(CodigoDeRecusa.DOMINIO_INVALIDO) from None


def normalizar_email(valor: object) -> str:
    """Sem espaços nas pontas e sem diferença de maiúsculas; o domínio em ASCII."""
    partes = valor.strip().casefold().split("@") if isinstance(valor, str) else []
    exigir(
        len(partes) == 2 and bool(_LOCAL_DE_EMAIL.fullmatch(partes[0])),
        CodigoDeRecusa.EMAIL_INVALIDO,
    )
    local, dominio = partes[0], partes[1].rstrip(".")
    try:
        dominio = dominio.encode("idna").decode("ascii")
        normalizar_recurso("dominio", dominio)
    except (IdentidadeInvalida, UnicodeError):
        raise recusar(CodigoDeRecusa.EMAIL_INVALIDO) from None
    return f"{local}@{dominio}"
