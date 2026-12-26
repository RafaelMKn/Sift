"""Bateria do Beta (#323): a volta de versão pelos scripts de quem opera, com o banco em `saida/`.

`test_ef_17_release_rollback` prova `implantar.sh` e `reverter.sh` com arquivos JSON. Aqui `saida/` tem
os bancos SQLite com linha em toda tabela, e as duas versões implantadas diferem na última migração.
Raiz e repositório temporários, sem rede; só dados sintéticos.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from linhas_por_migracao import conferir_integridade, crescer, fotografia, versoes

from raio_x.db.sqlite import (
    ARQUIVO_SNAPSHOTS,
    ARQUIVO_TRANSACIONAL,
    pasta_do_banco,
)

RAIZ = Path(__file__).resolve().parents[2]
GIT = shutil.which("git") or "git"
BASH = shutil.which("bash") or "bash"
MIGRACOES = "src/raio_x/db/migrations/sqlite/transacional"
ANTERIOR, ULTIMA = versoes("transacional")[-2:]
# O que a aplicação faz ao subir: abre o banco (e migra, se faltar) com o código da versão implantada.
SUBIR = (
    "import sys; from raio_x.db.sqlite import ArmazenamentoSqlite as A; "
    "a = A.abrir(sys.argv[1]); "
    "a.tx.execute(\"INSERT INTO company VALUES ('ws-bateria', ?, 'Nova', NULL, 'x')\", (sys.argv[2],)); "
    "a.fechar()"
)


def _rodar(
    comando: list[str], raiz: Path, **extra: str
) -> subprocess.CompletedProcess[str]:
    ambiente = {
        "PATH": os.environ["PATH"],
        "HOME": str(raiz),
        "LANG": "C.UTF-8",
        "GIT_CONFIG_GLOBAL": os.devnull,
        **{
            f"GIT_{papel}_{campo}": valor
            for papel in ("AUTHOR", "COMMITTER")
            for campo, valor in (("NAME", "Teste"), ("EMAIL", "teste@example.invalid"))
        },
        **extra,
    }
    return subprocess.run(  # noqa: S603 — comandos fixos deste teste, em pasta temporária.
        comando, env=ambiente, cwd=raiz, capture_output=True, text=True, timeout=120
    )


@pytest.fixture
def repositorio(tmp_path) -> Path:
    """`v1.0.0` sem a última migração e `v1.1.0` com o código de agora."""
    repo = tmp_path / "repo"
    shutil.copytree(
        RAIZ / "src" / "raio_x",
        repo / "src" / "raio_x",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    ultima = repo / MIGRACOES / f"{ULTIMA}.sql"
    guardada = ultima.read_bytes()
    ultima.unlink()
    passos = [["init", "--quiet"], ["add", "--all"], ["commit", "-qm", "a"]]
    for passo in [*passos, ["tag", "v1.0.0"]]:
        assert _rodar([GIT, "-C", str(repo), *passo], tmp_path).returncode == 0
    ultima.write_bytes(guardada)
    for passo in [*passos[1:], ["tag", "v1.1.0"]]:
        assert _rodar([GIT, "-C", str(repo), *passo], tmp_path).returncode == 0
    return repo


def test_implantar_e_reverter_devolvem_o_banco_da_versao_anterior(
    tmp_path, monkeypatch, repositorio
):
    raiz = tmp_path / "local"
    saida = raiz / "saida"
    pasta = pasta_do_banco(saida)
    crescer(monkeypatch, pasta, tmp_path / "codigo", transacional=ANTERIOR)

    def script(nome: str, *args: str) -> None:
        r = _rodar(
            [BASH, str(RAIZ / "scripts" / nome), *args],
            tmp_path,
            SIFT_LOCAL_ROOT=str(raiz),
            SIFT_REPO=str(repositorio),
            SIFT_PY=sys.executable,
            PREPARAR_CMD="true",
            SMOKE_CMD="true",
        )
        assert r.returncode == 0, r.stdout + r.stderr

    def subir(versao: str, empresa: str) -> subprocess.CompletedProcess[str]:
        return _rodar(
            [sys.executable, "-c", SUBIR, str(pasta), empresa],
            tmp_path,
            PYTHONPATH=str(raiz / versao / "src"),
        )

    def fotos() -> dict[str, dict[str, list[str]]]:
        nomes = (ARQUIVO_TRANSACIONAL, ARQUIVO_SNAPSHOTS)
        return {nome: fotografia(pasta / nome) for nome in nomes}

    script("implantar.sh", "v1.0.0")
    assert subir("atual", "na-v1.0").returncode == 0
    antes = fotos()

    script("implantar.sh", "v1.1.0")
    assert subir("atual", "na-v1.1").returncode == 0
    assert any(
        ULTIMA in linha for linha in fotos()[ARQUIVO_TRANSACIONAL]["schema_migracao"]
    )
    # Voltar só o código não serve: a versão anterior recusa o banco já migrado.
    recusa = subir("v1.0.0", "nao-grava")
    assert recusa.returncode != 0 and "MigracaoDivergente" in recusa.stderr

    script("reverter.sh")

    assert (raiz / "atual").resolve() == (raiz / "v1.0.0").resolve()
    assert fotos() == antes
    for nome in antes:
        conferir_integridade(pasta / nome)
    assert subir("atual", "de-volta").returncode == 0
