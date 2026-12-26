"""Contato escondido em texto livre (nome, trecho, hipótese, pergunta, URL)."""

import re
from collections.abc import Collection
from dataclasses import dataclass, field

from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import normalizar_email, normalizar_telefone

_EMAIL = re.compile(r"[^\s@<>,;:\"'()\[\]/?=&]+@[A-Za-z0-9.-]+")
_NUMERO = re.compile(r"\+?[0-9][0-9\s().-]{6,}[0-9]")
# Número local, sem DDD: não normaliza, mas ainda é um telefone.
_LOCAL = re.compile(r"(?<![0-9])9?[0-9]{4}[- ][0-9]{4}(?![0-9])")


def _digitos(valor: str) -> str:
    return "".join(c for c in valor if c.isdigit())


@dataclass(frozen=True, slots=True)
class Contatos:
    """Os contatos que podem aparecer e os que não podem, já normalizados."""

    permitidos: Collection[str] = field(default=(), repr=False)
    vedados: Collection[str] = field(default=(), repr=False)

    def em(self, texto: str) -> bool:
        """Há no texto um contato que não é um dos exportados."""
        if any(v.casefold() in texto.casefold() for v in self.vedados):
            return True
        for achado in _EMAIL.findall(texto):
            if self._email(achado.rstrip(".")) not in self.permitidos:
                return True
        liberados = {_digitos(p)[-8:] for p in self.permitidos if "@" not in p}
        for achado in _NUMERO.findall(texto):
            if self._telefone(achado) and _digitos(achado)[-8:] not in liberados:
                return True
        return any(_digitos(a)[-8:] not in liberados for a in _LOCAL.findall(texto))

    @staticmethod
    def _email(valor: str) -> str | None:
        try:
            return normalizar_email(valor)
        except ListaRecusada:
            return None

    @staticmethod
    def _telefone(valor: str) -> bool:
        try:
            normalizar_telefone(valor)
        except ListaRecusada:
            return False
        return True
