"""CLI do catálogo: contagens de codificação da leitura da RFB na saída de `importar` (#160).

Só dados sintéticos. A saída traz tabela, coluna, motivo e total, nunca o conteúdo de um
campo. Roda em processo, por `cli.main`, que é o mesmo caminho do executável.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from catalogo_cli_sintetico import argumentos_importar, entradas
from test_catalogo_osm import escrever as escrever_osm
from test_catalogo_rfb import _empresa, _escrever_basicos, _estab
from test_catalogo_rfb_codificacao import (
    BRUTOS,
    EMAIL,
    FUNDO,
    MARCADOR,
    TETO,
    _arquivos,
    _cenario_com_descarte,
    _com_bytes,
    _empresas,
    _fundo_empresas,
    _fundo_estabs,
)

from raio_x import cli


def _importar(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, rfb: Path, osm: Path
) -> tuple[int, str, str]:
    codigo = cli.main(argumentos_importar(tmp_path / "catalogo", rfb, osm))
    captura = capsys.readouterr()
    return codigo, captura.out, captura.err


def _ocorrencia(tabela: str, coluna: int, motivo: str, total: int) -> dict[str, object]:
    return {"tabela": tabela, "coluna": coluna, "motivo": motivo, "total": total}


def test_importar_sem_problema_traz_as_contagens_zeradas(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rfb, osm = entradas(tmp_path / "entradas")

    codigo, saida, _ = _importar(capsys, tmp_path, rfb, osm)

    assert codigo == 0
    assert json.loads(saida)["codificacao"] == {
        "ignoradas": [],
        "descartadas": [],
        "estabelecimentos_sem_empresa_descartada": 0,
    }


def test_issue_160_importar_mostra_os_campos_ignorados_por_tabela_coluna_e_motivo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    estabs = [
        _estab(1),
        *(
            _com_bytes(_estab(2 + i), EMAIL, BRUTOS[motivo])
            for i, motivo in enumerate(("c1", "nul", "utf8"))
        ),
    ]
    rfb = tmp_path / "entradas" / "rfb"
    _arquivos(rfb, estabs, _empresas(1, 2, 3, 4))
    osm = escrever_osm(tmp_path / "entradas")

    codigo, saida, erro = _importar(capsys, tmp_path, rfb, osm)

    assert codigo == 0, erro
    assert json.loads(saida)["codificacao"] == {
        "ignoradas": [
            _ocorrencia("rfb_estabelecimentos", EMAIL, "c1", 1),
            _ocorrencia("rfb_estabelecimentos", EMAIL, "nul", 1),
            _ocorrencia("rfb_estabelecimentos", EMAIL, "utf8", 1),
        ],
        "descartadas": [],
        "estabelecimentos_sem_empresa_descartada": 0,
    }


def test_issue_160_importar_mostra_as_linhas_descartadas_e_nao_o_conteudo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ruim = _com_bytes(_estab(3), 4, BRUTOS["utf8"])
    rfb = tmp_path / "entradas" / "rfb"
    _cenario_com_descarte(rfb, ruim, _empresa(3))
    osm = escrever_osm(tmp_path / "entradas")

    codigo, saida, erro = _importar(capsys, tmp_path, rfb, osm)

    assert codigo == 0, erro
    resultado = json.loads(saida)
    assert resultado["codificacao"] == {
        "ignoradas": [],
        "descartadas": [_ocorrencia("rfb_estabelecimentos", 4, "utf8", 1)],
        "estabelecimentos_sem_empresa_descartada": 0,
    }
    assert resultado["linhas"]["estabelecimento"] == 2
    assert MARCADOR not in saida + erro and "Ação" not in saida + erro


def test_importar_mostra_a_empresa_descartada_e_os_estabelecimentos_que_saem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ruim_empresa = _com_bytes(_empresa(3), 1, BRUTOS["c1"])
    rfb = tmp_path / "entradas" / "rfb"
    _escrever_basicos(
        rfb,
        _fundo_estabs(FUNDO) + [_estab(1), _estab(2), _estab(3)],
        _fundo_empresas(TETO - 3) + [_empresa(1), _empresa(2), ruim_empresa],
    )
    osm = escrever_osm(tmp_path / "entradas")

    codigo, saida, erro = _importar(capsys, tmp_path, rfb, osm)

    assert codigo == 0, erro
    assert json.loads(saida)["codificacao"] == {
        "ignoradas": [],
        "descartadas": [_ocorrencia("rfb_empresas", 1, "c1", 1)],
        "estabelecimentos_sem_empresa_descartada": 1,
    }
    assert MARCADOR not in saida + erro


def test_importar_acima_do_teto_recusa_sem_o_conteudo_do_campo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ruins = [_com_bytes(_estab(10 + i), 4, BRUTOS["utf8"]) for i in range(20)]
    rfb = tmp_path / "entradas" / "rfb"
    _arquivos(rfb, [_estab(1), *ruins], _empresas(1, *range(10, 30)))
    osm = escrever_osm(tmp_path / "entradas")

    codigo, saida, erro = _importar(capsys, tmp_path, rfb, osm)

    assert codigo == 1
    assert saida == ""
    assert "codificacao_inesperada" in erro and "rfb_estabelecimentos" in erro
    assert MARCADOR not in erro and "Ação" not in erro
    assert not (tmp_path / "catalogo").exists()
