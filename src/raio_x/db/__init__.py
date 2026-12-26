"""Persistência do Sift em Postgres (ADR 0003) e backup/restauração de `saida/` (EF.15).

Backup de `saida/` em um único `.tar.gz` verificável.

Layout do arquivo: `dados/<caminho relativo>` para cada arquivo e pasta de `saida/` e, por
último, `MANIFESTO.json` com SHA-256 e tamanho de cada arquivo, calculados sobre os mesmos
bytes que entraram no tar. A restauração extrai para uma pasta de preparo ao lado do destino,
confere tudo contra o manifesto e só então troca o destino; nunca apaga dados existentes.

Feche a aplicação antes do backup: cada arquivo é lido de forma consistente (as escritas do
Sift são atômicas), mas `saida/` não é fotografada como um todo.

Bancos SQLite (#103): os dois arquivos de `saida/banco/` (`backup_sqlite`) nunca são copiados como
arquivos comuns. Cada um é copiado pela API de backup online do SQLite, conferido
(`integrity_check`, contagens por tabela e checksum) e entra no tar como `dados/banco/<arquivo>`;
a seção `bancos` do manifesto guarda a conferência. A restauração a refaz antes de aceitar.
"""

import contextlib
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import tarfile
import zlib
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO, Any
from uuid import uuid4

from raio_x.db import backup_sqlite
from raio_x.erros import ErroBackup, ErroPersistencia

VERSAO_BACKUP = 1
MANIFESTO = "MANIFESTO.json"
RAIZ = "dados"
SUFIXO = ".tar.gz"
_LIMITE_MANIFESTO = 64 * 1024 * 1024
AVISO_DE_BLOQUEIOS = (
    "Atenção: bloqueios de contato criados ou desfeitos depois deste backup não estão "
    "na cópia e precisam ser refeitos."
)
_TEMPORARIO_ATOMICO = re.compile(r"^\..+\.[0-9a-f]{32}\.tmp$")  # arquivos.gravar_*


class _LeitorComHash:
    """Lê um arquivo para o tar calculando o SHA-256 dos mesmos bytes."""

    def __init__(self, arquivo: IO[bytes]):
        self._arquivo = arquivo
        self.hash = hashlib.sha256()

    def read(self, n: int = -1) -> bytes:
        dados = self._arquivo.read(n)
        self.hash.update(dados)
        return dados


def _inventariar(saida: Path) -> tuple[list[str], list[str]]:
    """Pastas e arquivos relativos (POSIX), ordenados. Recusa o que não sabe preservar.

    Os dois bancos SQLite e seus `-wal`/`-shm`/`-journal` ficam de fora: entram pela cópia online.
    Um arquivo SQLite em outro lugar é recusado, para nunca ser copiado como arquivo comum.
    """
    pastas: list[str] = []
    arquivos: list[str] = []
    for atual, subpastas, nomes in os.walk(saida):
        subpastas.sort()
        base = Path(atual)
        for nome in sorted([*subpastas, *nomes]):
            caminho = base / nome
            rel = caminho.relative_to(saida).as_posix()
            modo = caminho.lstat().st_mode
            if stat.S_ISDIR(modo):
                pastas.append(rel)
            elif stat.S_ISREG(modo):
                if backup_sqlite.e_arquivo_de_banco_ou_auxiliar(rel):
                    continue
                if not _TEMPORARIO_ATOMICO.match(nome):
                    backup_sqlite.conferir_arquivo_comum(saida, rel)
                    arquivos.append(rel)
            else:
                raise ErroBackup(
                    f"{rel}: link simbólico ou arquivo especial não é suportado."
                )
    return pastas, sorted(arquivos)


def _caminho_do_arquivo(destino: Path) -> Path:
    if destino.name.endswith(SUFIXO):
        return destino
    agora = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return destino / f"sift-backup-{agora}{SUFIXO}"


def _adicionar_pasta(tar: tarfile.TarFile, saida: Path, rel: str) -> None:
    info = tarfile.TarInfo(f"{RAIZ}/{rel}" if rel else RAIZ)
    info.type = tarfile.DIRTYPE
    info.mode = (saida / rel).stat().st_mode & 0o777
    tar.addfile(info)


