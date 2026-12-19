"""Os blocos de conferência da seção 7 de `migracao-beta.md` enxergam arquivo comum em `saida/banco/`.

O teste extrai os blocos `bash` do próprio documento e os executa numa `saida/` sintética:
só os dois bancos (e os auxiliares deles) ficam fora de `b0.sha`; uma nota comum em
`saida/banco/`, alterada depois da restauração, faz os dois comparadores sair com 1.
"""

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco

DOC = Path(__file__).resolve().parents[2] / "docs/engenharia/migracao-beta.md"
BLOCO = re.compile(r"^([ ]*)```bash\n(.*?)^[ ]*```", re.MULTILINE | re.DOTALL)

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("bash") is None,
    reason="os blocos do documento usam bash e GNU findutils",
)


def _sem_indentacao_da_cerca(recuo: str, corpo: str) -> str:
    """Como o renderizador: tira da cerca o recuo dela de cada linha que o tem."""
    return "".join(
        linha[len(recuo) :] if linha.startswith(recuo) else linha
        for linha in corpo.splitlines(keepends=True)
    )


def _bloco(marca: str) -> str:
    achados = [
        _sem_indentacao_da_cerca(recuo, corpo)
        for recuo, corpo in BLOCO.findall(DOC.read_text(encoding="utf-8"))
        if marca in corpo
    ]
    assert len(achados) == 1, f"bloco com {marca!r}: {len(achados)} no documento"
    return achados[0]


def _rodar(bloco: str, env: dict[str, str], cwd: Path):
    return subprocess.run(  # noqa: S603 — bash local, bloco do próprio documento, sem entrada externa.
        ["bash", "-c", bloco],  # noqa: S607 — bash do PATH do teste.
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def ambiente(tmp_path):
    """`saida/` com os dois bancos e uma nota comum em `banco/`; `sift` no PATH do bloco."""
    casa = tmp_path / "casa"
    casa.mkdir()
    saida = tmp_path / "trabalho" / "saida"
    saida.mkdir(parents=True)
    (saida / "resultado.json").write_text('{"dados": []}', encoding="utf-8")
    armazenamento = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    (saida / "banco" / "notas.txt").write_text(
        "nota de operacao v1\n", encoding="utf-8"
    )
    atalhos = tmp_path / "bin"
    atalhos.mkdir()
    sift = atalhos / "sift"
    sift.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" -m raio_x "$@"\n', encoding="utf-8"
    )
    sift.chmod(sift.stat().st_mode | stat.S_IXUSR)
    env = {
        "PATH": f"{atalhos}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(casa),
        "LC_ALL": "C",
    }
    yield saida, casa, env
    armazenamento.fechar()


def test_comparadores_da_secao_7_veem_arquivo_comum_em_banco(ambiente, tmp_path):
    saida, casa, env = ambiente
    trabalho = saida.parent

    passo0 = _rodar(_bloco("b0.sha.parcial"), env, trabalho)
    assert passo0.returncode == 0, passo0.stderr
    hashes = (casa / "backups-sift" / "b0.sha").read_bytes().split(b"\0")
    nomes = [h.split(b"  ", 1)[1].decode() for h in hashes if h]
    assert "./banco/notas.txt" in nomes  # arquivo comum de banco/ volta à comparação
    assert "./resultado.json" in nomes
    assert not [n for n in nomes if "sqlite3" in n]  # só os bancos e auxiliares saem

    restaurada = tmp_path / "restaurada"
    assert (
        cli.main(
            ["restaurar", str(casa / "backups-sift" / "b0.tar.gz"), str(restaurada)]
        )
        == 0
    )
    env = {**env, "SAIDA": str(restaurada)}
    alternativa = _bloco("B0SHA=")
    manifesto = _bloco("esperado.sha")

    # nota intacta depois da restauração: os dois blocos imprimem `igual` e saem com 0
    for bloco in (alternativa, manifesto):
        intacto = _rodar(bloco, env, trabalho)
        assert intacto.returncode == 0, intacto.stderr
        assert intacto.stdout.strip() == "igual"

    # nota comum alterada depois da restauração: os dois blocos saem com 1, sem `igual`
    (restaurada / "banco" / "notas.txt").write_text("nota alterada\n", encoding="utf-8")
    for bloco in (alternativa, manifesto):
        alterado = _rodar(bloco, env, trabalho)
        assert alterado.returncode == 1
        assert "igual" not in alterado.stdout
        assert "difere" in alterado.stderr
