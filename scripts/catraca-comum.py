"""Rotinas de comparação histórica e saída das catracas de qualidade."""

import os
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path


def git(*args):
    executavel = shutil.which("git")
    if executavel is None:
        raise RuntimeError("Git é necessário para comparar as linhas de base.")
    return subprocess.check_output(  # noqa: S603 — Git local, sem shell, com argumentos separados.
        [executavel, *args], text=True
    )


def anterior(base, caminho):
    if not base:
        return None
    commit = git(
        "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"
    ).strip()
    nome = caminho.as_posix()
    if git("ls-tree", commit, "--", nome):
        return git("show", f"{commit}:{nome}")
    # A base pode anteceder o marco. Preserve o primeiro registro já commitado, se houver.
    adicoes = git(
        "log", "--format=%H", "--diff-filter=A", "HEAD", "--", nome
    ).splitlines()
    return git("show", f"{adicoes[-1]}:{nome}") if adicoes else None


def publicar(chave, resumo):
    print(resumo)
    saida = os.environ.get("GITHUB_OUTPUT")
    if saida and os.environ.get("SIFT_QUALIDADE_PUBLICAR") == "1":
        with Path(saida).open("a", encoding="utf-8") as arquivo:
            print(f"{chave}={resumo}", file=arquivo)


def por_identidade(linhas):
    funcoes = defaultdict(list)
    for linha in linhas:
        identidade, pontos = linha.rsplit(":", 1)
        funcoes[identidade].append(int(pontos))
    return funcoes


def conferir_excecoes(nome, chave, limite, atuais, baseline, base_git):
    tolerados = Counter(baseline.read_text(encoding="utf-8").splitlines())
    historico = anterior(base_git, baseline)
    falhou = atuais != tolerados
    for item in sorted(atuais - tolerados):
        print(f"{nome} fora da linha de base: {item}")
    for item in sorted(tolerados - atuais):
        print(
            f"{nome}: remova ou atualize a exceção que deixou de corresponder: {item}"
        )
    if historico is not None:
        antigos = por_identidade(historico.splitlines())
        for identidade, pontos in sorted(por_identidade(tolerados.elements()).items()):
            teto = antigos[identidade]
            if len(pontos) > len(teto) or any(
                novo > velho
                for novo, velho in zip(
                    sorted(pontos, reverse=True),
                    sorted(teto, reverse=True),
                    strict=False,
                )
            ):
                print(f"{nome}: a exceção cresceu ou é nova: {identidade}")
                falhou = True
    publicar(
        chave,
        f"{nome}: {atuais.total()} função(ões) acima de {limite}; {tolerados.total()} exceção(ões).",
    )
    return int(falhou)
