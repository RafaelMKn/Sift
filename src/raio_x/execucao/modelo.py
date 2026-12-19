"""Modelo das execuções duráveis (ADR 0010, #145): tipos e a máquina de estados da InvestigationRun.

Camada de Aplicação: só regras e tipos, sem SQL, sem relógio e sem rede. A persistência entra por
injeção como `ArmazenamentoExecucao` (uma porta); o adaptador SQLite fica em `raio_x.db` e não
importa este módulo. O banco repete a tabela de transições num gatilho (migração 0003) e o teste
`tests/execucao/test_execucao_maquina.py` confere os dois, par a par.

Estado de execução e estado de qualificação são separados: nada aqui fala de qualificação.
"""

from collections.abc import Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol

from raio_x.erros import ExecucaoInvalida, TransicaoInvalida

__all__ = [
    "ESTADOS",
    "ESTADOS_DO_ITEM",
    "ESTADOS_TERMINAIS",
    "ORIGENS",
    "ORIGENS_NOVAS",
    "TIPOS_DE_EXECUCAO",
    "TRANSICOES",
    "ArmazenamentoExecucao",
    "Execucao",
    "ExecucaoInvalida",
    "RunEvent",
    "TransicaoInvalida",
    "WorkItem",
    "proximos_estados",
    "transicao_permitida",
    "validar_transicao",
]

Linha = dict[str, Any]

ESTADOS = (
    "na_fila",
    "rodando",
    "pausando",
    "pausada",
    "cancelando",
    "cancelada",
    "concluida",
    "falhou",
)
ESTADOS_TERMINAIS = frozenset({"cancelada", "concluida", "falhou"})
ORIGENS = ("avulsa", "prospeccao", "migrada")
# `migrada` só nasce na migração dos JSON e Lotes (#104); uma execução nova é avulsa ou de prospecção.
ORIGENS_NOVAS = ("avulsa", "prospeccao")
TIPOS_DE_EXECUCAO = ("prospecting_run", "investigation_run")
# Estados do item. As transições entre eles são da fila (#146); aqui só o conjunto que o banco aceita.
ESTADOS_DO_ITEM = ("pendente", "em_execucao", "concluido", "falhou", "cancelado")

# Transições permitidas, de cada estado para os seguintes. Qualquer outro par é recusado, inclusive
# o de um estado para ele mesmo; os terminais não têm saída. Retomar uma execução pausada a devolve
# à fila (`pausada -> na_fila`): `rodando` só se alcança saindo da fila.
TRANSICOES: Mapping[str, frozenset[str]] = {
    "na_fila": frozenset({"rodando", "pausada", "cancelada"}),
    "rodando": frozenset({"pausando", "cancelando", "concluida", "falhou"}),
    "pausando": frozenset({"pausada", "cancelando", "concluida", "falhou"}),
    "pausada": frozenset({"na_fila", "cancelada"}),
    "cancelando": frozenset({"cancelada"}),
    "cancelada": frozenset(),
    "concluida": frozenset(),
    "falhou": frozenset(),
}


def transicao_permitida(de: str, para: str) -> bool:
    """True só para um par do contrato; estado desconhecido nunca é permitido."""
    return para in TRANSICOES.get(de, frozenset())


def proximos_estados(de: str) -> frozenset[str]:
    """Os estados a que `de` pode ir. Estado desconhecido é recusado, não tratado como terminal."""
    if de not in TRANSICOES:
        raise TransicaoInvalida("Estado de execução desconhecido.")
    return TRANSICOES[de]


def validar_transicao(de: str, para: str) -> None:
    """Levanta `TransicaoInvalida` se o par não está no contrato. A mensagem só cita estados do contrato."""
    if de not in TRANSICOES or para not in TRANSICOES:
        raise TransicaoInvalida("Estado de execução desconhecido.")
    if para not in TRANSICOES[de]:
        raise TransicaoInvalida(f"Transição fora do contrato: {de} -> {para}.")


