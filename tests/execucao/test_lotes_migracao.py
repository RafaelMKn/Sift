"""Migração 0006 (#195): aplica sobre um banco com a 0001 a 0005, só acrescenta e falha sem deixar rastro.

Só dados sintéticos: ids e domínios reservados (RFC 2606).
"""

import re
import shutil
import sqlite3
from pathlib import Path

import pytest
from gatilhos_da_0020 import TROCADOS_PELA_0020
from test_grafo_migracao import CHECKSUMS, PASTA, _banco_ate_0004, _fotografia, _objetos

from raio_x.db import criar_backup, migracoes, restaurar_backup
from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite, MigracaoDivergente

ARQUIVO_0005 = PASTA / "0005_grafo_de_pistas.sql"
ARQUIVO_0006 = PASTA / "0006_lotes.sql"
CHECKSUM_0005 = "5276b25958bf75f0643a3dafa19d30b0719b1c2318570a720a74edfb44be7c8c"
TABELAS_0006 = {"lote", "lote_ativo"}
OBJETOS_NOVOS = {("table", "lote"), ("table", "lote_ativo"), ("index", "lote_ordem")}


def _pasta_ate_a_0005(destino: Path) -> Path:
    destino.mkdir()
    for p in [*(PASTA / f"{n}.sql" for n in CHECKSUMS), ARQUIVO_0005]:
        (destino / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    return destino


def _banco_ate_0005(tmp_path: Path) -> Path:
    """Diretório de dados cujo banco só tem a 0001 a 0005, com execuções, itens e eventos."""
    dados = _banco_ate_0004(tmp_path)
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    banco.aplicar_migracoes(conexao, _pasta_ate_a_0005(tmp_path / "so-ate-0005"))
    conexao.close()
    return dados


def _comandos(arquivo: Path) -> list[str]:
    texto = "\n".join(
        linha.split("--", 1)[0] for linha in arquivo.read_text("utf-8").splitlines()
    )
    comandos: list[str] = []
    atual = ""
    for linha in texto.splitlines():
        atual += linha + "\n"
        if sqlite3.complete_statement(atual):
            comandos.append(atual.strip())
            atual = ""
    assert not atual.strip()
    return comandos


def test_a_0006_nao_toca_a_0001_a_0005():
    for nome, checksum in CHECKSUMS.items():
        assert migracoes.checksum(PASTA / f"{nome}.sql") == checksum
    assert migracoes.checksum(ARQUIVO_0005) == CHECKSUM_0005
    assert sorted(p.name for p in PASTA.glob("*.sql"))[:6] == [
        "0001_fundacao.sql",
        "0002_migracao_beta.sql",
        "0003_execucao_duravel.sql",
        "0004_prospecting_run.sql",
        "0005_grafo_de_pistas.sql",
        "0006_lotes.sql",
    ]


def test_a_0006_so_tem_comandos_de_criacao():
    texto = "\n".join(
        linha.split("--", 1)[0]
        for linha in ARQUIVO_0006.read_text("utf-8").splitlines()
    )
    assert not re.search(
        r"^\s*(DROP|ALTER|INSERT|UPDATE|DELETE|REPLACE|PRAGMA)\b",
        texto,
        re.IGNORECASE | re.MULTILINE,
    )
    comandos = _comandos(ARQUIVO_0006)
    assert len(comandos) == 3
    assert all(re.match(r"CREATE\s+(TABLE|INDEX)\b", c) for c in comandos)


def test_a_0006_aplica_sobre_a_0005_sem_alterar_nenhum_objeto_nem_dado_existente(
    tmp_path,
):
    dados = _banco_ate_0005(tmp_path)
    previo = sqlite3.connect(dados / "sift.sqlite3")
    antes = _fotografia(previo)
    objetos_antes = _objetos(previo)
    versoes_antes = previo.execute(
        "SELECT versao, checksum FROM schema_migracao ORDER BY 1"
    ).fetchall()
    previo.close()
    assert [v for v, _ in versoes_antes][-1] == "0005_grafo_de_pistas"
    assert len(antes["investigation_run"]) == 4

    arm = ArmazenamentoSqlite.abrir(dados)
    try:
        tx = arm.tx
        assert (
            tx.execute(
                "SELECT versao, checksum FROM schema_migracao ORDER BY 1"
            ).fetchall()[: len(versoes_antes)]
            == versoes_antes
        )
        assert tx.execute(
            "SELECT versao, checksum FROM schema_migracao WHERE versao = '0006_lotes'"
        ).fetchall() == [("0006_lotes", migracoes.checksum(ARQUIVO_0006))]
        assert _fotografia(tx) == antes
        objetos_depois = _objetos(tx)
        # Todo objeto que já existia continua idêntico, byte a byte; só há os três novos.
        assert all(
            objetos_depois[chave] == sql
            for chave, sql in objetos_antes.items()
            if chave[1] not in TROCADOS_PELA_0020  # a 0020, da #539
        )
        # As migrações 0007 (claim), 0008 (orcamento), 0009 (disjuntor), 0010 (posse), 0011 (gatilhos)
        # e 0012 (oportunidades) ficam fora.
        assert {
            c
            for c in objetos_depois
            if c not in objetos_antes
            and not c[1].startswith(
                (
                    "claim",
                    "orcamento",
                    "disjuntor",
                    "posse",
                    "oportunidade",
                    "briefing_versao",
                    # a 0013, da #319
                    "icp",
                    "qualification",
                    "gate_result",
                    # a 0014, da #320
                    "lead_list",
                    "list_membership",
                    "delivery_history",
                    "contact_block",
                    "ranking_",  # a 0015, da #433
                    # a 0016, da #331
                    "export_",
                    "chave_de_marca",  # a 0017, da #327
                    "confirmacao_de_site",  # a 0018, da #372
                    "work_item_preparacao_empresa",  # a 0019, da #511
                    "exclusao_",  # a 0020, da #539
                )
            )
            and c[1] not in {"investigation_run_sem_delete", "work_item_sem_delete"}
        } == OBJETOS_NOVOS
        for tabela in TABELAS_0006:
            assert tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0] == 0  # noqa: S608
        assert tx.execute("PRAGMA foreign_key_check").fetchall() == []
        assert tx.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        arm.fechar()
    # Abrir de novo não reaplica nem muda o checksum registrado.
    de_novo = ArmazenamentoSqlite.abrir(dados)
    try:
        assert (
            de_novo.tx.execute("SELECT count(*) FROM schema_migracao").fetchone()[0]
            == 22
        )
        assert de_novo.tx.execute(
            "SELECT checksum FROM schema_migracao WHERE versao = '0006_lotes'"
        ).fetchone()[0] == migracoes.checksum(ARQUIVO_0006)
    finally:
        de_novo.fechar()


