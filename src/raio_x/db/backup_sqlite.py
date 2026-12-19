"""Backup e verificação dos bancos SQLite do Beta dentro do backup de `saida/` (#103).

Local (decisão desta parte, registrada em `docs/engenharia/persistencia.md`): os dois arquivos
ficam em `<saida>/banco/`, `sift.sqlite3` (transacional) e `snapshots.sqlite3` (conteúdo dos
Snapshots). Assim `sift backup <saida>` e `sift restaurar` os cobrem sem opção nova.

O arquivo de um SQLite aberto em WAL nunca é copiado como arquivo comum: parte dos dados
confirmados pode estar só no `-wal`. O backup usa a API de backup online (`Connection.backup`)
numa cópia temporária, confere a cópia e só então a entrega ao tar. O manifesto do backup
(`bancos`) guarda, por banco, o `integrity_check`, a contagem de cada tabela e um checksum de
todas as linhas; a restauração refaz as três conferências na cópia extraída antes de aceitar.

Este módulo não importa `raio_x.db.sqlite` (nem o pacote `raio_x.db`): `raio_x.db` o importa.
"""

import hashlib
import re
import shutil
import sqlite3
import tempfile
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import quote

from raio_x.erros import ErroBackup

PASTA_BANCO = "banco"
# Os mesmos nomes de `raio_x.db.sqlite` (`ARQUIVO_TRANSACIONAL`, `ARQUIVO_SNAPSHOTS`); um teste confere.
TRANSACIONAL = "sift.sqlite3"
SNAPSHOTS = "snapshots.sqlite3"
ARQUIVOS_BANCO = (TRANSACIONAL, SNAPSHOTS)
_SUFIXOS_AUXILIARES = ("-wal", "-shm", "-journal")
_MAGIA_SQLITE = b"SQLite format 3\x00"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_BUSY_MS = 5000


def relativo(nome: str) -> str:
    """Caminho do banco dentro de `saida/`, no formato do manifesto (POSIX)."""
    return f"{PASTA_BANCO}/{nome}"


RELATIVOS = tuple(relativo(n) for n in ARQUIVOS_BANCO)


def _auxiliares() -> frozenset[str]:
    return frozenset(f"{n}{s}" for n in ARQUIVOS_BANCO for s in _SUFIXOS_AUXILIARES)


def tem_magia_sqlite(caminho: Path) -> bool:
    """Os 16 primeiros bytes de um arquivo SQLite. Nunca use em um dos dois bancos abertos."""
    with caminho.open("rb") as f:
        return f.read(len(_MAGIA_SQLITE)) == _MAGIA_SQLITE


def e_arquivo_de_banco_ou_auxiliar(rel: str) -> bool:
    """Um dos dois bancos ou o `-wal`/`-shm`/`-journal` dele: o inventário nunca o copia."""
    pasta, _, nome = rel.rpartition("/")
    return pasta == PASTA_BANCO and (nome in ARQUIVOS_BANCO or nome in _auxiliares())


def conferir_arquivo_comum(saida: Path, rel: str) -> None:
    """Recusa um arquivo SQLite que não é um dos dois bancos conhecidos (seria cópia de bytes)."""
    if tem_magia_sqlite(saida / rel):
        raise ErroBackup(
            f"{rel}: banco SQLite fora do local previsto ({PASTA_BANCO}/{TRANSACIONAL} e "
            f"{PASTA_BANCO}/{SNAPSHOTS}). Um SQLite aberto não pode ser copiado como arquivo "
            "comum: mova-o para lá ou retire-o de saida/ antes do backup."
        )


def localizar(saida: Path) -> list[str]:
    """Bancos presentes em `<saida>/banco/`: os dois ou nenhum; um só é backup incompleto."""
    pasta = saida / PASTA_BANCO
    if not pasta.is_dir():
        return []
    presentes = [
        r for r in RELATIVOS if (saida / r).exists() or (saida / r).is_symlink()
    ]
    for rel in presentes:
        if not (saida / rel).is_file() or (saida / rel).is_symlink():
            raise ErroBackup(f"{rel} não é um arquivo regular.")
    if not presentes:
        sobras = [n for n in sorted(_auxiliares()) if (pasta / n).exists()]
        if sobras:
            raise ErroBackup(
                f"{PASTA_BANCO}/{sobras[0]} existe sem o arquivo principal do banco."
            )
        return []
    faltam = [r for r in RELATIVOS if r not in presentes]
    if faltam:
        raise ErroBackup(
            f"Banco incompleto: falta {faltam[0]}. O backup inclui os dois bancos ou nenhum."
        )
    return presentes


