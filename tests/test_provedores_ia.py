import json
import subprocess
from types import SimpleNamespace

import httpx
import pytest
from pydantic import BaseModel, StrictBool

from raio_x import provedores_ia as ia


def test_config_sem_arquivo_le_defaults_sem_gravar(tmp_path):
    assert ia.ConfigIA(tmp_path).ler() == {
        "provedor_ativo": "anthropic",
        "modelos": {
            "anthropic": {
                "verificacao": "claude-haiku-5-5",
                "analise": "claude-haiku-5-5",
            },
            "openai": {"verificacao": "gpt-4.1-mini", "analise": "gpt-4.1-mini"},
            "openrouter": {
                "verificacao": "anthropic/claude-haiku-5-5",
                "analise": "anthropic/claude-haiku-5-5",
            },
            "claude_cli": {"verificacao": "haiku", "analise": "haiku"},
        },
    }
    assert not (tmp_path / "workspace").exists()


def test_config_preserva_modelos_por_provedor_ao_trocar(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "credencial-de-teste")
    config = ia.ConfigIA(tmp_path)
    config.atualizar(
        provedor_ativo="openai",
        modelo="modelo-comum",
        modelo_verificacao="modelo-verifica",
        modelos={"anthropic": {"analise": "claude-personalizado"}},
    )
    config.atualizar(provedor_ativo="anthropic")
    reaberta = ia.ConfigIA(tmp_path)
    assert reaberta.modelo_para("verificacao") == "claude-haiku-5-5"
    assert reaberta.modelo_para("analise") == "claude-personalizado"
    reaberta.atualizar(provedor_ativo="openai")
    assert reaberta.modelo_para("verificacao") == "modelo-verifica"
    assert reaberta.modelo_para("analise") == "modelo-comum"
    texto = (tmp_path / "workspace" / "config_ia.json").read_text(encoding="utf-8")
    assert "credencial-de-teste" not in texto
    assert json.loads(texto) == {"versao_esquema": 2, "dados": reaberta.ler()}
    assert set(reaberta.ler()) == {"provedor_ativo", "modelos"}


@pytest.mark.parametrize(
    "campos",
    [
        {"provedor_ativo": "desconhecido"},
        {"modelo": ""},
        {"modelo_verificacao": "x" * 121},
        {"modelo_analise": "modelo com espaço"},
        {"modelo_analise": "modelo\x00"},
        {"modelos": {"outro": {"analise": "modelo"}}},
        {"modelos": {"openai": {"token": "credencial-de-teste"}}},
        {"modelos": {"claude_cli": {"verificacao": "--tools"}}},
    ],
)
def test_config_invalida_nao_altera_arquivo(tmp_path, campos):
    config = ia.ConfigIA(tmp_path)
    config.atualizar(modelo="modelo-inicial")
    caminho = tmp_path / "workspace" / "config_ia.json"
    original = caminho.read_bytes()
    with pytest.raises(ia.ConfigIAInvalida) as erro:
        config.atualizar(**campos)
    assert "credencial-de-teste" not in str(erro.value)
    assert caminho.read_bytes() == original


@pytest.mark.parametrize(
    "conteudo", [b'{"token": "credencial-de-teste",', b"{}", b"\xff"]
)
def test_config_corrompida_nao_e_lida_nem_sobrescrita(tmp_path, conteudo):
    arquivo = tmp_path / "workspace" / "config_ia.json"
    arquivo.parent.mkdir()
    arquivo.write_bytes(conteudo)
    config = ia.ConfigIA(tmp_path)
    with pytest.raises(ia.ConfigIACorrompida):
        config.ler()
    with pytest.raises(ia.ConfigIACorrompida) as erro:
        config.atualizar(provedor_ativo="openai")
    assert "credencial-de-teste" not in str(erro.value)
    assert arquivo.read_bytes() == conteudo


