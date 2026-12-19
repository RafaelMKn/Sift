"""Entradas sintéticas dos testes da CLI do catálogo (#115): RFB em pasta e extrato do OSM.

Reaproveita os geradores dos testes dos importadores (#113 e #114): arquivos no layout da
RFB e extrato `.osm` com a fronteira do RJ. Nada vem de coleta.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_catalogo_osm import escrever as escrever_osm
from test_catalogo_rfb import _cenario as escrever_rfb

VERSAO_RFB = "2026-11"
VERSAO_OSM = "2026-12-01"
SENTINELA = "valor-recusado-7f3a91"


def entradas(pasta: Path) -> tuple[Path, Path]:
    """Cria `pasta/rfb/` (cinco arquivos `.csv`) e `pasta/rj.osm`; devolve os dois caminhos."""
    pasta.mkdir(parents=True, exist_ok=True)
    escrever_rfb(pasta / "rfb")
    return pasta / "rfb", escrever_osm(pasta)


def argumentos_importar(
    raiz: Path,
    rfb: Path,
    osm: Path,
    *,
    versao_rfb: str = VERSAO_RFB,
    versao_osm: str = VERSAO_OSM,
) -> list[str]:
    return [
        "catalogo",
        "importar",
        "--raiz",
        str(raiz),
        "--rfb",
        str(rfb),
        "--osm",
        str(osm),
        "--versao-rfb",
        versao_rfb,
        "--versao-osm",
        versao_osm,
    ]


def metricas(stderr: str) -> list[dict[str, Any]]:
    """Linhas de log `catalogo_metrica` do stderr."""
    linhas = [
        json.loads(linha) for linha in stderr.splitlines() if linha.startswith("{")
    ]
    return [linha for linha in linhas if linha.get("evento") == "catalogo_metrica"]