def _uri(caminho: Path, parametros: str) -> str:
    return f"file:{quote(str(caminho.absolute()))}?{parametros}"


def _copiar_online(origem: Path, destino: Path) -> None:
    """API de backup online do SQLite, em uma só passada (leitura consistente em WAL)."""
    fonte = sqlite3.connect(_uri(origem, "mode=ro"), uri=True, timeout=_BUSY_MS / 1000)
    try:
        copia = sqlite3.connect(destino)
        try:
            fonte.backup(copia, pages=-1)
            # Um arquivo só, sem -wal: a cópia é entregue ao tar como está.
            copia.execute("PRAGMA journal_mode = DELETE").fetchone()
        finally:
            copia.close()
    finally:
        fonte.close()


def _linhas_de(con: sqlite3.Connection, tabela: str) -> Any:
    nome = '"' + tabela.replace('"', '""') + '"'
    try:
        return con.execute(f"SELECT * FROM {nome} ORDER BY rowid")  # noqa: S608 — nome vindo do sqlite_master, entre aspas.
    except sqlite3.OperationalError:  # WITHOUT ROWID
        colunas = len(con.execute(f"PRAGMA table_info({nome})").fetchall())  # noqa: S608
        ordem = ", ".join(str(i + 1) for i in range(colunas))
        return con.execute(f"SELECT * FROM {nome} ORDER BY {ordem}")  # noqa: S608


def conferir_banco(caminho: Path) -> dict[str, Any]:
    """`integrity_check`, contagem por tabela e checksum de todas as linhas (como no spike da #10).

    Abre o arquivo só para leitura e sem criar `-wal` nem `-shm` (`immutable`). Um arquivo que o
    SQLite não consegue ler vira `ErroBackup`.
    """
    try:
        con = sqlite3.connect(_uri(caminho, "mode=ro&immutable=1"), uri=True)
    except sqlite3.Error as exc:
        raise ErroBackup(
            f"{caminho.name}: banco ilegível ({type(exc).__name__})."
        ) from exc
    try:
        integridade = [str(r[0]) for r in con.execute("PRAGMA integrity_check")]
        orfas = con.execute("PRAGMA foreign_key_check").fetchall()
        tabelas = [
            r[0]
            for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name"
            )
        ]
        contagens: dict[str, int] = {}
        resumo = hashlib.sha256()
        for tabela in tabelas:
            n = 0
            resumo.update(f"T:{tabela}\n".encode())
            for linha in _linhas_de(con, tabela):
                resumo.update(repr(linha).encode("utf-8", "surrogatepass"))
                n += 1
            contagens[tabela] = n
    except sqlite3.Error as exc:
        raise ErroBackup(
            f"{caminho.name}: banco ilegível ({type(exc).__name__})."
        ) from exc
    finally:
        con.close()
    if integridade != ["ok"]:
        raise ErroBackup(f"{caminho.name}: integrity_check reprovou o banco.")
    if orfas:
        raise ErroBackup(
            f"{caminho.name}: foreign_key_check encontrou referências órfãs."
        )
    return {
        "integrity_check": "ok",
        "contagens": contagens,
        "checksum": resumo.hexdigest(),
    }


def conferir_referencias(transacional: Path, snapshots: Path) -> None:
    """Todo Snapshot referenciado tem conteúdo, e o conteúdo bate com o SHA-256 e o tamanho."""
    try:
        con = sqlite3.connect(_uri(transacional, "mode=ro&immutable=1"), uri=True)
    except sqlite3.Error as exc:
        raise ErroBackup(
            f"{transacional.name}: banco ilegível ({type(exc).__name__})."
        ) from exc
    try:
        con.execute("ATTACH DATABASE ? AS s", (_uri(snapshots, "mode=ro&immutable=1"),))
        sem_conteudo = con.execute(
            "SELECT count(*) FROM main.snapshot r WHERE NOT EXISTS ("
            "SELECT 1 FROM s.conteudo c WHERE c.workspace_id = r.workspace_id "
            "AND c.sha256 = r.sha256 AND c.tamanho = r.tamanho)"
        ).fetchone()[0]
        if sem_conteudo:
            raise ErroBackup(
                f"{sem_conteudo} Snapshot(s) sem conteúdo no banco de snapshots: backup incompleto."
            )
        for sha, tamanho, dados in con.execute(
            "SELECT sha256, tamanho, dados FROM s.conteudo"
        ):
            conteudo = zlib.decompress(dados)
            if len(conteudo) != tamanho or hashlib.sha256(conteudo).hexdigest() != sha:
                raise ErroBackup(
                    "Conteúdo de Snapshot não confere com o SHA-256 ou o tamanho gravados."
                )
    except (sqlite3.Error, zlib.error) as exc:
        raise ErroBackup(
            f"Bancos de snapshots ilegíveis ({type(exc).__name__})."
        ) from exc
    finally:
        con.close()


