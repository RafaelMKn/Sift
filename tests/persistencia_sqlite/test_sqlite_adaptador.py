"""Configuração do SQLite (ADR 0011), migrações imutáveis e erros do adaptador (#102)."""

import os
import re
import sqlite3
import stat
import zlib
from pathlib import Path

import pytest

from raio_x.db import migracoes
from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite, aplicar_migracoes
from raio_x.db.sqlite_base import traduzir_erro
from raio_x.erros import (
    BancoOcupado,
    ErroPersistencia,
    ReferenciaInexistente,
    RegistroImutavel,
)
from sinteticos import WS_A

PASTA_MIGRACOES = Path(banco.__file__).parent / "migrations" / "sqlite"


def test_conexoes_seguem_a_configuracao_minima_da_adr_0011(servicos):
    for conexao in (servicos.armazenamento.tx, servicos.armazenamento.snap):
        assert conexao.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert (
            conexao.execute("PRAGMA busy_timeout").fetchone()[0]
            == banco.BUSY_TIMEOUT_MS
        )
        assert conexao.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert banco.BUSY_TIMEOUT_MS > 0


def test_o_busy_timeout_pode_ser_configurado(tmp_path):
    with_timeout = ArmazenamentoSqlite.abrir(tmp_path / "d", busy_timeout_ms=1234)
    try:
        assert with_timeout.tx.execute("PRAGMA busy_timeout").fetchone()[0] == 1234
    finally:
        with_timeout.fechar()


@pytest.mark.parametrize("valor", [0, -1, 3_600_001])
def test_busy_timeout_fora_do_intervalo_e_recusado(tmp_path, valor):
    with pytest.raises(ErroPersistencia):
        ArmazenamentoSqlite.abrir(tmp_path / "d", busy_timeout_ms=valor)
    assert not (tmp_path / "d").exists()


def test_escritas_usam_begin_immediate_e_nunca_begin_deferido(servicos):
    comandos: list[str] = []
    servicos.armazenamento.tx.set_trace_callback(comandos.append)
    servicos.armazenamento.snap.set_trace_callback(comandos.append)
    servicos.empresas.registrar_company(WS_A, "Empresa Exemplo")
    servicos.empresas.registrar_recurso(WS_A, "dominio", "example.com")
    inicios = [c for c in comandos if c.upper().startswith("BEGIN")]
    assert inicios and all(c.upper() == "BEGIN IMMEDIATE" for c in inicios)


def test_apos_importar_roda_pragma_optimize(servicos):
    comandos: list[str] = []
    servicos.armazenamento.tx.set_trace_callback(comandos.append)
    servicos.armazenamento.otimizar()
    assert any(c.upper().startswith("PRAGMA OPTIMIZE") for c in comandos)


