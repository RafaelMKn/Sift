"""Pesos iniciais em arquivo, marcados como hipótese (#316, ADR 0009)."""

import json
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from ranking_sintetico import WS, candidato, recusa

from raio_x.ranking import (
    CAMINHO_PADRAO,
    CodigoDeRecusa,
    Pesos,
    PesosIniciais,
    RankingPolicy,
    ler_pesos_iniciais,
    ranquear,
)

RAIZ = Path(__file__).resolve().parents[2]
PACOTE = RAIZ / "src" / "raio_x"


def _dados() -> dict[str, Any]:
    dados: dict[str, Any] = json.loads(CAMINHO_PADRAO.read_text(encoding="utf-8"))
    return dados


def _arquivo(tmp_path: Path, texto: str | bytes) -> Path:
    caminho = tmp_path / "segredo.json"
    caminho.write_bytes(texto.encode() if isinstance(texto, str) else texto)
    return caminho


def test_issue_316_pesos_iniciais_sao_os_da_adr_0009_e_hipotese() -> None:
    iniciais = ler_pesos_iniciais()
    assert iniciais.hipotese is True
    assert "ADR 0009" in iniciais.fonte
    assert iniciais.pesos == Pesos(
        fit=40, icp_opcional=25, forca_da_oportunidade=20, cobertura=15
    )


def test_issue_316_pesos_nao_sao_constante_no_codigo(tmp_path: Path) -> None:
    dados = _dados()
    dados["pesos"] = {
        "fit": 0,
        "icp_opcional": 0,
        "forca_da_oportunidade": 0,
        "cobertura": 100,
    }
    outros = ler_pesos_iniciais(_arquivo(tmp_path, json.dumps(dados)))
    resultado = ranquear(
        RankingPolicy(WS, "ranking-1", 1, outros.pesos),
        [candidato("a", ("100", "100", "100", "10"))],
    )
    assert resultado.ordem[0].nota == 10


def _troca(campo: str, valor: Any) -> Callable[[dict[str, Any]], None]:
    return lambda dados: dados.update({campo: valor})


def _peso(campo: str, valor: Any) -> Callable[[dict[str, Any]], None]:
    return lambda dados: dados["pesos"].update({campo: valor})


@pytest.mark.parametrize(
    ("mutacao", "codigo"),
    [
        (lambda d: d.pop("hipotese"), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (lambda d: d.pop("versao"), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (lambda d: d.pop("fonte"), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (lambda d: d.pop("pesos"), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (lambda d: d["pesos"].pop("fit"), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("segredo", 1), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_peso("segredo", 0), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("pesos", [40, 25, 20, 15]), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("hipotese", "false"), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("hipotese", "False"), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("hipotese", 1), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("hipotese", None), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("versao", " "), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("versao", 1), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_troca("fonte", ""), CodigoDeRecusa.CONFIGURACAO_INVALIDA),
        (_peso("fit", 41), CodigoDeRecusa.PESOS_INVALIDOS),
        (_peso("fit", 39), CodigoDeRecusa.PESOS_INVALIDOS),
        (_peso("fit", 40.0), CodigoDeRecusa.PESOS_INVALIDOS),
        (_peso("fit", "40"), CodigoDeRecusa.PESOS_INVALIDOS),
        (_peso("fit", None), CodigoDeRecusa.PESOS_INVALIDOS),
    ],
)
def test_issue_316_arquivo_fora_do_contrato_e_recusado(
    tmp_path: Path,
    mutacao: Callable[[dict[str, Any]], object],
    codigo: CodigoDeRecusa,
) -> None:
    dados = _dados()
    mutacao(dados)
    caminho = _arquivo(tmp_path, json.dumps(dados))
    recusa(codigo, lambda: ler_pesos_iniciais(caminho))


@pytest.mark.parametrize(
    "texto",
    ["", "{", "[]", "null", b"\xff", "[" * 100_000, '{"versao": "a", "versao": "b"}'],
)
def test_issue_316_arquivo_ilegivel_e_recusado(
    tmp_path: Path, texto: str | bytes
) -> None:
    caminho = _arquivo(tmp_path, texto)
    recusa(CodigoDeRecusa.CONFIGURACAO_INVALIDA, lambda: ler_pesos_iniciais(caminho))


def test_issue_316_chave_repetida_num_arquivo_completo_e_recusada(
    tmp_path: Path,
) -> None:
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8")
    repetido = texto.replace('"fit": 40,', '"fit": 40, "fit": 40,')
    assert repetido != texto
    caminho = _arquivo(tmp_path, repetido)
    recusa(CodigoDeRecusa.CONFIGURACAO_INVALIDA, lambda: ler_pesos_iniciais(caminho))


def test_issue_316_arquivo_ausente_e_recusado(tmp_path: Path) -> None:
    recusa(
        CodigoDeRecusa.CONFIGURACAO_INVALIDA,
        lambda: ler_pesos_iniciais(tmp_path / "segredo.json"),
    )


def test_issue_316_hipotese_falsa_e_aceita_quando_houver_medicao() -> None:
    pesos = ler_pesos_iniciais().pesos
    assert PesosIniciais("r2", False, "medição sintética", pesos).hipotese is False


def test_issue_316_pesos_json_entra_no_package_data() -> None:
    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    padroes = pyproject["tool"]["setuptools"]["package-data"]["raio_x"]
    assert CAMINHO_PADRAO in {a for p in padroes for a in PACOTE.glob(p)}
