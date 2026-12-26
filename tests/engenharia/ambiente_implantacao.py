"""Ambiente dos testes que chamam implantar.sh, reverter.sh e os scripts de staging (#363).

Os scripts leem do ambiente onde ficam os dados (SIFT_LOCAL_ROOT, SAIDA), a porta e outras opções, e o
runbook de operação manda exportar essas variáveis no terminal. Um teste que repassa o ambiente do
terminal faz backup e reversão nos dados de quem o roda. Aqui o ambiente parte do zero: do terminal vem
só o PATH, e cada teste declara o resto.
"""

import os
import tarfile
from pathlib import Path

import pytest

VARIAVEIS_DO_RUNBOOK = ("SIFT_LOCAL_ROOT", "SAIDA", "PORTA")
MARCADOR = b"dado-sintetico-do-operador"


def montar_ambiente(home: Path, **proprias: str) -> dict[str, str]:
    """Ambiente completo de um subprocesso. `home` é obrigatório: sem SIFT_LOCAL_ROOT, a raiz sai dele."""
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "LANG": "C.UTF-8",
        **proprias,
    }


class Operador:
    """Implantação sintética de um operador, com as variáveis do runbook exportadas ou ausentes."""

    def __init__(self, pasta: Path, monkeypatch: pytest.MonkeyPatch, exportar: bool):
        self.pasta = pasta
        raiz = pasta / "sift-local"
        lotes = raiz / "saida" / "lotes"
        lotes.mkdir(parents=True)
        (lotes / "historico.json").write_text(
            '{"versao_esquema": 1, "ativo": null, "lotes": []}\n', encoding="utf-8"
        )
        (raiz / "saida" / "nota.txt").write_bytes(MARCADOR)
        valores = (str(raiz), str(raiz / "saida"), "18999")
        for nome, valor in zip(VARIAVEIS_DO_RUNBOOK, valores, strict=True):
            if exportar:
                monkeypatch.setenv(nome, valor)
            else:
                monkeypatch.delenv(nome, raising=False)
        self.antes = self.retrato()

    def retrato(self) -> dict[str, tuple[int, int, bytes]]:
        """Inode, modo e bytes de tudo na pasta: pega troca por cópia idêntica e arquivo novo ao lado."""
        return {
            str(item.relative_to(self.pasta)): (
                item.stat().st_ino,
                item.stat().st_mode,
                item.read_bytes() if item.is_file() else b"",
            )
            for item in sorted(self.pasta.rglob("*"))
        }


def copias_do_operador(pasta: Path) -> list[str]:
    """Arquivos sob `pasta`, soltos ou dentro de um backup .tar.gz, com o conteúdo do operador."""
    achados = []
    for arquivo in (item for item in pasta.rglob("*") if item.is_file()):
        if arquivo.name.endswith(".tar.gz"):
            with tarfile.open(arquivo) as tar:
                conteudos = [tar.extractfile(m).read() for m in tar if m.isfile()]
        else:
            conteudos = [arquivo.read_bytes()]
        if any(MARCADOR in conteudo for conteudo in conteudos):
            achados.append(str(arquivo.relative_to(pasta)))
    return achados
