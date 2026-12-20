"""EF.09: menor privilégio no compose local e nos workflows.

Cada regra roda contra o arquivo real do repositório e contra um canário em
`fixtures/ef_09/`, que prova que o check falha quando a regra é violada.
"""

import re
from pathlib import Path

import pytest
import yaml


RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures") / "ef_09"

LOOPBACK = {"127.0.0.1", "::1"}
CHAVE_DE_CREDENCIAL = re.compile(r"PASSWORD|PASSWD|SECRET|TOKEN|KEY|USER|_DB$", re.I)
VALOR_DO_ENV = re.compile(r"^\$\{[A-Z_][A-Z0-9_]*:\?[^}]*\}$")
IMAGEM_POR_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


# ------------------------------------------------------------------ compose
def _ip_publicado(porta) -> str | None:
    """IP do host de uma entrada de `ports:` (sintaxe curta ou longa); None se omitido."""
    if isinstance(porta, dict):
        return porta.get("host_ip")
    texto = re.sub(r"/(tcp|udp)$", "", str(porta))
    if texto.startswith("["):
        return texto[1 : texto.index("]")]
    partes = texto.split(":")
    return partes[0] if len(partes) == 3 else None


def _variaveis(servico) -> dict:
    env = servico.get("environment") or {}
    if isinstance(env, list):
        pares = (item.partition("=") for item in env)
        return {chave: (valor if sep else None) for chave, sep, valor in pares}
    return env


def violacoes_compose(caminho: Path) -> list[str]:
    achados = []
    servicos = (yaml.safe_load(caminho.read_text(encoding="utf-8")) or {}).get(
        "services", {}
    )
    for nome, servico in servicos.items():
        if not IMAGEM_POR_DIGEST.search(str(servico.get("image", ""))):
            achados.append(f"{nome}: imagem sem digest sha256")
        for porta in servico.get("ports") or []:
            if _ip_publicado(porta) not in LOOPBACK:
                achados.append(f"{nome}: porta {porta!r} fora do loopback")
        for chave, valor in _variaveis(servico).items():
            if not CHAVE_DE_CREDENCIAL.search(chave) or valor is None:
                continue
            if not VALOR_DO_ENV.match(str(valor)):
                achados.append(
                    f"{nome}: {chave} literal ou com padrão (use ${{VAR:?}})"
                )
    return achados


def test_compose_do_repo_so_escuta_em_loopback_e_sem_segredo_literal():
    assert violacoes_compose(RAIZ / "db" / "docker-compose.yml") == []


def test_compose_canario_ok_passa():
    assert violacoes_compose(FIXTURES / "compose" / "ok.yml") == []


@pytest.mark.parametrize(
    ("arquivo", "trecho"),
    [
        ("porta-sem-host.yml", "fora do loopback"),
        ("porta-0000.yml", "fora do loopback"),
        ("senha-literal.yml", "POSTGRES_PASSWORD literal"),
        ("senha-literal-lista.yml", "POSTGRES_PASSWORD literal"),
        ("senha-com-padrao.yml", "POSTGRES_PASSWORD literal ou com padrão"),
        ("sem-digest.yml", "sem digest"),
    ],
)
def test_compose_canario_falha(arquivo, trecho):
    achados = violacoes_compose(FIXTURES / "compose" / arquivo)
    assert any(trecho in achado for achado in achados), achados


# ---------------------------------------------------------------- workflows
ESCOPOS = (
    "actions|attestations|checks|contents|deployments|discussions|id-token|issues"
    "|models|packages|pages|pull-requests|security-events|statuses"
)
CONCESSAO_WRITE = re.compile(rf"(?:^|[\s{{,])(?:{ESCOPOS}):\s*write(?=[\s,}}]|$)")


def violacoes_workflow(caminho: Path) -> list[str]:
    texto = caminho.read_text(encoding="utf-8")
    achados = []
    permissoes = (yaml.safe_load(texto) or {}).get("permissions")
    if permissoes is None:
        achados.append("sem `permissions` no topo")
    elif permissoes == "write-all" or "write-all" in texto:
        achados.append("`write-all` é proibido")
    elif isinstance(permissoes, dict) and "write" in permissoes.values():
        achados.append("`write` no topo: conceda por job")
    linhas = texto.splitlines()
    for numero, linha in enumerate(linhas):
        if not CONCESSAO_WRITE.search(linha):
            continue
        anterior = linhas[numero - 1].strip() if numero else ""
        if "#" not in linha and not anterior.startswith("#"):
            achados.append(
                f"linha {numero + 1}: `write` sem justificativa em comentário"
            )
    return achados


def test_workflows_do_repo_tem_permissoes_minimas_justificadas():
    arquivos = sorted((RAIZ / ".github" / "workflows").glob("*.yml"))
    assert arquivos
    achados = {a.name: violacoes_workflow(a) for a in arquivos}
    assert {nome: v for nome, v in achados.items() if v} == {}


def test_workflow_canario_ok_passa():
    assert violacoes_workflow(FIXTURES / "workflows" / "ok.yml") == []


@pytest.mark.parametrize(
    ("arquivo", "trecho"),
    [
        ("sem-permissions.yml", "sem `permissions`"),
        ("write-sem-justificativa.yml", "linha 9: `write` sem justificativa"),
        ("write-comentario-distante.yml", "linha 11: `write` sem justificativa"),
        ("write-em-linha.yml", "linha 7: `write` sem justificativa"),
        ("write-all.yml", "write-all"),
        ("write-no-topo.yml", "`write` no topo"),
    ],
)
def test_workflow_canario_falha(arquivo, trecho):
    achados = violacoes_workflow(FIXTURES / "workflows" / arquivo)
    assert any(trecho in achado for achado in achados), achados
