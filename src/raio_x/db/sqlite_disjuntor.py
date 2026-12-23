"""Adaptador SQLite do disjuntor por fonte (#216, migração 0009).

Satisfaz por tipagem estrutural a porta `raio_x.orquestracao.disjuntor.ArmazenamentoDisjuntor`, sem
importar a orquestração. Cada alteração lê o relógio, o registro e grava numa transação
`BEGIN IMMEDIATE` (`escrita`): dois processos sobre o mesmo arquivo decidem um depois do outro.
Dentro de uma transação já aberta na mesma conexão, junta-se a ela, e o RunEvent confirma junto.
Instantes em microssegundos desde 1970 (UTC). Nenhuma mensagem traz caminho nem valor gravado.
"""

from collections.abc import Callable, Mapping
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

_CAMPOS = ("falhas", "geracao", "aberto_ate_us", "sonda_ate_us")
_EPOCA = datetime(1970, 1, 1, tzinfo=UTC)


def _relogio_utc() -> datetime:
    return datetime.now(UTC)


def _texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not 1 <= len(valor) <= 200:
        raise ExecucaoInvalida(
            f"O campo {campo} deve ser um texto de 1 a 200 caracteres."
        )
    return valor


class DisjuntorSqlite:
    """O estado dos disjuntores de um Workspace, sobre as conexões do `ArmazenamentoSqlite`."""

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
    def alterar(
        self,
        fonte: str,
        mudanca: Callable[
            [Mapping[str, int | None] | None, int], Mapping[str, int | None] | None
        ],
    ) -> None:
        chave = (self._ws, _texto(fonte, "fonte"))
        with escrita(self._c.tx) as tx:
            agora = self._agora_us()
            linha = um(
                tx.execute(
                    "SELECT falhas, geracao, aberto_ate_us, sonda_ate_us FROM disjuntor_fonte"
                    " WHERE workspace_id = ? AND fonte = ?",
                    chave,
                )
            )
            novo = mudanca(linha, agora)
            if novo is None:
                return
            valores = tuple(novo[campo] for campo in _CAMPOS)
            # Sem upsert: o gatilho da 0009 recusa qualquer INSERT sobre uma chave que já existe.
            if linha is None:
                tx.execute(
                    "INSERT INTO disjuntor_fonte (falhas, geracao, aberto_ate_us, sonda_ate_us,"
                    " workspace_id, fonte) VALUES (?, ?, ?, ?, ?, ?)",
                    (*valores, *chave),
                )
            else:
                tx.execute(
                    "UPDATE disjuntor_fonte SET falhas = ?, geracao = ?, aberto_ate_us = ?,"
                    " sonda_ate_us = ? WHERE workspace_id = ? AND fonte = ?",
                    (*valores, *chave),
                )
