import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts/gerar-openapi.py"
SNAPSHOT = RAIZ / "docs/api/openapi.json"
PLUGIN = RAIZ / "verificar.d/py-contratos.sh"
FIXTURES = Path(__file__).parent / "fixtures/ef_13"


def executar(*args):
    return subprocess.run(  # noqa: S603 — CLI local fixada, com argumentos do teste.
        [sys.executable, str(SCRIPT), *map(str, args)],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=False,
    )


def test_snapshot_confere_e_detecta_rota_nao_registrada(tmp_path):
    ok = executar("--check")
    assert ok.returncode == 0, ok.stderr

    desatualizado = tmp_path / "openapi.json"
    spec = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    del spec["paths"]["/api/status"]
    desatualizado.write_text(
        json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    falha = executar("--check", "--snapshot", desatualizado)
    assert falha.returncode == 1, falha.stderr
    assert "Atualize com `.venv/bin/python scripts/gerar-openapi.py`" in falha.stderr


def comparar(base, revisao, *opcoes):
    bash = shutil.which("bash")
    assert bash is not None
    return subprocess.run(  # noqa: S603 — plugin versionado e bash do ambiente.
        [bash, str(PLUGIN), "comparar-arquivos", str(base), str(revisao), *opcoes],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        check=False,
    )


def test_oasdiff_aceita_campo_opcional_e_bloqueia_remocao(tmp_path):
    base = FIXTURES / "openapi/base.json"
    revisao = tmp_path / "openapi.json"
    spec = json.loads(base.read_text(encoding="utf-8"))
    schema = spec["paths"]["/api/tarefas/{id}"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    schema["properties"]["progresso"] = {"type": "integer"}
    revisao.write_text(json.dumps(spec), encoding="utf-8")

    ok = comparar(base, revisao)
    assert ok.returncode == 0, ok.stdout + ok.stderr

    del schema["properties"]["estado"]
    schema["required"].remove("estado")
    revisao.write_text(json.dumps(spec), encoding="utf-8")

    falha = comparar(base, revisao)
    assert falha.returncode == 1, falha.stdout + falha.stderr
    assert "estado" in falha.stdout

    aprovado = comparar(base, revisao, "--aprovado")
    assert aprovado.returncode == 0, aprovado.stdout + aprovado.stderr
    assert "estado" in aprovado.stdout

    revisao.write_text("não é um documento OpenAPI", encoding="utf-8")
    assert comparar(base, revisao, "--aprovado").returncode != 0


def test_schemas_aceitam_exemplos_e_rejeitam_fixture_invalida():
    ok = executar("--validar-fixtures")
    assert ok.returncode == 0, ok.stderr
    assert "schema_lead/aguardando-conteudo.json" in ok.stdout
    assert "schema_saida_agente/raio-x.json" in ok.stdout

    falha = executar("--validar-fixtures", FIXTURES / "canario")
    assert falha.returncode == 1, falha.stdout + falha.stderr
    assert "crawl-invalido.json" in falha.stderr
    assert "$.crawl.conteudo_lido" in falha.stderr


def test_jsonschema_pertence_ao_extra_dev():
    extras = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["optional-dependencies"]
    assert any(
        dep == "jsonschema" or dep.startswith("jsonschema>=") for dep in extras["dev"]
    )
