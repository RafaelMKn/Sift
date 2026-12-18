"""EF.16: nada em `src/raio_x` contorna o log JSON com redação de segredos.

O check é este teste (roda em `./verificar.sh py` e no CI): varre o AST de `src/raio_x` atrás de
`traceback.print_exc/print_exception/print_stack` (imprimem a exceção crua em stderr),
`logging.basicConfig` (instala handler sem redação) e `logging.getLogger(...)` fora do
namespace literal `sift` (o handler JSON só está no logger `sift`). Use `logger.exception`
em um logger `sift.<área>`. Não há linha de base: o código atual não tem desvios.
"""

import ast
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
PROIBIDAS_TRACEBACK = {"print_exc", "print_exception", "print_stack"}


def _atributo(no: ast.AST) -> tuple[str, str] | None:
    if (
        isinstance(no, ast.Call)
        and isinstance(no.func, ast.Attribute)
        and isinstance(no.func.value, ast.Name)
    ):
        return no.func.value.id, no.func.attr
    return None


def _nome_do_logger_ok(chamada: ast.Call) -> bool:
    if len(chamada.args) != 1 or chamada.keywords:
        return False
    arg = chamada.args[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value == "sift" or arg.value.startswith("sift.")
    # NOME_LOGGER e f"{NOME_LOGGER}.x": a constante de raio_x.observabilidade vale "sift".
    if isinstance(arg, ast.Name):
        return arg.id == "NOME_LOGGER"
    return (
        isinstance(arg, ast.JoinedStr)
        and isinstance(arg.values[0], ast.FormattedValue)
        and isinstance(arg.values[0].value, ast.Name)
        and arg.values[0].value.id == "NOME_LOGGER"
    )


def violacoes(raiz: Path) -> list[str]:
    achados = []
    for arquivo in sorted(raiz.rglob("*.py")):
        rel = arquivo.relative_to(raiz).as_posix()
        for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
            par = _atributo(no)
            if par is None:
                continue
            modulo, funcao = par
            linha = f"{rel}:{no.lineno}"  # type: ignore[attr-defined]
            if modulo == "traceback" and funcao in PROIBIDAS_TRACEBACK:
                achados.append(f"{linha}: traceback.{funcao} imprime sem redação")
            elif modulo == "logging" and funcao == "basicConfig":
                achados.append(
                    f"{linha}: logging.basicConfig instala handler sem redação"
                )
            elif (
                modulo == "logging"
                and funcao == "getLogger"
                and not _nome_do_logger_ok(no)  # type: ignore[arg-type]
            ):
                achados.append(f"{linha}: logger fora do namespace 'sift'")
    return achados


def test_src_nao_contorna_o_log_json_com_redacao():
    assert violacoes(RAIZ / "src" / "raio_x") == []


def test_canario_e_reprovado_nos_tres_desvios(tmp_path):
    (tmp_path / "ok.py").write_text(
        "import logging, traceback\n"
        'LOG = logging.getLogger("sift.area")\n'
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except Exception:\n"
        '        LOG.exception("falhou")\n',
        encoding="utf-8",
    )
    assert violacoes(tmp_path) == []

    (tmp_path / "ruim.py").write_text(
        "import logging, traceback\n"
        "logging.basicConfig()\n"
        "OUTRO = logging.getLogger(__name__)\n"
        "RAIZ = logging.getLogger()\n"
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except Exception:\n"
        "        traceback.print_exc()\n",
        encoding="utf-8",
    )
    achados = violacoes(tmp_path)
    assert len(achados) == 4
    assert all(a.startswith("ruim.py:") for a in achados)
    assert any("basicConfig" in a for a in achados)
    assert any("print_exc" in a for a in achados)
    assert sum("namespace" in a for a in achados) == 2