def test_uma_0006_que_falha_e_desfeita_e_nao_e_registrada(tmp_path):
    dados = _banco_ate_0005(tmp_path)
    ruim = _pasta_ate_a_0005(tmp_path / "ruim")
    (ruim / "0006_lotes.sql").write_text(
        ARQUIVO_0006.read_text(encoding="utf-8") + "\nCREATE TABLE lote (x TEXT);\n",
        encoding="utf-8",
    )
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    antes = _fotografia(conexao)
    objetos_antes = _objetos(conexao)
    with pytest.raises(Exception, match="0006_lotes"):
        banco.aplicar_migracoes(conexao, ruim)
    assert _fotografia(conexao) == antes
    assert (
        _objetos(conexao) == objetos_antes
    )  # nem a `lote_ativo`, criada antes do erro
    assert (
        conexao.execute(
            "SELECT count(*) FROM schema_migracao WHERE versao = '0006_lotes'"
        ).fetchone()[0]
        == 0
    )
    conexao.close()


def test_toda_chave_das_tabelas_novas_comeca_por_workspace_id(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path)
    try:
        for tabela in sorted(TABELAS_0006):
            colunas = arm.tx.execute(f"PRAGMA table_info({tabela})").fetchall()  # noqa: S608
            assert colunas[0][1] == "workspace_id"
            chave = sorted((c[5], c[1]) for c in colunas if c[5])
            assert chave[0] == (1, "workspace_id")
            ligacoes = arm.tx.execute(f"PRAGMA foreign_key_list({tabela})").fetchall()  # noqa: S608
            primeiras = [
                fk[3] for fk in ligacoes if fk[1] == 0
            ]  # a coluna de cada chave, seq 0
            assert all(coluna == "workspace_id" for coluna in primeiras)
        assert arm.tx.execute("PRAGMA foreign_key_list(lote_ativo)").fetchall()
    finally:
        arm.fechar()


