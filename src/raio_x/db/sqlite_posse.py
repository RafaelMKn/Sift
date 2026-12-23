"""Adaptador SQLite da posse do orquestrador (#257, migração 0010).

Satisfaz por tipagem estrutural a porta `raio_x.orquestracao.posse.ArmazenamentoPosse`, sem importar
a orquestração. Cada operação lê o relógio, o registro e grava numa transação `BEGIN IMMEDIATE`
(`escrita`): dois processos sobre o mesmo arquivo decidem um depois do outro. Dentro de uma
transação já aberta na mesma conexão, junta-se a ela. Instantes em microssegundos desde 1970 (UTC).
Nenhuma mensagem traz caminho nem valor gravado.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from raio_x.db.sqlite_base import (
    Conexoes,
    escrita,
    marca_desfeita,
    marcar,
    traduzindo,
    um,
)
from raio_x.erros import ExecucaoInvalida

_EPOCA = datetime(1970, 1, 1, tzinfo=UTC)


def _relogio_utc() -> datetime:
    return datetime.now(UTC)


def _texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not 1 <= len(valor) <= 200:
        raise ExecucaoInvalida(
            f"O campo {campo} deve ser um texto de 1 a 200 caracteres."
        )
    return valor


class PosseSqlite:
    """Quem conduz cada execução de um Workspace, sobre as conexões do `ArmazenamentoSqlite`."""

    def __init__(
        self,
        conexoes: Conexoes,
        *,
        workspace_id: str,
        relogio: Callable[[], datetime] | None = None,
    ) -> None:
        self._c = conexoes
        self._ws = _texto(workspace_id, "workspace_id")
        self._relogio = relogio or _relogio_utc

    @property
    def workspace_id(self) -> str:
        return self._ws

    @traduzindo
    def marcar(self) -> None:
        marcar(self._c.tx)

    @traduzindo
    def marca_desfeita(self) -> bool:
        return marca_desfeita(self._c.tx)

    def _agora_us(self) -> int:
        agora = self._relogio()
        if not isinstance(agora, datetime) or agora.utcoffset() is None:
            raise ExecucaoInvalida("O relógio deve devolver um instante com fuso.")
        return (agora - _EPOCA) // timedelta(microseconds=1)

    @traduzindo
    def assumir(self, investigation_run_id: str, validade_s: float) -> int | None:
        """A geração da posse nova, ou `None` enquanto a anterior está no prazo."""
        chave = (self._ws, _texto(investigation_run_id, "investigation_run_id"))
        with escrita(self._c.tx) as tx:
            agora = self._agora_us()
            expira = agora + round(validade_s * 1_000_000)
            linha = um(
                tx.execute(
                    "SELECT geracao, expira_us FROM posse_orquestrador"
                    " WHERE workspace_id = ? AND investigation_run_id = ?",
                    chave,
                )
            )
            if linha is None:
                tx.execute(
                    "INSERT INTO posse_orquestrador"
                    " (workspace_id, investigation_run_id, geracao, expira_us)"
                    " VALUES (?, ?, 1, ?)",
                    (*chave, expira),
                )
                return 1
            if agora < linha["expira_us"]:
                return None
            geracao = int(linha["geracao"]) + 1
            tx.execute(
                "UPDATE posse_orquestrador SET geracao = ?, expira_us = ?"
                " WHERE workspace_id = ? AND investigation_run_id = ?",
                (geracao, expira, *chave),
            )
            return geracao

    @traduzindo
    def renovar(
        self, investigation_run_id: str, geracao: int, validade_s: float
    ) -> bool:
        """Estende (nunca encurta) o prazo se ninguém assumiu depois; senão `False`, sem gravar."""
        with escrita(self._c.tx) as tx:
            expira = self._agora_us() + round(validade_s * 1_000_000)
            cursor = tx.execute(
                "UPDATE posse_orquestrador SET expira_us = MAX(expira_us, ?)"
                " WHERE workspace_id = ? AND investigation_run_id = ? AND geracao = ?",
                (expira, self._ws, investigation_run_id, geracao),
            )
            return cursor.rowcount == 1

    @traduzindo
    def soltar(self, investigation_run_id: str, geracao: int) -> None:
        with escrita(self._c.tx) as tx:
            tx.execute(
                "UPDATE posse_orquestrador SET expira_us = 0"
                " WHERE workspace_id = ? AND investigation_run_id = ? AND geracao = ?",
                (self._ws, investigation_run_id, geracao),
            )
