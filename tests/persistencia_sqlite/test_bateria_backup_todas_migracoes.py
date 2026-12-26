"""Bateria do Beta (#323): backup, restauração e volta de versão com todas as migrações da `main`.

O banco dos testes cresceu versão a versão e tem linha em toda tabela (`linhas_por_migracao`). A volta
de versão é provada a partir de cada versão anterior, e não só da última. Sem rede, sem espera fixa e
sem repetição automática; só dados sintéticos.
"""

import json
import tarfile
from pathlib import Path

import pytest
from linhas_por_migracao import (
    EM,
    WS,
    conferir_integridade,
    crescer,
    fotografia,
    gravar,
    migracoes_ate,
    tabelas,
    versoes,
)

from raio_x import cli
from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite, MigracaoDivergente, pasta_do_banco

ARQUIVOS = (banco.ARQUIVO_TRANSACIONAL, banco.ARQUIVO_SNAPSHOTS)
# Toda versão que tem uma seguinte, nos dois bancos: migração nova entra sozinha.
ANTERIORES = [
    pytest.param(pasta, versao, seguinte, id=f"{pasta}-{versao}")
    for pasta in ("transacional", "snapshots")
    for versao, seguinte in zip(versoes(pasta), versoes(pasta)[1:], strict=False)
]


def _fotos(saida: Path) -> dict[str, dict[str, list[str]]]:
    return {nome: fotografia(pasta_do_banco(saida) / nome) for nome in ARQUIVOS}


def _sem_data_de_migracao(
    fotos: dict[str, dict[str, list[str]]],
) -> dict[str, dict[str, list[str]]]:
    """Sem `schema_migracao`, a única tabela que guarda a hora em que a atualização rodou."""
    return {
        nome: {t: linhas for t, linhas in foto.items() if t != "schema_migracao"}
        for nome, foto in fotos.items()
    }


def _perdidas(
    antes: dict[str, dict[str, list[str]]], depois: dict[str, dict[str, list[str]]]
) -> list[str]:
    """Tabelas que perderam linha na atualização. A que mudou de formato é comparada pela contagem."""
    return [
        f"{nome}: {tabela}"
        for nome, foto in antes.items()
        for tabela, linhas in foto.items()
        if tabela != "(esquema)"
        and not (
            set(linhas) <= set(depois[nome][tabela])
            or (
                _criacao(foto, tabela) != _criacao(depois[nome], tabela)
                and len(linhas) == len(depois[nome][tabela])
            )
        )
    ]


def _criacao(foto: dict[str, list[str]], tabela: str) -> list[str]:
    return [x for x in foto["(esquema)"] if x.startswith(f"('table', '{tabela}',")]


def _sem_linha(saida: Path) -> list[str]:
    return [
        f"{nome}: {tabela}"
        for nome, foto in _fotos(saida).items()
        for tabela, linhas in foto.items()
        if not linhas
    ]


def test_o_banco_da_bateria_tem_linha_em_toda_tabela_das_migracoes(
    tmp_path, monkeypatch
):
    """Tabela sem linha passaria no backup sem prova. Migração nova: complete `linhas_por_migracao`."""
    saida = tmp_path / "saida"
    crescer(monkeypatch, pasta_do_banco(saida), tmp_path / "codigo")

    assert _sem_linha(saida) == []

    # O guarda enxerga uma tabela que ninguém preencheu.
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        arm.tx.execute("CREATE TABLE tabela_sem_linha (x TEXT)")
        assert "tabela_sem_linha" in tabelas(arm.tx)
    assert _sem_linha(saida) == [f"{banco.ARQUIVO_TRANSACIONAL}: tabela_sem_linha"]