@dataclass(frozen=True, slots=True)
class Execucao:
    """InvestigationRun. `origem` e `id_legado` só existem na execução migrada."""

    workspace_id: str
    investigation_run_id: str
    estado: str
    tipo_origem: str
    prospecting_run_id: str | None
    origem: str | None
    id_legado: str | None
    rodada_id: str | None
    iniciada_em: str | None
    versao_codigo: str | None
    migrado_em: str | None
    criada_em: str
    terminada_em: str | None
    motivo: str | None

    @classmethod
    def de_linha(cls, linha: Linha) -> "Execucao":
        return cls(**{nome: linha[nome] for nome in cls.__dataclass_fields__})

    @property
    def terminada(self) -> bool:
        return self.estado in ESTADOS_TERMINAIS


@dataclass(frozen=True, slots=True)
class WorkItem:
    """Unidade de trabalho de uma execução. A chave de idempotência é `(acao, recurso, escopo)`."""

    workspace_id: str
    work_item_id: str
    investigation_run_id: str
    acao: str
    recurso: str
    escopo: str
    estado: str
    tentativas: int
    limite_tentativas: int
    dono: str | None
    lease_expira_em: str | None
    checkpoint: Any
    resultado_parcial: Any
    criado_em: str
    atualizado_em: str

    @classmethod
    def de_linha(cls, linha: Linha) -> "WorkItem":
        return cls(**{nome: linha[nome] for nome in cls.__dataclass_fields__})


@dataclass(frozen=True, slots=True)
class RunEvent:
    """Evento de uma execução, só de acréscimo. `sequencia` começa em 1 em cada execução."""

    workspace_id: str
    event_id: str
    tipo_execucao: str
    execucao_id: str
    sequencia: int
    ts: str
    evento: str
    carga: dict[str, Any]

    @classmethod
    def de_linha(cls, linha: Linha) -> "RunEvent":
        return cls(**{nome: linha[nome] for nome in cls.__dataclass_fields__})


class ArmazenamentoExecucao(Protocol):
    """Porta de persistência das execuções. Toda operação leva `workspace_id`.

    Escrita em `BEGIN IMMEDIATE`; uma escrita dentro de uma transação já aberta na mesma conexão se
    junta a ela (quem abriu confirma ou desfaz tudo). Erros: `ErroPersistencia` e subclasses,
    `ExecucaoInvalida`, `TransicaoInvalida`, `EstadoAnteriorDivergente`.
    """

    def transacao(self) -> AbstractContextManager[None]:
        """Agrupa as operações do bloco numa só transação: tudo confirma junto ou nada confirma."""
        ...

    def inserir_execucao(
        self,
        workspace_id: str,
        investigation_run_id: str,
        tipo_origem: str,
        prospecting_run_id: str | None,
        criada_em: str,
    ) -> bool:
        """Cria a execução em `na_fila`. False se o id já existia com os mesmos dados."""
        ...

    def obter_execucao(
        self, workspace_id: str, investigation_run_id: str
    ) -> Linha | None: ...

    def transicionar_execucao(
        self,
        workspace_id: str,
        investigation_run_id: str,
        *,
        estado_anterior: str,
        estado_novo: str,
        em: str,
        motivo: str | None = None,
    ) -> Linha:
        """Grava a transição só se o estado gravado ainda é `estado_anterior`; devolve a linha nova."""
        ...

    def inserir_work_item(
        self,
        workspace_id: str,
        work_item_id: str,
        investigation_run_id: str,
        acao: str,
        recurso: str,
        escopo: str,
        limite_tentativas: int,
        criado_em: str,
    ) -> tuple[Linha, bool]:
        """Cria o item `pendente`, ou devolve o que já existe para a mesma chave. `(linha, criado)`."""
        ...

    def obter_work_item(self, workspace_id: str, work_item_id: str) -> Linha | None: ...

    def obter_work_item_por_chave(
        self,
        workspace_id: str,
        investigation_run_id: str,
        acao: str,
        recurso: str,
        escopo: str,
    ) -> Linha | None: ...

    def listar_work_items(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[Linha]: ...

    def acrescentar_evento(
        self,
        workspace_id: str,
        tipo_execucao: str,
        execucao_id: str,
        event_id: str,
        ts: str,
        evento: str,
        carga: Mapping[str, Any],
    ) -> Linha:
        """Acrescenta o evento com a próxima sequência da execução e o devolve."""
        ...

    def listar_eventos(
        self,
        workspace_id: str,
        tipo_execucao: str,
        execucao_id: str,
        *,
        depois_de: int = 0,
        limite: int = 1000,
    ) -> list[Linha]: ...
