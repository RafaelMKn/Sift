"""Contato escondido em texto livre (nome, trecho, hipótese, pergunta, URL).

Na dúvida, o texto conta como contato: oito dígitos ou mais em sequência, fora os formatos
conhecidos abaixo, deixam a célula vazia.
"""

import re
import unicodedata
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from urllib.parse import unquote

from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import normalizar_email

EMAIL = re.compile(r"[^\s@<>,;:\"'()\[\]/?=&]+@[A-Za-z0-9.-]+")
_ARROBA = re.compile(
    r"[\[({<]\s*(?:at|arroba)\s*[\])}>]|\barroba\s+[\w-]+\.[a-z]{2,}", re.IGNORECASE
)
# Dígitos ligados por separadores de telefone.
_SEQUENCIA = re.compile(r"[0-9](?:[ .()+_/*·•-]{0,3}[0-9])*")
# Número que não é telefone. Sai do texto antes da busca e interrompe a sequência.
_OUTRO_NUMERO = re.compile(
    r"(?<![0-9])[0-9]{2}\.[0-9]{3}\.[0-9]{3}/[0-9]{4}-[0-9]{2}(?![0-9])"
    r"|\bCEP:? ?[0-9]{2}\.?[0-9]{3}-[0-9]{3}(?![0-9])"
    r"|(?<![0-9])(?:[0-9]{2}/[0-9]{2}/[0-9]{4}|(?:19|20)[0-9]{2}-[01][0-9]-[0-3][0-9])(?![0-9])"
    r"|R\$ ?(?:[0-9]{1,3}(?:\.[0-9]{3}){0,2},[0-9]{2}|[0-9]{1,6})(?![0-9])",
    re.IGNORECASE,
)
_MINIMO_DE_DIGITOS = 8


def legivel(texto: str) -> str:
    """O texto como se lê: largura cheia, traços, espaços, invisíveis e `%40` desfeitos."""
    saida = []
    for c in unicodedata.normalize("NFKC", unquote(texto)):
        categoria = unicodedata.category(c)
        if c.isspace():
            saida.append(" ")
        elif categoria == "Pd" or c == "\u2212":
            saida.append("-")
        elif categoria == "Nd":
            saida.append(str(unicodedata.decimal(c)))
        elif categoria != "Cf":
            saida.append(c)
    return "".join(saida)


def sequencias(texto: str) -> Iterator[str]:
    """Os dígitos de cada sequência de um texto já `legivel`."""
    for achado in _SEQUENCIA.findall(texto):
        yield "".join(c for c in achado if c.isdigit())


def _formas(numero: str) -> set[str]:
    """Os dígitos que um telefone liberado libera: sempre com DDD, nunca só o número local."""
    digitos = "".join(c for c in numero if c.isdigit())
    if not numero.startswith("+55"):
        return {digitos}
    nacional = digitos[2:]
    return {digitos, nacional}


@dataclass(frozen=True, slots=True)
class Contatos:
    """Os contatos que podem aparecer e os que não podem, já normalizados."""

    permitidos: Collection[str] = field(default=(), repr=False)
    vedados: Collection[str] = field(default=(), repr=False)
    # CNPJ do próprio Lead: a raiz abre o nome de empresa individual.
    cnpj: str | None = field(default=None, repr=False)

    def em(self, texto: str) -> bool:
        """Há no texto um contato que não é um dos exportados, ou algo que pode ser."""
        lido = legivel(texto)
        junto = re.sub(r" ?@ ?", "@", lido)
        if any(v.casefold() in junto.casefold() for v in self.vedados):
            return True
        if _ARROBA.search(junto):
            return True
        for achado in EMAIL.findall(junto):
            if self._email(achado.rstrip(".")) not in self.permitidos:
                return True
        liberados = {
            forma for p in self.permitidos if "@" not in p for forma in _formas(p)
        }
        if self.cnpj:
            liberados |= {self.cnpj, self.cnpj[:8]}
        return any(
            len(d) >= _MINIMO_DE_DIGITOS and d not in liberados
            for d in sequencias(_OUTRO_NUMERO.sub("|", lido))
        )

    @staticmethod
    def _email(valor: str) -> str | None:
        try:
            return normalizar_email(valor)
        except ListaRecusada:
            return None
