"""Dados sintéticos do catálogo para os testes (#112).

Nada aqui vem de coleta: os CNPJs são montados por um contador com dígitos
verificadores calculados, os nomes são rótulos numerados e os municípios são
fictícios. Os CNAEs são códigos públicos do mapa do Beta.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from raio_x.catalogo import classificar_cnae, fonte_osm, fonte_rfb

# (CNAE principal, Tipo de negócio esperado) de cada tipo do Beta.
CNAES = (
    ("4751201", "ecommerce"),
    ("6204000", "b2b_servicos"),
    ("8630504", "clinica"),
    ("6202300", "saas"),
    ("5510801", "outro"),
)
MUNICIPIOS = (
    ("9001", "Município Sintético Alfa"),
    ("9002", "Município Sintético Beta"),
)

FONTE_RFB = fonte_rfb("2026-11")
FONTE_OSM = fonte_osm("2026-12-01")


def _digito(corpo: str) -> str:
    pesos = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos = pesos[len(pesos) - len(corpo) :]
    resto = sum(int(d) * p for d, p in zip(corpo, pesos, strict=True)) % 11
    return str(0 if resto < 2 else 11 - resto)


def cnpj_sintetico(n: int) -> str:
    """CNPJ de 14 dígitos gerado por contador, com os dois dígitos verificadores."""
    corpo = f"{9_000_0000 + n:08d}0001"
    corpo += _digito(corpo)
    return corpo + _digito(corpo)


def estabelecimento(n: int, **sobre: Any) -> dict[str, Any]:
    """Registro válido número `n`; `sobre` troca campos (use `None` para esvaziar)."""
    cnae, tipo = CNAES[n % len(CNAES)]
    classe = classificar_cnae(cnae, ())
    assert classe is not None
    codigo, nome = MUNICIPIOS[n % len(MUNICIPIOS)]
    registro: dict[str, Any] = {
        "cnpj": cnpj_sintetico(n),
        "nome_empresarial": f"Empresa Sintética {n:04d} Ltda",
        "nome_fantasia": f"Fantasia Sintética {n:04d}" if n % 2 else None,
        "cnae_principal": cnae,
        "cnaes_secundarios": ["4789099", "7020400"] if n % 3 == 0 else [],
        "natureza_juridica": "2062",
        "empresario_individual": n % 4 == 0,
        "situacao_cadastral": "02",
        "uf": "RJ",
        "municipio_codigo": codigo,
        "municipio_nome": nome,
        "latitude": -22.0 - n / 1000,
        "longitude": -43.0 - n / 1000,
        "precisao_geo": "municipio",
        "tipo_negocio_esperado": classe.tipo_negocio,
        "situacao_decisao_cnae": classe.situacao_decisao,
    }
    assert classe.tipo_negocio == tipo
    registro.update(sobre)
    return registro


def lote_estabelecimentos(quantidade: int, inicio: int = 1) -> list[dict[str, Any]]:
    return [estabelecimento(n) for n in range(inicio, inicio + quantidade)]


def ponto_osm(n: int, **sobre: Any) -> dict[str, Any]:
    codigo, nome = MUNICIPIOS[n % len(MUNICIPIOS)]
    registro: dict[str, Any] = {
        "osm_id": 5_000 + n,
        "tipo_objeto": ("node", "way", "relation")[n % 3],
        "nome": f"Ponto Sintético {n:04d}" if n % 2 else None,
        "etiquetas": {"shop": "books", "name": f"Ponto Sintético {n:04d}"},
        "latitude": -22.5 - n / 1000,
        "longitude": -43.5 - n / 1000,
        "uf": "RJ" if n % 5 else None,
        "municipio_codigo": codigo if n % 5 else None,
        "municipio_nome": nome if n % 5 else None,
    }
    registro.update(sobre)
    return registro


def lote_pontos(quantidade: int, inicio: int = 1) -> list[dict[str, Any]]:
    return [ponto_osm(n) for n in range(inicio, inicio + quantidade)]


def arvore(raiz: Path) -> dict[str, str]:
    """Foto da pasta: caminho relativo → SHA-256, para comparar antes e depois."""
    return {
        str(p.relative_to(raiz)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(raiz.rglob("*"))
        if p.is_file()
    }


def todas_as_paginas(consulta: Any, **filtros: Any) -> Iterator[Any]:
    """Percorre uma consulta paginada com páginas pequenas, na ordem devolvida."""
    apos = None
    while True:
        pagina = consulta(limite=3, apos=apos, **filtros)
        yield from pagina.itens
        if pagina.proximo is None:
            return
        apos = pagina.proximo


def manifesto_de(raiz: Path, versao: str) -> dict[str, Any]:
    texto = (raiz / "versoes" / versao / "MANIFESTO.json").read_text(encoding="utf-8")
    manifesto: dict[str, Any] = json.loads(texto)
    return manifesto
