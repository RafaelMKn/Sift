"""Logs estruturados, redação de segredos e métricas por rodada."""

import json
import logging
import os
import re
import sys
import threading
import traceback
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, UTC
from functools import wraps
from pathlib import Path
from time import perf_counter
from typing import Any, TextIO

from raio_x.arquivos import gravar_json_atomico

if sys.platform != "win32":
    import resource

# ------------------------------------------------- observabilidade: logs (EF.16)
MARCA_REDACAO = "[REDIGIDO]"
NOME_LOGGER = "sift"
VARIAVEL_NIVEL = "SIFT_LOG_NIVEL"
_SUFIXOS_SEGREDO = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_TAMANHO_MINIMO_SEGREDO = 4  # valores curtos demais (ex.: "1") redigiriam texto comum
_PADROES_SEGREDO = (
    (re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), rf"\1{MARCA_REDACAO}"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), MARCA_REDACAO),
    (
        re.compile(r"(?i)\b(x-api-key|api[_-]?key)(\s*[:=]\s*)[^\s,;'\"}\]]+"),
        rf"\1\2{MARCA_REDACAO}",
    ),
)
_IDS_DE_CONTEXTO = ("request_id", "lote_id", "rodada_id")
_CONTEXTO: dict[str, ContextVar[str | None]] = {
    nome: ContextVar(f"sift_{nome}", default=None) for nome in _IDS_DE_CONTEXTO
}
_RESERVADOS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "asctime",
    "taskName",
    "_sift_tipo_excecao",
}


@contextmanager
def contexto_log(**ids: str | None) -> Iterator[None]:
    """Define `request_id`, `lote_id` e/ou `rodada_id` para os logs do bloco (aninhável)."""
    desconhecidos = set(ids) - set(_IDS_DE_CONTEXTO)
    if desconhecidos:
        raise ValueError(
            f"Identificadores de log desconhecidos: {sorted(desconhecidos)}"
        )
    tokens = [
        (_CONTEXTO[nome], _CONTEXTO[nome].set(valor)) for nome, valor in ids.items()
    ]
    try:
        yield
    finally:
        for variavel, token in reversed(tokens):
            variavel.reset(token)


def ids_de_contexto() -> dict[str, str | None]:
    return {nome: variavel.get() for nome, variavel in _CONTEXTO.items()}


def _segredos_do_ambiente() -> list[str]:
    valores = {
        valor
        for nome, valor in os.environ.items()
        if len(valor) >= _TAMANHO_MINIMO_SEGREDO
        and (nome.upper().endswith(_SUFIXOS_SEGREDO) or nome.upper() == "DATABASE_URL")
    }
    return sorted(valores, key=len, reverse=True)


def redigir(texto: str) -> str:
    """Troca por `[REDIGIDO]` os valores de `*_API_KEY`/`*_TOKEN`/... do ambiente e formatos de chave."""
    for segredo in _segredos_do_ambiente():
        texto = texto.replace(segredo, MARCA_REDACAO)
    for padrao, troca in _PADROES_SEGREDO:
        texto = padrao.sub(troca, texto)
    return texto


def redigir_valor(valor: Any) -> Any:
    if isinstance(valor, str):
        return redigir(valor)
    if isinstance(valor, Mapping):
        return {redigir(str(k)): redigir_valor(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple, set, frozenset)):
        return [redigir_valor(v) for v in valor]
    return valor


