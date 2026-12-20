"""Id da planilha só com dígitos ASCII no nome do `.md` e na ordem da fila (#206, depois da #188).

`str.isdigit()` aceita `²`, e `int()` recusa esse caractere com `ValueError`. Um dígito decimal
de outro sistema (arábico-índico, largura total) passa no `isdigit()`, `int()` o converte e o
id colide com o id ASCII de mesmo valor. Id fora do formato ASCII segue o caminho do id não
numérico. Os dígitos aparecem como escapes, e todos os valores são sintéticos.
"""

import ast
from pathlib import Path

import pytest

import raio_x
from raio_x.pipeline import _nome_md, salvar_coleta
from raio_x.web.dados import _id_ordem, montar_fila

SOBRESCRITO = chr(0x00B2)  # `²`
ARABICO_3 = chr(0x0663)  # arábico-índico 3
ARABICO_EST_3 = chr(0x06F3)  # arábico-índico estendido 3
LARGURA_3 = chr(0xFF13)  # largura total 3

# (id não ASCII, id ASCII de mesmo valor que ele não pode igualar)
NAO_ASCII = [
    pytest.param(SOBRESCRITO, "2", id="sobrescrito"),
    pytest.param(ARABICO_3, "3", id="arabico"),
    pytest.param(ARABICO_EST_3, "3", id="arabico_estendido"),
    pytest.param(LARGURA_3, "3", id="largura_total"),
    pytest.param(f"1{ARABICO_3}", "13", id="arabico_depois_de_ascii"),
    pytest.param(f"{LARGURA_3}{LARGURA_3}", "33", id="largura_total_dois_digitos"),
]


# ------------------------------------------------- ids ASCII: mesmos nomes e mesma ordem
@pytest.mark.parametrize(
    ("id_", "nome"),
    [
        ("0", "000.md"),
        ("7", "007.md"),
        ("12", "012.md"),
        ("123", "123.md"),
        ("1234", "1234.md"),
        ("abc", "abc.md"),
        ("a1", "a1.md"),
        ("1a", "1a.md"),
        ("", ".md"),
    ],
)
def test_issue_206_nome_md_de_id_ascii_nao_muda(id_: str, nome: str) -> None:
    assert _nome_md(id_) == nome


def test_issue_206_nome_md_aceita_id_inteiro_como_antes() -> None:
    assert _nome_md(7) == "007.md"


def test_issue_206_ordem_de_ids_ascii_nao_muda() -> None:
    ids = ["10", "2", "b", "1", "a", "100", "01"]
    assert sorted(ids, key=_id_ordem) == ["01", "1", "2", "10", "100", "a", "b"]
    assert _id_ordem("7") == (0, 7, "7")
    assert _id_ordem("abc") == (1, 0, "abc")


# ----------------------------------------- ids não ASCII: sem ValueError e sem colisão
@pytest.mark.parametrize(("estranho", "ascii_igual"), NAO_ASCII)
def test_issue_206_nome_md_nao_ascii_nao_quebra_nem_colide(
    estranho: str, ascii_igual: str
) -> None:
    nome = _nome_md(estranho)
    assert nome == f"{estranho}.md"  # caminho do id não numérico
    assert nome != _nome_md(ascii_igual)


@pytest.mark.parametrize(("estranho", "ascii_igual"), NAO_ASCII)
def test_issue_206_id_ordem_nao_ascii_nao_quebra_nem_colide(
    estranho: str, ascii_igual: str
) -> None:
    assert _id_ordem(estranho) == (1, 0, estranho)  # grupo dos ids não numéricos
    assert _id_ordem(estranho) != _id_ordem(ascii_igual)


@pytest.mark.parametrize(("estranho", "ascii_igual"), NAO_ASCII)
def test_issue_206_salvar_coleta_grava_dois_arquivos_distintos(
    tmp_path: Path, estranho: str, ascii_igual: str
) -> None:
    registros = [
        {"id": ascii_igual, "evidencia": {"markdown": "ascii"}},
        {"id": estranho, "evidencia": {"markdown": "estranho"}},
    ]
    salvar_coleta(registros, tmp_path)
    arquivos = {
        p.name: p.read_text(encoding="utf-8") for p in (tmp_path / "md").iterdir()
    }
    assert arquivos == {_nome_md(ascii_igual): "ascii", f"{estranho}.md": "estranho"}


@pytest.mark.parametrize(("estranho", "ascii_igual"), NAO_ASCII)
def test_issue_206_fila_ordena_sem_quebrar_e_sem_colidir(
    estranho: str, ascii_igual: str
) -> None:
    fila = montar_fila(
        [
            {"id": estranho, "status_coleta": "ok"},
            {"id": "texto", "status_coleta": "ok"},
            {"id": ascii_igual, "status_coleta": "ok"},
        ]
    )
    # numéricos ASCII primeiro, depois os demais em ordem de texto
    esperado = [ascii_igual, *sorted(["texto", estranho])]
    assert [loja["id"] for loja in fila] == esperado


def test_issue_206_fila_com_ids_ascii_mantem_a_ordem_numerica() -> None:
    fila = montar_fila(
        [{"id": i, "status_coleta": "ok"} for i in ["10", "9", "x", "2", "1"]]
    )
    assert [loja["id"] for loja in fila] == ["1", "2", "9", "10", "x"]


# ------------------------------------- canário: `isdigit()` sem `isascii()` nos dois pontos
_RAIZ = Path(raio_x.__file__).parent
_MODULOS = ("pipeline.py", "web/dados.py")


def _chamadas(no: ast.AST, atributo: str) -> list[ast.Call]:
    return [
        n
        for n in ast.walk(no)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == atributo
    ]


def _isdigit_sem_isascii(arquivo: Path) -> list[int]:
    """Linhas com `.isdigit()` numa função que não chama `.isascii()` (nem no nível do módulo)."""
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    achados = []
    funcoes = [
        n
        for n in ast.walk(arvore)
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    for funcao in funcoes:
        if _chamadas(funcao, "isascii"):
            continue
        achados += [c.lineno for c in _chamadas(funcao, "isdigit")]
    dentro = {c.lineno for f in funcoes for c in _chamadas(f, "isdigit")}
    achados += [
        c.lineno for c in _chamadas(arvore, "isdigit") if c.lineno not in dentro
    ]
    return sorted(achados)


@pytest.mark.parametrize("modulo", _MODULOS)
def test_issue_206_isdigit_dos_dois_pontos_vem_com_isascii(modulo: str) -> None:
    assert _isdigit_sem_isascii(_RAIZ / modulo) == []


def test_issue_206_o_canario_enxerga_isdigit_sem_isascii(tmp_path: Path) -> None:
    ruim = tmp_path / "ruim.py"
    ruim.write_text(
        "def f(x):\n    return x.isdigit()\n\nY = 'a'.isdigit()\n", encoding="utf-8"
    )
    bom = tmp_path / "bom.py"
    bom.write_text(
        "def f(x):\n    return x.isascii() and x.isdigit()\n", encoding="utf-8"
    )
    assert _isdigit_sem_isascii(ruim) == [2, 4]
    assert _isdigit_sem_isascii(bom) == []
