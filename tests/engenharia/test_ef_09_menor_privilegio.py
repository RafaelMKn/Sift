"""EF.09: menor privilégio no compose local, nos workflows e no Chromium da coleta.

Cada regra roda contra o arquivo real do repositório e contra um canário em
`fixtures/ef_09/`, que prova que o check falha quando a regra é violada.
"""

import os
import re
import sys
import types
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path

import pytest
import yaml

from raio_x import coleta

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


# ------------------------------------------------------------------ Chromium
SANDBOX = "CRAWL4AI_CHROMIUM_SANDBOX"
CREDENCIAIS_SINTETICAS = {
    "ANTHROPIC_API_KEY": "canario-anthropic",
    "OPENAI_API_KEY": "canario-openai",
    "OPENROUTER_API_KEY": "canario-openrouter",
    "DATABASE_URL": "postgresql://canario@localhost/canario",
    "POSTGRES_PASSWORD": "canario-senha",
    "SAFE_BROWSING_KEY": "canario-safe-browsing",
    "GITHUB_TOKEN": "canario-token",
    "SSH_AUTH_SOCK": "/tmp/canario-ssh",  # noqa: S108 — valor sintético, nunca aberto.
}


def test_config_do_navegador_e_efemera_e_sem_no_sandbox():
    config = coleta.config_do_navegador()
    assert config["headless"] is True
    assert config["user_data_dir"] is None
    assert config["use_persistent_context"] is False
    assert config["use_managed_browser"] is False
    assert config["storage_state"] is None
    assert config["cookies"] == []
    assert "--no-sandbox" not in config["extra_args"]


def test_ambiente_sem_credenciais_filtra_so_o_sensivel():
    env = {**CREDENCIAIS_SINTETICAS, "PATH": "/usr/bin", "LANG": "pt_BR.UTF-8"}
    assert coleta.ambiente_sem_credenciais(env) == {
        "PATH": "/usr/bin",
        "LANG": "pt_BR.UTF-8",
    }
    assert env["ANTHROPIC_API_KEY"] == "canario-anthropic"  # a entrada não é alterada


@pytest.fixture
def playwright_falso(monkeypatch):
    """`playwright._impl.transport` falso: só `get_driver_env`, como o driver real o usa."""
    transporte = types.ModuleType("playwright._impl.transport")
    transporte.get_driver_env = lambda: dict(os.environ, PW_LANG_NAME="python")
    for nome in ("playwright", "playwright._impl"):
        monkeypatch.setitem(sys.modules, nome, types.ModuleType(nome))
    monkeypatch.setitem(sys.modules, "playwright._impl.transport", transporte)
    return transporte


@pytest.fixture
def ambiente_de_dev(monkeypatch):
    """Máquina de desenvolvimento: fora do CI, com credenciais sintéticas no ambiente."""
    for chave in ("CI", "GITHUB_ACTIONS", SANDBOX):
        monkeypatch.delenv(chave, raising=False)
    for chave, valor in CREDENCIAIS_SINTETICAS.items():
        monkeypatch.setenv(chave, valor)


def test_fora_do_ci_o_driver_nao_recebe_credenciais_e_o_sandbox_e_imposto(
    playwright_falso, ambiente_de_dev
):
    with coleta.navegador_isolado():
        env_do_driver = playwright_falso.get_driver_env()
        assert not set(CREDENCIAIS_SINTETICAS) & set(env_do_driver)
        assert env_do_driver["PW_LANG_NAME"] == "python"  # o resto do ambiente segue
        assert os.environ[SANDBOX] == "true"
        # Outras threads continuam lendo as credenciais em os.environ.
        assert os.environ["ANTHROPIC_API_KEY"] == "canario-anthropic"
    assert SANDBOX not in os.environ
    assert playwright_falso.get_driver_env()["ANTHROPIC_API_KEY"] == "canario-anthropic"


