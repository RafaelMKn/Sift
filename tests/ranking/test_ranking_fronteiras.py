"""O pacote só importa o permitido e não usa float (#316)."""

import ast
import socket
import time
from pathlib import Path

import pytest
from ranking_sintetico import POLITICA, candidato

from raio_x.ranking import ranquear

ARQUIVOS = sorted(
    (Path(__file__).resolve().parents[2] / "src" / "raio_x" / "ranking").glob("*.py")
)
DA_BIBLIOTECA_PADRAO = {
    "collections",
    "dataclasses",
    "decimal",
    "enum",
    "json",
    "pathlib",
    "typing",
}
DO_SIFT = {"raio_x.empresas", "raio_x.erros"}
# A porta e o serviço de gravação (#433) identificam e datam o que gravam; o relógio vem de quem
# chama. O cálculo continua sem isso, e `float` segue proibido em todo o pacote.
DA_GRAVACAO = {
    "armazenamento.py": {"raio_x.observacoes"},
    "servico.py": {
        "contextlib",
        "datetime",
        "hashlib",
        "uuid",
        "raio_x.observacoes",
    },
}


def _importados(arvore: ast.AST) -> set[str]:
    nomes: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            nomes.update(alias.name for alias in no.names)
        elif isinstance(no, ast.ImportFrom):
            nomes.add("." * no.level + (no.module or ""))
    return nomes


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda a: a.name)
def test_issue_316_so_importa_o_permitido_e_nao_usa_float(arquivo: Path) -> None:
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    extra = DA_GRAVACAO.get(arquivo.name, set())
    for nome in _importados(arvore):
        assert (
            nome in extra
            or nome.split(".")[0] in DA_BIBLIOTECA_PADRAO
            or nome in DO_SIFT
            or nome.startswith("raio_x.ranking.")
        ), nome
    for no in ast.walk(arvore):
        assert not (isinstance(no, ast.Constant) and isinstance(no.value, float))
        assert not (isinstance(no, ast.Name) and no.id == "float")


def test_issue_316_o_pacote_tem_os_modulos_conferidos() -> None:
    assert {a.stem for a in ARQUIVOS} >= {"configuracao", "erros", "motor", "tipos"}


def test_issue_316_ranquear_nao_abre_rede_nem_le_relogio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def proibido(*args: object, **kwargs: object) -> None:
        raise AssertionError("o ranking não usa rede nem relógio")

    monkeypatch.setattr(socket, "socket", proibido)
    monkeypatch.setattr(time, "time", proibido)
    assert ranquear(POLITICA, [candidato("a")]).ordem
