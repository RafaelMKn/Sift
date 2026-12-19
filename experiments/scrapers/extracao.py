"""Extração com lxml (título, descrição) e Extruct (JSON-LD, microdados, Open Graph)."""

from collections.abc import Iterator
from typing import Any

import extruct
import lxml.etree
import lxml.html

from .campos import CAMPOS, ExtracaoFalhou, normalizar

SINTAXES = ["json-ld", "microdata", "opengraph"]


def decodificar(corpo: bytes, content_type: str | None) -> str:
    charset = "utf-8"
    for parte in (content_type or "").split(";")[1:]:
        chave, _, valor = parte.partition("=")
        if chave.strip().lower() == "charset" and valor.strip():
            charset = valor.strip().strip("\"'")
    try:
        return corpo.decode(charset, errors="replace")
    except LookupError:
        return corpo.decode("utf-8", errors="replace")


def _nos(dado: Any) -> Iterator[dict[str, Any]]:
    if isinstance(dado, dict):
        yield dado
        for valor in dado.values():
            yield from _nos(valor)
    elif isinstance(dado, list):
        for item in dado:
            yield from _nos(item)


def _valores(bruto: Any) -> list[str]:
    itens = bruto if isinstance(bruto, list) else [bruto]
    return [
        normalizar(i)
        for i in itens
        if isinstance(i, (str, int, float)) and normalizar(i)
    ]


def _tipo(bruto: Any) -> list[str]:
    return [t.rstrip("/").rsplit("/", 1)[-1] for t in _valores(bruto)]


def _estruturados(texto: str, url: str) -> dict[str, list[str]]:
    dados = extruct.extract(
        texto, base_url=url, syntaxes=SINTAXES, uniform=True, errors="ignore"
    )
    achados: dict[str, list[str]] = {c: [] for c in CAMPOS}
    for no in _nos([dados.get("json-ld", []), dados.get("microdata", [])]):
        if "@type" in no:
            achados["tipo_schema"] += _tipo(no["@type"])
            achados["nome"] += _valores(no.get("name"))
        achados["email"] += _valores(no.get("email"))
        achados["telefone"] += _valores(no.get("telephone"))
    for no in _nos(dados.get("opengraph", [])):
        achados["nome_og"] += _valores(no.get("og:site_name"))
    return achados


def extrair(corpo: bytes, content_type: str | None, url: str) -> dict[str, list[str]]:
    """Campo -> valores normalizados, sem repetição e em ordem de aparição."""
    texto = decodificar(corpo, content_type)
    try:
        arvore = lxml.html.document_fromstring(
            texto.encode("utf-8"), parser=lxml.html.HTMLParser(encoding="utf-8")
        )
    except (lxml.etree.ParserError, ValueError) as erro:
        raise ExtracaoFalhou(type(erro).__name__) from erro
    achados = _estruturados(texto, url)
    achados["titulo"] = _valores(
        [t.text_content() for t in arvore.xpath("//head/title")]
    )
    achados["descricao"] = _valores(
        arvore.xpath("//meta[@name='description']/@content")
    )
    return {campo: list(dict.fromkeys(valores)) for campo, valores in achados.items()}