def test_sandbox_vem_imposto_mesmo_se_o_ambiente_o_desligou(
    playwright_falso, ambiente_de_dev, monkeypatch
):
    monkeypatch.setenv(SANDBOX, "false")
    with coleta.navegador_isolado():
        assert os.environ[SANDBOX] == "true"
    assert os.environ[SANDBOX] == "false"


@pytest.mark.parametrize(
    "ci", [{"CI": "true"}, {"GITHUB_ACTIONS": "true"}, {"CI": "TRUE"}]
)
def test_no_ci_o_sandbox_nao_e_imposto_mas_as_credenciais_saem(
    playwright_falso, ambiente_de_dev, monkeypatch, ci
):
    for chave, valor in ci.items():
        monkeypatch.setenv(chave, valor)
    with coleta.navegador_isolado():
        assert SANDBOX not in os.environ
        assert "ANTHROPIC_API_KEY" not in playwright_falso.get_driver_env()


def test_navegador_isolado_restaura_mesmo_com_erro(playwright_falso, ambiente_de_dev):
    original = playwright_falso.get_driver_env
    with pytest.raises(RuntimeError), coleta.navegador_isolado():
        raise RuntimeError("falha ao abrir o navegador")
    assert playwright_falso.get_driver_env is original
    assert SANDBOX not in os.environ


def test_navegador_isolado_falha_fechado_se_o_playwright_mudar(playwright_falso):
    del playwright_falso.get_driver_env
    with (
        pytest.raises(RuntimeError, match="get_driver_env"),
        coleta.navegador_isolado(),
    ):
        pytest.fail("o navegador não pode iniciar sem o isolamento")


def test_buscador_inicia_o_navegador_isolado(
    playwright_falso, ambiente_de_dev, monkeypatch
):
    visto = {}

    class NavegadorFalso:
        def __init__(self, **kwargs):
            visto["config"] = kwargs

    class CrawlerFalso:
        def __init__(self, config):
            visto["navegador"] = config

        async def start(self):
            visto["env_do_driver"] = playwright_falso.get_driver_env()
            visto["sandbox"] = os.environ.get(SANDBOX)

        async def close(self):
            pass

    modulo = types.ModuleType("crawl4ai")
    modulo.AsyncWebCrawler = CrawlerFalso
    modulo.BrowserConfig = NavegadorFalso
    monkeypatch.setitem(sys.modules, "crawl4ai", modulo)

    with coleta.Crawl4AIBuscador():
        assert visto["navegador"].__class__ is NavegadorFalso
        assert visto["config"] == coleta.config_do_navegador()
        assert not set(CREDENCIAIS_SINTETICAS) & set(visto["env_do_driver"])
        assert visto["sandbox"] == "true"


def test_contextos_concorrentes_so_restauram_depois_do_ultimo(
    playwright_falso, ambiente_de_dev
):
    original = playwright_falso.get_driver_env
    primeiro_entrou, segundo_entrou, primeiro_saiu = Event(), Event(), Event()

    def primeiro():
        with coleta.navegador_isolado():
            primeiro_entrou.set()
            assert segundo_entrou.wait(5)
        primeiro_saiu.set()

    def segundo():
        assert primeiro_entrou.wait(5)
        with coleta.navegador_isolado():
            segundo_entrou.set()
            assert primeiro_saiu.wait(5)
            assert os.environ.get(SANDBOX) == "true"
            assert not set(CREDENCIAIS_SINTETICAS) & set(
                playwright_falso.get_driver_env()
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        tarefas = [executor.submit(funcao) for funcao in (primeiro, segundo)]
        try:
            for tarefa in tarefas:
                tarefa.result(timeout=10)
        finally:
            # O canário antigo deixa o sandbox global alterado ao sair fora de ordem.
            sandbox_final = os.environ.pop(SANDBOX, None)
    assert sandbox_final is None
    assert playwright_falso.get_driver_env is original
