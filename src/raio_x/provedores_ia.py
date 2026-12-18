"""Configuração local e execução estruturada dos provedores de IA do Sift."""

import json
import os
import shutil
import subprocess
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal, TypedDict, TypeVar, cast

import httpx
from anthropic import Anthropic, APITimeoutError, transform_schema
from dotenv import load_dotenv
from pydantic import BaseModel

from raio_x.erros import ErroSift
from raio_x.arquivos import (
    VersaoEsquemaNaoSuportada,
    gravar_json_versionado,
    ler_json_versionado,
)
from raio_x.observabilidade import informar_uso, medir_chamada_ia
from raio_x.sanitizacao import sanitizar

if TYPE_CHECKING:
    from anthropic.types import OutputConfigParam


PROVEDORES = ("anthropic", "openai", "openrouter", "claude_cli")
MODELOS_PADRAO = {
    "anthropic": {"verificacao": "claude-haiku-5-5", "analise": "claude-haiku-5-5"},
    "openai": {"verificacao": "gpt-4.1-mini", "analise": "gpt-4.1-mini"},
    "openrouter": {
        "verificacao": "anthropic/claude-haiku-5-5",
        "analise": "anthropic/claude-haiku-5-5",
    },
    "claude_cli": {"verificacao": "haiku", "analise": "haiku"},
}


ENV_VAR_PROVEDOR = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
AVISO_COMPLIANCE_CLAUDE_CLI = (
    "Uso estritamente pessoal na própria máquina (ADR 0004). "
    "Nunca habilite em servidor compartilhado ou SaaS."
)
_NOMES = {
    "anthropic": "Anthropic API",
    "openai": "OpenAI API",
    "openrouter": "OpenRouter API",
    "claude_cli": "Claude CLI local",
}

_LOCK = Lock()  # Compartilhado pelas instâncias no processo.
Etapa = Literal["verificacao", "analise"]
_ETAPAS = ("verificacao", "analise")


T = TypeVar("T", bound=BaseModel)


class ErroProvedorIA(ErroSift, RuntimeError):
    """O provedor não retornou uma resposta estruturada utilizável."""


class ProvedorNaoPermitido(ErroSift, PermissionError):
    """O modo local está bloqueado pela trava de compliance."""


class ConfigIACorrompida(ErroSift, RuntimeError):
    """A configuração existente não corresponde ao contrato do workspace."""


class ConfigIAVersaoNaoSuportada(ConfigIACorrompida):
    """`config_ia.json` foi gravado numa versão de esquema que este Sift não lê."""


class ConfigIAInvalida(ErroSift, ValueError):
    """A seleção de provedor ou modelos é inválida."""


_MOTIVO_CLI_BLOQUEADO = (
    "Habilite SIFT_ALLOW_LOCAL_CLI=1 em bind local (127.0.0.1/localhost)."
)


_MOTIVO_CLI_SEM_BINARIO = "Binário claude não encontrado no PATH."


def _chave(env_var: str) -> str:
    return os.environ.get(env_var, "").strip()


def _motivo_sem_chave(env_var: str) -> str:
    return f"Configure {env_var} no ambiente ou no .env."


def host_eh_loopback(host: str) -> bool:
    return host.strip().lower() in {"127.0.0.1", "localhost", "::1", "[::1]"}


def cli_local_permitido(host: str | None = "127.0.0.1") -> bool:
    return os.environ.get("SIFT_ALLOW_LOCAL_CLI", "").strip() == "1" and (
        host is None or host_eh_loopback(host)
    )


def cli_local_binario() -> str | None:
    return shutil.which("claude")


def cli_local_disponivel(host: str | None = "127.0.0.1") -> bool:
    return cli_local_permitido(host) and bool(cli_local_binario())


def _validar_provedor(provedor: str) -> None:
    if provedor not in PROVEDORES:
        raise ConfigIAInvalida("Provedor de IA desconhecido.")


def _validar_modelo(provedor: str, nome: str) -> None:
    if (
        not isinstance(nome, str)
        or not nome
        or len(nome) > 120
        or any(
            c.isspace() or unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in nome
        )
        or (provedor == "claude_cli" and nome.startswith("-"))
    ):
        raise ConfigIAInvalida("Nome de modelo de IA inválido.")


def _validar_modelos(modelos: dict[str, dict[str, str]]) -> None:
    if not isinstance(modelos, dict):
        raise ConfigIAInvalida("Modelos devem ser informados por provedor e etapa.")
    for provedor, etapas in modelos.items():
        _validar_provedor(provedor)
        if not isinstance(etapas, dict) or etapas.keys() - set(_ETAPAS):
            raise ConfigIAInvalida("Etapas de IA inválidas.")
        for nome in etapas.values():
            _validar_modelo(provedor, nome)


