"""Contrato HTTP da configuração de IA, sem credenciais reais ou chamadas a provedores."""

import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x import provedores_ia  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402

ROTA = "/api/config/ia"
STATUS_PADRAO = {
    "provedor_ativo": "anthropic",
    "modelo": "claude-haiku-5-5",
    "modelo_verificacao": "claude-haiku-5-5",
    "modelo_analise": "claude-haiku-5-5",
    "configurado": True,
    "motivo_indisponivel": None,
    "modos_disponiveis": ["anthropic"],
    "cli_local_disponivel": False,
}
SEGREDO_FICTICIO = "credencial-ficticia-que-nao-deve-aparecer"


@pytest.fixture(autouse=True)
def ambiente_isolado(monkeypatch):
    for variavel in (
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "SIFT_ALLOW_LOCAL_CLI",
    ):
        monkeypatch.delenv(variavel, raising=False)
    monkeypatch.setattr(provedores_ia, "load_dotenv", lambda: None)
    monkeypatch.setattr("raio_x.web.app.load_dotenv", lambda: None)
    monkeypatch.setattr(provedores_ia, "cli_local_binario", lambda: "/bin/claude")


@pytest.fixture
def cliente(tmp_path):
    return TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist"))


def test_status_e_detalhe_expoem_disponibilidade_sem_segredos(
    cliente, monkeypatch, tmp_path
):
    monkeypatch.setenv("ANTHROPIC_API_KEY", SEGREDO_FICTICIO)
    status = cliente.get("/api/status")
    assert status.status_code == 200
    assert status.json() == {
        "saida": str(tmp_path),
        "tem_dados": False,
        "lote_ativo": None,
        "planilha_padrao": "data/urls_exemplo.csv",
        "ia": STATUS_PADRAO,
    }
    resposta = cliente.get(ROTA)
    assert resposta.status_code == 200
    detalhe = resposta.json()
    provedores = detalhe.pop("provedores")
    assert detalhe == {
        **STATUS_PADRAO,
        "cli_local_permitido": False,
        "cli_local_binario": True,
    }
    assert set(provedores) == {"anthropic", "openai", "openrouter", "claude_cli"}
    assert provedores["anthropic"] == {
        "nome": "Anthropic API",
        "tipo": "api_key",
        "env_var": "ANTHROPIC_API_KEY",
        "chave_configurada": True,
        "disponivel": True,
        "motivo_indisponivel": None,
        "modelo_verificacao": "claude-haiku-5-5",
        "modelo_analise": "claude-haiku-5-5",
        "modelo_padrao": "claude-haiku-5-5",
        "aviso_compliance": None,
    }
    for provedor, variavel in (
        ("openai", "OPENAI_API_KEY"),
        ("openrouter", "OPENROUTER_API_KEY"),
    ):
        info = provedores[provedor]
        assert info["env_var"] == variavel and info["chave_configurada"] is False
        assert info["disponivel"] is False and variavel in info["motivo_indisponivel"]
    assert provedores["claude_cli"]["chave_configurada"] is None
    assert "ADR 0004" in provedores["claude_cli"]["aviso_compliance"]
    assert all(SEGREDO_FICTICIO not in r.text for r in (status, resposta))
    assert not (tmp_path / "workspace" / "config_ia.json").exists()


def test_put_persiste_modelos_por_provedor_e_preserva_ao_alternar(
    cliente, monkeypatch, tmp_path
):
    monkeypatch.setenv("OPENAI_API_KEY", SEGREDO_FICTICIO)
    resposta = cliente.put(
        ROTA,
        json={
            "provedor_ativo": "openai",
            "modelo_verificacao": "gpt-verifica",
            "modelo_analise": "gpt-analisa",
            "modelos": {"openrouter": {"analise": "outro/modelo"}},
        },
    )
    assert resposta.status_code == 200
    detalhe = resposta.json()
    assert detalhe["provedor_ativo"] == "openai" and detalhe["configurado"] is True
    assert detalhe["modelo"] == "gpt-verifica / gpt-analisa"
    assert detalhe["provedores"]["openrouter"]["modelo_analise"] == "outro/modelo"
    assert (
        cliente.get("/api/status").json()["ia"]["modelo"]
        == "gpt-verifica / gpt-analisa"
    )
    outro = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist"))
    assert outro.get(ROTA).json() == detalhe
    alternado = outro.put(
        ROTA, json={"provedor_ativo": "anthropic", "modelo": "haiku-custom"}
    ).json()
    assert (
        alternado["modelo_verificacao"] == alternado["modelo_analise"] == "haiku-custom"
    )
    assert (
        cliente.put(ROTA, json={"provedor_ativo": "openai"}).json()["modelo"]
        == detalhe["modelo"]
    )

    arquivo = tmp_path / "workspace" / "config_ia.json"
    texto = arquivo.read_text(encoding="utf-8")
    envelope = json.loads(texto)
    assert envelope["versao_esquema"] == 2
    config = envelope["dados"]
    assert set(config) == {"provedor_ativo", "modelos"}
    assert config["provedor_ativo"] == "openai"
    assert config["modelos"]["openai"] == {
        "verificacao": "gpt-verifica",
        "analise": "gpt-analisa",
    }
    assert SEGREDO_FICTICIO not in texto and SEGREDO_FICTICIO not in resposta.text


