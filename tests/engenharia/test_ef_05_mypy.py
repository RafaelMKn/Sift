"""Contratos do mypy gradual observados pelos comandos públicos."""

import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_05"
LISTA = "qualidade/mypy-estritos.txt"


def executar(pasta, *args):
    return subprocess.run(  # noqa: S603 — executável da venv e argumentos do teste.
        [sys.executable, *args], cwd=pasta, capture_output=True, text=True, check=False
    )


def criar_modulos(raiz, nomes, fixture):
    """Grava a mesma fixture em cada módulo de um pacote raio_x sintético."""
    conteudo = (FIXTURES / fixture).read_text(encoding="utf-8")
    caminhos = {}
    for nome in sorted(nomes):
        partes = nome.split(".")
        pasta = raiz / "src"
        for parte in partes[:-1]:
            pasta /= parte
            pasta.mkdir(parents=True, exist_ok=True)
            (pasta / "__init__.py").touch()
        eh_pacote = any(outro.startswith(f"{nome}.") for outro in nomes)
        alvo = pasta / partes[-1] / "__init__.py" if eh_pacote else None
        alvo = alvo or pasta / f"{partes[-1]}.py"
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(conteudo, encoding="utf-8")
        caminhos[nome] = alvo.relative_to(raiz).as_posix()
    return caminhos


def rodar_mypy(raiz):
    return executar(
        raiz, "-m", "mypy", "--config-file", str(RAIZ / "mypy.ini"), "src/raio_x"
    )


def codigos(saida, caminho):
    """Códigos de erro que o mypy atribuiu a um arquivo."""
    return {
        linha.rsplit("[", 1)[1].rstrip("]")
        for linha in saida.splitlines()
        if linha.startswith(f"{caminho}:") and ": error:" in linha
    }


def test_mypy_reprova_tipo_errado_e_funcao_sem_anotacao_em_modulo_estrito(tmp_path):
    # Os três últimos não existem no pacote: nascem estritos sem editar o mypy.ini.
    nomes = (
        "raio_x.web.exemplo",
        "raio_x.modulo_novo",
        "raio_x.pacote_novo.regras",
        "raio_x.db.novo",
    )
    configuracao = (RAIZ / "mypy.ini").read_text(encoding="utf-8")
    assert not [nome for nome in nomes if nome in configuracao]

    criar_modulos(tmp_path, nomes, "mypy-ok.py.txt")
    ok = rodar_mypy(tmp_path)
    assert ok.returncode == 0 and not ok.stderr, ok.stdout + ok.stderr

    caminhos = criar_modulos(tmp_path, nomes, "mypy-canario.py.txt")
    canario = rodar_mypy(tmp_path)
    assert canario.returncode == 1 and not canario.stderr, (
        canario.stdout + canario.stderr
    )
    assert {nome: codigos(canario.stdout, caminhos[nome]) for nome in nomes} == {
        nome: {"return-value", "no-untyped-def"} for nome in nomes
    }


def test_mypy_mantem_o_nivel_de_cada_modulo_legado(tmp_path):
    verificador = runpy.run_path(str(RAIZ / "scripts" / "checar-mypy-estritos.py"))
    promovidos = verificador["modulos"]((RAIZ / LISTA).read_text(encoding="utf-8"))
    legados = verificador["LEGADOS"] - promovidos
    assert legados

    caminhos = criar_modulos(tmp_path, legados, "mypy-canario.py.txt")
    resultado = rodar_mypy(tmp_path)
    # Gradual: aponta o retorno errado e aceita a função sem anotação.
    # `coleta` silencia tudo, pelo motivo registrado no mypy.ini.
    assert {nome: codigos(resultado.stdout, caminhos[nome]) for nome in legados} == {
        nome: set() if nome == "raio_x.coleta" else {"return-value"} for nome in legados
    }, resultado.stdout + resultado.stderr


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


@pytest.mark.parametrize(
    ("trecho", "troca", "diagnostico"),
    [
        pytest.param(
            "[mypy-extruct.*",
            "[mypy-raio_x.web.app]\nignore_errors = True\n\n[mypy-extruct.*",
            "Configuração não estrita para raio_x.web.app: ignore_errors",
            id="secao-propria-silencia",
        ),
        pytest.param(
            "[mypy-raio_x,",
            "[mypy-raio_x,raio_x.web.app,",
            "Configuração não estrita para raio_x.web.app: disallow_any_generics",
            id="estrito-na-linha-dos-legados",
        ),
        pytest.param(
            "disallow_untyped_defs = True",
            "disallow_untyped_defs = False",
            "Configuração não estrita para raio_x.web.app: disallow_untyped_defs",
            id="secao-padrao-afrouxada",
        ),
        pytest.param(
            "[mypy]\n",
            "[mypy]\nexclude = src/raio_x/web/\n",
            "Não exclua módulos do pacote no mypy.ini.",
            id="exclusao",
        ),
    ],
)
def test_lista_estrita_reprova_configuracao_que_afrouxa(
    tmp_path, trecho, troca, diagnostico
):
    original = (RAIZ / "mypy.ini").read_text(encoding="utf-8")
    assert original.count(trecho) == 1
    config = tmp_path / "mypy.ini"
    config.write_text(original.replace(trecho, troca), encoding="utf-8")
    resultado = executar(
        RAIZ, "scripts/checar-mypy-estritos.py", "--config", str(config)
    )
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert diagnostico in resultado.stderr


def copiar_repositorio(destino):
    """Copia o que o verificador lê para um repositório local sem origin/main."""
    git = shutil.which("git")
    assert git
    subprocess.run([git, "init", "-q", str(destino)], check=True)  # noqa: S603 — repo local sintético.
    for nome in ("scripts/checar-mypy-estritos.py", LISTA, "mypy.ini"):
        alvo = destino / nome
        alvo.parent.mkdir(exist_ok=True)
        shutil.copyfile(RAIZ / nome, alvo)
    shutil.copytree(
        RAIZ / "src", destino / "src", ignore=shutil.ignore_patterns("__pycache__")
    )


def test_modulo_novo_entra_so_na_lista_estrita(tmp_path):
    copiar_repositorio(tmp_path)
    novo = "raio_x.modulo_novo"
    shutil.copyfile(
        FIXTURES / "mypy-ok.py.txt", tmp_path / "src" / "raio_x" / "modulo_novo.py"
    )
    lista = tmp_path / LISTA
    config = tmp_path / "mypy.ini"

    def checar():
        return executar(tmp_path, "scripts/checar-mypy-estritos.py")

    fora = checar()
    assert fora.returncode == 1, fora.stdout + fora.stderr
    assert fora.stderr.splitlines() == [f"Módulo novo fora da lista estrita: {novo}"]

    lista.write_text(lista.read_text(encoding="utf-8") + f"{novo}\n", encoding="utf-8")
    dentro = checar()
    assert dentro.returncode == 0, dentro.stdout + dentro.stderr

    # Declarar o módulo novo como legado no mypy.ini não o dispensa do modo estrito.
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "[mypy-raio_x,", f"[mypy-raio_x,{novo},"
        ),
        encoding="utf-8",
    )
    legado = checar()
    assert legado.returncode == 1, legado.stdout + legado.stderr
    assert f"Configuração não estrita para {novo}: " in legado.stderr


def test_lista_estrita_sem_origin_main_faz_bootstrap_explicito(tmp_path):
    copiar_repositorio(tmp_path)
    resultado = executar(tmp_path, "scripts/checar-mypy-estritos.py")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "Bootstrap" in resultado.stdout and "origin/main" in resultado.stdout