@pytest.mark.parametrize(
    "opt_in, host, permitido",
    [
        (" 1 ", "  LOCALHOST ", True),
        ("1", "127.0.0.1", True),
        ("1", "::1", True),
        ("1", " [::1] ", True),
        ("1", None, True),
        ("", "127.0.0.1", False),
        ("true", None, False),
        ("1", "0.0.0.0", False),  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
        ("1", "::", False),
        ("1", "192.168.0.1", False),
        ("1", "sift.example", False),
    ],
)
def test_config_ativa_cli_so_com_opt_in_e_host_local(
    tmp_path, monkeypatch, opt_in, host, permitido
):
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", opt_in)
    config = ia.ConfigIA(tmp_path)
    if permitido:
        config.atualizar(provedor_ativo="claude_cli", host=host)
        assert config.ler()["provedor_ativo"] == "claude_cli"
    else:
        with pytest.raises(ia.ProvedorNaoPermitido):
            config.atualizar(provedor_ativo="claude_cli", host=host)
        assert config.ler()["provedor_ativo"] == "anthropic"


@pytest.mark.parametrize("opt_in, host", [(None, "127.0.0.1"), ("1", "0.0.0.0")])  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
def test_config_bloqueia_edicao_de_cli_ativo_mas_permite_trocar_provedor(
    tmp_path, monkeypatch, opt_in, host
):
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", "1")
    config = ia.ConfigIA(tmp_path)
    config.atualizar(provedor_ativo="claude_cli")
    if opt_in is None:
        monkeypatch.delenv("SIFT_ALLOW_LOCAL_CLI")
    arquivo = tmp_path / "workspace" / "config_ia.json"
    original = arquivo.read_bytes()

    with pytest.raises(ia.ProvedorNaoPermitido, match="SIFT_ALLOW_LOCAL_CLI=1"):
        config.atualizar(modelo="sonnet", host=host)
    assert arquivo.read_bytes() == original

    config.atualizar(provedor_ativo="openai", host=host)
    assert config.ler()["provedor_ativo"] == "openai"


def test_config_expoe_status_e_detalhe_sem_chaves(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "credencial-de-teste")
    monkeypatch.setenv("OPENAI_API_KEY", " ")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", "1")
    monkeypatch.setattr("shutil.which", lambda _: "/bin-falso/claude")
    config = ia.ConfigIA(tmp_path)
    config.atualizar(modelo_analise="claude-personalizado")
    status = {
        "provedor_ativo": "anthropic",
        "modelo": "claude-haiku-5-5 / claude-personalizado",
        "modelo_verificacao": "claude-haiku-5-5",
        "modelo_analise": "claude-personalizado",
        "configurado": True,
        "motivo_indisponivel": None,
        "modos_disponiveis": ["anthropic"],
        "cli_local_disponivel": False,
    }
    assert config.status_ia(host="0.0.0.0") == status  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
    detalhe = config.detalhe_config(host="0.0.0.0")  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
    assert set(detalhe) == set(status) | {
        "cli_local_permitido",
        "cli_local_binario",
        "provedores",
    }
    assert {k: detalhe[k] for k in status} == status
    assert detalhe["cli_local_permitido"] is False
    assert detalhe["cli_local_binario"] is True
    assert list(detalhe["provedores"]) == [
        "anthropic",
        "openai",
        "openrouter",
        "claude_cli",
    ]
    assert detalhe["provedores"]["anthropic"] == {
        "nome": "Anthropic API",
        "tipo": "api_key",
        "env_var": "ANTHROPIC_API_KEY",
        "chave_configurada": True,
        "disponivel": True,
        "motivo_indisponivel": None,
        "modelo_verificacao": "claude-haiku-5-5",
        "modelo_analise": "claude-personalizado",
        "modelo_padrao": "claude-haiku-5-5",
        "aviso_compliance": None,
    }
    assert detalhe["provedores"]["claude_cli"] == {
        "nome": "Claude CLI local",
        "tipo": "cli_local",
        "env_var": None,
        "chave_configurada": None,
        "disponivel": False,
        "motivo_indisponivel": "Habilite SIFT_ALLOW_LOCAL_CLI=1 em bind local (127.0.0.1/localhost).",
        "modelo_verificacao": "haiku",
        "modelo_analise": "haiku",
        "modelo_padrao": "haiku",
        "aviso_compliance": "Uso estritamente pessoal na própria máquina (ADR 0004). "
        "Nunca habilite em servidor compartilhado ou SaaS.",
    }
    config.atualizar(provedor_ativo="openai")
    local = config.status_ia(host="[::1]")
    assert local["configurado"] is False
    assert local["modelo"] == "gpt-4.1-mini"
    assert "OPENAI_API_KEY" in local["motivo_indisponivel"]
    assert local["modos_disponiveis"] == ["anthropic", "claude_cli"]
    assert local["cli_local_disponivel"] is True
    assert "credencial-de-teste" not in json.dumps(detalhe)
    assert "/bin-falso/claude" not in json.dumps(detalhe)