class _SelecaoIA(TypedDict):
    provedor_ativo: str
    modelos: dict[str, dict[str, str]]


# Versão 1: objeto legado sem envelope. Versão 2: `{"versao_esquema": 2, "dados": ...}` (#5).
VERSAO_ESQUEMA_CONFIG_IA = 2


class ConfigIA:
    """Seleção não secreta de provedor e modelos por workspace."""

    def __init__(self, saida: Path):
        self._arquivo = Path(saida) / "workspace" / "config_ia.json"

    def ler(self) -> _SelecaoIA:
        with _LOCK:
            return self._ler()

    def _ler(self) -> _SelecaoIA:
        try:
            dados = ler_json_versionado(
                self._arquivo, versao_suportada=VERSAO_ESQUEMA_CONFIG_IA
            )
            if not isinstance(dados, dict) or dados.keys() != {
                "provedor_ativo",
                "modelos",
            }:
                raise ConfigIAInvalida("Campos de configuração inválidos.")
            _validar_provedor(dados["provedor_ativo"])
            modelos = dados["modelos"]
            _validar_modelos(modelos)
            if modelos.keys() != set(PROVEDORES) or any(
                etapas.keys() != set(_ETAPAS) for etapas in modelos.values()
            ):
                raise ConfigIAInvalida("Configuração de modelos incompleta.")
            return cast(_SelecaoIA, dados)
        except FileNotFoundError:
            return {
                "provedor_ativo": "anthropic",
                "modelos": {p: modelos.copy() for p, modelos in MODELOS_PADRAO.items()},
            }
        except VersaoEsquemaNaoSuportada as exc:
            raise ConfigIAVersaoNaoSuportada(str(exc)) from None
        except (ValueError, RecursionError):
            raise ConfigIACorrompida(
                "O arquivo config_ia.json está corrompido."
            ) from None

    def _gravar(self, dados: _SelecaoIA) -> None:
        gravar_json_versionado(
            self._arquivo, dados, versao_esquema=VERSAO_ESQUEMA_CONFIG_IA
        )

    def atualizar(
        self,
        *,
        provedor_ativo: str | None = None,
        modelo_verificacao: str | None = None,
        modelo_analise: str | None = None,
        modelo: str | None = None,
        modelos: dict[str, dict[str, str]] | None = None,
        host: str | None = "127.0.0.1",
    ) -> _SelecaoIA:
        with _LOCK:
            dados = self._ler()
            alvo = dados["provedor_ativo"] if provedor_ativo is None else provedor_ativo
            _validar_provedor(alvo)
            if alvo == "claude_cli" and not cli_local_permitido(host):
                raise ProvedorNaoPermitido(_MOTIVO_CLI_BLOQUEADO)
            if modelos is not None:
                _validar_modelos(modelos)
                for provedor, etapas in modelos.items():
                    dados["modelos"][provedor].update(etapas)
            for nome in (modelo, modelo_verificacao, modelo_analise):
                if nome is not None:
                    _validar_modelo(alvo, nome)
            for etapa, nome in (
                ("verificacao", modelo_verificacao),
                ("analise", modelo_analise),
            ):
                nome = modelo if nome is None else nome
                if nome is not None:
                    dados["modelos"][alvo][etapa] = nome
            dados["provedor_ativo"] = alvo
            self._gravar(dados)
        return dados

    def modelo_para(self, etapa: Etapa) -> str:
        dados = self.ler()
        return dados["modelos"][dados["provedor_ativo"]][etapa]

    def status_ia(self, host: str | None = "127.0.0.1") -> dict[str, Any]:
        status, _ = self._disponibilidade(host)
        return status

    def detalhe_config(self, host: str | None = "127.0.0.1") -> dict[str, Any]:
        status, detalhe = self._disponibilidade(host)
        return {**status, **detalhe}

    def _disponibilidade(
        self, host: str | None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        dados = self.ler()
        load_dotenv()
        permitido = cli_local_permitido(host)
        binario = bool(cli_local_binario())
        provedores = {}
        for provedor in PROVEDORES:
            env_var = ENV_VAR_PROVEDOR.get(provedor)
            if env_var is not None:
                chave_configurada = bool(_chave(env_var))
                motivo = None if chave_configurada else _motivo_sem_chave(env_var)
            else:
                chave_configurada = None
                motivo = None
                if not permitido:
                    motivo = _MOTIVO_CLI_BLOQUEADO
                elif not binario:
                    motivo = _MOTIVO_CLI_SEM_BINARIO
            modelos = dados["modelos"][provedor]
            provedores[provedor] = {
                "nome": _NOMES[provedor],
                "tipo": "api_key" if env_var else "cli_local",
                "env_var": env_var,
                "chave_configurada": chave_configurada,
                "disponivel": motivo is None,
                "motivo_indisponivel": motivo,
                "modelo_verificacao": modelos["verificacao"],
                "modelo_analise": modelos["analise"],
                "modelo_padrao": MODELOS_PADRAO[provedor]["verificacao"],
                "aviso_compliance": None if env_var else AVISO_COMPLIANCE_CLAUDE_CLI,
            }
        ativo = dados["provedor_ativo"]
        atual = provedores[ativo]
        verificacao, analise = atual["modelo_verificacao"], atual["modelo_analise"]
        status = {
            "provedor_ativo": ativo,
            "modelo": verificacao
            if verificacao == analise
            else f"{verificacao} / {analise}",
            "modelo_verificacao": verificacao,
            "modelo_analise": analise,
            "configurado": atual["disponivel"],
            "motivo_indisponivel": atual["motivo_indisponivel"],
            "modos_disponiveis": [
                p for p, info in provedores.items() if info["disponivel"]
            ],
            "cli_local_disponivel": provedores["claude_cli"]["disponivel"],
        }
        return status, {
            "cli_local_permitido": permitido,
            "cli_local_binario": binario,
            "provedores": provedores,
        }


@contextmanager
def _proteger_chamada(provedor: str) -> Iterator[None]:
    # Exceções de SDK/transporte podem conter cabeçalhos, prompts ou saída bruta.
    try:
        yield
    except (
        TimeoutError,
        APITimeoutError,
        httpx.TimeoutException,
        subprocess.TimeoutExpired,
    ):
        raise ErroProvedorIA(f"Tempo limite excedido no provedor {provedor}.") from None
    except Exception:  # noqa: BLE001 — traduz falhas inesperadas do provedor sem expor a mensagem original.
        raise ErroProvedorIA(f"Falha ao chamar o provedor {provedor}.") from None


def _credencial(provedor: str) -> str:
    env_var = ENV_VAR_PROVEDOR[provedor]
    load_dotenv()
    chave = _chave(env_var)
    if not chave:
        raise ErroProvedorIA(_motivo_sem_chave(env_var))
    return chave


type _RespostaJSON = dict[str, Any]
type _RunnerCLI = Callable[..., subprocess.CompletedProcess[str]]


def _sanitizar_texto(texto: object) -> _RespostaJSON:
    if not isinstance(texto, str):
        raise ValueError("Resposta sem conteúdo textual.")
    return sanitizar(texto)


def _informar_uso_dict(dados: Any, campo_entrada: str, campo_saida: str) -> None:
    uso = dados.get("usage") if isinstance(dados, dict) else None
    if isinstance(uso, dict):
        informar_uso(uso.get(campo_entrada), uso.get(campo_saida))


def _chamada_anthropic(
    system: str,
    user: str,
    schema: type[BaseModel],
    modelo: str,
    sdk: Anthropic | None,
    timeout: float,
    recursos: ExitStack,
) -> Callable[[], _RespostaJSON]:
    if sdk is None:
        chave = _credencial("anthropic")
        with _proteger_chamada("anthropic"):
            sdk = recursos.enter_context(
                Anthropic(api_key=chave, timeout=timeout, max_retries=0)
            )
    output_config: OutputConfigParam = {
        "effort": "low",
        "format": {"type": "json_schema", "schema": transform_schema(schema)},
    }

    def chamar() -> _RespostaJSON:
        with _proteger_chamada("anthropic"):
            resposta = sdk.messages.create(
                model=modelo,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config=output_config,
            )
            motivo = resposta.stop_reason
            uso = getattr(resposta, "usage", None)
            informar_uso(
                getattr(uso, "input_tokens", None), getattr(uso, "output_tokens", None)
            )
        if motivo in ("refusal", "max_tokens"):
            raise ErroProvedorIA(f"Resposta Anthropic interrompida ({motivo}).")
        with _proteger_chamada("anthropic"):
            texto = "".join(
                bloco.text for bloco in resposta.content if bloco.type == "text"
            )
        return _sanitizar_texto(texto)

    return chamar


_URLS_CHAT = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}