def _adicionar_arquivo(tar: tarfile.TarFile, origem: Path, rel: str) -> dict[str, Any]:
    with origem.open("rb") as f:
        estado = os.fstat(f.fileno())
        info = tarfile.TarInfo(f"{RAIZ}/{rel}")
        info.size = estado.st_size
        info.mtime = int(estado.st_mtime)
        info.mode = stat.S_IMODE(estado.st_mode)
        leitor = _LeitorComHash(f)
        tar.addfile(info, leitor)  # type: ignore[arg-type]
    return {"sha256": leitor.hash.hexdigest(), "tamanho": estado.st_size}


def _gravar_arquivo(
    tar: tarfile.TarFile,
    saida: Path,
    pastas: list[str],
    arquivos: list[str],
    copias: dict[str, Path],
    bancos: dict[str, Any],
) -> None:
    _adicionar_pasta(tar, saida, "")
    for rel in pastas:
        _adicionar_pasta(tar, saida, rel)
    origens = {rel: saida / rel for rel in arquivos} | copias
    manifesto: dict[str, Any] = {
        "versao_backup": VERSAO_BACKUP,
        "criado_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "diretorios": pastas,
        "arquivos": {
            rel: _adicionar_arquivo(tar, origens[rel], rel) for rel in sorted(origens)
        },
    }
    if bancos:
        manifesto["bancos"] = bancos
    corpo = json.dumps(manifesto, ensure_ascii=False, indent=2).encode("utf-8")
    info = tarfile.TarInfo(MANIFESTO)
    info.size = len(corpo)
    info.mode = 0o644
    tar.addfile(info, io.BytesIO(corpo))


