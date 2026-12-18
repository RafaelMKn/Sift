"""migracoes.py — Aplica, em ordem, os arquivos SQL de `raio_x/db/migrations/` ainda não aplicados.

Política (EF.15, docs/engenharia/persistencia.md): só para frente. Migração aplicada é
imutável: o SHA-256 do arquivo fica em `schema_migracao.checksum` e qualquer diferença
posterior aborta antes de aplicar o que for. Correção de esquema vira migração nova; não há
`down`. O comando `db migrar` faz `pg_dump` (`fazer_dump`) antes de aplicar qualquer migração
num banco que já tinha sido migrado; o retorno é a restauração (runbooks/restore.md).
"""

import hashlib
import os
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from raio_x.erros import ErroSift

PASTA = Path(__file__).parent / "migrations"


class MigracaoAlterada(ErroSift):
    """Migração já aplicada foi editada; crie uma migração nova em vez de editá-la."""


class BackupIndisponivel(ErroSift):
    """`pg_dump` não existe no PATH, então não há como fazer o backup exigido."""


class BackupFalhou(ErroSift):
    """`pg_dump` rodou e falhou; nenhum arquivo parcial foi deixado."""


def checksum(arquivo: Path) -> str:
    """SHA-256 do SQL, com fim de linha normalizado (checkout no Windows usa CRLF)."""
    conteudo = arquivo.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(conteudo).hexdigest()


def banco_inicializado(conn) -> bool:
    """True se o banco já passou por `migrar` (tabela de controle presente)."""
    return (
        conn.execute("SELECT to_regclass('schema_migracao')").fetchone()[0] is not None
    )


def _garantir_tabela(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migracao ("
        "versao text PRIMARY KEY, aplicada_em timestamptz NOT NULL DEFAULT now())"
    )
    # Bancos anteriores ao EF.15 não têm a coluna.
    conn.execute("ALTER TABLE schema_migracao ADD COLUMN IF NOT EXISTS checksum text")


def _verificar_aplicadas(conn, arquivos: dict[str, Path], adotar: bool) -> set[str]:
    """Confere o checksum de cada migração aplicada; devolve as versões aplicadas.

    Linha legada (checksum NULL) é adotada com o checksum atual do arquivo, uma única vez:
    não há como saber se foi editada antes do EF.15.
    """
    aplicadas = set()
    for versao, registrado in conn.execute(
        "SELECT versao, checksum FROM schema_migracao"
    ).fetchall():
        aplicadas.add(versao)
        arquivo = arquivos.get(versao)
        if arquivo is None:
            raise MigracaoAlterada(
                f"Migração aplicada {versao} não existe mais em {PASTA.name}/."
            )
        atual = checksum(arquivo)
        if registrado is None:
            if adotar:
                conn.execute(
                    "UPDATE schema_migracao SET checksum = %s WHERE versao = %s",
                    (atual, versao),
                )
        elif registrado != atual:
            raise MigracaoAlterada(
                f"Migração {versao} foi editada depois de aplicada "
                f"(registrado {registrado[:12]}…, atual {atual[:12]}…). "
                "Restaure o arquivo original e crie uma migração nova."
            )
    return aplicadas


def _arquivos(pasta: Path) -> dict[str, Path]:
    return {a.stem: a for a in sorted(pasta.glob("*.sql"))}


def pendentes(conn, pasta: Path | None = None) -> list[str]:
    """Versões ainda não aplicadas, sem alterar o banco. Falha se alguma aplicada mudou."""
    arquivos = _arquivos(pasta or PASTA)
    if not banco_inicializado(conn):
        return list(arquivos)
    tem_checksum = conn.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
        "AND table_name = 'schema_migracao' AND column_name = 'checksum'"
    ).fetchone()
    if tem_checksum:
        feitas = _verificar_aplicadas(conn, arquivos, adotar=False)
    else:
        feitas = {r[0] for r in conn.execute("SELECT versao FROM schema_migracao")}
    return [v for v in arquivos if v not in feitas]


def migrar(conn, pasta: Path | None = None) -> list[str]:
    """Aplica as migrações pendentes. Devolve as versões aplicadas nesta chamada."""
    arquivos = _arquivos(pasta or PASTA)
    with conn.transaction():
        _garantir_tabela(conn)
        feitas = _verificar_aplicadas(conn, arquivos, adotar=True)
    aplicadas = []
    for versao, arquivo in arquivos.items():
        if versao in feitas:
            continue
        with conn.transaction():
            conn.execute(arquivo.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO schema_migracao (versao, checksum) VALUES (%s, %s)",
                (versao, checksum(arquivo)),
            )
        aplicadas.append(versao)
    return aplicadas


# ------------------------------------------------------------------ backup antes de migrar
_VARIAVEIS_LIBPQ = {
    "host": "PGHOST",
    "port": "PGPORT",
    "user": "PGUSER",
    "password": "PGPASSWORD",
    "dbname": "PGDATABASE",
    "sslmode": "PGSSLMODE",
    "sslrootcert": "PGSSLROOTCERT",
    "sslcert": "PGSSLCERT",
    "sslkey": "PGSSLKEY",
    "connect_timeout": "PGCONNECT_TIMEOUT",
    "options": "PGOPTIONS",
}


def _ambiente_pg(url: str) -> dict[str, str]:
    """Traduz a URL em variáveis PG*: a senha não pode aparecer na linha de comando."""
    from psycopg.conninfo import conninfo_to_dict

    ambiente = os.environ.copy()
    for chave, valor in conninfo_to_dict(url).items():
        variavel = _VARIAVEIS_LIBPQ.get(chave)
        if variavel is None:
            raise BackupFalhou(
                f"Parâmetro de conexão sem equivalente no pg_dump: {chave}"
            )
        ambiente[variavel] = str(valor)
    return ambiente


def fazer_dump(url: str, pasta: Path | str) -> Path:
    """`pg_dump` do banco inteiro (formato custom, restaurável com `pg_restore`) em `pasta`."""
    pg_dump = shutil.which("pg_dump")
    if pg_dump is None:
        raise BackupIndisponivel("pg_dump não encontrado no PATH.")
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    agora = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    arquivo = pasta / f"sift-db-{agora}.dump"
    try:
        resultado = subprocess.run(  # noqa: S603 — binário resolvido por which, sem shell.
            [pg_dump, "--format=custom", "--file", str(arquivo)],
            env=_ambiente_pg(url),
            capture_output=True,
            text=True,
            check=False,
        )
        if resultado.returncode != 0:
            detalhe = (resultado.stderr or "").strip()[-500:]
            raise BackupFalhou(
                f"pg_dump falhou (código {resultado.returncode}): {detalhe}"
            )
        arquivo.chmod(0o600)
    except BaseException:
        arquivo.unlink(missing_ok=True)
        raise
    return arquivo
