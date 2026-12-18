"""EF.15: nenhuma escrita direta de JSON em `src/raio_x` fora do helper atômico.

O check é este teste (roda em `./verificar.sh py` e no CI): varre o AST de `src/raio_x`
atrás de `json.dump(...)` e de `write_text/write_bytes(... json.dumps(...) ...)`. Quem
precisar gravar JSON usa `raio_x.arquivos.gravar_json_atomico`. Os desvios que já
existiam estão listados nominalmente em LINHA_DE_BASE; a lista só pode encolher.
"""

import ast
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_15"

# (arquivo, função) -> motivo. Entrada nova aqui exige justificativa na revisão do PR.
LINHA_DE_BASE = {
    ("src/raio_x/coleta.py", "_salvar"): (
        "caminho legado de `python -m raio_x.coleta`; dono do arquivo é o EF.09. "
        "A coleta oficial grava por pipeline.salvar_coleta (atômico)."
    ),
    ("src/raio_x/guardrails_crawl.py", "main"): (
        "relatório de diagnóstico para um caminho dado pelo usuário, fora de saida/."
    ),
    ("src/raio_x/zona_abertura.py", "rodar"): (
        "zona_abertura_resultado.json: artefato de diagnóstico descartável, fora de saida/."
    ),
}


def _chama(no: ast.AST, *nomes: str) -> bool:
    return (
        isinstance(no, ast.Call)
        and isinstance(no.func, ast.Attribute)
        and no.func.attr in nomes
    )


def _e_json_dumps(no: ast.AST) -> bool:
    return (
        _chama(no, "dumps")
        and isinstance(no.func.value, ast.Name)  # type: ignore[attr-defined]
        and no.func.value.id == "json"  # type: ignore[attr-defined]
    )


def escritas_diretas(codigo: str) -> list[tuple[str, int]]:
    """[(função, linha)] das escritas diretas de JSON em `codigo`."""
    achadas: list[tuple[str, int]] = []

    class Visitante(ast.NodeVisitor):
        def __init__(self) -> None:
            self.pilha = ["<modulo>"]

        def visit_FunctionDef(self, no: ast.FunctionDef) -> None:
            self.pilha.append(no.name)
            self.generic_visit(no)
            self.pilha.pop()

        visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

        def visit_Call(self, no: ast.Call) -> None:
            direto = _chama(no, "dump") and getattr(no.func.value, "id", "") == "json"  # type: ignore[attr-defined]
            via_texto = _chama(no, "write_text", "write_bytes") and any(
                _e_json_dumps(sub) for arg in no.args for sub in ast.walk(arg)
            )
            if direto or via_texto:
                achadas.append((self.pilha[-1], no.lineno))
            self.generic_visit(no)

    Visitante().visit(ast.parse(codigo))
    return achadas


def test_canario_escrita_direta_e_detectada_e_o_helper_passa():
    canario = escritas_diretas((FIXTURES / "escrita_direta.py.txt").read_text("utf-8"))
    assert [f for f, _ in canario] == ["salvar", "salvar_com_dump"]

    conforme = escritas_diretas(
        (FIXTURES / "escrita_atomica.py.txt").read_text("utf-8")
    )
    assert conforme == []


def test_src_nao_grava_json_direto_fora_da_linha_de_base():
    encontrados = {}
    for arquivo in sorted((RAIZ / "src" / "raio_x").rglob("*.py")):
        rel = arquivo.relative_to(RAIZ).as_posix()
        if rel == "src/raio_x/arquivos.py":
            continue  # o próprio helper
        for funcao, linha in escritas_diretas(arquivo.read_text(encoding="utf-8")):
            encontrados[(rel, funcao)] = linha

    novos = sorted(set(encontrados) - set(LINHA_DE_BASE))
    assert not novos, (
        "Escrita direta de JSON; use raio_x.arquivos.gravar_json_atomico: "
        + ", ".join(f"{a}:{encontrados[(a, f)]} ({f})" for a, f in novos)
    )
    resolvidos = sorted(set(LINHA_DE_BASE) - set(encontrados))
    assert not resolvidos, f"Remova da LINHA_DE_BASE o que foi corrigido: {resolvidos}"


def test_helper_gera_json_valido_com_versao(tmp_path):
    from raio_x.arquivos import gravar_json_atomico

    alvo = tmp_path / "workspace" / "x.json"
    gravar_json_atomico(alvo, {"k": 1}, versao_esquema=1)
    assert json.loads(alvo.read_text(encoding="utf-8")) == {"versao_esquema": 1, "k": 1}


# ------------------------------------------------------------------ workspace_id (ADR 0008)
MIGRACOES = RAIZ / "src" / "raio_x" / "db" / "migrations"
# Tabelas anteriores ao EF.15, sem `workspace_id`. Só encolhe: uma migração futura esvazia isto.
LEGADO_SEM_WORKSPACE = "0001_schema"
_CRIA_TABELA = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<nome>[\w.\"]+)\s*\((?P<corpo>.*?)\n\)\s*;",
    re.IGNORECASE | re.DOTALL,
)


def tabelas_sem_workspace_id(sql: str) -> list[str]:
    sem_comentarios = re.sub(r"--[^\n]*", "", sql)
    return [
        m["nome"]
        for m in _CRIA_TABELA.finditer(sem_comentarios)
        if not re.search(r"\bworkspace_id\b", m["corpo"], re.IGNORECASE)
    ]


def test_canario_tabela_nova_sem_workspace_id_e_detectada():
    canario = (FIXTURES / "0002_sem_workspace.sql.txt").read_text("utf-8")
    assert tabelas_sem_workspace_id(canario) == ["cliente_novo"]
    conforme = (FIXTURES / "0002_com_workspace.sql.txt").read_text("utf-8")
    assert tabelas_sem_workspace_id(conforme) == []


def test_o_legado_0001_continua_sem_workspace_id_e_e_o_unico_isento():
    # Se o 0001 passar a ter workspace_id em todas as tabelas, remova a isenção.
    assert tabelas_sem_workspace_id(
        (MIGRACOES / f"{LEGADO_SEM_WORKSPACE}.sql").read_text("utf-8")
    )


def test_migracoes_novas_criam_tabelas_com_workspace_id():
    ruins = {
        arquivo.name: faltam
        for arquivo in sorted(MIGRACOES.glob("*.sql"))
        if arquivo.stem != LEGADO_SEM_WORKSPACE
        and (faltam := tabelas_sem_workspace_id(arquivo.read_text("utf-8")))
    }
    assert not ruins, f"Tabela nova sem workspace_id (ADR 0008): {ruins}"
