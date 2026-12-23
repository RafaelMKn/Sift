"""Consulta avulsa de um CNPJ pela BrasilAPI, desligada por padrão (#253).

Contrato em `docs/engenharia/site.md`. O módulo não grava o resultado, não usa cache nem log e
não o trata como Evidência. Não há transporte padrão: quem chama injeta o transporte, o relógio
e a espera.
"""

import json
import re
import threading
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj
from raio_x.mascara_cpf import mascarar_cpf_no_nome
from raio_x.site.ritmo import Ritmo

URL_BASE = "https://brasilapi.com.br/api/cnpj/v1/"
PRAZO_S = 10.0
MAX_BYTES_DO_CORPO = 1024 * 1024
SITUACOES = frozenset({"ATIVA", "BAIXADA", "INAPTA", "NULA", "SUSPENSA"})
SITUACAO_NAO_RECONHECIDA = "NAO_RECONHECIDA"
# Só estas chaves da resposta sobrevivem à leitura do JSON; o resto nem chega a um objeto.
_CHAVES = frozenset(
    {
        "cnpj",
        "razao_social",
        "nome_fantasia",
        "descricao_situacao_cadastral",
        "cnae_fiscal",
        "data_inicio_atividade",
        "municipio",
        "uf",
    }
)

# Recebe a URL e o prazo em segundos; devolve o status HTTP e o corpo em partes.
Transporte = Callable[[str, float], tuple[int, Iterable[bytes]]]


class Motivo(StrEnum):
    DESLIGADA = "desligada"
    INDISPONIVEL = "indisponivel"


class Codigo(StrEnum):
    """Por que a consulta ficou indisponível."""

    FALHA_NO_TRANSPORTE = "falha_no_transporte"
    TEMPO_ESGOTADO = "tempo_esgotado"
    NAO_ENCONTRADO = "nao_encontrado"
    LIMITE_EXCEDIDO = "limite_excedido"
    SERVICO_INDISPONIVEL = "servico_indisponivel"
    STATUS_INESPERADO = "status_inesperado"
    CORPO_INVALIDO = "corpo_invalido"
    CORPO_ACIMA_DO_LIMITE = "corpo_acima_do_limite"
    CNPJ_DIVERGENTE = "cnpj_divergente"


_CODIGO_DO_STATUS = {
    404: Codigo.NAO_ENCONTRADO,
    429: Codigo.LIMITE_EXCEDIDO,
    503: Codigo.SERVICO_INDISPONIVEL,
}


@dataclass(frozen=True, slots=True)
class DadosCadastrais:
    """Os seis campos que saem da resposta. `None` é campo ausente ou em branco."""

    razao_social: str | None = field(repr=False)
    nome_fantasia: str | None = field(repr=False)
    situacao_cadastral: str | None = field(repr=False)
    cnae_principal: str | None = field(repr=False)
    municipio: str | None = field(repr=False)
    uf: str | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class ResultadoConsulta:
    """Com dados, `motivo` é `None`. Sem dados, a ausência não é nota sobre o Lead."""

    motivo: Motivo | None = None
    codigo: Codigo | None = None
    dados: DadosCadastrais | None = None


@dataclass(frozen=True, slots=True)
class SituacaoCadastral:
    """O que o guardrail de CNPJ usa (#271). Só valores de formato fechado, sem texto livre."""

    situacao: str | None = field(repr=False)
    data_abertura: str | None = field(repr=False)
    cnae_principal: str | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class ResultadoSituacao:
    motivo: Motivo | None = None
    codigo: Codigo | None = None
    dados: SituacaoCadastral | None = None


class _Falha(Exception):
    def __init__(self, codigo: Codigo) -> None:
        super().__init__(codigo.value)
        self.codigo = codigo


class _RitmoDoProcesso:
    """Um `Ritmo` para o processo inteiro; relógio e espera são os da chamada em curso."""

    def __init__(self) -> None:
        self._trava = threading.Lock()
        self._relogio: Callable[[], float]
        self._dormir: Callable[[float], None]
        self._ritmo = Ritmo(lambda: self._relogio(), lambda s: self._dormir(s))

    def aguardar(
        self, relogio: Callable[[], float], dormir: Callable[[float], None]
    ) -> None:
        with self._trava:
            self._relogio, self._dormir = relogio, dormir
            self._ritmo.aguardar("brasilapi")


_RITMO = _RitmoDoProcesso()


def consultar_cnpj(
    cnpj: str,
    *,
    transporte: Transporte,
    relogio: Callable[[], float],
    dormir: Callable[[float], None],
    ativada: bool = False,
) -> ResultadoConsulta:
    """Consulta um CNPJ, só se `ativada` for exatamente `True`.

    Levanta `IdentidadeInvalida`, antes de qualquer efeito, quando `cnpj` não é um CNPJ
    único e válido (lista e lote inclusos). Falhas da consulta voltam no resultado.
    """
    if ativada is not True:
        return ResultadoConsulta(Motivo.DESLIGADA)
    try:
        dados = _cadastrais(_pedir(cnpj, transporte, relogio, dormir))
    except _Falha as falha:
        return ResultadoConsulta(Motivo.INDISPONIVEL, falha.codigo)
    return ResultadoConsulta(dados=dados)


