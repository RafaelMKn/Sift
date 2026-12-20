"""Disposição em disco do catálogo: ponteiro, trava, manifesto e conferência de versão.

```
<raiz>/ATUAL                     ponteiro: nome da versão vigente
<raiz>/.publicacao.lock          trava dos publicadores (fcntl.flock)
<raiz>/staging/<tmp>/            área de trabalho de uma publicação em curso
<raiz>/versoes/<seq>-<hash>/     versão imutável: MANIFESTO.json, LICENCAS.md e os Parquet
<raiz>/uso/<versao>.lock         trava compartilhada dos leitores (protege a poda)
```
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import IO, Any

from raio_x.catalogo.erros import CatalogoIndisponivel, VersaoIncompleta
from raio_x.catalogo.modelo import TABELAS, VERSAO_ESQUEMA


def importar_fcntl() -> ModuleType | None:
    """O módulo `fcntl`, ou `None` onde ele não existe (Windows): a publicação recusa."""
    try:
        import fcntl as modulo
    except ImportError:
        return None
    return modulo


fcntl = importar_fcntl()

ARQUIVO_PONTEIRO = "ATUAL"
ARQUIVO_MANIFESTO = "MANIFESTO.json"
ARQUIVO_LICENCAS = "LICENCAS.md"
ARQUIVO_TRAVA = ".publicacao.lock"
PASTA_VERSOES = "versoes"
PASTA_STAGING = "staging"
PASTA_USO = "uso"
NOME_VERSAO = re.compile(r"[0-9]{6,}-[0-9a-f]{16}")


def exigir_flock() -> ModuleType:
    """O módulo `fcntl`, ou `CatalogoIndisponivel` onde a trava de arquivo não existe."""
    if fcntl is None:
        raise CatalogoIndisponivel(
            "A publicação do catálogo exige fcntl.flock (Linux ou macOS); "
            "esta plataforma não o oferece."
        )
    return fcntl


@contextlib.contextmanager
def trava_publicacao(raiz: Path) -> Iterator[None]:
    """Serializa publicadores, reversões e podas da mesma pasta (mesmo host)."""
    travas = exigir_flock()
    with (raiz / ARQUIVO_TRAVA).open("a") as arquivo:
        travas.flock(arquivo, travas.LOCK_EX)
        try:
            yield
        finally:
            travas.flock(arquivo, travas.LOCK_UN)


def sequencia(nome: str) -> int:
    return int(nome.split("-", 1)[0])


def listar_versoes(raiz: Path) -> list[str]:
    """Pastas de versão (nome válido), em ordem de sequência; ignora o resto."""
    pasta = raiz / PASTA_VERSOES
    if not pasta.is_dir():
        return []
    nomes = [
        p.name for p in pasta.iterdir() if NOME_VERSAO.fullmatch(p.name) and p.is_dir()
    ]
    return sorted(nomes, key=sequencia)


def ler_ponteiro(raiz: Path) -> str | None:
    """Versão apontada por `ATUAL`; `None` sem ponteiro; `VersaoIncompleta` se ilegível."""
    try:
        texto = (raiz / ARQUIVO_PONTEIRO).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as erro:
        raise VersaoIncompleta("O ponteiro ATUAL não pôde ser lido.") from erro
    if not NOME_VERSAO.fullmatch(texto):
        raise VersaoIncompleta("O ponteiro ATUAL não contém um nome de versão válido.")
    return texto


def trocar_ponteiro(raiz: Path, versao: str) -> None:
    """Grava num temporário da mesma pasta e troca com `os.replace` (chame sob a trava)."""
    temporario = raiz / f"{ARQUIVO_PONTEIRO}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with temporario.open("w", encoding="utf-8") as arquivo:
            arquivo.write(versao + "\n")
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, raiz / ARQUIVO_PONTEIRO)
    except OSError:
        with contextlib.suppress(OSError):
            temporario.unlink()
        raise
    _sincronizar_pasta(raiz)


def _sincronizar_pasta(pasta: Path) -> None:
    """Durabilidade do rename; depois do `os.replace` uma falha aqui não desfaz a troca."""
    with contextlib.suppress(OSError):
        descritor = os.open(pasta, os.O_RDONLY)
        try:
            os.fsync(descritor)
        finally:
            os.close(descritor)


def sha256_arquivo(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b""):
            digest.update(bloco)
    return digest.hexdigest()


def hashes_da_pasta(pasta: Path) -> dict[str, str]:
    """SHA-256 de cada arquivo da versão (exceto o manifesto), por caminho relativo."""
    saida: dict[str, str] = {}
    for caminho in sorted(pasta.rglob("*")):
        if caminho.is_dir() and not caminho.is_symlink():
            continue
        relativo = caminho.relative_to(pasta).as_posix()
        if caminho.is_symlink() or not caminho.is_file():
            raise VersaoIncompleta(
                f"{pasta.name}: arquivo não regular na versão ({relativo})."
            )
        if relativo != ARQUIVO_MANIFESTO:
            saida[relativo] = sha256_arquivo(caminho)
    return saida


def json_canonico(valor: Any) -> str:
    return json.dumps(valor, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ------------------------------------------------------ conferência de versão


@dataclass(frozen=True)
class VersaoValidada:
    """Versão conferida: manifesto íntegro e os arquivos Parquet de cada tabela."""

    nome: str
    pasta: Path
    manifesto: dict[str, Any]
    arquivos: dict[str, tuple[Path, ...]]


def ler_manifesto(pasta: Path) -> dict[str, Any]:
    nome = pasta.name
    try:
        manifesto = json.loads((pasta / ARQUIVO_MANIFESTO).read_text(encoding="utf-8"))
    except FileNotFoundError as erro:
        raise VersaoIncompleta(f"{nome}: manifesto ausente.") from erro
    except (OSError, ValueError) as erro:
        raise VersaoIncompleta(f"{nome}: manifesto ilegível.") from erro
    if not isinstance(manifesto, dict):
        raise VersaoIncompleta(f"{nome}: manifesto inválido.")
    return manifesto


def _conferir_cabecalho(manifesto: dict[str, Any], nome: str) -> dict[str, str]:
    if manifesto.get("versao_esquema") != VERSAO_ESQUEMA:
        raise VersaoIncompleta(
            f"{nome}: esquema do manifesto não suportado (esperado {VERSAO_ESQUEMA})."
        )
    registrados = manifesto.get("arquivos")
    if manifesto.get("versao") != nome or not isinstance(registrados, dict):
        raise VersaoIncompleta(
            f"{nome}: manifesto inválido (versão ou lista de arquivos)."
        )
    if not all(
        _caminho_seguro(k) and isinstance(v, str) for k, v in registrados.items()
    ):
        raise VersaoIncompleta(f"{nome}: manifesto inválido (caminho de arquivo).")
    return dict(registrados)


def _caminho_seguro(relativo: str) -> bool:
    caminho = Path(relativo)
    return (
        bool(relativo)
        and not caminho.is_absolute()
        and ".." not in caminho.parts
        and relativo != ARQUIVO_MANIFESTO
    )


def _conferir_hashes(pasta: Path, registrados: dict[str, str]) -> None:
    atuais = hashes_da_pasta(pasta)
    for relativo in sorted(registrados):
        if relativo not in atuais:
            raise VersaoIncompleta(f"{pasta.name}: arquivo {relativo} falta na versão.")
    for relativo in sorted(atuais):
        if relativo not in registrados:
            raise VersaoIncompleta(
                f"{pasta.name}: arquivo {relativo} está fora do manifesto."
            )
        if atuais[relativo] != registrados[relativo]:
            raise VersaoIncompleta(
                f"{pasta.name}: arquivo {relativo} diverge do manifesto."
            )


def _arquivos_das_tabelas(
    manifesto: dict[str, Any], registrados: dict[str, str], pasta: Path
) -> dict[str, tuple[Path, ...]]:
    tabelas = manifesto.get("tabelas")
    saida: dict[str, tuple[Path, ...]] = {}
    for tabela in TABELAS:
        entrada = tabelas.get(tabela) if isinstance(tabelas, dict) else None
        lista = entrada.get("arquivos") if isinstance(entrada, dict) else None
        if not isinstance(lista, list) or not all(a in registrados for a in lista):
            raise VersaoIncompleta(
                f"{pasta.name}: manifesto inválido (tabela {tabela})."
            )
        saida[tabela] = tuple(pasta / a for a in lista)
    return saida


def exigir_pasta_da_versao(raiz: Path, nome: str) -> Path:
    if not NOME_VERSAO.fullmatch(nome):
        raise VersaoIncompleta("Nome de versão inválido.")
    pasta = raiz / PASTA_VERSOES / nome
    if not pasta.is_dir():
        raise VersaoIncompleta(f"{nome}: a pasta da versão não existe.")
    return pasta


def validar_versao(raiz: Path, nome: str) -> VersaoValidada:
    """Confere nome, manifesto, esquema e SHA-256 de todos os arquivos da versão."""
    pasta = exigir_pasta_da_versao(raiz, nome)
    manifesto = ler_manifesto(pasta)
    registrados = _conferir_cabecalho(manifesto, nome)
    _conferir_hashes(pasta, registrados)
    arquivos = _arquivos_das_tabelas(manifesto, registrados, pasta)
    return VersaoValidada(nome, pasta, manifesto, arquivos)


# -------------------------------------------------- trava de uso (leitores)


def _arquivo_de_uso(raiz: Path, nome: str) -> IO[str]:
    pasta = raiz / PASTA_USO
    pasta.mkdir(exist_ok=True)
    return (pasta / f"{nome}.lock").open("a")


def travar_uso(raiz: Path, nome: str) -> IO[str] | None:
    """Trava compartilhada que o leitor segura enquanto usa a versão; `None` se não der.

    Sem a trava (pasta somente leitura, plataforma sem `fcntl`) a leitura segue: a poda
    ainda preserva a ATUAL e a de rollback, só deixa de enxergar este leitor.
    """
    if fcntl is None:
        return None
    try:
        arquivo = _arquivo_de_uso(raiz, nome)
    except OSError:
        return None
    fcntl.flock(arquivo, fcntl.LOCK_SH)
    return arquivo


def tentar_trava_exclusiva_de_uso(raiz: Path, nome: str) -> IO[str] | None:
    """Trava exclusiva sem esperar; `None` se algum leitor usa a versão (ou não há como saber)."""
    travas = exigir_flock()
    try:
        arquivo = _arquivo_de_uso(raiz, nome)
    except OSError:
        return None
    try:
        travas.flock(arquivo, travas.LOCK_EX | travas.LOCK_NB)
    except OSError:
        arquivo.close()
        return None
    return arquivo


def soltar(arquivo: IO[str] | None) -> None:
    if arquivo is not None:
        arquivo.close()
