"""O mapa da bateria adversarial (#323) só cita teste que existe e que roda no CI."""

import ast
import importlib.util
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
MAPA = RAIZ / "docs" / "engenharia" / "bateria-adversarial.md"
CASOS = (
    "SSRF",
    "DNS",
    "Redirecionamento",
    "Sub-recursos",
    "Conteúdo hostil",
    "Injeção em CSV",
    "Segredos",
    "Tempo esgotado",
    "403 e 429",
    "Ciclos",
    "Reinício",
    "Concorrência",
    "Cancelamento",
    "Ausência de IA",
    "Rotas antigas",
    "Backup, restauração e volta de versão",
)
CITACAO = re.compile(r"^- `(?P<arquivo>tests/[^`]+\.py)::(?P<teste>\w+)`: \S", re.M)
# Marcas que tiram o teste da seleção padrão do pytest (`docs/engenharia/testes.md`) ou o pulam.
FORA_DO_CI = re.compile(r"\bmark\.(?:rede|llm|e2e|skip|skipif|xfail)\b")


def _testes_do_ci(arquivo: Path) -> set[str]:
    """Os testes do módulo que a seleção padrão roda; vazio se o módulo não existe."""
    if not arquivo.is_file():
        return set()
    corpo = ast.parse(arquivo.read_text(encoding="utf-8")).body
    funcoes = ast.FunctionDef | ast.AsyncFunctionDef
    if any(isinstance(n, ast.Assign | ast.AnnAssign) and _fora_do_ci(n) for n in corpo):
        return set()  # `pytestmark` do módulo, com ou sem anotação de tipo.
    if any(_pula(n) for n in corpo if not isinstance(n, funcoes | ast.ClassDef)):
        return set()  # `pytest.skip` ou `importorskip` ao importar o módulo.
    return {
        n.name
        for n in corpo
        if isinstance(n, funcoes)
        and n.name.startswith("test_")
        and not any(map(_fora_do_ci, n.decorator_list))
        and not _pula(n)
    }


def _fora_do_ci(no: ast.AST) -> bool:
    return FORA_DO_CI.search(ast.unparse(no)) is not None


def _pula(no: ast.AST) -> bool:
    """`pytest.skip()`, ou `importorskip` de módulo que este ambiente não tem."""
    for chamada in ast.walk(no):
        if not isinstance(chamada, ast.Call):
            continue
        nome = ast.unparse(chamada.func)
        if nome == "pytest.skip":
            return True
        if nome == "pytest.importorskip" and not _instalado(chamada.args):
            return True
    return False


def _instalado(args: list[ast.expr]) -> bool:
    """O módulo citado por extenso existe; nome calculado não dá para conferir."""
    if not args or not isinstance(args[0], ast.Constant):
        return False
    try:
        return importlib.util.find_spec(args[0].value) is not None
    except ModuleNotFoundError:  # o pacote pai de um nome com ponto.
        return False


def problemas(texto: str, raiz: Path = RAIZ) -> list[str]:
    """Caso ausente ou sem teste, linha fora do formato e citação que não roda no CI."""
    mapa = texto.partition("\n## Casos e testes\n")[2].partition("\n## ")[0]
    secoes = {
        titulo.strip(): corpo
        for titulo, _, corpo in (s.partition("\n") for s in mapa.split("\n### ")[1:])
    }
    achados = [f"caso fora da lista: {t}" for t in secoes if t not in CASOS]
    for caso in CASOS:
        corpo = secoes.get(caso, "")
        citados = [(m["arquivo"], m["teste"]) for m in CITACAO.finditer(corpo)]
        if not citados:
            achados.append(f"caso sem teste citado: {caso}")
        if len(citados) != len(re.findall(r"^- ", corpo, re.M)):
            achados.append(f"linha fora do formato: {caso}")
        achados += [
            f"teste que não roda no CI: {arquivo}::{teste}"
            for arquivo, teste in citados
            if teste not in _testes_do_ci(raiz / arquivo)
        ]
    return achados


def test_o_mapa_cobre_todos_os_casos_com_testes_que_rodam_no_ci():
    assert problemas(MAPA.read_text(encoding="utf-8")) == []


def _mapa(citacao: str) -> str:
    linhas = [f"### {caso}\n\n- `{citacao}`: prova.\n" for caso in CASOS]
    return "# Mapa\n\n## Casos e testes\n\n" + "\n".join(linhas) + "\n## Lacunas\n"


def test_canario_o_mapa_errado_e_reprovado(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(
        "import pytest\n\ndef test_bom(): pass\n\n"
        "@pytest.mark.rede\ndef test_manual(): pass\n\ndef apoio(): pass\n",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_llm.py").write_text(
        "import pytest\npytestmark = [pytest.mark.llm]\n\ndef test_bom(): pass\n",
        encoding="utf-8",
    )
    # As formas de pular um teste citado (#323); o par aceito usa um extra instalado.
    pulos = {
        "skipif": '@pytest.mark.skipif(True, reason="x")\ndef test_bom(): pass\n',
        "corpo": "def test_bom():\n    pytest.skip()\n",
        "importorskip": 'pytest.importorskip("modulo_ausente")\ndef test_bom(): pass\n',
        "no_corpo": 'def test_bom():\n    pytest.importorskip("pacote_ausente.sub")\n',
        "anotado": "pytestmark: list = [pytest.mark.skip]\ndef test_bom(): pass\n",
    }
    for forma, fonte in pulos.items():
        (tmp_path / "tests" / f"test_{forma}.py").write_text(
            f"import pytest\n{fonte}", encoding="utf-8"
        )
        citacao = f"tests/test_{forma}.py::test_bom"
        assert problemas(_mapa(citacao), tmp_path) == [
            f"teste que não roda no CI: {citacao}"
        ] * len(CASOS), forma
    (tmp_path / "tests" / "test_extra.py").write_text(
        'import pytest\npytest.importorskip("fastapi")\n'
        'def test_bom():\n    pytest.importorskip("fastapi")\n',
        encoding="utf-8",
    )
    assert problemas(_mapa("tests/test_extra.py::test_bom"), tmp_path) == []

    bom = _mapa("tests/test_a.py::test_bom")
    assert problemas(bom, tmp_path) == []

    for ruim in ("a.py::test_sumiu", "a.py::test_manual", "a.py::apoio"):
        achados = problemas(_mapa(f"tests/test_{ruim}"), tmp_path)
        assert achados == [f"teste que não roda no CI: tests/test_{ruim}"] * len(CASOS)
    for modulo in (
        "llm",
        "ausente",
    ):  # marca no módulo inteiro; arquivo que não existe.
        assert len(problemas(_mapa(f"tests/test_{modulo}.py::test_bom"), tmp_path)) == (
            len(CASOS)
        )
    assert problemas(bom.replace("### DNS\n", "### Outro\n"), tmp_path) == [
        "caso fora da lista: Outro",
        "caso sem teste citado: DNS",
    ]
    sem_formato = bom.replace("### DNS\n", "### DNS\n\n- só uma promessa\n")
    assert problemas(sem_formato, tmp_path) == ["linha fora do formato: DNS"]
