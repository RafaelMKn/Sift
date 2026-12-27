"""Forma única de telefone, e-mail e domínio, igual no bloqueio e no contato.

O que não fecha é recusado: um bloqueio aceito que não pega o contato é pior do que uma recusa.
O domínio usa a regra de `raio_x.empresas` (ADR 0010): o domínio registrável.
"""

import re
import unicodedata

from raio_x.empresas import IdentidadeInvalida, normalizar_recurso
from raio_x.listas.base import exigir, recusar
from raio_x.listas.erros import CodigoDeRecusa

_MASCARA = re.compile(r"[\s().\-]")
_INTERNACIONAL = re.compile(r"\+(?!55)[1-9][0-9]{7,14}")
# O que vem antes do DDD ou do 800: `+55`, `0055` ou `55`.
_PAIS = re.compile(r"(?:\+|00)55|55(?=[0-9]{10})")
_GRATUITO = re.compile(r"0?(800[0-9]{6,7})")
# Zero de tronco, com ou sem operadora; DDD; celular com nove dígitos ou número de oito.
_NACIONAL = re.compile(r"(?:0(?:[1-9][0-9])?)?([1-9]{2})(9[0-9]{8}|[2-9][0-9]{7})")

_LOCAL_DE_EMAIL = re.compile(r"[^\s@<>,;:\"()\[\]]+")
_ROTULO = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMINIO_DE_EMAIL = re.compile(rf"(?=.{{1,253}}$)(?:{_ROTULO}\.)+(?![0-9]+$){_ROTULO}")


def normalizar_telefone(valor: object) -> str:
    """`+55` com DDD e número, `0800...` ou `+` com o número internacional.

    Sem `+`, o número só vale se fechar como brasileiro com DDD. Celular de oito dígitos ganha o
    nono, porque links de WhatsApp ainda o omitem.
    """
    texto = _MASCARA.sub("", valor) if isinstance(valor, str) else ""
    if _INTERNACIONAL.fullmatch(texto):
        return texto
    nacional = _PAIS.sub("", texto, count=1) if _PAIS.match(texto) else texto
    if gratuito := _GRATUITO.fullmatch(nacional):
        return f"0{gratuito[1]}"
    partes = _NACIONAL.fullmatch(nacional)
    if partes is None:
        raise recusar(CodigoDeRecusa.TELEFONE_INVALIDO)
    ddd, numero = partes.groups()
    nono = "9" if len(numero) == 8 and numero[0] in "6789" else ""
    return f"+55{ddd}{nono}{numero}"


def normalizar_dominio(valor: object) -> str:
    try:
        return normalizar_recurso("dominio", valor)  # type: ignore[arg-type]
    except IdentidadeInvalida:
        raise recusar(CodigoDeRecusa.DOMINIO_INVALIDO) from None


def normalizar_email(valor: object) -> str:
    """Sem espaços nas pontas e sem diferença de maiúsculas; o domínio em ASCII.

    O domínio não precisa ser registrável: há endereço em domínio que é só sufixo público.
    """
    partes = valor.split("@") if isinstance(valor, str) else []
    # A limpeza das margens também removeria controles, como a tabulação.
    exigir(
        len(partes) == 2 and all(unicodedata.category(c)[0] != "C" for c in partes[0]),
        CodigoDeRecusa.EMAIL_INVALIDO,
    )
    local = partes[0].lstrip().casefold()
    exigir(bool(_LOCAL_DE_EMAIL.fullmatch(local)), CodigoDeRecusa.EMAIL_INVALIDO)
    dominio = partes[1].rstrip().casefold().rstrip(".")
    try:
        dominio = dominio.encode("idna").decode("ascii")
    except UnicodeError:
        raise recusar(CodigoDeRecusa.EMAIL_INVALIDO) from None
    exigir(bool(_DOMINIO_DE_EMAIL.fullmatch(dominio)), CodigoDeRecusa.EMAIL_INVALIDO)
    return f"{local}@{dominio}"


def dominio_do_email(email: str) -> frozenset[str]:
    """O domínio registrável de um e-mail já normalizado.

    Vazio quando não há: nesse caso, nenhum bloqueio de domínio poderia ter sido registrado.
    """
    try:
        return frozenset({normalizar_recurso("dominio", email.split("@")[1])})
    except IdentidadeInvalida:
        return frozenset()