# ---------------------------------------------------------------- rodada 2: o caminho de volta é o backup
GUIA = (
    Path(__file__).resolve().parents[2] / "docs" / "engenharia" / "execucao-tarefas.md"
)
EM = "2026-12-20T09:00:00+00:00"


def _versao_anterior(monkeypatch, tmp_path: Path) -> None:
    """O código de antes da `0006`: só conhece as migrações 0001 a 0005 (as dos snapshots não mudam)."""
    pasta = tmp_path / "migracoes-anteriores"
    if not pasta.exists():
        pasta.mkdir()
        _pasta_ate_a_0005(pasta / "transacional")
        shutil.copytree(banco.PASTA_MIGRACOES / "snapshots", pasta / "snapshots")
    monkeypatch.setattr(banco, "PASTA_MIGRACOES", pasta)


def test_o_caminho_de_volta_e_o_backup_e_o_codigo_anterior_abre_o_banco_restaurado(
    tmp_path, monkeypatch
):
    saida = tmp_path / "saida"
    pasta_do_banco = saida / "banco"
    with (
        monkeypatch.context() as anterior
    ):  # a versão que está em produção antes de subir esta
        _versao_anterior(anterior, tmp_path)
        with ArmazenamentoSqlite.abrir(pasta_do_banco) as arm:
            assert arm.execucao.inserir_execucao("beta", "exec-1", "avulsa", None, EM)
    backup = criar_backup(saida, tmp_path / "antes-da-migracao.tar.gz")  # `sift backup`

    # Sobe o código novo: aplica a 0006 e passa a guardar lotes.
    with ArmazenamentoSqlite.abrir(pasta_do_banco) as arm:
        assert arm.execucao.importar_lotes("beta", [], None, EM) == 0
        assert arm.tx.execute(
            "SELECT count(*) FROM schema_migracao WHERE versao = '0006_lotes'"
        ).fetchone() == (1,)

    # Voltar SÓ o código não funciona: o banco registra a 0006 e o código anterior não a conhece.
    with monkeypatch.context() as anterior:
        _versao_anterior(anterior, tmp_path)
        with pytest.raises(MigracaoDivergente, match="0006_lotes"):
            ArmazenamentoSqlite.abrir(pasta_do_banco)

    # O ponto de recuperação é o backup tirado antes: restaurado, o código anterior abre o banco.
    restaurar_backup(backup, saida, substituir=True)
    assert list(
        tmp_path.glob("saida.anterior-*")
    )  # a pasta migrada fica guardada ao lado
    with monkeypatch.context() as anterior:
        _versao_anterior(anterior, tmp_path)
        with ArmazenamentoSqlite.abrir(pasta_do_banco) as arm:
            assert arm.execucao.obter_execucao("beta", "exec-1")["estado"] == "na_fila"
            versoes = [
                v
                for (v,) in arm.tx.execute(
                    "SELECT versao FROM schema_migracao ORDER BY 1"
                ).fetchall()
            ]
            assert versoes[-1] == "0005_grafo_de_pistas"
            assert not {"lote", "lote_ativo"} & {
                n for (n,) in arm.tx.execute("SELECT name FROM sqlite_master")
            }
    # E o código novo sobe de novo sobre o banco restaurado (a 0006 é reaplicada).
    with ArmazenamentoSqlite.abrir(pasta_do_banco) as arm:
        assert arm.execucao.lotes_importados("beta") is False
        assert arm.execucao.obter_execucao("beta", "exec-1")["estado"] == "na_fila"


def test_o_guia_nao_promete_voltar_so_o_codigo():
    """O texto do caminho de volta diz o que acontece (`MigracaoDivergente`) e aponta o backup."""
    paragrafos = [
        linha
        for linha in GUIA.read_text(encoding="utf-8").splitlines()
        if "Caminho de volta" in linha and "0006" in linha
    ]
    assert len(paragrafos) == 2  # a seção "Lotes no banco" e o resumo da parte 4
    for texto in paragrafos:
        assert "MigracaoDivergente" in texto
        assert "sift backup" in texto and "sift restaurar" in texto
        assert "volta a ler o `historico.json`" not in texto
        assert "volta às tarefas em memória" not in texto
        assert "Voltar não corrompe nada" not in texto
