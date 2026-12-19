"""Fases `paralela` e `serie` do pytest (issue #124): a marca `serie` separa os testes."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"


def _conftest():
    spec = importlib.util.spec_from_file_location("conftest_fases", CONFTEST)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class Item:
    def __init__(self, nome: str, serie: bool) -> None:
        self.nome, self.serie = nome, serie

    def get_closest_marker(self, nome: str):
        return object() if nome == "serie" and self.serie else None


ITENS = [Item("a", False), Item("b", True), Item("c", False), Item("d", True)]


@pytest.mark.parametrize("fase", [None, ""])
def test_sem_fase_todos_os_testes_rodam(fase):
    mantidos, descartados = _conftest().filtrar_por_fase(fase, ITENS)
    assert [i.nome for i in mantidos] == ["a", "b", "c", "d"]
    assert descartados == []


def test_fase_paralela_deixa_so_os_testes_sem_a_marca_serie():
    mantidos, descartados = _conftest().filtrar_por_fase("paralela", ITENS)
    assert [i.nome for i in mantidos] == ["a", "c"]
    assert [i.nome for i in descartados] == ["b", "d"]


def test_fase_serie_deixa_so_os_testes_com_a_marca_serie():
    mantidos, descartados = _conftest().filtrar_por_fase("serie", ITENS)
    assert [i.nome for i in mantidos] == ["b", "d"]
    assert [i.nome for i in descartados] == ["a", "c"]


@pytest.mark.parametrize("fase", ["Paralela", "SERIE", "serial", "1", " serie", "x"])
def test_fase_desconhecida_reprova(fase):
    with pytest.raises(pytest.UsageError, match="SIFT_PYTEST_FASE inválida"):
        _conftest().filtrar_por_fase(fase, ITENS)


@pytest.mark.parametrize(
    ("fase", "esperado"),
    [
        ("", "2 passed"),
        ("paralela", "1 passed, 1 deselected"),
        ("serie", "1 passed, 1 deselected"),
    ],
)
def test_pytest_real_aplica_a_fase_pela_variavel_de_ambiente(tmp_path, fase, esperado):
    (tmp_path / "conftest.py").write_bytes(CONFTEST.read_bytes())
    (tmp_path / "test_amostra.py").write_text(
        "import pytest\n\n\ndef test_livre():\n    pass\n\n\n"
        "@pytest.mark.serie\ndef test_relogio():\n    pass\n",
        encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if k != "SIFT_PYTEST_FASE"}
    if fase:
        env["SIFT_PYTEST_FASE"] = fase
    resultado = subprocess.run(  # noqa: S603 — pytest do próprio ambiente em pasta temporária.
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert esperado in resultado.stdout