class FiltroRedacao(logging.Filter):
    """Redige o registro no lugar: mensagem, campos extras, exceção formatada e stack."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            mensagem = record.getMessage()
        except Exception:  # noqa: BLE001 — log com argumentos inválidos não pode derrubar quem loga.
            mensagem = str(record.msg)
        record.msg, record.args = redigir(mensagem), None
        for chave in set(record.__dict__) - _RESERVADOS:
            record.__dict__[chave] = redigir_valor(record.__dict__[chave])
        if record.exc_info and record.exc_info[0] is not None:
            record._sift_tipo_excecao = record.exc_info[0].__name__
            record.exc_text = "".join(traceback.format_exception(*record.exc_info))
            record.exc_info = None
        if record.exc_text:
            record.exc_text = redigir(record.exc_text)
        if record.stack_info:
            record.stack_info = redigir(record.stack_info)
        return True


class FormatadorJSON(logging.Formatter):
    """Uma linha JSON por registro; a linha inteira passa por `redigir` antes de sair."""

    def format(self, record: logging.LogRecord) -> str:
        quando = datetime.fromtimestamp(record.created, UTC)
        linha: dict[str, Any] = {
            "ts": quando.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "nivel": record.levelname,
            "logger": record.name,
            "evento": record.getMessage(),
            **ids_de_contexto(),
        }
        for chave, valor in record.__dict__.items():
            if chave not in _RESERVADOS:
                linha[chave] = valor
        if record.exc_info and record.exc_info[0] is not None:
            record.exc_text = "".join(traceback.format_exception(*record.exc_info))
        if record.exc_text:
            classe = record.exc_info[0] if record.exc_info else None
            tipo = (
                classe.__name__
                if classe is not None
                else record.__dict__.get("_sift_tipo_excecao")
            )
            linha["excecao"] = {"tipo": tipo, "traceback": record.exc_text}
        return redigir(json.dumps(linha, ensure_ascii=False, default=str))


class _HandlerStderr(logging.StreamHandler):  # type: ignore[type-arg]
    """Escreve no `sys.stderr` do momento da emissão (sobrevive à troca do stream em testes)."""

    def __init__(self) -> None:
        logging.Handler.__init__(self)

    @property
    def stream(self) -> TextIO:
        return sys.stderr


def _nivel(nome: str | None) -> int:
    texto = (nome if nome is not None else os.environ.get(VARIAVEL_NIVEL, "")).strip()
    return logging.getLevelNamesMapping().get(texto.upper(), logging.INFO)


def configurar_logging(
    *, fluxo: TextIO | None = None, nivel: str | None = None
) -> logging.Logger:
    """Instala o handler JSON no logger `sift` (idempotente). Nível: argumento ou `SIFT_LOG_NIVEL`."""
    logger = logging.getLogger(NOME_LOGGER)
    for existente in list(logger.handlers):
        if getattr(existente, "_sift_json", False):
            logger.removeHandler(existente)
    handler: logging.Handler = (
        logging.StreamHandler(fluxo) if fluxo is not None else _HandlerStderr()
    )
    handler.setFormatter(FormatadorJSON())
    handler.addFilter(FiltroRedacao())
    handler._sift_json = True  # type: ignore[attr-defined]
    logger.addHandler(handler)
    logger.setLevel(_nivel(nivel))
    return logger


# Sem configuração explícita o logger fica mudo (o `lastResort` imprimiria sem redação).
logging.getLogger(NOME_LOGGER).addHandler(logging.NullHandler())


# --------------------------------------------- observabilidade: métricas da rodada (EF.16)
ARQUIVO_METRICAS = "metricas_rodada.json"
VERSAO_METRICAS = 1
VARIAVEL_PRECOS = "SIFT_PRECOS_IA_ARQUIVO"
_LOG = logging.getLogger(f"{NOME_LOGGER}.rodada")

type _Numero = int | float | None


def _somar[N: (int, float)](a: N | None, b: N | None) -> N | None:
    """Soma ignorando ausências: só vira `None` se nenhum dos lados tem dado."""
    if a is None:
        return b
    return a if b is None else a + b


def _inteiro(valor: object) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        return None
    return valor


def _numero(valor: object) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def pico_rss_kb() -> int | None:
    """Pico de memória residente do processo em KiB (`resource.getrusage`); `None` no Windows."""
    if sys.platform == "win32":
        return None
    pico = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return pico // 1024 if sys.platform == "darwin" else pico  # macOS informa bytes


def carregar_precos(arquivo: Path | str | None = None) -> dict[str, dict[str, float]]:
    """Tabela `provedor/modelo` -> preço por milhão de tokens (USD), lida de `SIFT_PRECOS_IA_ARQUIVO`.

    Não há preços embutidos: sem arquivo, ou sem a entrada do modelo, o custo fica `null`.
    """
    caminho = arquivo if arquivo is not None else os.environ.get(VARIAVEL_PRECOS)
    if not caminho:
        return {}
    try:
        bruto = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _LOG.warning("tabela_de_precos_ilegivel")
        return {}
    if not isinstance(bruto, dict):
        return {}
    tabela: dict[str, dict[str, float]] = {}
    for chave, preco in bruto.items():
        if not isinstance(preco, dict):
            continue
        entrada = _numero(preco.get("entrada_por_mtok_usd"))
        saida = _numero(preco.get("saida_por_mtok_usd"))
        if entrada is not None and saida is not None:
            tabela[str(chave)] = {
                "entrada_por_mtok_usd": entrada,
                "saida_por_mtok_usd": saida,
            }
    return tabela


def custo_estimado(
    provedor: str,
    modelo: str,
    tokens_entrada: int | None,
    tokens_saida: int | None,
    precos: Mapping[str, Mapping[str, float]] | None = None,
) -> float | None:
    """Custo em USD, ou `None` se faltar preço do modelo ou a contagem de tokens."""
    tabela = carregar_precos() if precos is None else precos
    preco = tabela.get(f"{provedor}/{modelo}")
    if preco is None or tokens_entrada is None or tokens_saida is None:
        return None
    return (
        tokens_entrada * preco["entrada_por_mtok_usd"]
        + tokens_saida * preco["saida_por_mtok_usd"]
    ) / 1_000_000


def _ia_vazia() -> dict[str, Any]:
    return {
        "chamadas": 0,
        "chamadas_com_erro": 0,
        "chamadas_sem_uso": 0,
        "chamadas_sem_preco": 0,
        "tokens_entrada": None,
        "tokens_saida": None,
        "custo_estimado_usd": None,
    }


def _acumular_ia(
    destino: dict[str, Any],
    *,
    ok: bool,
    tokens_entrada: int | None,
    tokens_saida: int | None,
    custo: float | None,
) -> None:
    destino["chamadas"] += 1
    destino["chamadas_com_erro"] += 0 if ok else 1
    destino["chamadas_sem_uso"] += (
        1 if tokens_entrada is None or tokens_saida is None else 0
    )
    destino["chamadas_sem_preco"] += 1 if custo is None else 0
    destino["tokens_entrada"] = _somar(destino["tokens_entrada"], tokens_entrada)
    destino["tokens_saida"] = _somar(destino["tokens_saida"], tokens_saida)
    destino["custo_estimado_usd"] = _somar(destino["custo_estimado_usd"], custo)


class MedidorRodada:
    """Acumula as métricas de uma rodada; pode continuar de um arquivo da mesma rodada."""

    def __init__(
        self, rodada_id: str | None, base: dict[str, Any] | None = None
    ) -> None:
        self._trava = threading.Lock()
        self.dados: dict[str, Any] = {
            "rodada_id": rodada_id,
            "atualizada_em": None,
            "etapas": {},
            "ia": {**_ia_vazia(), "por_modelo": {}},
            "coleta": {"paginas": 0, "bytes": 0},
            "rss_pico_kb": None,
        }
        if base is not None:
            for chave in self.dados:
                if chave in base:
                    self.dados[chave] = base[chave]

    def etapa(self, nome: str, duracao_s: float) -> None:
        with self._trava:
            atual = self.dados["etapas"].setdefault(
                nome, {"execucoes": 0, "duracao_s": 0.0}
            )
            atual["execucoes"] += 1
            atual["duracao_s"] = round(atual["duracao_s"] + duracao_s, 6)
        self.amostrar_rss()

    def chamada_ia(
        self,
        chave: str,
        *,
        ok: bool,
        tokens_entrada: int | None,
        tokens_saida: int | None,
        custo: float | None,
    ) -> None:
        with self._trava:
            ia = self.dados["ia"]
            for destino in (ia, ia["por_modelo"].setdefault(chave, _ia_vazia())):
                _acumular_ia(
                    destino,
                    ok=ok,
                    tokens_entrada=tokens_entrada,
                    tokens_saida=tokens_saida,
                    custo=custo,
                )

    def pagina(self, tamanho_bytes: int) -> None:
        with self._trava:
            self.dados["coleta"]["paginas"] += 1
            self.dados["coleta"]["bytes"] += tamanho_bytes

    def amostrar_rss(self) -> None:
        with self._trava:
            self.dados["rss_pico_kb"] = _maior(self.dados["rss_pico_kb"], pico_rss_kb())

    def resumo(self) -> dict[str, Any]:
        with self._trava:
            copia: dict[str, Any] = json.loads(json.dumps(self.dados))
            return copia


def _maior(a: int | None, b: int | None) -> int | None:
    return b if a is None else a if b is None else max(a, b)


_MEDIDOR: ContextVar[MedidorRodada | None] = ContextVar("sift_medidor", default=None)
_ETAPA: ContextVar[str | None] = ContextVar("sift_etapa", default=None)


def ler_metricas(pasta: Path | str) -> dict[str, Any] | None:
    """Métricas gravadas em `pasta/metricas_rodada.json`, ou `None` se não existirem/estiverem ilegíveis."""
    try:
        dados = json.loads((Path(pasta) / ARQUIVO_METRICAS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def _gravar_metricas(pasta: Path, medidor: MedidorRodada) -> None:
    medidor.amostrar_rss()
    medidor.dados["atualizada_em"] = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        gravar_json_atomico(
            pasta / ARQUIVO_METRICAS, medidor.resumo(), versao_esquema=VERSAO_METRICAS
        )
    except OSError:
        _LOG.warning("metricas_nao_gravadas")


@contextmanager
def rodada_medida(
    pasta: Path | str, rodada_id: str | None
) -> Iterator[MedidorRodada | None]:
    """Abre o contexto da rodada: `rodada_id` nos logs, medidor ativo e `metricas_rodada.json` ao sair.

    Se a mesma rodada já tem arquivo em `pasta` (coleta antes, verificação depois), continua dele.
    Aninhada na mesma rodada, reaproveita o medidor externo e deixa quem abriu gravar.
    """
    externo = _MEDIDOR.get()
    if externo is not None and externo.dados["rodada_id"] == rodada_id:
        yield externo
        return
    pasta = Path(pasta)
    base = ler_metricas(pasta)
    continua = (
        base is not None
        and rodada_id is not None
        and base.get("rodada_id") == rodada_id
    )
    medidor = MedidorRodada(rodada_id, base if continua else None)
    token = _MEDIDOR.set(medidor)
    inicio = perf_counter()
    try:
        with contexto_log(rodada_id=rodada_id):
            _LOG.info("rodada_inicio", extra={"retomada": continua})
            try:
                yield medidor
            finally:
                if rodada_id is not None:
                    _gravar_metricas(pasta, medidor)
                _LOG.info(
                    "rodada_fim",
                    extra={
                        "duracao_s": round(perf_counter() - inicio, 4),
                        "metricas": medidor.resumo(),
                    },
                )
    finally:
        _MEDIDOR.reset(token)


@contextmanager
def etapa(nome: str) -> Iterator[None]:
    """Mede e loga uma etapa (`etapa_fim` com `duracao_s`); soma na rodada ativa, se houver."""
    token = _ETAPA.set(nome)
    inicio = perf_counter()
    ok = True
    try:
        yield
    except Exception:
        ok = False
        raise
    finally:
        duracao = perf_counter() - inicio
        _ETAPA.reset(token)
        medidor = _MEDIDOR.get()
        if medidor is not None:
            medidor.etapa(nome, duracao)
        _LOG.info(
            "etapa_fim", extra={"etapa": nome, "duracao_s": round(duracao, 4), "ok": ok}
        )


def etapa_medida[**P, R](nome: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Decorador: executa a função dentro de `etapa(nome)`."""

    def aplicar(funcao: Callable[P, R]) -> Callable[P, R]:
        @wraps(funcao)
        def medida(*args: P.args, **kwargs: P.kwargs) -> R:
            with etapa(nome):
                return funcao(*args, **kwargs)

        return medida

    return aplicar


