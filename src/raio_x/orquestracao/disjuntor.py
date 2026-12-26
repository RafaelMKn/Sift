"""Circuit breaker por fonte e adiamento de pista (#216, parte 3b da #39).

A fonte é a de `chave_da_fonte`: `Manifesto.politica`, e aberta ela vale para todos os adaptadores
dela; ou, quando cada recurso é um servidor diferente (site), a política mais o resumo do domínio, e
aberta ela vale só para aquele servidor (#275). Três estados: fechado (conta as falhas seguidas),
aberto (até o fim da janela, ninguém passa) e meio-aberto (passa uma tentativa por vez, a sonda). O
estado fica num `ArmazenamentoDisjuntor` injetado, que lê e grava sob a mesma trava, então vale entre
processos. Este módulo não lê relógio: o instante chega do armazenamento, em microssegundos.
"""

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from raio_x.orquestracao.configuracao import conferir_campos, inteiro_positivo, secao
from raio_x.orquestracao.erros import OrquestracaoInvalida
from raio_x.orquestracao.orcamento import segundos
from raio_x.pistas import Action, Manifesto, Node

EVENTO_DE_ABERTURA = "disjuntor_aberto"
EVENTO_DE_FECHAMENTO = "disjuntor_fechado"
EVENTO_DE_TROCA = "disjuntor_fonte_trocada"
EVENTO_DE_ADIAMENTO = "disjuntor_pista_adiada"

type Registro = Mapping[str, int | None]
type Mudanca = Callable[[Registro | None, int], Registro | None]


def chave_da_fonte(manifesto: Manifesto, recurso: Node) -> str:
    """A chave do disjuntor para uma Action do adaptador sobre `recurso`.

    É o único lugar que a monta: admitir, contar, trocar de fonte e adiar usam esta função. O
    domínio entra só como os 32 primeiros caracteres do SHA-256; o endereço não é guardado.
    """
    if not manifesto.servidor_por_recurso:
        return manifesto.politica
    dominio = recurso.dominio
    if dominio is None:
        raise OrquestracaoInvalida("O recurso da Action não é um servidor.")
    resumo = hashlib.sha256(dominio.encode("utf-8")).hexdigest()[:32]
    return f"{manifesto.politica}:{resumo}"


class EstadoDoDisjuntor(StrEnum):
    FECHADO = "fechado"
    ABERTO = "aberto"
    MEIO_ABERTO = "meio_aberto"


class CodigoDoDisjuntor(StrEnum):
    """Código fixo dos RunEvents do disjuntor. Nunca texto livre."""

    LIMIAR_DE_FALHAS = "limiar_de_falhas"
    SONDA_FALHOU = "sonda_falhou"
    SONDA_BEM_SUCEDIDA = "sonda_bem_sucedida"
    FONTE_INDISPONIVEL = "fonte_indisponivel"


class MotivoDoAdiamento(StrEnum):
    FONTE_INDISPONIVEL = "fonte_indisponivel"


@dataclass(frozen=True, slots=True)
class Adiamento:
    """Action que não rodou porque nenhuma fonte elegível estava disponível. Não reprova o alvo."""

    acao: Action
    motivo: MotivoDoAdiamento


@dataclass(frozen=True, slots=True)
class CalibracaoDoDisjuntor:
    """Seção `disjuntor` de `calibracao.json`."""

    limiar_de_falhas: int
    janela_de_espera_s: float
    validade_da_sonda_s: float

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "CalibracaoDoDisjuntor":
        dados = secao("disjuntor", dados)
        campos = ("limiar_de_falhas", "janela_de_espera_s", "validade_da_sonda_s")
        conferir_campos("disjuntor", dados, campos)
        return cls(
            inteiro_positivo("disjuntor.limiar_de_falhas", dados["limiar_de_falhas"]),
            segundos("disjuntor.janela_de_espera_s", dados["janela_de_espera_s"]),
            segundos("disjuntor.validade_da_sonda_s", dados["validade_da_sonda_s"]),
        )


@dataclass(frozen=True, slots=True)
class Passagem:
    """Licença para uma tentativa. `geracao` muda a cada abertura, fechamento e sonda nova: o
    resultado de uma passagem antiga não mexe no estado."""

    fonte: str
    geracao: int
    sonda: bool


class ArmazenamentoDisjuntor(Protocol):
    """Estado por fonte de um Workspace (`raio_x.db.sqlite_disjuntor.DisjuntorSqlite`)."""

    @property
    def workspace_id(self) -> str: ...

    def marcar(self) -> None:
        """Deixa uma marca (um SAVEPOINT) na conexão em que o estado é gravado."""
        ...

    def marca_desfeita(self) -> bool:
        """`True` se a marca sumiu com um rollback; senão a solta e devolve `False`."""
        ...

    def alterar(self, fonte: str, mudanca: Mudanca) -> None:
        """Chama `mudanca(registro, agora_us)` sob a trava e grava o que ela devolver.

        O registro tem `falhas`, `geracao`, `aberto_ate_us` e `sonda_ate_us`; `None` na entrada é
        fonte sem registro, e na saída é nada a gravar.
        """
        ...