def test_a_restauracao_devolve_as_mesmas_linhas_de_todas_as_tabelas(
    tmp_path, monkeypatch
):
    saida, volta = tmp_path / "saida", tmp_path / "volta"
    arquivo = tmp_path / "beta.tar.gz"
    crescer(monkeypatch, pasta_do_banco(saida), tmp_path / "codigo")
    # Banco aberto durante o backup, com a última gravação ainda só no `-wal`.
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        gravar(
            arm.tx,
            [("company", {"company_id": "no-wal", "nome": "WAL", "criado_em": EM})],
        )
        antes = _fotos(saida)
        assert cli.main(["backup", str(saida), str(arquivo)]) == 0

    assert cli.main(["restaurar", str(arquivo), str(volta)]) == 0

    assert _fotos(volta) == antes
    assert any("no-wal" in linha for linha in antes[ARQUIVOS[0]]["company"])
    with tarfile.open(arquivo) as tar:
        manifesto = json.load(tar.extractfile("MANIFESTO.json"))
    for nome in ARQUIVOS:
        conferir_integridade(pasta_do_banco(volta) / nome)
        contagens = {t: len(x) for t, x in antes[nome].items() if t != "(esquema)"}
        assert manifesto["bancos"][f"banco/{nome}"]["contagens"] == contagens
    # O código de agora abre o banco restaurado e não tem o que migrar nem o que mudar.
    with ArmazenamentoSqlite.abrir(pasta_do_banco(volta)):
        pass
    assert _fotos(volta) == antes


@pytest.mark.parametrize(("arquivo_do_banco", "versao", "seguinte"), ANTERIORES)
def test_volta_de_cada_versao_anterior_pelo_backup(
    tmp_path, monkeypatch, arquivo_do_banco, versao, seguinte
):
    """Atualizar, arrepender-se e voltar: as linhas de antes voltam e o código antigo as abre."""
    saida, backup = tmp_path / "saida", tmp_path / "antes.tar.gz"
    pasta = pasta_do_banco(saida)
    codigo_antigo = migracoes_ate(tmp_path / "antigo", **{arquivo_do_banco: versao})
    crescer(monkeypatch, pasta, tmp_path / "codigo", **{arquivo_do_banco: versao})
    antes = _fotos(saida)
    assert cli.main(["backup", str(saida), str(backup)]) == 0

    # Atualização: o código de agora migra o resto por cima dos dados e grava.
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        gravar(
            arm.tx,
            [("company", {"company_id": "depois", "nome": "Nova", "criado_em": EM})],
        )
    migrado = _fotos(saida)
    assert _perdidas(antes, migrado) == []
    for nome in ARQUIVOS:
        conferir_integridade(pasta / nome)

    # Voltar só o código não serve: ele recusa o banco e não o altera.
    with monkeypatch.context() as antigo:
        antigo.setattr(banco, "PASTA_MIGRACOES", codigo_antigo)
        with pytest.raises(MigracaoDivergente, match=seguinte):
            ArmazenamentoSqlite.abrir(pasta)
    assert _fotos(saida) == migrado

    assert cli.main(["restaurar", str(backup), str(saida), "--substituir"]) == 0

    with monkeypatch.context() as antigo:
        antigo.setattr(banco, "PASTA_MIGRACOES", codigo_antigo)
        with ArmazenamentoSqlite.abrir(pasta) as arm:
            nomes = arm.tx.execute(
                "SELECT nome FROM company WHERE workspace_id = ?", (WS,)
            )
            assert ("Nova",) not in nomes.fetchall()
    assert _fotos(saida) == antes
    for nome in ARQUIVOS:
        conferir_integridade(pasta / nome)
    # O que foi gravado depois da atualização não some: fica na pasta guardada ao lado.
    (guardada,) = tmp_path.glob("saida.anterior-*")
    assert _fotos(guardada) == migrado

    # Atualizar de novo, a partir do banco restaurado, também funciona: só falta a linha posterior.
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        gravar(
            arm.tx,
            [("company", {"company_id": "depois", "nome": "Nova", "criado_em": EM})],
        )
    for nome, foto in _sem_data_de_migracao(_fotos(saida)).items():
        conferir_integridade(pasta / nome)
        assert foto == _sem_data_de_migracao(migrado)[nome]
