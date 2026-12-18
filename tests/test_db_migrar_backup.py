"""`sift db migrar`: política forward-only com backup (pg_dump) antes de migrar (EF.15)."""

import os
import shutil
import stat
from pathlib import Path

import pytest

pytest.importorskip("psycopg", reason="instale o extra [db]")

from raio_x import cli
from raio_x.db import migracoes

pytestmark = [pytest.mark.db, pytest.mark.integracao]

NOVA = "CREATE TABLE tabela_nova (id int);"


def _bin_pg_dump() -> str:
    achado = shutil.which("pg_dump")
    if achado:
        return str(Path(achado).parent)
    pgserver = pytest.importorskip("pgserver")
    return str(Path(pgserver.__file__).parent / "pginstall" / "bin")


@pytest.fixture
def pasta_migracoes(tmp_path, monkeypatch):
    destino = tmp_path / "migrations"
    shutil.copytree(migracoes.PASTA, destino)
    monkeypatch.setattr(migracoes, "PASTA", destino)
    return destino


@pytest.fixture
def com_pg_dump(monkeypatch):
    monkeypatch.setenv("PATH", f"{_bin_pg_dump()}{os.pathsep}{os.environ['PATH']}")


def _tabela_nova_existe(conn) -> bool:
    return conn.execute("SELECT to_regclass('tabela_nova')").fetchone()[0] is not None


def _preparar_banco_existente(conn, db_url, monkeypatch, pasta_migracoes):
    monkeypatch.setenv("DATABASE_URL", db_url)
    assert cli.main(["db", "migrar"]) == 0  # aplica 0001 em banco novo
    (pasta_migracoes / "0002_nova.sql").write_text(NOVA, encoding="utf-8")


def test_banco_novo_migra_sem_backup(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes, com_pg_dump
):
    monkeypatch.setenv("DATABASE_URL", db_url)
    destino = tmp_path / "backups"

    assert cli.main(["db", "migrar", "--backup-dir", str(destino)]) == 0

    assert not destino.exists()


def test_banco_existente_com_pendente_gera_dump_antes_de_migrar(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes, com_pg_dump, capsys
):
    _preparar_banco_existente(conn, db_url, monkeypatch, pasta_migracoes)
    destino = tmp_path / "backups"
    capsys.readouterr()

    assert cli.main(["db", "migrar", "--backup-dir", str(destino)]) == 0

    dumps = list(destino.glob("sift-db-*.dump"))
    assert len(dumps) == 1
    assert dumps[0].read_bytes()[:5] == b"PGDMP"  # formato custom do pg_dump
    assert stat.S_IMODE(dumps[0].stat().st_mode) == 0o600
    assert str(dumps[0]) in capsys.readouterr().out
    assert _tabela_nova_existe(conn)