_NOVO: Registro = {
    "falhas": 0,
    "geracao": 0,
    "aberto_ate_us": None,
    "sonda_ate_us": None,
}


def _estado(registro: Registro, agora: int) -> EstadoDoDisjuntor:
    ate = registro["aberto_ate_us"]
    if ate is None:
        return EstadoDoDisjuntor.FECHADO
    return EstadoDoDisjuntor.ABERTO if agora < ate else EstadoDoDisjuntor.MEIO_ABERTO


def _sonda_viva(registro: Registro, agora: int) -> bool:
    ate = registro["sonda_ate_us"]
    return ate is not None and agora < ate


def _proxima(registro: Registro, **campos: int | None) -> Registro:
    return {**registro, "geracao": (registro["geracao"] or 0) + 1, **campos}


class Disjuntor:
    def __init__(
        self,
        armazenamento: ArmazenamentoDisjuntor,
        calibracao: CalibracaoDoDisjuntor,
    ) -> None:
        self._arm = armazenamento
        self._limiar = calibracao.limiar_de_falhas
        self._janela_us = round(calibracao.janela_de_espera_s * 1_000_000)
        self._sonda_us = round(calibracao.validade_da_sonda_s * 1_000_000)

    @property
    def workspace_id(self) -> str:
        return self._arm.workspace_id

    def marcar(self) -> None:
        self._arm.marcar()

    def marca_desfeita(self) -> bool:
        return self._arm.marca_desfeita()

    def _consultar[T](
        self, fonte: str, decidir: Callable[[Registro, int], tuple[Registro | None, T]]
    ) -> T:
        saida: list[T] = []

        def mudanca(registro: Registro | None, agora: int) -> Registro | None:
            novo, resposta = decidir(registro or _NOVO, agora)
            saida.append(resposta)
            return novo

        self._arm.alterar(fonte, mudanca)
        return saida[0]

    def estado(self, fonte: str) -> EstadoDoDisjuntor:
        return self._consultar(fonte, lambda r, agora: (None, _estado(r, agora)))

    def bloqueada(self, fonte: str) -> bool:
        """Aberta, ou meio-aberta com a sonda de alguém em andamento. Não reserva a sonda."""

        def decidir(r: Registro, agora: int) -> tuple[None, bool]:
            estado = _estado(r, agora)
            return None, estado is EstadoDoDisjuntor.ABERTO or (
                estado is EstadoDoDisjuntor.MEIO_ABERTO and _sonda_viva(r, agora)
            )

        return self._consultar(fonte, decidir)

    def admitir(self, fonte: str) -> Passagem | None:
        """A passagem para uma tentativa, ou `None`. No meio-aberto, só um processo a recebe."""

        def decidir(r: Registro, agora: int) -> tuple[Registro | None, Passagem | None]:
            estado = _estado(r, agora)
            if estado is EstadoDoDisjuntor.FECHADO:
                return None, Passagem(fonte, r["geracao"] or 0, sonda=False)
            if estado is EstadoDoDisjuntor.ABERTO or _sonda_viva(r, agora):
                return None, None
            novo = _proxima(r, sonda_ate_us=agora + self._sonda_us)
            return novo, Passagem(fonte, novo["geracao"] or 0, sonda=True)

        return self._consultar(fonte, decidir)

    def sucesso(self, passagem: Passagem) -> bool:
        """Zera a contagem. `True` quando a sonda fechou o disjuntor."""

        def decidir(r: Registro, agora: int) -> tuple[Registro | None, bool]:
            if r["geracao"] != passagem.geracao:
                return None, False
            if passagem.sonda:
                return (
                    _proxima(r, falhas=0, aberto_ate_us=None, sonda_ate_us=None),
                    True,
                )
            return ({**r, "falhas": 0} if r["falhas"] else None), False

        return self._consultar(passagem.fonte, decidir)

    def falha(self, passagem: Passagem) -> CodigoDoDisjuntor | None:
        """Conta a falha. Devolve o código quando ela abre (ou reabre) o disjuntor."""

        def decidir(
            r: Registro, agora: int
        ) -> tuple[Registro | None, CodigoDoDisjuntor | None]:
            if r["geracao"] != passagem.geracao:
                return None, None
            ate = agora + self._janela_us
            if passagem.sonda:
                novo = _proxima(r, aberto_ate_us=ate, sonda_ate_us=None)
                return novo, CodigoDoDisjuntor.SONDA_FALHOU
            falhas = (r["falhas"] or 0) + 1
            if falhas < self._limiar:
                return {**r, "falhas": falhas}, None
            novo = _proxima(r, falhas=falhas, aberto_ate_us=ate)
            return novo, CodigoDoDisjuntor.LIMIAR_DE_FALHAS

        return self._consultar(passagem.fonte, decidir)

    def devolver(self, passagem: Passagem) -> None:
        """A tentativa não chegou à fonte, ou o fim dela não diz nada sobre a fonte."""

        def decidir(r: Registro, agora: int) -> tuple[Registro | None, None]:
            if passagem.sonda and r["geracao"] == passagem.geracao:
                return {**r, "sonda_ate_us": None}, None
            return None, None

        self._consultar(passagem.fonte, decidir)
