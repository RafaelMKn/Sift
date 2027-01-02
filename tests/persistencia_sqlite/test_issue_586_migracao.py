"""Migração de uma saída com páginas extras (#586): o resultado é o de antes. Só dados sintéticos."""

import json
import re
import sqlite3
from contextlib import closing

import pytest

from raio_x import empresas
from raio_x.arquivos import gravar_json_resultado, ler_json_resultado
from raio_x.coleta import gravar_paginas_extras
from raio_x.db.sqlite import pasta_do_banco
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
# Gerados a cada banco: os ids da ocorrência e do que vem dela, e a hora da gravação.
IDS_DE_CADA_CARGA = ("occurrence_id", "snapshot_id", "evidence_id")
DATA_E_HORA = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")


@pytest.fixture(autouse=True)
def _sufixos(monkeypatch):
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)


def saida_com(pasta, *, extras: bool, inicial: str = INICIAL):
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
    (pasta / "md" / "001.md").write_text(inicial, encoding="utf-8")
    if extras:
        coleta = registro["coleta"]
        extra = {"fonte": URL + "sobre", "markdown": EXTRA.encode("utf-8")}
        coleta["evidencia"]["paginas"] = [extra]
        gravar_paginas_extras(pasta, coleta)
    gravar_json_resultado(pasta / "resultado.json", [registro])
    return pasta


def conteudo_do_banco(saida):
    """Todas as linhas de todas as tabelas, sem o que muda a cada carga.

    A cópia do registro legado é o próprio registro de entrada: ela é comparada sem a
    chave nova, que é a única diferença entre as duas saídas.
    """
    banco = {}
    with closing(sqlite3.connect(pasta_do_banco(saida) / "sift.sqlite3")) as conexao:
        conexao.row_factory = sqlite3.Row
        tabelas = conexao.execute("SELECT name FROM sqlite_master WHERE type='table'")
        for (tabela,) in tabelas.fetchall():
            linhas = []
            consulta = f'SELECT * FROM "{tabela}"'  # noqa: S608 — nomes do esquema
            for linha in map(dict, conexao.execute(consulta)):
                for coluna, valor in linha.items():
                    if coluna in IDS_DE_CADA_CARGA:
                        linha[coluna] = "<id>"
                    elif isinstance(valor, str) and DATA_E_HORA.match(valor):
                        linha[coluna] = "<quando>"
                if tabela == "registro_legado":
                    registro = json.loads(linha.pop("registro"))
                    registro["coleta"]["evidencia"].pop("paginas", None)
                    linha.pop("sha256")
                    linha["registro"] = registro
                linhas.append(json.dumps(linha, sort_keys=True, default=repr))
            banco[tabela] = sorted(linhas)
    return banco


def test_issue_586_migracao_nao_muda_com_paginas_extras(tmp_path):
    antes = saida_com(tmp_path / "sem", extras=False)
    sem = dry_run(antes)
    saida = saida_com(tmp_path / "com", extras=True)
    com = dry_run(saida)

    assert com == sem
    # O trecho que só existe numa página extra continua recusado, com o motivo de antes.
    assert com.nao_migra["evidencia_fora_do_markdown"] == 1
    assert com.contagens["evidencias"] == 1
    resultado = migrar(saida, backup=tmp_path / "copia.tar.gz")
    assert {k: resultado.criados[k] for k in com.contagens} == com.contagens

    # O mesmo conteúdo no banco.
    migrar(antes, backup=tmp_path / "copia-sem.tar.gz")
    banco = conteudo_do_banco(saida)
    assert banco == conteudo_do_banco(antes)
    assert banco["registro_legado"] and banco["evidence"] and banco["snapshot"]


def test_issue_586_trecho_que_tambem_esta_na_inicial_e_aceito(tmp_path):
    saida = saida_com(tmp_path / "saida", extras=True, inicial=f"{INICIAL}{EXTRA}\n")
    plano = dry_run(saida)
    assert plano.contagens["evidencias"] == 2
    assert not plano.nao_migra.get("evidencia_fora_do_markdown")


@pytest.mark.parametrize("ruim", ["md/nao-existe.txt", "md/vazio.txt", "../fora.md"])
def test_issue_586_arquivo_de_extra_com_problema_nao_muda_a_migracao(tmp_path, ruim):
    sem = dry_run(saida_com(tmp_path / "sem", extras=False))
    saida = saida_com(tmp_path / "com", extras=True)
    (saida / "md" / "vazio.txt").write_text("", encoding="utf-8")
    # Se o arquivo de fora fosse lido, o trecho da extra passaria a ser aceito.
    (tmp_path / "fora.md").write_text(f"{INICIAL}{EXTRA}\n", encoding="utf-8")
    [registro] = ler_json_resultado(saida / "resultado.json")
    registro["coleta"]["evidencia"]["paginas"] = [
        {"fonte": URL + "sobre", "arquivo": ruim}
    ]
    gravar_json_resultado(saida / "resultado.json", [registro])

    assert dry_run(saida) == sem


def test_issue_586_repetir_a_migracao_nao_cria_linhas(tmp_path):
    saida = saida_com(tmp_path / "saida", extras=True)
    primeira = migrar(saida, backup=tmp_path / "primeira.tar.gz")
    segunda = migrar(saida, backup=tmp_path / "segunda.tar.gz")
    assert sum(primeira.criados.values()) > 0
    assert sum(segunda.criados.values()) == 0
