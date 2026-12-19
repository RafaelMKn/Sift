"""Reprova a edição, a renomeação ou a remoção de migração já publicada na base.

Regra de docs/engenharia/persistencia.md: migração publicada é imutável. O checksum de
`raio_x.db.migracoes` só age ao aplicar num banco que já rodou a versão anterior; este
check age no PR. Compara cada arquivo de `src/raio_x/db/migrations/` presente no commit
base (`--base-git`, no CI o SHA base do PR) com a árvore de trabalho. Migração nova passa.
O fim de linha é normalizado como no checksum (checkout no Windows usa CRLF). Não usa
rede: a base precisa existir no clone local (o CI faz checkout com `fetch-depth: 0`).
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

PASTA = "src/raio_x/db/migrations"


class BaseIndisponivel(Exception):
    """O commit base não existe no clone local."""


def git(*args: str) -> bytes:
    executavel = shutil.which("git")
    if executavel is None:
        raise BaseIndisponivel("Git é necessário para comparar com a base.")
    return subprocess.check_output(  # noqa: S603 — Git local, sem shell, argumentos separados.
        [executavel, *args], stderr=subprocess.DEVNULL
    )


def normalizar(conteudo: bytes) -> bytes:
    return conteudo.replace(b"\r\n", b"\n")


def publicadas(base: str, pasta: str) -> tuple[str, dict[str, bytes]]:
    """Devolve o SHA da base e o conteúdo de cada arquivo da pasta nela."""
    try:
        commit = git("rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}")
    except subprocess.CalledProcessError as exc:
        raise BaseIndisponivel(
            f"Base {base!r} não encontrada no clone local. No CI, o checkout precisa "
            "de fetch-depth: 0; localmente, rode `git fetch origin main`."
        ) from exc
    sha = commit.decode().strip()
    arquivos = {}
    for entrada in git("ls-tree", "-r", "-z", sha, "--", f"{pasta}/").split(b"\0"):
        if not entrada:
            continue
        meta, caminho = entrada.split(b"\t", 1)
        nome = caminho.decode()
        if meta.split()[1] != b"blob":
            arquivos[nome] = b""
            continue
        arquivos[nome] = git("show", f"{sha}:{nome}")
    return sha, arquivos


def via_link_simbolico(atual: Path, raiz: Path) -> bool:
    """Diz se o arquivo ou algum diretório ancestral, até a raiz, é link simbólico."""
    corrente = atual
    while corrente != raiz and corrente != corrente.parent:
        if corrente.is_symlink():
            return True
        corrente = corrente.parent
    return False


def divergencias(arquivos: dict[str, bytes], raiz: Path) -> list[str]:
    erros = []
    for nome, conteudo in sorted(arquivos.items()):
        atual = raiz / nome
        if via_link_simbolico(atual, raiz) or (atual.exists() and not atual.is_file()):
            erros.append(f"Migração publicada virou outro tipo de arquivo: {nome}")
        elif not atual.exists():
            erros.append(f"Migração publicada removida ou renomeada: {nome}")
        elif normalizar(atual.read_bytes()) != normalizar(conteudo):
            erros.append(f"Migração publicada editada: {nome}")
    return erros


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-git", default="origin/main")
    parser.add_argument("--pasta", default=PASTA)
    args = parser.parse_args()
    try:
        raiz = Path(git("rev-parse", "--show-toplevel").decode().strip())
        sha, arquivos = publicadas(args.base_git, args.pasta)
    except (BaseIndisponivel, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if not arquivos:
        print(f"Bootstrap: a base {sha[:12]} não tem migrações em {args.pasta}/.")
        return 0
    erros = divergencias(arquivos, raiz)
    for erro in erros:
        print(erro, file=sys.stderr)
    if erros:
        print(
            "Correção de esquema vira migração nova (NNNN_nome.sql); veja "
            "docs/engenharia/persistencia.md#migrações.",
            file=sys.stderr,
        )
        return 1
    print(
        f"Migrações publicadas preservadas: {len(arquivos)} arquivo(s) iguais à base {sha[:12]}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