class RespostaTeste(BaseModel):
    aprovada: StrictBool


def sdk_falso(criar):
    return SimpleNamespace(messages=SimpleNamespace(create=criar))


@pytest.mark.parametrize("primeira", ["texto sem JSON", '{"aprovada":"sim"}'])
def test_anthropic_valida_e_repete_resposta_invalida(primeira):
    from anthropic import transform_schema

    chamadas = []
    respostas = iter([primeira, '```json\n{"aprovada":true}\n```'])

    def criar(**kwargs):
        chamadas.append(kwargs)
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text=next(respostas))],
        )

    resultado = ia.executar_estruturado(
        "sistema", "usuário", RespostaTeste, sdk_anthropic=sdk_falso(criar)
    )

    assert resultado == RespostaTeste(aprovada=True)
    assert (
        chamadas
        == [
            {
                "model": "claude-haiku-5-5",
                "max_tokens": 16000,
                "system": "sistema",
                "messages": [{"role": "user", "content": "usuário"}],
                "output_config": {
                    "effort": "low",
                    "format": {
                        "type": "json_schema",
                        "schema": transform_schema(RespostaTeste),
                    },
                },
            }
        ]
        * 2
    )


@pytest.mark.parametrize("motivo", ["refusal", "max_tokens"])
def test_anthropic_falha_sem_retry_em_resposta_interrompida(motivo):
    chamadas = []

    def criar(**kwargs):
        chamadas.append(kwargs)
        return SimpleNamespace(
            stop_reason=motivo,
            content=[SimpleNamespace(type="text", text='{"aprovada":true}')],
        )

    with pytest.raises(ia.ErroProvedorIA, match=motivo):
        ia.executar_estruturado("s", "u", RespostaTeste, sdk_anthropic=sdk_falso(criar))
    assert len(chamadas) == 1


@pytest.mark.parametrize(
    "provedor, env_var, url, titulo",
    [
        (
            "openai",
            "OPENAI_API_KEY",
            "https://api.openai.com/v1/chat/completions",
            None,
        ),
        (
            "openrouter",
            "OPENROUTER_API_KEY",
            "https://openrouter.ai/api/v1/chat/completions",
            "Sift",
        ),
    ],
)
def test_http_envia_schema_e_valida_conteudo(
    monkeypatch, provedor, env_var, url, titulo
):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv(env_var, "credencial-de-teste")

    def responder(req):
        assert req.method == "POST"
        assert str(req.url) == url
        assert req.headers["Authorization"] == "Bearer credencial-de-teste"
        assert req.headers.get("X-Title") == titulo
        assert json.loads(req.content) == {
            "model": "modelo-pedido",
            "messages": [
                {"role": "system", "content": "sistema"},
                {"role": "user", "content": "usuário"},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "RespostaTeste",
                    "strict": False,
                    "schema": RespostaTeste.model_json_schema(),
                },
            },
        }
        return httpx.Response(
            200, json={"choices": [{"message": {"content": 'JSON: {"aprovada":true}'}}]}
        )

    with httpx.Client(transport=httpx.MockTransport(responder)) as cliente:
        resultado = ia.executar_estruturado(
            "sistema",
            "usuário",
            RespostaTeste,
            "modelo-pedido",
            provedor=provedor,
            http_client=cliente,
        )
        assert not cliente.is_closed
    assert resultado == RespostaTeste(aprovada=True)


