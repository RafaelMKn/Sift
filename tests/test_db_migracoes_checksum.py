"""Checksum das migrações aplicadas (EF.15): editar o SQL depois de aplicado é erro."""

import hashlib
import shutil

import pytest

from raio_x.db import migracoes
from raio_x.db.migracoes import MigracaoAlterada, migrar

pytestmark = [pytest.mark.db, pytest.mark.integracao]


@pytest.fixture
def pasta_copia(tmp_path):
    destino = tmp_path / "migrations"
    shutil.copytree(migracoes.PASTA, destino)
    return destino


def _checksums(conn):
    return dict(conn.execute("SELECT versao, checksum FROM schema_migracao"))


def test_checksum_sha256_da_migracao_fica_na_tabela_de_controle(conn, pasta_copia):
    assert migrar(conn, pasta_copia) == ["0001_schema"]
    esperado = hashlib.sha256(
        (pasta_copia / "0001_schema.sql").read_bytes()
    ).hexdigest()
    assert _checksums(conn) == {"0001_schema": esperado}


def test_migracao_editada_depois_de_aplicada_falha_ao_reaplicar(conn, pasta_copia):
    migrar(conn, pasta_copia)
    arquivo = pasta_copia / "0001_schema.sql"
    arquivo.write_text(
        arquivo.read_text(encoding="utf-8") + "\n-- edição posterior\n",
        encoding="utf-8",
    )

    with pytest.raises(MigracaoAlterada, match="0001_schema"):
        migrar(conn, pasta_copia)


def test_migracao_editada_barra_tambem_as_pendentes(conn, pasta_copia):
    migrar(conn, pasta_copia)
    arquivo = pasta_copia / "0001_schema.sql"
    arquivo.write_text(
        arquivo.read_text(encoding="utf-8") + "\n-- x\n", encoding="utf-8"
    )
    (pasta_copia / "0002_nova.sql").write_text(
        "CREATE TABLE nova_tabela (id int);", encoding="utf-8"
    )

    with pytest.raises(MigracaoAlterada):
        migrar(conn, pasta_copia)
    existe = conn.execute("SELECT to_regclass('nova_tabela')").fetchone()[0]
    assert existe is None


def test_fim_de_linha_do_checkout_nao_conta_como_edicao(conn, pasta_copia):
    migrar(conn, pasta_copia)
    arquivo = pasta_copia / "0001_schema.sql"
    arquivo.write_bytes(arquivo.read_bytes().replace(b"\n", b"\r\n"))

    assert migrar(conn, pasta_copia) == []


def test_tabela_de_controle_legada_sem_checksum_e_adotada_uma_vez(conn, pasta_copia):
    # Banco criado antes do EF.15: a tabela não tinha a coluna `checksum`.
    conn.execute(
        "CREATE TABLE schema_migracao (versao text PRIMARY KEY, "
        "aplicada_em timestamptz NOT NULL DEFAULT now())"
    )
    conn.execute(pasta_copia.joinpath("0001_schema.sql").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO schema_migracao (versao) VALUES ('0001_schema')")

    assert migrar(conn, pasta_copia) == []
    assert _checksums(conn)["0001_schema"] is not None

    arquivo = pasta_copia / "0001_schema.sql"
    arquivo.write_text(
        arquivo.read_text(encoding="utf-8") + "\n-- y\n", encoding="utf-8"
    )
    with pytest.raises(MigracaoAlterada):
        migrar(conn, pasta_copia)


def test_pendentes_lista_sem_aplicar(conn, pasta_copia):
    assert migracoes.pendentes(conn, pasta_copia) == ["0001_schema"]
    assert conn.execute("SELECT to_regclass('schema_migracao')").fetchone()[0] is None
    migrar(conn, pasta_copia)
    assert migracoes.pendentes(conn, pasta_copia) == []