def criar_backup(saida: Path | str, destino: Path | str) -> Path:
    """Gera o `.tar.gz` de `saida` em `destino` (pasta ou caminho terminado em .tar.gz)."""
    saida = Path(saida).resolve()
    if not saida.is_dir():
        raise ErroBackup(f"Pasta de saída inexistente: {saida}")
    arquivo = _caminho_do_arquivo(Path(destino).absolute())
    if arquivo.resolve().is_relative_to(saida):
        raise ErroBackup("O destino do backup não pode ficar dentro da própria saída.")
    pastas, arquivos = _inventariar(saida)
    bancos = backup_sqlite.localizar(saida)  # incompleto: recusa antes de criar algo
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    parcial = arquivo.with_name(f".{arquivo.name}.{uuid4().hex}.parcial")
    temporaria = backup_sqlite.pasta_temporaria(arquivo.parent) if bancos else None
    try:
        copias = backup_sqlite.preparar_copias(saida, temporaria) if temporaria else {}
        resumos = backup_sqlite.resumir_copias(copias)
        fd = os.open(
            parcial,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
        with os.fdopen(fd, "wb") as bruto:
            with tarfile.open(fileobj=bruto, mode="w:gz") as tar:
                _gravar_arquivo(tar, saida, pastas, arquivos, copias, resumos)
            bruto.flush()
            os.fsync(bruto.fileno())
        os.replace(parcial, arquivo)
    except (OSError, tarfile.TarError) as exc:
        raise ErroBackup(
            f"Backup interrompido ({exc}); o destino não foi alterado."
        ) from exc
    finally:
        parcial.unlink(missing_ok=True)
        backup_sqlite.descartar(temporaria)
    return arquivo


# ------------------------------------------------------------------ restauração
def _relativo_seguro(nome: str) -> str:
    caminho = PurePosixPath(nome)
    if caminho.is_absolute() or ".." in caminho.parts or not caminho.parts:
        raise ErroBackup(f"Membro com caminho inseguro no backup: {nome!r}")
    if caminho.parts[0] != RAIZ:
        raise ErroBackup(f"Membro fora de {RAIZ}/ no backup: {nome!r}")
    return (
        PurePosixPath(*caminho.parts[1:]).as_posix() if len(caminho.parts) > 1 else ""
    )


def _extrair_arquivo(
    tar: tarfile.TarFile, membro: tarfile.TarInfo, alvo: Path
) -> dict[str, Any]:
    fonte = tar.extractfile(membro)
    if fonte is None:
        raise ErroBackup(f"Membro ilegível no backup: {membro.name!r}")
    alvo.parent.mkdir(parents=True, exist_ok=True)
    resumo = hashlib.sha256()
    tamanho = 0
    with fonte, alvo.open("wb") as saida:
        while bloco := fonte.read(1024 * 1024):
            resumo.update(bloco)
            tamanho += len(bloco)
            saida.write(bloco)
    alvo.chmod(membro.mode & 0o777)
    os.utime(alvo, (membro.mtime, membro.mtime))
    return {"sha256": resumo.hexdigest(), "tamanho": tamanho}


def _ler_manifesto(tar: tarfile.TarFile, membro: tarfile.TarInfo) -> dict[str, Any]:
    fonte = tar.extractfile(membro)
    if fonte is None or membro.size > _LIMITE_MANIFESTO:
        raise ErroBackup(f"{MANIFESTO} ilegível ou grande demais.")
    try:
        manifesto = json.loads(fonte.read().decode("utf-8"))
    except ValueError as exc:
        raise ErroBackup(f"{MANIFESTO} inválido.") from exc
    if (
        not isinstance(manifesto, dict)
        or manifesto.get("versao_backup") != VERSAO_BACKUP
    ):
        raise ErroBackup(f"{MANIFESTO} com versão de backup não suportada.")
    return manifesto


def _extrair_tudo(
    tar: tarfile.TarFile, preparo: Path
) -> tuple[dict[str, Any], dict[str, Any], dict[str, int]]:
    manifesto: dict[str, Any] | None = None
    extraidos: dict[str, Any] = {}
    pastas: dict[str, int] = {}
    for membro in tar:
        if membro.name == MANIFESTO and membro.isfile():
            manifesto = _ler_manifesto(tar, membro)
            continue
        rel = _relativo_seguro(membro.name)
        if membro.isdir():
            (preparo / rel).mkdir(parents=True, exist_ok=True)
            pastas[rel] = membro.mode & 0o777
        elif membro.isfile() and rel:
            extraidos[rel] = _extrair_arquivo(tar, membro, preparo / rel)
        else:
            raise ErroBackup(f"Tipo de membro não suportado no backup: {membro.name!r}")
    if manifesto is None:
        raise ErroBackup(f"{MANIFESTO} ausente: o arquivo não é um backup do Sift.")
    return manifesto, extraidos, pastas


def _conferir(
    manifesto: dict[str, Any], extraidos: dict[str, Any], pastas: set[str]
) -> None:
    esperado = manifesto.get("arquivos")
    if not isinstance(esperado, dict):
        raise ErroBackup(f"{MANIFESTO} sem a lista de arquivos.")
    for rel in sorted(esperado.keys() | extraidos.keys()):
        if rel not in extraidos:
            raise ErroBackup(f"Arquivo do manifesto ausente no backup: {rel}")
        if rel not in esperado:
            raise ErroBackup(f"Arquivo fora do manifesto no backup: {rel}")
        if extraidos[rel] != esperado[rel]:
            raise ErroBackup(
                f"Conteúdo diferente do manifesto (adulterado ou corrompido): {rel}"
            )
    if set(manifesto.get("diretorios", [])) != pastas:
        raise ErroBackup("Lista de pastas do backup difere do manifesto.")


def _conferir_gzip(fonte: IO[bytes]) -> None:
    """Lê o gzip inteiro, até o rodapé (CRC32 e tamanho), antes de extrair algo.

    O tar para no marcador de fim de arquivo e nunca chega ao rodapé: um backup truncado
    ou corrompido ali seria aceito. O formato do backup é `.tar.gz`; outro conteúdo é
    recusado aqui, como `gzip -t` faria. Recebe o arquivo já aberto: quem chama volta ao
    início e extrai do mesmo descritor, então trocar o arquivo pelo nome depois da
    abertura não muda o que foi validado.
    """
    try:
        with gzip.GzipFile(fileobj=fonte) as gz:
            while gz.read(1024 * 1024):
                pass
    except (OSError, EOFError, zlib.error) as exc:
        raise ErroBackup(
            f"Backup ilegível ou corrompido: o gzip não pôde ser lido até o fim ({exc})."
        ) from exc


def _preparar_destino(saida: Path, substituir: bool) -> None:
    if saida.exists() and not saida.is_dir():
        raise ErroBackup(f"O destino existe e não é uma pasta: {saida}")
    if saida.is_dir() and any(saida.iterdir()) and not substituir:
        raise ErroBackup(
            f"{saida} não está vazia. Use --substituir para guardar a atual "
            f"como {saida.name}.anterior-<data> e restaurar o backup."
        )


def _trocar(preparo: Path, saida: Path) -> None:
    anterior = None
    if saida.is_dir() and any(saida.iterdir()):
        agora = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        anterior = saida.with_name(f"{saida.name}.anterior-{agora}-{uuid4().hex[:6]}")
        saida.rename(anterior)
    elif saida.is_dir():
        saida.rmdir()
    try:
        preparo.rename(saida)
    except OSError as exc:
        if anterior is not None:
            anterior.rename(saida)
        raise ErroBackup(
            f"Não foi possível colocar a restauração no lugar ({exc})."
        ) from exc


def _reter_no_preparo(preparo: Path) -> None:
    """Só o arquivo com páginas vencidas pode mudar na cópia privada já conferida."""
    from raio_x.db.sqlite import (
        BUSY_TIMEOUT_MS,
        PASTA_MIGRACOES,
        abrir_conexao,
        aplicar_migracoes,
    )
    from raio_x.db.sqlite_observacoes import (
        ConexoesRetencao,
        ObservacoesSqlite,
        abrir_para_leitura,
    )

    transacional, conteudo = (preparo / rel for rel in backup_sqlite.RELATIVOS)
    agora = datetime.now(UTC)
    try:
        # A abertura normal migraria também o transacional, impedindo a reversão.
        with closing(abrir_para_leitura(transacional)) as tx:
            with closing(abrir_para_leitura(conteudo)) as leitura:
                obs = ObservacoesSqlite(ConexoesRetencao(tx, leitura))
                pendentes = [
                    ws
                    for (ws,) in tx.execute(
                        "SELECT DISTINCT workspace_id FROM snapshot"
                    )
                    if obs.expirar_paginas(ws, agora, simular=True)
                ]
            if not pendentes:
                return
            with closing(abrir_conexao(conteudo, BUSY_TIMEOUT_MS)) as snap:
                if aplicar_migracoes(snap, PASTA_MIGRACOES / "snapshots"):
                    snap.execute("PRAGMA optimize")
                obs = ObservacoesSqlite(ConexoesRetencao(tx, snap))
                for ws in pendentes:
                    obs.expirar_paginas(ws, agora, simular=False)
    except (ErroPersistencia, sqlite3.Error):
        raise ErroBackup(
            "Não foi possível reaplicar a retenção na restauração."
        ) from None


def _restaurar_aberto(bruto: IO[bytes], saida: Path) -> Path:
    saida.parent.mkdir(parents=True, exist_ok=True)
    preparo = saida.with_name(f".{saida.name}.restaurando-{uuid4().hex[:8]}")
    preparo.mkdir(mode=0o700)
    try:
        with tarfile.open(fileobj=bruto, mode="r:gz") as tar:
            manifesto, extraidos, pastas = _extrair_tudo(tar, preparo)
            _conferir(manifesto, extraidos, set(pastas) - {""})
            backup_sqlite.conferir_bancos(manifesto, extraidos, preparo)
        if "bancos" in manifesto:
            _reter_no_preparo(preparo)
        # Filhas antes das mães: um modo restritivo não pode impedir a extração.
        for rel in sorted(pastas, reverse=True):
            (preparo / rel).chmod(pastas[rel])
        _trocar(preparo, saida)
    except (OSError, tarfile.TarError, EOFError, zlib.error) as exc:
        raise ErroBackup(f"Backup ilegível ou corrompido: {exc}") from exc
    finally:
        shutil.rmtree(preparo, ignore_errors=True)
    return saida


def _avisar(texto: str) -> None:
    """A restauração já terminou: um aviso que não sai não a transforma em erro."""
    if sys.stderr is None:  # processo sem console
        return
    with contextlib.suppress(OSError, ValueError):
        sys.stderr.write(f"{texto}\n")


def restaurar_backup(
    arquivo: Path | str, saida: Path | str, *, substituir: bool = False
) -> Path:
    """Restaura `arquivo` em `saida`, conferindo cada hash. Devolve `saida`.

    O arquivo é aberto uma vez: o mesmo descritor valida o gzip inteiro e, depois de
    voltar ao início, alimenta a extração.
    """
    arquivo = Path(arquivo)
    saida = Path(saida).absolute()
    if not arquivo.is_file():
        raise ErroBackup(f"Arquivo de backup inexistente: {arquivo}")
    _preparar_destino(saida, substituir)
    try:
        with arquivo.open("rb") as bruto:
            _conferir_gzip(bruto)
            bruto.seek(0)
            restaurada = _restaurar_aberto(bruto, saida)
    except OSError as exc:
        raise ErroBackup(f"Backup ilegível ou corrompido: {exc}") from exc
    _avisar(AVISO_DE_BLOQUEIOS)
    return restaurada
