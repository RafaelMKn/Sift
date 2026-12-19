"""Exercita os contratos reais do import-linter em pacotes descartáveis."""

import os
import subprocess
import sys
from pathlib import Path
from shutil import copyfile, copytree, ignore_patterns

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_12"


def _lint(pasta: Path, contrato: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — executável da venv, config local e argumentos fixos.
        [
            str(Path(sys.executable).with_name("lint-imports")),
            "--no-cache",
            "--contract",
            contrato,
            ".importlinter",
        ],
        cwd=pasta,
        env={**os.environ, "PYTHONPATH": str(pasta)},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def pacote(tmp_path: Path) -> Path:
    copyfile(RAIZ / ".importlinter", tmp_path / ".importlinter")
    pacote = tmp_path / "raio_x"
    for modulo in (pacote / "web", pacote / "db"):
        modulo.mkdir(parents=True)
        (modulo / "__init__.py").touch()
    (pacote / "__init__.py").touch()
    (pacote / "pipeline.py").touch()
    return pacote


def test_web_pode_importar_aplicacao_mas_nao_db(pacote: Path) -> None:
    adaptador = pacote / "web" / "adaptador.py"
    adaptador.write_text("import raio_x.pipeline\n", encoding="utf-8")
    ok = _lint(pacote.parent, "web-sem-db")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "1 kept, 0 broken" in ok.stdout

    copyfile(FIXTURES / "web-db.py.txt", adaptador)
    falha = _lint(pacote.parent, "web-sem-db")
    assert falha.returncode == 1, falha.stdout + falha.stderr
    assert "raio_x.web.adaptador -> raio_x.db" in falha.stdout

    adaptador.write_text("import raio_x.pipeline\n", encoding="utf-8")
    copyfile(FIXTURES / "web-db.py.txt", pacote / "pipeline.py")
    indireto = _lint(pacote.parent, "web-sem-db")
    assert indireto.returncode == 1, indireto.stdout + indireto.stderr
    assert "raio_x.pipeline -> raio_x.db" in indireto.stdout


@pytest.fixture
def pacote_real(tmp_path: Path) -> Path:
    copyfile(RAIZ / ".importlinter", tmp_path / ".importlinter")
    return copytree(
        RAIZ / "src" / "raio_x",
        tmp_path / "raio_x",
        ignore=ignore_patterns("__pycache__"),
    )


def test_ciclo_entre_provedores_e_verificacao_nao_pode_voltar(
    pacote_real: Path,
) -> None:
    ok = _lint(pacote_real.parent, "sem-ciclos")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "1 kept, 0 broken" in ok.stdout

    with (pacote_real / "provedores_ia.py").open("a", encoding="utf-8") as modulo:
        modulo.write("\nimport raio_x.verificacao_evidencia\n")
    falha = _lint(pacote_real.parent, "sem-ciclos")
    assert falha.returncode == 1, falha.stdout + falha.stderr
    assert "No cycles are allowed in raio_x." in falha.stdout
    assert ".provedores_ia" in falha.stdout
    assert ".verificacao_evidencia" in falha.stdout


def test_dominio_nao_importa_aplicacao(pacote_real: Path) -> None:
    ok = _lint(pacote_real.parent, "camadas")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "1 kept, 0 broken" in ok.stdout

    with (pacote_real / "portfolio.py").open("a", encoding="utf-8") as modulo:
        modulo.write("\nimport raio_x.exportar\n")
    falha = _lint(pacote_real.parent, "camadas")
    assert falha.returncode == 1, falha.stdout + falha.stderr
    assert "raio_x.portfolio -> raio_x.exportar" in falha.stdout


def test_sanitizacao_nao_exporta_persistencia_ou_observabilidade() -> None:
    from raio_x import sanitizacao

    assert sanitizacao.sanitizar('```json\n{"ok": true}\n```') == {"ok": True}
    assert not hasattr(sanitizacao, "gravar_json_atomico")
    assert not hasattr(sanitizacao, "configurar_logging")

    from raio_x import arquivos, observabilidade

    assert callable(arquivos.gravar_json_atomico)
    assert callable(observabilidade.configurar_logging)


def test_web_nao_importa_o_catalogo_nem_indiretamente(pacote: Path) -> None:
    catalogo = pacote / "catalogo"
    catalogo.mkdir()
    (catalogo / "__init__.py").touch()
    adaptador = pacote / "web" / "adaptador.py"
    adaptador.write_text("import raio_x.pipeline\n", encoding="utf-8")
    ok = _lint(pacote.parent, "web-sem-catalogo")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "1 kept, 0 broken" in ok.stdout

    adaptador.write_text("import raio_x.catalogo\n", encoding="utf-8")
    direto = _lint(pacote.parent, "web-sem-catalogo")
    assert direto.returncode == 1, direto.stdout + direto.stderr
    assert "raio_x.web.adaptador -> raio_x.catalogo" in direto.stdout

    adaptador.write_text("import raio_x.pipeline\n", encoding="utf-8")
    (pacote / "pipeline.py").write_text("import raio_x.catalogo\n", encoding="utf-8")
    indireto = _lint(pacote.parent, "web-sem-catalogo")
    assert indireto.returncode == 1, indireto.stdout + indireto.stderr
    assert "raio_x.pipeline -> raio_x.catalogo" in indireto.stdout


def test_catalogo_fica_na_camada_de_infraestrutura(pacote_real: Path) -> None:
    ok = _lint(pacote_real.parent, "camadas")
    assert ok.returncode == 0, ok.stdout + ok.stderr

    with (pacote_real / "catalogo" / "modelo.py").open("a", encoding="utf-8") as modulo:
        modulo.write("\nimport raio_x.pipeline\n")
    falha = _lint(pacote_real.parent, "camadas")
    assert falha.returncode == 1, falha.stdout + falha.stderr
    assert "raio_x.catalogo.modelo -> raio_x.pipeline" in falha.stdout