def _chamada_http(
    provedor: str,
    system: str,
    user: str,
    schema: type[BaseModel],
    modelo: str,
    cliente: httpx.Client | None,
    timeout: float,
    recursos: ExitStack,
) -> Callable[[], _RespostaJSON]:
    chave = _credencial(provedor)
    headers = {"Authorization": f"Bearer {chave}"}
    if provedor == "openrouter":
        headers["X-Title"] = "Sift"
    if cliente is None:
        with _proteger_chamada(provedor):
            cliente = recursos.enter_context(httpx.Client(timeout=timeout))
    corpo: dict[str, Any] = {
        "model": modelo,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": schema.__name__,
                "schema": schema.model_json_schema(),
                "strict": False,
            },
        },
    }

    def postar() -> httpx.Response:
        with _proteger_chamada(provedor):
            return cliente.post(_URLS_CHAT[provedor], headers=headers, json=corpo)

    def chamar() -> _RespostaJSON:
        resposta = postar()
        if (
            provedor == "openrouter"
            and resposta.status_code == 400
            and corpo["response_format"]["type"] == "json_schema"
            and "response_format"
            in resposta.text.casefold().replace(" ", "_").replace("-", "_")
        ):
            corpo["response_format"] = {"type": "json_object"}
            resposta = postar()
        if not resposta.is_success:
            raise ErroProvedorIA(
                f"Provedor {provedor} retornou HTTP {resposta.status_code}."
            )
        dados = resposta.json()
        _informar_uso_dict(dados, "prompt_tokens", "completion_tokens")
        try:
            texto = dados["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ValueError("Resposta HTTP sem mensagem do modelo.") from None
        return _sanitizar_texto(texto)

    return chamar


def _chamada_cli(
    system: str,
    user: str,
    schema: type[BaseModel],
    modelo: str,
    host: str | None,
    runner: _RunnerCLI | None,
    timeout: float,
) -> Callable[[], _RespostaJSON]:
    if not cli_local_permitido(host):
        raise ErroProvedorIA(_MOTIVO_CLI_BLOQUEADO)
    binario = cli_local_binario()
    if runner is None:
        if binario is None:
            raise ErroProvedorIA(_MOTIVO_CLI_SEM_BINARIO)
        runner = subprocess.run
    comando = [
        binario or "claude",
        "-p",
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(schema.model_json_schema(), ensure_ascii=False),
        "--system-prompt",
        system,
        "--model",
        modelo,
        "--tools",
        "",
        "--no-session-persistence",
        "--safe-mode",
    ]
    env = os.environ.copy()
    env.pop("ANTHROPIC_API_KEY", None)

    def chamar() -> _RespostaJSON:
        with _proteger_chamada("claude_cli"):
            processo = runner(
                comando,
                input=user,
                text=True,
                capture_output=True,
                timeout=timeout,
                env=env,
            )
            codigo, saida = processo.returncode, processo.stdout
        if codigo != 0:
            raise ErroProvedorIA("O Claude CLI terminou com erro.")
        dados = json.loads(saida)
        if not isinstance(dados, dict):
            raise ValueError("Envelope do Claude CLI inválido.")
        if dados.get("is_error"):
            raise ErroProvedorIA("O Claude CLI retornou um envelope de erro.")
        _informar_uso_dict(dados, "input_tokens", "output_tokens")
        estruturado = dados.get("structured_output")
        if isinstance(estruturado, dict):
            return estruturado
        return _sanitizar_texto(dados.get("result"))

    return chamar


def executar_estruturado(  # noqa: UP047 — mantém o TypeVar e as anotações da assinatura existente.
    system: str,
    user: str,
    schema_pydantic: type[T],
    modelo: str | None = None,
    *,
    provedor: str = "anthropic",
    host: str | None = "127.0.0.1",
    tentativas: int = 2,
    sdk_anthropic: Anthropic | None = None,
    http_client: httpx.Client | None = None,
    runner_cli: _RunnerCLI | None = None,
    timeout: float = 120.0,
) -> T:
    """Executa o provedor e devolve somente uma resposta validada pelo schema."""
    try:
        _validar_provedor(provedor)
        modelo_efetivo = (
            MODELOS_PADRAO[provedor]["verificacao"] if modelo is None else modelo
        )
        _validar_modelo(provedor, modelo_efetivo)
    except ConfigIAInvalida as erro:
        raise ErroProvedorIA(str(erro)) from None
    with ExitStack() as recursos:
        if provedor == "claude_cli":
            chamar = _chamada_cli(
                system, user, schema_pydantic, modelo_efetivo, host, runner_cli, timeout
            )
        elif provedor in _URLS_CHAT:
            chamar = _chamada_http(
                provedor,
                system,
                user,
                schema_pydantic,
                modelo_efetivo,
                http_client,
                timeout,
                recursos,
            )
        else:
            chamar = _chamada_anthropic(
                system,
                user,
                schema_pydantic,
                modelo_efetivo,
                sdk_anthropic,
                timeout,
                recursos,
            )
        for _ in range(tentativas):
            try:
                with medir_chamada_ia(provedor, modelo_efetivo):
                    bruto = chamar()
                return schema_pydantic.model_validate(bruto)
            except (ValueError, RecursionError):
                # Pydantic e decodificadores podem incluir dados brutos na exceção.
                continue
    raise ErroProvedorIA(f"Resposta do provedor {provedor} fora do schema.")