def registrar_pagina(tamanho_bytes: int) -> None:
    """Conta uma página coletada (e seus bytes de markdown) na rodada ativa."""
    medidor = _MEDIDOR.get()
    if medidor is not None:
        medidor.pagina(tamanho_bytes)


class _UsoIA:
    def __init__(self) -> None:
        self.tokens_entrada: int | None = None
        self.tokens_saida: int | None = None


_CHAMADA_IA: ContextVar[_UsoIA | None] = ContextVar("sift_chamada_ia", default=None)


def informar_uso(tokens_entrada: object, tokens_saida: object) -> None:
    """Chamado pelo adaptador do provedor, dentro de `medir_chamada_ia`, com o uso devolvido pela API."""
    uso = _CHAMADA_IA.get()
    if uso is not None:
        uso.tokens_entrada, uso.tokens_saida = (
            _inteiro(tokens_entrada),
            _inteiro(tokens_saida),
        )


@contextmanager
def medir_chamada_ia(provedor: str, modelo: str) -> Iterator[None]:
    """Registra uma chamada de IA: duração, tokens (se informados), custo estimado e sucesso."""
    uso = _UsoIA()
    token = _CHAMADA_IA.set(uso)
    inicio = perf_counter()
    ok = True
    try:
        yield
    except BaseException:
        ok = False
        raise
    finally:
        duracao = perf_counter() - inicio
        _CHAMADA_IA.reset(token)
        custo = custo_estimado(provedor, modelo, uso.tokens_entrada, uso.tokens_saida)
        medidor = _MEDIDOR.get()
        if medidor is not None:
            medidor.chamada_ia(
                f"{provedor}/{modelo}",
                ok=ok,
                tokens_entrada=uso.tokens_entrada,
                tokens_saida=uso.tokens_saida,
                custo=custo,
            )
        _LOG.info(
            "chamada_ia",
            extra={
                "etapa": _ETAPA.get(),
                "provedor": provedor,
                "modelo": modelo,
                "duracao_s": round(duracao, 4),
                "tokens_entrada": uso.tokens_entrada,
                "tokens_saida": uso.tokens_saida,
                "custo_estimado_usd": custo,
                "ok": ok,
            },
        )