def test_o_dump_e_anterior_a_migracao_e_nao_contem_a_tabela_nova(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes, com_pg_dump
):
    import subprocess

    _preparar_banco_existente(conn, db_url, monkeypatch, pasta_migracoes)
    destino = tmp_path / "backups"
    cli.main(["db", "migrar", "--backup-dir", str(destino)])
    dump = next(destino.glob("sift-db-*.dump"))

    listagem = subprocess.run(  # noqa: S603 — binário do pgserver/PATH e argumentos fixos.
        [str(Path(_bin_pg_dump()) / "pg_restore"), "--list", str(dump)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "schema_migracao" in listagem
    assert "tabela_nova" not in listagem


def test_sem_nada_pendente_nao_gera_dump(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes, com_pg_dump
):
    monkeypatch.setenv("DATABASE_URL", db_url)
    cli.main(["db", "migrar"])
    destino = tmp_path / "backups"

    assert cli.main(["db", "migrar", "--backup-dir", str(destino)]) == 0

    assert not destino.exists()


def test_sem_pg_dump_a_migracao_e_recusada_e_nada_e_aplicado(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes, capsys
):
    _preparar_banco_existente(conn, db_url, monkeypatch, pasta_migracoes)
    monkeypatch.setenv("PATH", str(tmp_path / "vazio"))
    capsys.readouterr()

    assert cli.main(["db", "migrar", "--backup-dir", str(tmp_path / "b")]) == 2

    erro = capsys.readouterr().err
    assert "pg_dump" in erro and "--sem-backup" in erro
    assert not _tabela_nova_existe(conn)


def test_sem_backup_explicito_migra_mesmo_sem_pg_dump(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes
):
    _preparar_banco_existente(conn, db_url, monkeypatch, pasta_migracoes)
    monkeypatch.setenv("PATH", str(tmp_path / "vazio"))

    assert cli.main(["db", "migrar", "--sem-backup"]) == 0

    assert _tabela_nova_existe(conn)


def test_pg_dump_que_falha_impede_a_migracao_e_nao_deixa_dump_parcial(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes, capsys
):
    _preparar_banco_existente(conn, db_url, monkeypatch, pasta_migracoes)
    falso = tmp_path / "bin"
    falso.mkdir()
    script = falso / "pg_dump"
    script.write_text(
        "#!/bin/sh\n"
        'while [ $# -gt 0 ]; do [ "$1" = "--file" ] && echo parcial > "$2"; shift; done\n'
        "echo 'falha simulada' >&2\nexit 1\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{falso}{os.pathsep}{os.environ['PATH']}")
    destino = tmp_path / "b"
    capsys.readouterr()

    assert cli.main(["db", "migrar", "--backup-dir", str(destino)]) == 1

    assert "falha simulada" in capsys.readouterr().err
    assert list(destino.glob("*")) == []
    assert not _tabela_nova_existe(conn)


def test_migracao_editada_falha_antes_de_qualquer_backup(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes, com_pg_dump, capsys
):
    _preparar_banco_existente(conn, db_url, monkeypatch, pasta_migracoes)
    original = pasta_migracoes / "0001_schema.sql"
    original.write_text(
        original.read_text(encoding="utf-8") + "\n-- editada\n", encoding="utf-8"
    )
    destino = tmp_path / "backups"
    capsys.readouterr()

    assert cli.main(["db", "migrar", "--backup-dir", str(destino)]) == 1

    assert "0001_schema" in capsys.readouterr().err
    assert not destino.exists()
    assert not _tabela_nova_existe(conn)


def test_senha_da_url_nao_vai_para_a_linha_de_comando_do_pg_dump(monkeypatch, tmp_path):
    capturado = {}

    def falso_run(cmd, **kwargs):
        capturado.update(cmd=cmd, env=kwargs["env"])
        Path(cmd[cmd.index("--file") + 1]).write_bytes(b"PGDMP")

        class R:
            returncode = 0
            stderr = ""

        return R()

    monkeypatch.setattr(migracoes.subprocess, "run", falso_run)
    monkeypatch.setattr(migracoes.shutil, "which", lambda _n: "/usr/bin/pg_dump")

    migracoes.fazer_dump(
        "postgresql://usuario:segredo-de-teste@127.0.0.1:5432/sift", tmp_path
    )

    assert "segredo-de-teste" not in " ".join(capturado["cmd"])
    assert capturado["env"]["PGPASSWORD"] == "segredo-de-teste"
    assert capturado["env"]["PGHOST"] == "127.0.0.1"
    assert capturado["env"]["PGDATABASE"] == "sift"


def test_cli_adota_checksum_legado_sem_pendentes_ou_dump(
    conn, db_url, monkeypatch, tmp_path, pasta_migracoes, capsys
):
    monkeypatch.setenv("DATABASE_URL", db_url)
    assert cli.main(["db", "migrar"]) == 0
    conn.execute("ALTER TABLE schema_migracao DROP COLUMN checksum")
    destino = tmp_path / "backups"
    args = ["db", "migrar", "--backup-dir", str(destino)]
    assert cli.main(args) == 0
    original = pasta_migracoes / "0001_schema.sql"
    original.write_bytes(original.read_bytes() + b"\n-- editada\n")
    assert cli.main(args) == 1
    assert "foi editada depois de aplicada" in capsys.readouterr().err
    assert not destino.exists()
