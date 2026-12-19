"""CLI do catálogo: importar, reverter, situacao e consultar (#115).

Todos os dados são sintéticos (`catalogo_cli_sintetico`). Pelo executável real
(`python -m raio_x`) rodam só a prova de cada subcomando e uma recusa por tipo, porque
cada subprocesso custa cerca de 2,4 s e o job `python` tem 10 min (L-042). A matriz
completa de recusas roda em processo, por `cli.main`, que é o mesmo caminho.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

import pytest
from catalogo_cli_sintetico import (
    SENTINELA,
    VERSAO_OSM,
    VERSAO_RFB,
    argumentos_importar,
    entradas,
    metricas,
)
from catalogo_sintetico import arvore

from raio_x import cli
from raio_x.catalogo import abrir, comandos, listar_versoes, versao_atual
from raio_x.catalogo.erros import CatalogoIndisponivel, ErroCatalogo
from raio_x.catalogo.osm import ler_pontos
from raio_x.catalogo.rfb import ler_recorte_rfb

PREFIXO = "Execução recusada: "


def _rodar(
    capsys: pytest.CaptureFixture[str], *argumentos: str
) -> tuple[int, str, str]:
    codigo = cli.main(["catalogo", *argumentos])
    captura = capsys.readouterr()
    return codigo, captura.out, captura.err


def _foto(raiz: Path) -> dict[str, str]:
    """SHA-256 de cada arquivo, sem as travas de uso: todo leitor cria a sua (`uso/`)."""
    return {c: h for c, h in arvore(raiz).items() if "/uso/" not in f"/{c}"}


def _recusas(stderr: str) -> list[str]:
    return [linha for linha in stderr.splitlines() if linha.startswith(PREFIXO)]


def _processo(tmp_path: Path, *argumentos: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, "-m", "raio_x", "catalogo", *argumentos],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=tmp_path,
    )


@pytest.fixture
def publicado(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Path]:
    """Catálogo com uma versão publicada pela própria CLI, mais as entradas usadas."""
    rfb, osm = entradas(tmp_path / "entradas")
    raiz = tmp_path / "catalogo"
    assert cli.main(argumentos_importar(raiz, rfb, osm)) == 0
    capsys.readouterr()
    return {"raiz": raiz, "rfb": rfb, "osm": osm}


# ------------------------------------------- critério 1: cada subcomando, pela CLI real


def test_importar_publica_uma_versao_so_com_as_duas_fontes_pelo_executavel(
    tmp_path: Path,
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")
    raiz = tmp_path / "catalogo"

    proc = _processo(tmp_path, *argumentos_importar(raiz, rfb, osm)[1:])

    assert proc.returncode == 0, proc.stderr
    resultado = json.loads(proc.stdout)
    assert resultado["gravou"] is True
    assert resultado["versao_anterior"] is None
    assert listar_versoes(raiz) == [resultado["versao"]] == [versao_atual(raiz)]
    with abrir(raiz) as catalogo:
        tabelas = catalogo.manifesto["tabelas"]
    assert tabelas["estabelecimento"]["herdada_de"] is None
    assert tabelas["estabelecimento"]["versao_fonte"] == VERSAO_RFB
    assert tabelas["ponto_osm"]["herdada_de"] is None
    assert tabelas["ponto_osm"]["versao_fonte"] == VERSAO_OSM
    assert resultado["linhas"] == {
        "estabelecimento": tabelas["estabelecimento"]["linhas"],
        "ponto_osm": tabelas["ponto_osm"]["linhas"],
    }
    assert "Traceback" not in proc.stderr


def test_situacao_mostra_versao_atual_fontes_e_contagens_pelo_executavel(
    publicado: dict[str, Path], tmp_path: Path
) -> None:
    proc = _processo(tmp_path, "situacao", "--raiz", str(publicado["raiz"]))

    assert proc.returncode == 0, proc.stderr
    situacao = json.loads(proc.stdout)
    assert situacao["versao"] == versao_atual(publicado["raiz"])
    rfb, osm = situacao["tabelas"]["estabelecimento"], situacao["tabelas"]["ponto_osm"]
    assert rfb["fonte"].startswith("Receita Federal")
    assert rfb["versao_fonte"] == VERSAO_RFB
    assert rfb["linhas"] == len(
        ler_recorte_rfb(**_arquivos(publicado["rfb"])).estabelecimentos
    )
    assert osm["licenca"].startswith("ODbL") or "ODbL" in osm["licenca"]
    assert osm["linhas"] == len(ler_pontos(publicado["osm"]))
    assert str(tmp_path) not in proc.stdout


def test_consultar_filtra_pagina_e_devolve_a_mesma_resposta_em_duas_execucoes(
    publicado: dict[str, Path], tmp_path: Path
) -> None:
    comando = (
        "consultar",
        "--raiz",
        str(publicado["raiz"]),
        "--uf",
        "RJ",
        "--limite",
        "2",
    )

    primeira = _processo(tmp_path, *comando)
    segunda = _processo(tmp_path, *comando)

    assert primeira.returncode == segunda.returncode == 0, primeira.stderr
    assert primeira.stdout == segunda.stdout  # critério 3: mesma versão, mesma resposta
    pagina = json.loads(primeira.stdout)
    assert len(pagina["itens"]) == 2
    assert pagina["proximo"] == pagina["itens"][-1]["cnpj"]
    assert pagina["versao"] == versao_atual(publicado["raiz"])


def test_reverter_volta_para_a_versao_anterior_pelo_executavel(
    publicado: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    primeira = versao_atual(publicado["raiz"])
    nova = argumentos_importar(
        publicado["raiz"], publicado["rfb"], publicado["osm"], versao_osm="2026-12-02"
    )
    assert cli.main(nova) == 0
    capsys.readouterr()
    segunda = versao_atual(publicado["raiz"])
    assert segunda != primeira

    proc = _processo(tmp_path, "reverter", "--raiz", str(publicado["raiz"]))

    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {"versao": primeira, "revertida": segunda}
    assert versao_atual(publicado["raiz"]) == primeira
    assert segunda in listar_versoes(publicado["raiz"])  # nada é apagado


@pytest.mark.parametrize(
    ("argumentos", "trecho"),
    [
        (["situacao", f"--{SENTINELA}", SENTINELA], "uso inválido"),
        (["situacao", "--raiz", "vazio"], "não há versão publicada neste catálogo."),
        (
            ["importar", "--raiz", "c", "--rfb", "sem-rfb", "--osm", "x.osm"]
            + ["--versao-rfb", "1", "--versao-osm", "1"],
            "o extrato do OSM não existe",
        ),
    ],
    ids=["uso", "sem-versao", "entrada"],
)
def test_recusa_pelo_executavel_tem_prefixo_codigo_1_e_nenhum_traceback(
    tmp_path: Path, argumentos: list[str], trecho: str
) -> None:
    proc = _processo(tmp_path, *argumentos)

    assert proc.returncode == 1 and proc.stdout == ""
    recusas = [r for r in proc.stderr.splitlines() if r.startswith(PREFIXO)]
    assert len(recusas) == 1 and trecho in recusas[0]
    assert "Traceback" not in proc.stderr
    assert SENTINELA not in proc.stderr and str(tmp_path) not in proc.stderr
    assert list(tmp_path.iterdir()) == []  # a recusa não cria pasta nem arquivo


def _arquivos(pasta: Path) -> dict[str, Path]:
    return {
        grupo: pasta / f"{grupo}.csv"
        for grupo in (
            "empresas",
            "estabelecimentos",
            "cnaes",
            "municipios",
            "naturezas",
        )
    }


# ------------------------------------------------ importar: uma versão, metrica, efeitos


def test_importar_igual_ao_vigente_nao_grava_outra_versao(
    publicado: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    antes = _foto(publicado["raiz"])

    codigo, saida, _ = _rodar(
        capsys,
        *argumentos_importar(publicado["raiz"], publicado["rfb"], publicado["osm"])[1:],
    )

    assert codigo == 0
    assert json.loads(saida)["gravou"] is False
    assert _foto(publicado["raiz"]) == antes


def test_importar_emite_uma_metrica_com_etapas_e_linhas_lidas_aceitas_e_recusadas(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")
    esperado_rfb = ler_recorte_rfb(**_arquivos(rfb))

    codigo, _, erro = _rodar(
        capsys, *argumentos_importar(tmp_path / "catalogo", rfb, osm)[1:]
    )

    assert codigo == 0
    (metrica,) = metricas(erro)
    assert metrica["comando"] == "importar" and metrica["resultado"