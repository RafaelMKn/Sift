"""Apoio dos testes da extração do site (#170): fixtures estáticas e dados sintéticos."""

from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

from raio_x.site.extracao import Campo, DadosDoSite

from catalogo_sintetico import cnpj_sintetico

PASTA = Path(__file__).resolve().parent / "fixtures"
URL_COMPLETA = "https://www.clinica.example/"
URL_GENERICA = "https://loja.example/"
URL_CNPJ = "https://oficina.example/"
URL_HOSTIL = "https://padaria.example/"

CNPJ_JSON_LD = cnpj_sintetico(1)
CNPJ_RODAPE = cnpj_sintetico(2)
CNPJ_NO_SCRIPT = cnpj_sintetico(3)


def ler(nome: str) -> str:
    return (PASTA / nome).read_text(encoding="utf-8")


def valores(campos: tuple[Campo, ...]) -> list[str]:
    return [c.valor for c in campos]


def por_valor(campos: tuple[Campo, ...], valor: str) -> Campo:
    (achado,) = [c for c in campos if c.valor == valor]
    return achado


def textos(objeto: Any) -> list[str]:
    """Todo texto que a extração devolveu, em qualquer nível, para provar o que não vazou."""
    if isinstance(objeto, str):
        return [objeto]
    if isinstance(objeto, tuple | list):
        return [t for item in objeto for t in textos(item)]
    if is_dataclass(objeto):
        return [t for f in fields(objeto) for t in textos(getattr(objeto, f.name))]
    return []


def com_pedaco(html_corpo: str) -> str:
    return f"<!doctype html><html><head><title>t</title></head><body>{html_corpo}</body></html>"


__all__ = [
    "CNPJ_JSON_LD",
    "CNPJ_NO_SCRIPT",
    "CNPJ_RODAPE",
    "DadosDoSite",
    "URL_CNPJ",
    "URL_COMPLETA",
    "URL_GENERICA",
    "URL_HOSTIL",
    "com_pedaco",
    "ler",
    "por_valor",
    "textos",
    "valores",
]