@pytest.mark.parametrize("fallback_status", [200, 400])
def test_openrouter_fallback_e_unico(monkeypatch, fallback_status):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "credencial-de-teste")
    formatos = []

    def responder(req):
        formatos.append(json.loads(req.content)["response_format"])
        erro = {
            "error": {"message": "Unsupported response_format: credencial-de-teste"}
        }
        if len(formatos) == 1 or fallback_status == 400:
            return httpx.Response(400, json=erro)
        texto = "sem objeto" if len(formatos) == 2 else '{"aprovada":true}'
        return httpx.Response(200, json={"choices": [{"message": {"content": texto}}]})

    with httpx.Client(transport=httpx.MockTransport(responder)) as cliente:

        def executar():
            return ia.executar_estruturado(
                "s", "u", RespostaTeste, provedor="openrouter", http_client=cliente
            )

        if fallback_status == 400:
            with pytest.raises(ia.ErroProvedorIA, match="HTTP 400") as erro:
                executar()
            assert "credencial-de-teste" not in str(erro.value)
            assert formatos[1:] == [{"type": "json_object"}]
        else:
            assert executar() == RespostaTeste(aprovada=True)
            assert formatos[1:] == [{"type": "json_object"}] * 2
    assert formatos[0]["type"] == "json_schema"


@pytest.mark.parametrize(
    "envelope",
    [
        {"structured_output": {"aprovada": True}, "result": "ignorado"},
        {"result": '```json\n{"aprovada":true}\n```'},
    ],
)
def test_cli_envia_usuario_via_stdin_com_flags_seguras(monkeypatch, envelope):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setattr("shutil.which", lambda _: "/bin-falso/claude")
    chamadas = []

    def runner(comando, **kwargs):
        kwargs["env"] = {"contem_chave": "ANTHROPIC_API_KEY" in kwargs["env"]}
        chamadas.append((comando, kwargs))
        return SimpleNamespace(returncode=0, stdout=json.dumps(envelope))

    resultado = ia.executar_estruturado(
        "sistema",
        "usuário via stdin",
        RespostaTeste,
        provedor="claude_cli",
        host=None,
        runner_cli=runner,
        timeout=3.0,
    )

    assert resultado == RespostaTeste(aprovada=True)
    assert chamadas == [
        (
            [
                "/bin-falso/claude",
                "-p",
                "--output-format",
                "json",
                "--json-schema",
                json.dumps(RespostaTeste.model_json_schema(), ensure_ascii=False),
                "--system-prompt",
                "sistema",
                "--model",
                "haiku",
                "--tools",
                "",
                "--no-session-persistence",
                "--safe-mode",
            ],
            {
                "input": "usuário via stdin",
                "text": True,
                "capture_output": True,
                "timeout": 3.0,
                "env": {"contem_chave": False},
            },
        )
    ]


def test_cli_falha_sem_retry_se_envelope_sinaliza_erro(monkeypatch):
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", "1")
    monkeypatch.setattr("shutil.which", lambda _: None)
    chamadas = []

    def runner(comando, **kwargs):
        chamadas.append(comando[0])
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "is_error": True,
                    "structured_output": {"aprovada": True},
                    "result": "credencial-de-teste",
                }
            ),
        )

    with pytest.raises(ia.ErroProvedorIA, match="envelope de erro") as erro:
        ia.executar_estruturado(
            "s", "u", RespostaTeste, provedor="claude_cli", runner_cli=runner
        )
    assert chamadas == ["claude"]
    assert "credencial-de-teste" not in str(erro.value)


def test_cli_limita_retries_com_envelope_json_invalido(monkeypatch):
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", "1")
    monkeypatch.setattr("shutil.which", lambda _: None)
    chamadas = []

    def runner(*args, **kwargs):
        chamadas.append(None)
        saida = '{"result": "credencial-de-teste",'
        return SimpleNamespace(returncode=0, stdout=saida)

    with pytest.raises(ia.ErroProvedorIA, match="fora do schema") as erro:
        ia.executar_estruturado(
            "s",
            "u",
            RespostaTeste,
            provedor="claude_cli",
            runner_cli=runner,
            tentativas=3,
        )
    assert len(chamadas) == 3
    assert "credencial-de-teste" not in str(erro.value)