def test_banco_ocupado_vira_erro_do_sift_sem_traceback_do_sqlite(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d", busy_timeout_ms=50)
    outro = sqlite3.connect(arm.caminho_transacional, isolation_level=None)
    try:
        outro.execute("BEGIN IMMEDIATE")
        with pytest.raises(BancoOcupado) as erro:
            arm.empresas.inserir_company(
                WS_A, "c-1", "Empresa Exemplo", None, "2026-12-01T12:00:00+00:00"
            )
        assert "ocupado" in str(erro.value)
        assert str(tmp_path) not in str(erro.value)
        outro.execute("ROLLBACK")
        assert arm.empresas.inserir_company(
            WS_A, "c-1", "Empresa Exemplo", None, "2026-12-01T12:00:00+00:00"
        )
    finally:
        outro.close()
        arm.fechar()


def test_o_banco_nao_expoe_o_caminho_nem_o_valor_em_erro_de_integridade(servicos):
    with pytest.raises(ErroPersistencia) as erro:
        servicos.armazenamento.empresas.inserir_estabelecimento(
            WS_A,
            "e-1",
            "company-inexistente",
            "15740317000131",
            None,
            "2026-12-01T12:00:00+00:00",
        )
    texto = str(erro.value)
    assert "15740317000131" not in texto and "company-inexistente" not in texto


# ---------------------------------------------------------------- migrações imutáveis
def _tabelas_do_arquivo(conexao):
    return [
        r[0]
        for r in conexao.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]


@pytest.mark.parametrize("conexao", ["tx", "snap"])
def test_toda_tabela_de_negocio_tem_workspace_id_no_inicio_de_toda_chave_unica(
    servicos, conexao
):
    c = getattr(servicos.armazenamento, conexao)
    tabelas = [t for t in _tabelas_do_arquivo(c) if t != "schema_migracao"]
    assert tabelas
    for tabela in tabelas:
        colunas = c.execute(f"PRAGMA table_info({tabela})").fetchall()  # noqa: S608 — nome vindo do sqlite_master.
        assert colunas[0][1] == "workspace_id", tabela
        pk = [r[1] for r in sorted((r for r in colunas if r[5]), key=lambda r: r[5])]
        assert pk[0] == "workspace_id", f"{tabela}: PK começa por {pk[:1]}"
        for _, nome, unico, *_ in c.execute(f"PRAGMA index_list({tabela})").fetchall():  # noqa: S608
            if unico:
                primeira = c.execute(f"PRAGMA index_info({nome})").fetchall()[0][2]
                assert primeira == "workspace_id", f"{tabela}.{nome}"


def test_migracoes_ficam_numa_pasta_propria_e_a_do_postgres_nao_as_enxerga():
    arquivos = sorted(
        p.relative_to(PASTA_MIGRACOES).as_posix()
        for p in PASTA_MIGRACOES.rglob("*.sql")
    )
    assert arquivos == [
        "snapshots/0001_conteudo.sql",
        "snapshots/0002_conteudo_sem_substituir.sql",
        "snapshots/0003_descarte_pagina.sql",
        "transacional/0001_fundacao.sql",
        "transacional/0002_migracao_beta.sql",
        "transacional/0003_execucao_duravel.sql",
        "transacional/0004_prospecting_run.sql",
        "transacional/0005_grafo_de_pistas.sql",
        "transacional/0006_lotes.sql",
        "transacional/0007_evidencias.sql",
        "transacional/0008_orcamento_compartilhado.sql",
        "transacional/0009_disjuntor_por_fonte.sql",
        "transacional/0010_posse_do_orquestrador.sql",
        "transacional/0011_gatilhos_do_orcamento.sql",
        "transacional/0012_oportunidades.sql",
        "transacional/0013_qualificacao.sql",
        "transacional/0014_listas.sql",
        "transacional/0015_ranking.sql",
        "transacional/0016_exportacoes.sql",
        "transacional/0017_chave_de_marca.sql",
        "transacional/0018_confirmacao_de_site.sql",
        "transacional/0019_preparacao_por_empresa.sql",
        "transacional/0020_exclusao_de_contato.sql",
        "transacional/0021_icp_historico.sql",
        "transacional/0022_escala_e_criterios_do_fit.sql",
    ]
    assert all(re.fullmatch(r"\d{4}_[a-z0-9_]+\.sql", Path(a).name) for a in arquivos)
    # `db migrar` (Postgres) só lê `migrations/*.sql`, sem descer nas subpastas.
    assert not list(PASTA_MIGRACOES.parent.glob("*.sql"))[1:]
    assert [a.name for a in migracoes._arquivos(migracoes.PASTA).values()] == [
        "0001_schema.sql"
    ]


def test_migracoes_registram_o_checksum_e_reabrir_nao_reaplica(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    registradas = arm.tx.execute(
        "SELECT versao, checksum FROM schema_migracao"
    ).fetchall()
    arm.fechar()
    assert registradas == [
        (
            versao,
            migracoes.checksum(PASTA_MIGRACOES / "transacional" / f"{versao}.sql"),
        )
        for versao in (
            "0001_fundacao",
            "0002_migracao_beta",
            "0003_execucao_duravel",
            "0004_prospecting_run",
            "0005_grafo_de_pistas",
            "0006_lotes",
            "0007_evidencias",
            "0008_orcamento_compartilhado",
            "0009_disjuntor_por_fonte",
            "0010_posse_do_orquestrador",
            "0011_gatilhos_do_orcamento",
            "0012_oportunidades",
            "0013_qualificacao",
            "0014_listas",
            "0015_ranking",
            "0016_exportacoes",
            "0017_chave_de_marca",
            "0018_confirmacao_de_site",
            "0019_preparacao_por_empresa",
            "0020_exclusao_de_contato",
            "0021_icp_historico",
            "0022_escala_e_criterios_do_fit",
        )
    ]
    de_novo = ArmazenamentoSqlite.abrir(tmp_path / "d")
    try:
        assert (
            de_novo.tx.execute("SELECT count(*) FROM schema_migracao").fetchone()[0]
            == 22
        )
    finally:
        de_novo.fechar()


def _pasta_com(tmp_path, **arquivos):
    pasta = tmp_path / "migs"
    pasta.mkdir()
    for nome, sql in arquivos.items():
        (pasta / f"{nome}.sql").write_text(sql, encoding="utf-8")
    return pasta


def test_migracao_editada_depois_de_aplicada_aborta_antes_de_aplicar_outra(tmp_path):
    pasta = _pasta_com(
        tmp_path, **{"0001_a": "CREATE TABLE a (workspace_id TEXT NOT NULL);\n"}
    )
    conexao = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    assert aplicar_migracoes(conexao, pasta) == ["0001_a"]
    (pasta / "0001_a.sql").write_text(
        "CREATE TABLE a (workspace_id TEXT NOT NULL, x TEXT);\n", encoding="utf-8"
    )
    (pasta / "0002_b.sql").write_text(
        "CREATE TABLE b (workspace_id TEXT NOT NULL);\n", encoding="utf-8"
    )
    with pytest.raises(migracoes.MigracaoAlterada):
        aplicar_migracoes(conexao, pasta)
    assert _tabelas_do_arquivo(conexao) == ["a", "schema_migracao"]


def test_migracao_aplicada_e_removida_aborta(tmp_path):
    pasta = _pasta_com(
        tmp_path,
        **{
            "0001_a": "CREATE TABLE a (workspace_id TEXT NOT NULL);\n",
            "0002_b": "CREATE TABLE b (workspace_id TEXT NOT NULL);\n",
        },
    )
    conexao = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    aplicar_migracoes(conexao, pasta)
    (pasta / "0001_a.sql").unlink()
    with pytest.raises(migracoes.MigracaoAlterada):
        aplicar_migracoes(conexao, pasta)


def test_migracao_com_erro_desfaz_tudo_e_nao_registra_versao(tmp_path):
    pasta = _pasta_com(
        tmp_path,
        **{
            "0001_a": "CREATE TABLE a (workspace_id TEXT NOT NULL);\nCREATE TABLE a (workspace_id TEXT);\n"
        },
    )
    conexao = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    with pytest.raises(ErroPersistencia) as erro:
        aplicar_migracoes(conexao, pasta)
    assert "0001_a" in str(erro.value)
    assert not conexao.in_transaction
    assert _tabelas_do_arquivo(conexao) == ["schema_migracao"]
    assert conexao.execute("SELECT count(*) FROM schema_migracao").fetchone()[0] == 0


def test_migracao_aplica_so_as_pendentes_em_ordem(tmp_path):
    pasta = _pasta_com(
        tmp_path, **{"0001_a": "CREATE TABLE a (workspace_id TEXT NOT NULL);\n"}
    )
    conexao = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    assert aplicar_migracoes(conexao, pasta) == ["0001_a"]
    (pasta / "0003_c.sql").write_text(
        "CREATE TABLE c (workspace_id TEXT NOT NULL);\n", encoding="utf-8"
    )
    (pasta / "0002_b.sql").write_text(
        "CREATE TABLE b (workspace_id TEXT NOT NULL);\n", encoding="utf-8"
    )
    assert aplicar_migracoes(conexao, pasta) == ["0002_b", "0003_c"]
    assert aplicar_migracoes(conexao, pasta) == []


def test_pasta_de_migracoes_inexistente_ou_vazia_falha(tmp_path):
    conexao = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    with pytest.raises(ErroPersistencia):
        aplicar_migracoes(conexao, tmp_path / "nao-existe")
    vazia = tmp_path / "vazia"
    vazia.mkdir()
    with pytest.raises(ErroPersistencia):
        aplicar_migracoes(conexao, vazia)
    assert _tabelas_do_arquivo(conexao) == []


def test_banco_de_versao_futura_nao_e_aberto_nem_alterado(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    arm.tx.execute(
        "INSERT INTO schema_migracao (versao, checksum, aplicada_em) VALUES ('9999_futura', 'x', 'agora')"
    )
    arm.fechar()
    with pytest.raises(migracoes.MigracaoAlterada):
        ArmazenamentoSqlite.abrir(tmp_path / "d")


def test_abrir_recusa_caminho_que_nao_e_pasta(tmp_path):
    arquivo = tmp_path / "arquivo"
    arquivo.write_text("x", encoding="utf-8")
    antes = arquivo.read_bytes()
    with pytest.raises(ErroPersistencia):
        ArmazenamentoSqlite.abrir(arquivo)
    assert arquivo.read_bytes() == antes


def test_uso_apos_fechar_e_recusado_com_motivo(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    arm.fechar()
    arm.fechar()  # idempotente
    with pytest.raises(ErroPersistencia) as erro:
        arm.empresas.obter_company(WS_A, "c-1")
    assert "fechado" in str(erro.value)


def test_script_sem_ponto_e_virgula_final_e_comentario_solto_sao_aplicados(tmp_path):
    pasta = _pasta_com(
        tmp_path, **{"0001_a": "CREATE TABLE a (workspace_id TEXT NOT NULL)"}
    )
    conexao = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    assert aplicar_migracoes(conexao, pasta) == ["0001_a"]
    (pasta / "0002_b.sql").write_text(
        "CREATE TABLE b (workspace_id TEXT NOT NULL);\n-- fim\n", encoding="utf-8"
    )
    assert aplicar_migracoes(conexao, pasta) == ["0002_b"]
    assert _tabelas_do_arquivo(conexao) == ["a", "b", "schema_migracao"]


def test_nome_de_migracao_fora_do_padrao_e_recusado(tmp_path):
    pasta = _pasta_com(
        tmp_path, **{"1_a": "CREATE TABLE a (workspace_id TEXT NOT NULL);\n"}
    )
    conexao = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    with pytest.raises(ErroPersistencia):
        aplicar_migracoes(conexao, pasta)


def test_arquivos_novos_so_o_dono_le_e_os_existentes_nao_mudam_de_modo(tmp_path):
    if os.name == "nt":
        pytest.skip("modo POSIX")
    arm = ArmazenamentoSqlite.abrir(tmp_path / "novo")
    try:
        for caminho in (arm.caminho_transacional, arm.caminho_snapshots):
            assert stat.S_IMODE(caminho.stat().st_mode) == 0o600
    finally:
        arm.fechar()
    pasta = tmp_path / "antigo"
    pasta.mkdir()
    existente = pasta / banco.ARQUIVO_TRANSACIONAL
    existente.touch()
    existente.chmod(0o640)
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        assert stat.S_IMODE(existente.stat().st_mode) == 0o640
    finally:
        arm.fechar()


@pytest.mark.parametrize(
    "arquivo", [banco.ARQUIVO_TRANSACIONAL, banco.ARQUIVO_SNAPSHOTS]
)
def test_arquivo_que_nao_abre_vira_erro_do_sift_sem_caminho(tmp_path, arquivo):
    pasta = tmp_path / "d"
    (pasta / arquivo).mkdir(parents=True)
    with pytest.raises(ErroPersistencia) as erro:
        ArmazenamentoSqlite.abrir(pasta)
    assert str(tmp_path) not in str(erro.value)


def test_arquivo_que_nao_e_sqlite_e_recusado_sem_ser_alterado(tmp_path):
    pasta = tmp_path / "d"
    pasta.mkdir()
    lixo = pasta / banco.ARQUIVO_TRANSACIONAL
    lixo.write_bytes(b"isto nao e um banco sqlite" * 10)
    antes = lixo.read_bytes()
    with pytest.raises(ErroPersistencia):
        ArmazenamentoSqlite.abrir(pasta)
    assert lixo.read_bytes() == antes


def test_sem_wal_o_banco_nao_e_aceito():
    with pytest.raises(ErroPersistencia) as erro:
        banco.abrir_conexao(Path(":memory:"), 100)
    assert "WAL" in str(erro.value)


def test_snap_e_otimizar_depois_de_fechar_sao_recusados(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    arm.fechar()
    with pytest.raises(ErroPersistencia):
        _ = arm.snap
    with pytest.raises(ErroPersistencia):
        arm.otimizar()


def test_armazenamento_como_gerenciador_de_contexto_fecha_ao_sair(tmp_path):
    with ArmazenamentoSqlite.abrir(tmp_path / "d") as arm:
        assert arm.tx.execute("SELECT 1").fetchone() == (1,)
    with pytest.raises(ErroPersistencia):
        _ = arm.tx


@pytest.mark.parametrize(
    ("erro", "classe"),
    [
        (sqlite3.IntegrityError("registro_imutavel"), RegistroImutavel),
        (
            sqlite3.IntegrityError("FOREIGN KEY constraint failed"),
            ReferenciaInexistente,
        ),
        (sqlite3.IntegrityError("alvo_inexistente"), ReferenciaInexistente),
        (sqlite3.IntegrityError("CHECK constraint failed: nome"), ErroPersistencia),
        (sqlite3.OperationalError("database is locked"), BancoOcupado),
        (sqlite3.OperationalError("database table is busy"), BancoOcupado),
        (sqlite3.OperationalError("disk I/O error"), ErroPersistencia),
        (sqlite3.DatabaseError("file is not a database"), ErroPersistencia),
    ],
)
def test_traducao_de_erros_do_sqlite_usa_mensagem_fixa(erro, classe):
    traduzido = traduzir_erro(erro)
    assert type(traduzido) is classe
    assert str(erro) not in str(traduzido)


def test_conteudo_que_nao_e_zlib_e_recusado_como_falha_de_integridade(servicos):
    snap = servicos.armazenamento.snap
    snap.execute(
        "INSERT INTO conteudo (workspace_id, sha256, tamanho, dados, criado_em) VALUES (?, ?, 5, ?, 'agora')",
        (WS_A, "a" * 64, b"nao-zlib"),
    )
    with pytest.raises(ErroPersistencia) as erro:
        servicos.armazenamento.observacoes.ler_conteudo(WS_A, "a" * 64)
    assert "integridade" in str(erro.value)
    assert zlib.compress(b"x")  # o módulo zlib segue disponível para as demais provas


def test_primeira_abertura_simultanea_nao_reaplica_a_migracao_que_outra_conexao_ja_fez(
    tmp_path, monkeypatch
):
    pasta = _pasta_com(
        tmp_path, **{"0001_a": "CREATE TABLE a (workspace_id TEXT NOT NULL);\n"}
    )
    lenta = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    rapida = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    real = banco._preparar_controle

    def lista_velha_e_outra_conexao_aplica_antes_da_trava(conexao, arquivos):
        feitas = real(conexao, arquivos)
        if conexao is lenta:
            assert aplicar_migracoes(rapida, pasta) == ["0001_a"]
        return feitas

    monkeypatch.setattr(
        banco, "_preparar_controle", lista_velha_e_outra_conexao_aplica_antes_da_trava
    )
    assert aplicar_migracoes(lenta, pasta) == []
    assert _tabelas_do_arquivo(lenta) == ["a", "schema_migracao"]
    assert lenta.execute("SELECT count(*) FROM schema_migracao").fetchone()[0] == 1


def test_primeira_abertura_simultanea_com_checksum_divergente_aborta_sem_aplicar_a_seguinte(
    tmp_path, monkeypatch
):
    """L-041: sob a trava, a versão que outra conexão aplicou tem de ter o mesmo checksum."""
    (tmp_path / "lenta").mkdir()
    (tmp_path / "rapida").mkdir()
    da_lenta = _pasta_com(
        tmp_path / "lenta",
        **{
            "0001_base": "CREATE TABLE a (workspace_id TEXT NOT NULL);\n",
            "0002_seguinte": "CREATE TABLE b (workspace_id TEXT NOT NULL);\n",
        },
    )
    da_rapida = _pasta_com(
        tmp_path / "rapida",
        **{"0001_base": "CREATE TABLE a (workspace_id TEXT NOT NULL, x TEXT);\n"},
    )
    lenta = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    rapida = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    real = banco._preparar_controle

    def outra_instalacao_aplica_a_base_antes_da_trava(conexao, arquivos):
        feitas = real(conexao, arquivos)
        if conexao is lenta:
            assert aplicar_migracoes(rapida, da_rapida) == ["0001_base"]
        return feitas

    monkeypatch.setattr(
        banco, "_preparar_controle", outra_instalacao_aplica_a_base_antes_da_trava
    )
    with pytest.raises(ErroPersistencia):
        aplicar_migracoes(lenta, da_lenta)
    assert not lenta.in_transaction
    assert _tabelas_do_arquivo(lenta) == ["a", "schema_migracao"]
    assert lenta.execute("SELECT versao FROM schema_migracao").fetchall() == [
        ("0001_base",)
    ]
    assert lenta.execute("PRAGMA table_info(a)").fetchall()[-1][1] == "x"
