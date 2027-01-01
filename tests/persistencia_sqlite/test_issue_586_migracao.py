"""Migração de uma saída com páginas extras (#586): o resultado é o de antes. Só dados sintéticos."""

import pytest

from raio_x import empresas
from raio_x.arquivos import gravar_json_resultado
from raio_x.coleta import gravar_paginas_extras
from raio_x.migracao_beta import dry_run, migrar
from saida_sintetica import (
    RODADA_A,
    evidencia,
    registro_verificado,
    sufixos_da_saida_sintetica,
)

URL = "https://loja-a.example.com/"
INICIAL = "# Loja A\nCamiseta Exemplo por R$ 59,90 com frete grátis.\n"
EXTRA = "Garantia de um ano descrita só na página sobre."


@pytest.fixture(autouse=True)
def _sufixos(monkeypatch):
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)


def saida_com(pasta, *, extras: bool):
    registro = registro_verificado(
        "1",
        URL,
        "md/001.md",
        rodada=RODADA_A,
        evidencias=(
            evidencia("observado", "R$ 59,90"),
            evidencia("observado", EXTRA),
        ),
    )
    (pasta / "md").mkdir(parents=True)
    (pasta / "md" / "001.md").write_text(INICIAL, encoding="utf-8")
    if extras:
        coleta = registro["coleta"]
        coleta["evidencia"]["paginas"] = [{"fonte": URL + "sobre", "markdown": EXTRA}]
        gravar_paginas_extras(pasta, coleta)
    gravar_json_resultado(pasta / "resultado.json", [registro])
    return pasta


def test_issue_586_migracao_nao_muda_com_paginas_extras(tmp_path):
    sem = dry_run(saida_com(tmp_path / "sem", extras=False))
    saida = saida_com(tmp_path / "com", extras=True)
    com = dry_run(saida)

    assert com == sem
    # O trecho que só existe numa página extra continua recusado, com o motivo de antes.
    assert com.nao_migra["evidencia_fora_do_markdown"] == 1
    assert com.contagens["evidencias"] == 1
    resultado = migrar(saida, backup=tmp_path / "copia.tar.gz")
    assert {k: resultado.criados[k] for k in com.contagens} == com.contagens