def test_config_preserva_arquivo_se_substituicao_atomica_falhar(tmp_path, monkeypatch):
    config = ia.ConfigIA(tmp_path)
    config.atualizar(modelo="modelo-inicial")
    caminho = tmp_path / "workspace" / "config_ia.json"
    original = caminho.read_bytes()

    def falhar(*args):
        raise OSError("falha no filesystem")

    with monkeypatch.context() as ambiente:
        ambiente.setattr("os.replace", falhar)
        with pytest.raises(OSError, match="falha no filesystem"):
            config.atualizar(modelo="modelo-novo")
    assert caminho.read_bytes() == original
    assert list(caminho.parent.iterdir()) == [caminho]


@pytest.mark.parametrize(
    "provedor, env_var",
    [
        ("anthropic", "ANTHROPIC_API_KEY"),
        ("openai", "OPENAI_API_KEY"),
        ("openrouter", "OPENROUTER_API_KEY"),
    ],
)
def test_executor_exige_chave_do_provedor(monkeypatch, provedor, env_var):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv(env_var, " ")

    def responder(req):
        pytest.fail("Fez uma requisição sem credencial")

    with (
        httpx.Client(transport=httpx.MockTransport(responder)) as cliente,
        pytest.raises(ia.ErroProvedorIA, match=env_var),
    ):
        ia.executar_estruturado(
            "s", "u", RespostaTeste, provedor=provedor, http_client=cliente
        )


@pytest.mark.parametrize("falha", ["http-400", "http-503", "timeout"])
def test_openrouter_falha_sem_retry_em_erro_de_transporte(monkeypatch, falha):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "credencial-de-teste")
    chamadas = []

    def responder(req):
        chamadas.append(None)
        if falha == "timeout":
            raise httpx.ReadTimeout(
                "Authorization: Bearer credencial-de-teste", request=req
            )
        return httpx.Response(
            int(falha.split("-")[1]), text="Authorization: Bearer credencial-de-teste"
        )

    with (
        httpx.Client(transport=httpx.MockTransport(responder)) as cliente,
        pytest.raises(ia.ErroProvedorIA) as erro,
    ):
        ia.executar_estruturado(
            "s", "u", RespostaTeste, provedor="openrouter", http_client=cliente
        )
    assert len(chamadas) == 1
    assert "credencial-de-teste" not in str(erro.value)
    assert "Authorization" not in str(erro.value)


def test_anthropic_nao_expoe_erro_bruto_do_sdk():
    chamadas = []

    def criar(**kwargs):
        chamadas.append(None)
        raise RuntimeError("Authorization: Bearer credencial-de-teste")

    with pytest.raises(ia.ErroProvedorIA) as erro:
        ia.executar_estruturado("s", "u", RespostaTeste, sdk_anthropic=sdk_falso(criar))
    assert len(chamadas) == 1
    assert "credencial-de-teste" not in str(erro.value)
    assert "Authorization" not in str(erro.value)


@pytest.mark.parametrize(
    "opt_in, host, motivo",
    [
        ("0", None, "SIFT_ALLOW_LOCAL_CLI"),
        ("1", "0.0.0.0", "SIFT_ALLOW_LOCAL_CLI"),  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
        ("1", "localhost", "Binário claude não encontrado"),
    ],
)
def test_cli_falha_sem_trava_ou_binario(monkeypatch, opt_in, host, motivo):
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", opt_in)
    monkeypatch.setattr("shutil.which", lambda _: None)
    with pytest.raises(ia.ErroProvedorIA, match=motivo):
        ia.executar_estruturado(
            "s", "u", RespostaTeste, provedor="claude_cli", host=host
        )


@pytest.mark.parametrize("timeout", [False, True])
def test_cli_falha_sem_retry_em_exit_nao_zero_ou_timeout(monkeypatch, timeout):
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", "1")
    monkeypatch.setattr("shutil.which", lambda _: None)
    chamadas = []

    def runner(comando, **kwargs):
        chamadas.append(None)
        if timeout:
            raise subprocess.TimeoutExpired(comando, 120, stderr="credencial-de-teste")
        return SimpleNamespace(returncode=1, stdout='{"result":"credencial-de-teste"}')

    with pytest.raises(ia.ErroProvedorIA) as erro:
        ia.executar_estruturado(
            "s", "u", RespostaTeste, provedor="claude_cli", runner_cli=runner
        )
    assert len(chamadas) == 1
    assert "credencial-de-teste" not in str(erro.value)