@pytest.mark.parametrize(
    "payload",
    [
        {"api_key": SEGREDO_FICTICIO},
        {"token": SEGREDO_FICTICIO},
        {"oauth": SEGREDO_FICTICIO},
        {"chave": SEGREDO_FICTICIO},
        {"modelos": {"openai": {"token": SEGREDO_FICTICIO}}},
        {"modelo": {"api_key": SEGREDO_FICTICIO}},
        {"modelo_analise": 42},
        {"modelo_verificacao": None},
        {"modelos": {"openai": {"verificacao": False}}},
    ],
)
def test_put_rejeita_campos_extras_e_tipos_invalidos_sem_ecoa_los(
    cliente, tmp_path, payload
):
    resposta = cliente.put(ROTA, json=payload)
    assert resposta.status_code == 422
    assert SEGREDO_FICTICIO not in resposta.text
    assert not (tmp_path / "workspace" / "config_ia.json").exists()


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        ({"provedor_ativo": "desconhecido"}, "Provedor de IA desconhecido."),
        ({"modelo": "tem espaços"}, "Nome de modelo de IA inválido."),
        (
            {"modelos": {"claude_cli": {"verificacao": "--flag"}}},
            "Nome de modelo de IA inválido.",
        ),
    ],
)
def test_put_retorna_erro_de_dominio_sem_gravar(cliente, tmp_path, payload, detail):
    resposta = cliente.put(ROTA, json=payload)
    assert resposta.status_code == 422
    assert resposta.json() == {"detail": detail}
    assert not (tmp_path / "workspace" / "config_ia.json").exists()


@pytest.mark.parametrize(
    ("host", "habilitado", "status"),
    [
        ("127.0.0.1", "0", 403),
        ("0.0.0.0", "1", 403),  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
        ("127.0.0.1", "1", 200),
        ("localhost", "1", 200),
        ("::1", "1", 200),
    ],
)
def test_modo_claude_cli_exige_opt_in_e_bind_local(
    tmp_path, monkeypatch, host, habilitado, status
):
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", habilitado)
    c = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist", host=host))
    resposta = c.put(ROTA, json={"provedor_ativo": "claude_cli"})
    assert resposta.status_code == status
    arquivo = tmp_path / "workspace" / "config_ia.json"
    if status == 403:
        assert resposta.json() == {
            "detail": "Habilite SIFT_ALLOW_LOCAL_CLI=1 em bind local (127.0.0.1/localhost)."
        }
        assert not arquivo.exists()
        assert c.get("/api/status").json()["ia"]["cli_local_disponivel"] is False
    else:
        assert resposta.json()["provedor_ativo"] == "claude_cli"
        assert resposta.json()["configurado"] is True
        assert arquivo.exists()


@pytest.mark.parametrize("opt_in, host", [(None, "127.0.0.1"), ("1", "0.0.0.0")])  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
def test_put_bloqueia_edicao_de_cli_ativo_mas_permite_trocar_provedor(
    tmp_path, monkeypatch, opt_in, host
):
    monkeypatch.setenv("SIFT_ALLOW_LOCAL_CLI", "1")
    provedores_ia.ConfigIA(tmp_path).atualizar(provedor_ativo="claude_cli")
    if opt_in is None:
        monkeypatch.delenv("SIFT_ALLOW_LOCAL_CLI")
    arquivo = tmp_path / "workspace" / "config_ia.json"
    original = arquivo.read_bytes()
    c = TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist", host=host))

    resposta = c.put(ROTA, json={"modelo_analise": "sonnet"})
    assert resposta.status_code == 403
    assert "SIFT_ALLOW_LOCAL_CLI=1" in resposta.json()["detail"]
    assert arquivo.read_bytes() == original

    resposta = c.put(ROTA, json={"provedor_ativo": "openai"})
    assert resposta.status_code == 200
    assert resposta.json()["provedor_ativo"] == "openai"
    assert json.loads(arquivo.read_bytes())["dados"]["provedor_ativo"] == "openai"


@pytest.mark.parametrize(
    ("metodo", "rota", "kwargs"),
    [
        ("GET", ROTA, {}),
        ("PUT", ROTA, {"json": {"provedor_ativo": "openai"}}),
        ("GET", "/api/status", {}),
    ],
)
def test_config_corrompida_retorna_erro_sem_sobrescrever(
    cliente, tmp_path, metodo, rota, kwargs
):
    arquivo = tmp_path / "workspace" / "config_ia.json"
    arquivo.parent.mkdir()
    corrompido = b'{"provedor_ativo":'
    arquivo.write_bytes(corrompido)
    resposta = cliente.request(metodo, rota, **kwargs)
    assert resposta.status_code == 500
    assert resposta.json() == {
        "detail": "Configuração de IA corrompida: workspace/config_ia.json não foi alterado.",
    }
    assert arquivo.read_bytes() == corrompido
