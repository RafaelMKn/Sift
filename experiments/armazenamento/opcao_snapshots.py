"""Snapshots de páginas coletadas: BLOB no SQLite vs. arquivos versionados.

S1: conteúdo comprimido (zlib) numa tabela SQLite endereçada por SHA-256.
S2: arquivo `.md.gz` endereçado por conteúdo (`ab/<sha256>.md.gz`), gravado
    por temporário + `os.replace`; o SQLite guarda só a referência.
Nos dois, a mesma página coletada de novo não grava conteúdo novo.

O restore só passa se o restaurado tiver exatamente o conjunto esperado: mesma
contagem e mesmos SHA-256 de conteúdo, rehash de cada item, mesmas referências
(contagem e checksum), nenhuma referência sem conteúdo e, em S2, cada referência
apontando para o conteúdo do próprio SHA-256.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import shutil
import sqlite3
import zlib
from pathlib import Path
from typing import Any

from dados import WORKSPACE
from medir import cronometrar, exigir, hash_linhas, restaurar_verificado, tamanho

ESQUEMA_BLOB = """
-- Tabela com rowid: com linhas grandes, WITHOUT ROWID quase dobrou o arquivo
-- (17,6 contra 9,9 MiB num ensaio com estes 10 mil documentos).
CREATE TABLE snapshot_conteudo (
    id INTEGER PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    bytes_originais INTEGER NOT NULL,
    conteudo BLOB NOT NULL,
    UNIQUE (workspace_id, sha256)
);
CREATE TABLE snapshot (
    workspace_id TEXT NOT NULL,
    fonte_id TEXT NOT NULL,
    coletado_em TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    PRIMARY KEY (workspace_id, fonte_id, coletado_em)
) WITHOUT ROWID;
"""
ESQUEMA_ARQUIVO = """
CREATE TABLE snapshot (
    workspace_id TEXT NOT NULL,
    fonte_id TEXT NOT NULL,
    coletado_em TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    caminho TEXT NOT NULL,
    PRIMARY KEY (workspace_id, fonte_id, coletado_em)
) WITHOUT ROWID;
"""
INSERIR_CONTEUDO = (
    "INSERT INTO snapshot_conteudo (workspace_id, sha256, bytes_originais, conteudo) "
    "VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING"
)
INSERIR_REF_BLOB = "INSERT INTO snapshot (workspace_id, fonte_id, coletado_em, sha256) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING"
INSERIR_REF_ARQUIVO = (
    "INSERT INTO snapshot (workspace_id, fonte_id, coletado_em, sha256, caminho) "
    "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING"
)
COLETADO_EM = "2026-12-01T00:00:00Z"


def _con(caminho: Path, esquema: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(caminho, isolation_level=None)
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA synchronous = NORMAL")
    if esquema:
        con.executescript(esquema)
    return con


def gravar_blobs(banco: Path, textos: list[str]) -> int:
    """Devolve quantos conteúdos novos entraram."""
    con = _con(banco)
    antes = con.execute("SELECT count(*) FROM snapshot_conteudo").fetchone()[0]
    con.execute("BEGIN IMMEDIATE")
    for i, texto in enumerate(textos):
        dados = texto.encode()
        sha = hashlib.sha256(dados).hexdigest()
        con.execute(
            INSERIR_CONTEUDO, (WORKSPACE, sha, len(dados), zlib.compress(dados, 6))
        )
        con.execute(INSERIR_REF_BLOB, (WORKSPACE, f"fonte-{i:06d}", COLETADO_EM, sha))
    con.execute("COMMIT")
    depois = con.execute("SELECT count(*) FROM snapshot_conteudo").fetchone()[0]
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    return int(depois - antes)


def _gravar_arquivo(raiz: Path, sha: str, dados: bytes) -> bool:
    destino = raiz / sha[:2] / f"{sha}.md.gz"
    if destino.exists():
        return False
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_name(f".{destino.name}.{os.getpid()}.tmp")
    temporario.write_bytes(gzip.compress(dados, compresslevel=6, mtime=0))
    os.replace(temporario, destino)
    return True


def gravar_arquivos(banco: Path, raiz: Path, textos: list[str]) -> int:
    """Grava arquivos endereçados por conteúdo e as referências; devolve arquivos novos."""
    con = _con(banco)
    novos = 0
    refs = []
    for i, texto in enumerate(textos):
        dados = texto.encode()
        sha = hashlib.sha256(dados).hexdigest()
        novos += _gravar_arquivo(raiz, sha, dados)
        refs.append(
            (WORKSPACE, f"fonte-{i:06d}", COLETADO_EM, sha, f"{sha[:2]}/{sha}.md.gz")
        )
    con.execute("BEGIN IMMEDIATE")
    con.executemany(INSERIR_REF_ARQUIVO, refs)
    con.execute("COMMIT")
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    return novos


REFERENCIAS = (
    "SELECT workspace_id, fonte_id, coletado_em, sha256 FROM snapshot ORDER BY 1, 2, 3"
)


def _ler(banco: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{banco}?mode=ro", uri=True)


def referencia_blob(banco: Path) -> dict[str, Any]:
    """O que um restore de S1 tem de reproduzir."""
    con = _ler(banco)
    shas = [s for (s,) in con.execute("SELECT sha256 FROM snapshot_conteudo")]
    refs = con.execute(REFERENCIAS).fetchall()
    con.close()
    return {"shas": sorted(shas), "refs": len(refs), "refs_sha256": hash_linhas(refs)}


def referencia_arquivos(banco: Path, raiz: Path) -> dict[str, Any]:
    """O que um restore de S2 tem de reproduzir."""
    con = _ler(banco)
    refs = con.execute(REFERENCIAS).fetchall()
    con.close()
    shas = [p.name.removesuffix(".md.gz") for p in raiz.rglob("*.md.gz")]
    return {"shas": sorted(shas), "refs": len(refs), "refs_sha256": hash_linhas(refs)}


def _problemas(
    esperado: dict[str, Any],
    vistos: list[str],
    divergentes: int,
    refs: list[tuple[Any, ...]],
    orfas: int,
) -> list[str]:
    problemas = []
    if len(vistos) != len(esperado["shas"]):
        problemas.append(f"{len(vistos)} conteúdos, esperados {len(esperado['shas'])}")
    if faltando := set(esperado["shas"]) - set(vistos):
        problemas.append(f"{len(faltando)} conteúdos ausentes")
    if sobrando := set(vistos) - set(esperado["shas"]):
        problemas.append(f"{len(sobrando)} conteúdos inesperados")
    if divergentes:
        problemas.append(f"{divergentes} conteúdos com hash divergente")
    if len(refs) != esperado["refs"] or hash_linhas(refs) != esperado["refs_sha256"]:
        problemas.append(f"referências: {len(refs)}, esperadas {esperado['refs']}")
    if orfas:
        problemas.append(f"{orfas} referências sem conteúdo")
    return problemas


def verificar_blobs(banco: Path, esperado: dict[str, Any]) -> list[str]:
    """Rehash de cada BLOB e conferência do conjunto; devolve os problemas."""
    con = _ler(banco)
    vistos: list[str] = []
    divergentes = 0
    for sha, conteudo in con.execute("SELECT sha256, conteudo FROM snapshot_conteudo"):
        vistos.append(sha)
        divergentes += hashlib.sha256(zlib.decompress(conteudo)).hexdigest() != sha
    refs = con.execute(REFERENCIAS).fetchall()
    orfas = con.execute(
        "SELECT count(*) FROM snapshot s LEFT JOIN snapshot_conteudo c "
        "ON c.workspace_id = s.workspace_id AND c.sha256 = s.sha256 "
        "WHERE c.id IS NULL"
    ).fetchone()[0]
    con.close()
    return _problemas(esperado, vistos, divergentes, refs, orfas)


def verificar_arquivos(pasta: Path, esperado: dict[str, Any]) -> list[str]:
    """Rehash de cada arquivo restaurado e conferência do conjunto e das referências."""
    raiz = pasta / "arquivos"
    vistos: list[str] = []
    divergentes = 0
    calculados: dict[str, str] = {}  # caminho relativo -> SHA-256 do conteúdo
    for arquivo in raiz.rglob("*.md.gz"):
        nome = arquivo.name.removesuffix(".md.gz")
        vistos.append(nome)
        sha = hashlib.sha256(gzip.decompress(arquivo.read_bytes())).hexdigest()
        calculados[str(arquivo.relative_to(raiz))] = sha
        divergentes += sha != nome
    con = _ler(pasta / "snapshots.sqlite")
    refs = con.execute(REFERENCIAS).fetchall()
    alvos = con.execute("SELECT sha256, caminho FROM snapshot").fetchall()
    con.close()
    orfas = sum(caminho not in calculados for _, caminho in alvos)
    trocadas = sum(calculados.get(caminho, sha) != sha for sha, caminho in alvos)
    problemas = _problemas(esperado, vistos, divergentes, refs, orfas)
    if trocadas:
        problemas.append(f"{trocadas} referências apontam para outro conteúdo")
    return problemas


def medir(dir_base: Path, textos: list[str], repeticoes: int) -> dict[str, Any]:
    unicos = len({hashlib.sha256(t.encode()).hexdigest() for t in textos})
    return {
        "documentos": len(textos),
        "conteudos_unicos": unicos,
        "bytes_texto_total": sum(len(t.encode()) for t in textos),
        "blob_sqlite": _medir_blob(dir_base, textos, repeticoes, unicos),
        "arquivos_versionados": _medir_arquivos(dir_base, textos, repeticoes, unicos),
    }


def _medir_blob(
    dir_base: Path, textos: list[str], repeticoes: int, unicos: int
) -> dict[str, Any]:
    escrita: list[float] = []
    for rodada in range(repeticoes):
        banco = dir_base / f"snap-blob-{rodada}.sqlite"
        _con(banco, ESQUEMA_BLOB).close()
        ms, novos = cronometrar(lambda b=banco: gravar_blobs(b, textos))
        escrita.append(ms)
        exigir(novos == unicos, f"S1: {novos} conteúdos gravados, esperados {unicos}")
        if rodada < repeticoes - 1:
            banco.unlink()
    reimport = [
        cronometrar(lambda: gravar_blobs(banco, textos)) for _ in range(repeticoes)
    ]
    exigir(all(n == 0 for _, n in reimport), "S1: reimportação gravou conteúdo")
    esperado = referencia_blob(banco)
    exigir(not verificar_blobs(banco, esperado), "S1: original não confere")
    backup_ms: list[float] = []
    copia_ms: list[float] = []
    verificacao_ms: list[float] = []
    for rodada in range(repeticoes):
        copia = dir_base / f"snap-blob-backup-{rodada}.sqlite"
        backup_ms.append(cronometrar(lambda c=copia: _backup_sqlite(banco, c))[0])
        restaurado = dir_base / f"snap-blob-restaurado-{rodada}.sqlite"
        ms_copia, ms_verif, problemas = restaurar_verificado(
            lambda c=copia, r=restaurado: shutil.copyfile(c, r),
            lambda r=restaurado: verificar_blobs(r, esperado),
        )
        copia_ms.append(ms_copia)
        verificacao_ms.append(ms_verif)
        exigir(not problemas, f"S1: restore incompleto ou divergente: {problemas}")
        copia.unlink()
        restaurado.unlink()
    return {
        "escrita_ms": escrita,
        "reimportacao_ms": [ms for ms, _ in reimport],
        "disco_bytes": tamanho(banco),
        "backup_ms": backup_ms,
        "restore_verificado_ms": _somar(copia_ms, verificacao_ms),
        "restore_copia_ms": copia_ms,
        "restore_verificacao_ms": verificacao_ms,
    }


def _medir_arquivos(
    dir_base: Path, textos: list[str], repeticoes: int, unicos: int
) -> dict[str, Any]:
    escrita: list[float] = []
    for rodada in range(repeticoes):
        banco = dir_base / f"snap-ref-{rodada}.sqlite"
        raiz = dir_base / f"snap-arquivos-{rodada}"
        _con(banco, ESQUEMA_ARQUIVO).close()
        ms, novos = cronometrar(lambda b=banco, r=raiz: gravar_arquivos(b, r, textos))
        escrita.append(ms)
        exigir(novos == unicos, f"S2: {novos} arquivos gravados, esperados {unicos}")
        if rodada < repeticoes - 1:
            banco.unlink()
            shutil.rmtree(raiz)
    reimport = [
        cronometrar(lambda: gravar_arquivos(banco, raiz, textos))
        for _ in range(repeticoes)
    ]
    exigir(all(n == 0 for _, n in reimport), "S2: reimportação gravou arquivo")
    esperado = referencia_arquivos(banco, raiz)
    backup_ms: list[float] = []
    copia_ms: list[float] = []
    verificacao_ms: list[float] = []
    for rodada in range(repeticoes):
        copia = dir_base / f"snap-arquivos-backup-{rodada}"
        backup_ms.append(
            cronometrar(lambda c=copia: _backup_arquivos(banco, raiz, c))[0]
        )
        restaurado = dir_base / f"snap-arquivos-restaurado-{rodada}"
        ms_copia, ms_verif, problemas = restaurar_verificado(
            lambda c=copia, r=restaurado: shutil.copytree(c, r),
            lambda r=restaurado: verificar_arquivos(r, esperado),
        )
        copia_ms.append(ms_copia)
        verificacao_ms.append(ms_verif)
        exigir(not problemas, f"S2: restore incompleto ou divergente: {problemas}")
        shutil.rmtree(copia)
        shutil.rmtree(restaurado)
    return {
        "escrita_ms": escrita,
        "reimportacao_ms": [ms for ms, _ in reimport],
        "disco_bytes": tamanho(banco) + tamanho(raiz),
        "arquivos": sum(1 for _ in raiz.rglob("*.md.gz")),
        "backup_ms": backup_ms,
        "restore_verificado_ms": _somar(copia_ms, verificacao_ms),
        "restore_copia_ms": copia_ms,
        "restore_verificacao_ms": verificacao_ms,
    }


def _somar(a: list[float], b: list[float]) -> list[float]:
    return [x + y for x, y in zip(a, b, strict=True)]


def _backup_sqlite(banco: Path, copia: Path) -> None:
    fonte = sqlite3.connect(f"file:{banco}?mode=ro", uri=True)
    alvo = sqlite3.connect(copia)
    fonte.backup(alvo)
    alvo.close()
    fonte.close()


def _backup_arquivos(banco: Path, raiz: Path, copia: Path) -> None:
    copia.mkdir()
    _backup_sqlite(banco, copia / "snapshots.sqlite")
    shutil.copytree(raiz, copia / "arquivos")
