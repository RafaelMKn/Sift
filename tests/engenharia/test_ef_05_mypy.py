"""Contratos do mypy gradual observados pelos comandos públicos."""

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_05"


def executar(pasta, *args):
    return subprocess.run(  # noqa: S603 — executável da venv e argumentos do teste.
        [sys.executable, *args], cwd=pasta, capture_output=True, text=True, check=False
    )


def test_mypy_reprova_tipo_errado_e_funcao_sem_anotacao_em_modulo_estrito(tmp_path):
    pacote = tmp_path / "src" / "raio_x"
    web = pacote / "web"
    web.mkdir(parents=True)
    for pasta in (pacote, web):
        (pasta / "__init__.py").touch()
    modulo = web / "exemplo.py"

    def checar(nome):
        modulo.write_text(
            (FIXTURES / nome).read_text(encoding="utf-8"), encoding="utf-8"
        )
        return executar(
            tmp_path, "-m", "mypy", "--config-file", str(RAIZ / "mypy.ini"), str(modulo)
        )

    ok = checar("mypy-ok.py.txt")
    assert ok.returncode == 0 and not ok.stderr, ok.stdout + ok.stderr

    canario = checar("mypy-canario.py.txt")
    assert canario.returncode == 1 and not canario.stderr, (
        canario.stdout + canario.stderr
    )
    assert "[return-value]" in canario.stdout
    assert "[no-untyped-def]" in canario.stdout


def test_lista_estrita_so_cresce(tmp_path):
    lista_real = (RAIZ / "qualidade" / "mypy-estritos.txt").read_text(encoding="utf-8")
    referencia = FIXTURES / "estritos-referencia.txt"
    remocao = FIXTURES / "estritos-remocao.txt"
    removidos = set(referencia.read_text(encoding="utf-8").splitlines()) - set(
        remocao.read_text(encoding="utf-8").splitlines()
    )
    canario_lista = tmp_path / "lista-sem-modulo.txt"
    canario_lista.write_text(
        "\n".join(linha for linha in lista_real.splitlines() if linha not in removidos)
        + "\n",
        encoding="utf-8",
    )

    def checar(lista):
        return executar(
            RAIZ,
            "scripts/checar-mypy-estritos.py",
            "--lista",
            str(lista),
            "--referencia",
            str(referencia),
        )

    ok = checar(RAIZ / "qualidade" / "mypy-estritos.txt")
    assert ok.returncode == 0, ok.stdout + ok.stderr

    canario = checar(canario_lista)
    assert canario.returncode == 1, canario.stdout + canario.stderr
    assert "Módulo removido da lista estrita: raio_x.liberacao" in canario.stderr


def test_lista_estrita_reprova_override_que_silencia_erros(tmp_path):
    config = tmp_path / "mypy.ini"
    config.write_text(
        (RAIZ / "mypy.ini").read_text(encoding="utf-8")
        + "\n[mypy-raio_x.web.app]\nignore_errors = True\n",
        encoding="utf-8",
    )
    resultado = executar(
        RAIZ, "scripts/checar-mypy-estritos.py", "--config", str(config)
    )
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert (
        "Configuração não estrita para raio_x.web.app: ignore_errors"
        in resultado.stderr
    )


def test_lista_estrita_sem_origin_main_faz_bootstrap_explicito(tmp_path):
    import shutil

    git = shutil.which("git")
    assert git
    subprocess.run([git, "init", "-q", str(tmp_path)], check=True)  # noqa: S603 — repo local sintético.
    for nome in (
        "scripts/checar-mypy-estritos.py",
        "qualidade/mypy-estritos.txt",
        "mypy.ini",
    ):
        alvo = tmp_path / nome
        alvo.parent.mkdir(exist_ok=True)
        shutil.copyfile(RAIZ / nome, alvo)
    shutil.copytree(RAIZ / "src", tmp_path / "src")
    resultado = executar(tmp_path, "scripts/checar-mypy-estritos.py")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "Bootstrap" in resultado.stdout and "origin/main" in resultado.stdout