def preparar_copias(saida: Path, onde: Path) -> dict[str, Path]:
    """Copia online cada banco para `onde` e confere a cópia. Devolve `{relativo: cópia}`.

    O transacional vai primeiro: o conteúdo de um Snapshot é gravado antes da referência, então
    uma cópia do snapshots feita depois tem todo conteúdo que o transacional copiado referencia.
    """
    copias: dict[str, Path] = {}
    for rel in localizar(saida):
        copia = onde / Path(rel).name
        try:
            _copiar_online(saida / rel, copia)
        except sqlite3.Error as exc:
            raise ErroBackup(
                f"{rel}: a cópia online do banco falhou ({type(exc).__name__}); nada foi gravado."
            ) from exc
        copia.chmod(0o600)
        copias[rel] = copia
    return copias


def resumir_copias(copias: dict[str, Path]) -> dict[str, Any]:
    """Confere cada cópia e as referências entre elas; devolve a seção `bancos` do manifesto."""
    bancos = {rel: conferir_banco(c) for rel, c in copias.items()}
    if copias:
        conferir_referencias(
            copias[relativo(TRANSACIONAL)], copias[relativo(SNAPSHOTS)]
        )
    return bancos


def pasta_temporaria(perto_de: Path) -> Path:
    return Path(tempfile.mkdtemp(prefix=".sift-backup-banco-", dir=perto_de))


def descartar(pasta: Path | None) -> None:
    if pasta is not None:
        shutil.rmtree(pasta, ignore_errors=True)


# ------------------------------------------------------------------ restauração
def _entrada_valida(entrada: Any) -> bool:
    if not isinstance(entrada, dict) or set(entrada) != {
        "integrity_check",
        "contagens",
        "checksum",
    }:
        return False
    contagens = entrada["contagens"]
    return (
        entrada["integrity_check"] == "ok"
        and isinstance(entrada["checksum"], str)
        and bool(_SHA256.fullmatch(entrada["checksum"]))
        and isinstance(contagens, dict)
        and all(
            isinstance(k, str) and type(v) is int and v >= 0
            for k, v in contagens.items()
        )
    )


def _sem_banco_escondido(bancos: Any, extraidos: dict[str, Any], preparo: Path) -> None:
    """Um SQLite que não consta de `bancos` não passa só por ter hash no manifesto."""
    for rel in sorted(extraidos):
        if rel not in RELATIVOS and tem_magia_sqlite(preparo / rel):
            raise ErroBackup(
                f"{rel}: banco SQLite no backup sem verificação. Backup recusado."
            )
    if bancos is None and any(rel in extraidos for rel in RELATIVOS):
        raise ErroBackup("O backup traz um banco sem a seção `bancos` no manifesto.")


def _conferir_um(rel: str, entrada: Any, preparo: Path) -> None:
    if not _entrada_valida(entrada):
        raise ErroBackup(f"{rel}: entrada de `bancos` inválida no manifesto.")
    obtido = conferir_banco(preparo / rel)
    for campo, nome in (
        ("contagens", "contagens por tabela"),
        ("checksum", "checksum"),
    ):
        if obtido[campo] != entrada[campo]:
            raise ErroBackup(
                f"{rel}: {nome} diferem do manifesto (banco adulterado ou corrompido)."
            )


def conferir_bancos(
    manifesto: dict[str, Any], extraidos: dict[str, Any], preparo: Path
) -> None:
    """Confere os bancos extraídos em `preparo` contra a seção `bancos` do manifesto.

    Roda sobre os mesmos bytes que acabaram de bater com o SHA-256 do manifesto (pasta de preparo
    privada), antes de qualquer troca do destino.
    """
    bancos = manifesto.get("bancos")
    _sem_banco_escondido(bancos, extraidos, preparo)
    if bancos is None:
        return
    if not isinstance(bancos, dict) or set(bancos) != set(RELATIVOS):
        raise ErroBackup(
            "A seção `bancos` do manifesto precisa listar o banco transacional e o de snapshots."
        )
    for rel in RELATIVOS:
        if rel not in extraidos:
            raise ErroBackup(f"Banco do manifesto ausente no backup: {rel}")
        _conferir_um(rel, bancos[rel], preparo)
    conferir_referencias(
        preparo / relativo(TRANSACIONAL), preparo / relativo(SNAPSHOTS)
    )