def consultar_situacao(
    cnpj: str,
    *,
    transporte: Transporte,
    relogio: Callable[[], float],
    dormir: Callable[[float], None],
    ativada: bool = False,
) -> ResultadoSituacao:
    """Como `consultar_cnpj`, mas sem razão social nem outro campo que identifique pessoa."""
    if ativada is not True:
        return ResultadoSituacao(Motivo.DESLIGADA)
    try:
        dados = _situacao(_pedir(cnpj, transporte, relogio, dormir))
    except _Falha as falha:
        return ResultadoSituacao(Motivo.INDISPONIVEL, falha.codigo)
    return ResultadoSituacao(dados=dados)


def _pedir(
    cnpj: str,
    transporte: Transporte,
    relogio: Callable[[], float],
    dormir: Callable[[float], None],
) -> dict[str, Any]:
    """Valida o CNPJ, espera o ritmo e faz o único pedido."""
    consultado = normalizar_cnpj(cnpj)
    _RITMO.aguardar(relogio, dormir)
    corpo = _buscar(URL_BASE + consultado, transporte, relogio)
    return _ler(corpo, consultado)


def _buscar(url: str, transporte: Transporte, relogio: Callable[[], float]) -> bytes:
    """Um pedido só, sem repetição. O corpo é lido até o teto de bytes e de tempo."""
    inicio = relogio()
    partes: Iterable[bytes] | None = None
    try:
        status, partes = transporte(url, PRAZO_S)
        if status != 200:
            raise _Falha(_CODIGO_DO_STATUS.get(status, Codigo.STATUS_INESPERADO))
        corpo = bytearray()
        for parte in partes:
            if not isinstance(parte, bytes):
                raise _Falha(Codigo.CORPO_INVALIDO)
            if len(corpo) + len(parte) > MAX_BYTES_DO_CORPO:
                raise _Falha(Codigo.CORPO_ACIMA_DO_LIMITE)
            corpo += parte
            _conferir_prazo(inicio, relogio)
        _conferir_prazo(inicio, relogio)
        return bytes(corpo)
    except _Falha:
        raise
    except TimeoutError:
        raise _Falha(Codigo.TEMPO_ESGOTADO) from None
    except Exception:  # noqa: BLE001 - a mensagem do transporte pode citar a URL e o CNPJ.
        raise _Falha(Codigo.FALHA_NO_TRANSPORTE) from None
    finally:
        fechar = getattr(partes, "close", None)
        if callable(fechar):
            with suppress(Exception):
                fechar()


def _conferir_prazo(inicio: float, relogio: Callable[[], float]) -> None:
    if relogio() - inicio > PRAZO_S:
        raise _Falha(Codigo.TEMPO_ESGOTADO)


def _so_campos_usados(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    return {chave: valor for chave, valor in pares if chave in _CHAVES}


def _ler(corpo: bytes, consultado: str) -> dict[str, Any]:
    try:
        resposta: dict[str, Any] = json.loads(
            corpo.decode("utf-8"), object_pairs_hook=_so_campos_usados
        )
        recebido = normalizar_cnpj(resposta["cnpj"])
    except (ValueError, TypeError, KeyError, RecursionError, IdentidadeInvalida):
        raise _Falha(Codigo.CORPO_INVALIDO) from None
    if recebido != consultado:
        raise _Falha(Codigo.CNPJ_DIVERGENTE)
    return resposta


def _cadastrais(resposta: dict[str, Any]) -> DadosCadastrais:
    razao = _texto(resposta.get("razao_social"))
    fantasia = _texto(resposta.get("nome_fantasia"))
    return DadosCadastrais(
        razao_social=None if razao is None else mascarar_cpf_no_nome(razao),
        nome_fantasia=None if fantasia is None else mascarar_cpf_no_nome(fantasia),
        situacao_cadastral=_texto(resposta.get("descricao_situacao_cadastral")),
        cnae_principal=_cnae(resposta.get("cnae_fiscal")),
        municipio=_texto(resposta.get("municipio")),
        uf=_texto(resposta.get("uf")),
    )


def _situacao(resposta: dict[str, Any]) -> SituacaoCadastral:
    """A situação decide; data e CNAE fora do formato ficam vazios, sem mudar a decisão."""
    situacao = _texto(resposta.get("descricao_situacao_cadastral"))
    if situacao is not None and situacao not in SITUACOES:
        situacao = SITUACAO_NAO_RECONHECIDA
    data = resposta.get("data_inicio_atividade")
    if not (
        isinstance(data, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", data, re.ASCII)
    ):
        data = None
    try:
        cnae = _cnae(resposta.get("cnae_fiscal"))
    except _Falha:
        cnae = None
    return SituacaoCadastral(situacao, data, cnae)


def _texto(valor: Any) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise _Falha(Codigo.CORPO_INVALIDO)
    return valor.strip() or None


def _cnae(valor: Any) -> str | None:
    """CNAE com 7 dígitos; a fonte manda número, que perde o zero à esquerda."""
    if type(valor) is int and 0 < valor <= 9_999_999:
        return f"{valor:07d}"
    texto = _texto(valor)
    if texto is None or (len(texto) == 7 and texto.isascii() and texto.isdigit()):
        return texto
    raise _Falha(Codigo.CORPO_INVALIDO)
