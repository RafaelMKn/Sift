"""Adaptador SQLite do orçamento compartilhado da orquestração (#215, migração 0008).

Satisfaz por tipagem estrutural a porta `raio_x.orquestracao.orcamento.ArmazenamentoOrcamento`; o
pacote de orquestração não é importado aqui (a Infraestrutura não depende do Domínio), então as
dimensões abaixo repetem `raio_x.orquestracao.orcamento.DIMENSOES` e um teste confere as duas.

Cada operação de escrita roda numa transação `BEGIN IMMEDIATE` (`escrita`): o relógio é lido já sob a
trava, as reservas que deixaram de valer são apagadas e a decisão e a gravação acontecem juntas. Assim
dois processos sobre o mesmo arquivo nunca somam, entre confirmado e reservado, mais que o limite.
Dentro de `ExecucaoSqlite.transacao()` (a mesma conexão), a operação se junta à transação aberta: é
assim que o gasto confirmado, a conclusão do WorkItem e o RunEvent confirmam juntos ou nenhum confirma.

Uma reserva vale até `expira_em` enquanto não está vinculada; vinculada, vale enquanto o lease do
WorkItem vale: item `em_execucao`, mesmo dono do lease, mesma tentativa e prazo no futuro. Um lease
ilegível ou sem fuso conta como vencido, pelo instante e não pela ordem do texto, como na fila.
Nenhuma mensagem de erro traz caminho nem valor gravado.
"""

import math
import sqlite3
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.erros import (
    ConflitoDeIdentidade,
    ExecucaoInvalida,
    ReferenciaInexistente,
)

DIMENSOES = ("acoes", "ms", "bytes", "tokens")
LIMITE_DO_DONO = 200
LIMITE_DA_VALIDADE_S = 3600
# O teto do INTEGER do SQLite: acima dele o driver levanta `OverflowError` antes de gravar.
MAIOR_INTEIRO = 2**63 - 1
SITUACOES = ("reservada", "sem_saldo", "fechado", "aguardando_vez")

_RESERVA = (
    "r.reserva_id, r.dono, r.estimativa_acoes, r.estimativa_ms, r.estimativa_bytes,"
    " r.estimativa_tokens, r.expira_em, r.work_item_id, r.dono_do_lease, r.tentativa,"
    " w.estado AS item_estado, w.dono AS item_dono, w.tentativas AS item_tentativas,"
    " w.lease_expira_em AS item_lease"
)


def _relogio_utc() -> datetime:
    return datetime.now(UTC)


def _texto(valor: object, campo: str, limite: int = LIMITE_DO_DONO) -> str:
    if not isinstance(valor, str) or not valor or len(valor) > limite:
        raise ExecucaoInvalida(
            f"O campo {campo} deve ser um texto de 1 a {limite} caracteres."
        )
    return valor


def _inteiro(valor: object, campo: str, minimo: int = 0) -> int:
    if (
        isinstance(valor, bool)
        or not isinstance(valor, int)
        or not minimo <= valor <= MAIOR_INTEIRO
    ):
        raise ExecucaoInvalida(
            f"O campo {campo} deve ser um inteiro de {minimo} a {MAIOR_INTEIRO}."
        )
    return valor


def _dimensoes(valores: object, campo: str) -> tuple[int, int, int, int]:
    """As quatro dimensões, na ordem de `DIMENSOES`; nada a mais, nada a menos."""
    if not isinstance(valores, Mapping) or set(valores) != set(DIMENSOES):
        raise ExecucaoInvalida(f"O campo {campo} deve trazer as quatro dimensões.")
    a, m, b, t = (_inteiro(valores[n], f"{campo}.{n}") for n in DIMENSOES)
    return a, m, b, t


def _validade(valor: object, campo: str) -> timedelta:
    """Segundos de pelo menos 1 microssegundo e até `LIMITE_DA_VALIDADE_S`, conferidos já convertidos."""
    if (
        isinstance(valor, bool)
        or not isinstance(valor, int | float)
        or not math.isfinite(valor)
        or not 0 < valor <= LIMITE_DA_VALIDADE_S
        or (duracao := timedelta(seconds=valor)) <= timedelta(0)
    ):
        raise ExecucaoInvalida(
            f"O campo {campo} deve ser um número de segundos maior que 0 e até {LIMITE_DA_VALIDADE_S}."
        )
    return duracao


def _instante(valor: object) -> datetime | None:
    """Instante gravado, ou `None` se ilegível ou sem fuso (quem recebe `None` trata como vencido)."""
    if not isinstance(valor, str):
        return None
    try:
        lido = datetime.fromisoformat(valor)
    except ValueError:
        return None
    return lido if lido.tzinfo is not None else None


def _vence_depois(valor: object, agora: datetime) -> bool:
    instante = _instante(valor)
    return instante is not None and instante > agora


def _canonico(valor: datetime) -> str:
    return valor.astimezone(UTC).isoformat(timespec="microseconds")


def _reserva_vale(linha: Linha, agora: datetime) -> bool:
    """Sem vínculo, vale até `expira_em`; com vínculo, enquanto o lease do item vale."""
    if linha["work_item_id"] is None:
        return _vence_depois(linha["expira_em"], agora)
    return (
        linha["item_estado"] == "em_execucao"
        and linha["item_dono"] == linha["dono_do_lease"]
        and linha["item_tentativas"] == linha["tentativa"]
        and _vence_depois(linha["item_lease"], agora)
    )


class OrcamentoSqlite:
    """O orçamento `orcamento_id` de um Workspace, sobre as conexões do `ArmazenamentoSqlite`."""

    def __init__(
        self,
        conexoes: Conexoes,
        *,
        workspace_id: str,
        orcamento_id: str,
        relogio: Callable[[], datetime] | None = None,
    ) -> None:
        self._c = conexoes
        self._ws = _texto(workspace_id, "workspace_id")
        self._id = _texto(orcamento_id, "orcamento_id")
        self._relogio = relogio or _relogio_utc

    # ------------------------------------------------------------------ apoio
    def _agora(self) -> datetime:
        """Só chame dentro da transação de escrita, já com a trava."""
        agora = self._relogio()
        if not isinstance(agora, datetime) or agora.utcoffset() is None:
            raise ExecucaoInvalida("O relógio deve devolver um instante com fuso.")
        return agora.astimezone(UTC)

    def _chave(self) -> tuple[str, str]:
        return (self._ws, self._id)

    def _orcamento(self, tx: sqlite3.Connection) -> Linha:
        linha = um(
            tx.execute(
                "SELECT * FROM orcamento WHERE workspace_id = ? AND orcamento_id = ?",
                self._chave(),
            )
        )
        if linha is None:
            raise ReferenciaInexistente(
                "O orçamento não foi aberto neste Workspace; nada foi gravado."
            )
        return linha

    def _reservas(self, tx: sqlite3.Connection) -> list[Linha]:
        return todos(
            tx.execute(
                f"SELECT {_RESERVA} FROM orcamento_reserva AS r"  # noqa: S608 — colunas fixas.
                " LEFT JOIN work_item AS w"
                " ON w.workspace_id = r.workspace_id AND w.work_item_id = r.work_item_id"
                " WHERE r.workspace_id = ? AND r.orcamento_id = ? ORDER BY r.reserva_id",
                self._chave(),
            )
        )

    def _validas(self, tx: sqlite3.Connection, agora: datetime) -> list[Linha]:
        """Apaga as reservas que deixaram de valer e devolve as que valem (sob a trava)."""
        validas: list[Linha] = []
        for linha in self._reservas(tx):
            if _reserva_vale(linha, agora):
                validas.append(linha)
            else:
                tx.execute(
                    "DELETE FROM orcamento_reserva WHERE workspace_id = ? AND orcamento_id = ?"
                    " AND reserva_id = ?",
                    (*self._chave(), linha["reserva_id"]),
                )
        return validas

    def _reserva(
        self, tx: sqlite3.Connection, reserva_id: int, dono: str, agora: datetime
    ) -> Linha | None:
        """A reserva `reserva_id` deste dono, se ainda vale; senão `None`."""
        for linha in self._validas(tx, agora):
            if linha["reserva_id"] == reserva_id and linha["dono"] == dono:
                return linha
        return None

    # ------------------------------------------------------------------ abrir
    @traduzindo
    def abrir(self, limites: Mapping[str, int]) -> None:
        """Cria o orçamento com estes limites, ou confere que o existente tem os mesmos.

        Limites diferentes de um orçamento já aberto são `ConflitoDeIdentidade` e nada muda.
        """
        valores = _dimensoes(limites, "limites")
        with escrita(self._c.tx) as tx:
            existente = um(
                tx.execute(
                    "SELECT limite_acoes, limite_ms, limite_bytes, limite_tokens FROM orcamento"
                    " WHERE workspace_id = ? AND orcamento_id = ?",
                    self._chave(),
                )
            )
            if existente is None:
                tx.execute(
                    "INSERT INTO orcamento (workspace_id, orcamento_id, limite_acoes, limite_ms,"
                    " limite_bytes, limite_tokens, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (*self._chave(), *valores, _canonico(self._agora())),
                )
            elif tuple(existente.values()) != valores:
                raise ConflitoDeIdentidade(
                    "O orçamento já existe com outros limites; nada foi alterado."
                )

    # ------------------------------------------------------------------ reservar
    @traduzindo
    def reservar(
        self,
        dono: str,
        estimativa: Mapping[str, int],
        *,
        max_sem_admissao: int,
        validade_da_vez_s: float,
        validade_da_reserva_s: float,
    ) -> dict[str, Any]:
        """Decide e grava, numa transação, a admissão de `estimativa` para `dono`.

        Devolve `situacao` (`reservada`, `sem_saldo`, `fechado` ou `aguardando_vez`), `reserva_id`
        (só na `reservada`) e `dimensoes` (as que não cabem, na `sem_saldo`). A demanda do dono no
        rodízio é registrada em toda situação: é o que faz os outros donos cederem a vez a ele.
        """
        _texto(dono, "dono")
        valores = _dimensoes(estimativa, "estimativa")
        maximo = _inteiro(max_sem_admissao, "max_sem_admissao", 1)
        vez = _validade(validade_da_vez_s, "validade_da_vez_s")
        prazo = _validade(validade_da_reserva_s, "validade_da_reserva_s")
        with escrita(self._c.tx) as tx:
            agora = self._agora()
            orcamento = self._orcamento(tx)
            validas = self._validas(tx, agora)
            fome = self._registrar_demanda(tx, dono, orcamento["admissoes"], agora, vez)
            if self._fechado(tx):
                return {"situacao": "fechado", "reserva_id": None, "dimensoes": ()}
            if fome is not None and fome >= maximo:
                return {
                    "situacao": "aguardando_vez",
                    "reserva_id": None,
                    "dimensoes": (),
                }
            excedidas = self._excedidas(orcamento, validas, valores)
            if excedidas:
                return {
                    "situacao": "sem_saldo",
                    "reserva_id": None,
                    "dimensoes": excedidas,
                }
            numero = orcamento["admissoes"] + 1
            tx.execute(
                "UPDATE orcamento SET admissoes = ? WHERE workspace_id = ? AND orcamento_id = ?",
                (numero, *self._chave()),
            )
            tx.execute(
                "INSERT INTO orcamento_reserva (workspace_id, orcamento_id, reserva_id, dono,"
                " estimativa_acoes, estimativa_ms, estimativa_bytes, estimativa_tokens, expira_em,"
                " criada_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    *self._chave(),
                    numero,
                    dono,
                    *valores,
                    _canonico(agora + prazo),
                    _canonico(agora),
                ),
            )
            tx.execute(
                "UPDATE orcamento_vez SET base = ? WHERE workspace_id = ? AND orcamento_id = ?"
                " AND dono = ?",
                (numero, *self._chave(), dono),
            )
            return {"situacao": "reservada", "reserva_id": numero, "dimensoes": ()}

    def _registrar_demanda(
        self,
        tx: sqlite3.Connection,
        dono: str,
        admissoes: int,
        agora: datetime,
        vez: timedelta,
    ) -> int | None:
        """Renova a demanda de `dono` e devolve a maior espera de OUTRO dono mais faminto que ele.

        A espera de um dono é quantas admissões houve desde a última dele (ou desde que começou a
        pedir). Demanda vencida não conta e recomeça do contador atual. Devolve `None` quando nenhum
        outro dono com demanda viva espera mais que `dono`.
        """
        linhas = todos(
            tx.execute(
                "SELECT dono, base, ate FROM orcamento_vez WHERE workspace_id = ? AND orcamento_id = ?",
                self._chave(),
            )
        )
        vivas = {
            linha["dono"]: admissoes - linha["base"]
            for linha in linhas
            if _vence_depois(linha["ate"], agora)
        }
        tx.execute(
            "DELETE FROM orcamento_vez WHERE workspace_id = ? AND orcamento_id = ? AND dono = ?",
            (*self._chave(), dono),
        )
        for linha in linhas:
            if linha["dono"] not in vivas:
                tx.execute(
                    "DELETE FROM orcamento_vez WHERE workspace_id = ? AND orcamento_id = ?"
                    " AND dono = ?",
                    (*self._chave(), linha["dono"]),
                )
        propria = vivas.pop(dono, 0)
        tx.execute(
            "INSERT INTO orcamento_vez (workspace_id, orcamento_id, dono, base, ate)"
            " VALUES (?, ?, ?, ?, ?)",
            (*self._chave(), dono, admissoes - propria, _canonico(agora + vez)),
        )
        famintos = [espera for espera in vivas.values() if espera > propria]
        return max(famintos) if famintos else None

    def _fechado(self, tx: sqlite3.Connection) -> bool:
        return (
            tx.execute(
                "SELECT 1 FROM orcamento_violacao WHERE workspace_id = ? AND orcamento_id = ? LIMIT 1",
                self._chave(),
            ).fetchone()
            is not None
        )

    @staticmethod
    def _excedidas(
        orcamento: Linha, validas: list[Linha], estimativa: tuple[int, ...]
    ) -> tuple[str, ...]:
        excedidas: list[str] = []
        for indice, nome in enumerate(DIMENSOES):
            reservado = sum(linha[f"estimativa_{nome}"] for linha in validas)
            total = orcamento[f"confirmado_{nome}"] + reservado + estimativa[indice]
            if total > orcamento[f"limite_{nome}"]:
                excedidas.append(nome)
        return tuple(excedidas)

    # ------------------------------------------------------------------ vincular, confirmar, liberar
    @traduzindo
    def vincular(
        self,
        reserva_id: int,
        *,
        dono: str,
        work_item_id: str,
        dono_do_lease: str,
        tentativa: int,
    ) -> bool:
        """Liga a reserva ao lease do WorkItem. False, sem gravar nada, se ela não vale mais.

        O item precisa ser da execução `dono` e estar com o lease vigente deste `dono_do_lease` e desta
        `tentativa`. Uma reserva antiga do mesmo item, que já não vale, é apagada.
        """
        numero = _inteiro(reserva_id, "reserva_id", 1)
        _texto(dono, "dono")
        _texto(work_item_id, "work_item_id")
        _texto(dono_do_lease, "dono_do_lease")
        _inteiro(tentativa, "tentativa", 1)
        with escrita(self._c.tx) as tx:
            agora = self._agora()
            linha = self._reserva(tx, numero, dono, agora)
            item = um(
                tx.execute(
                    "SELECT investigation_run_id, estado, dono, tentativas, lease_expira_em"
                    " FROM work_item WHERE workspace_id = ? AND work_item_id = ?",
                    (self._ws, work_item_id),
                )
            )
            if (
                linha is None
                or linha["work_item_id"] is not None
                or item is None
                or item["investigation_run_id"] != dono
                or item["estado"] != "em_execucao"
                or item["dono"] != dono_do_lease
                or item["tentativas"] != tentativa
                or not _vence_depois(item["lease_expira_em"], agora)
                or self._item_reservado(tx, work_item_id)
            ):
                return False
            tx.execute(
                "UPDATE orcamento_reserva SET work_item_id = ?, dono_do_lease = ?, tentativa = ?"
                " WHERE workspace_id = ? AND orcamento_id = ? AND reserva_id = ?",
                (work_item_id, dono_do_lease, tentativa, *self._chave(), numero),
            )
            return True

    def _item_reservado(self, tx: sqlite3.Connection, work_item_id: str) -> bool:
        """O item já tem reserva válida (as que não valiam foram apagadas) ou já foi cobrado."""
        for tabela in ("orcamento_reserva", "orcamento_gasto"):
            if (
                tx.execute(
                    f"SELECT 1 FROM {tabela} WHERE workspace_id = ? AND orcamento_id = ?"  # noqa: S608 — nomes fixos.
                    " AND work_item_id = ?",
                    (*self._chave(), work_item_id),
                ).fetchone()
                is not None
            ):
                return True
        return False

    @traduzindo
    def confirmar(
        self, reserva_id: int, *, dono: str, gasto: Mapping[str, int]
    ) -> list[dict[str, Any]] | None:
        """Troca a reserva pelo gasto. `None`, sem gravar nada, se a reserva não vale mais.

        Devolve as violações novas (dimensão, reservado, gasto): gasto acima do reservado entra como
        foi e fecha a admissão do orçamento inteiro.
        """
        numero = _inteiro(reserva_id, "reserva_id", 1)
        _texto(dono, "dono")
        valores = _dimensoes(gasto, "gasto")
        with escrita(self._c.tx) as tx:
            agora = self._agora()
            linha = self._reserva(tx, numero, dono, agora)
            if linha is None:
                return None
            em = _canonico(agora)
            tx.execute(
                "INSERT INTO orcamento_gasto (workspace_id, orcamento_id, reserva_id, dono,"
                " work_item_id, gasto_acoes, gasto_ms, gasto_bytes, gasto_tokens, confirmado_em)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*self._chave(), numero, dono, linha["work_item_id"], *valores, em),
            )
            tx.execute(
                "UPDATE orcamento SET confirmado_acoes = confirmado_acoes + ?,"
                " confirmado_ms = confirmado_ms + ?, confirmado_bytes = confirmado_bytes + ?,"
                " confirmado_tokens = confirmado_tokens + ? WHERE workspace_id = ? AND orcamento_id = ?",
                (*valores, *self._chave()),
            )
            tx.execute(
                "DELETE FROM orcamento_reserva WHERE workspace_id = ? AND orcamento_id = ?"
                " AND reserva_id = ?",
                (*self._chave(), numero),
            )
            return self._violacoes_novas(tx, numero, linha, valores, em)

    def _violacoes_novas(
        self,
        tx: sqlite3.Connection,
        numero: int,
        linha: Linha,
        gasto: tuple[int, ...],
        em: str,
    ) -> list[dict[str, Any]]:
        novas: list[dict[str, Any]] = []
        for indice, nome in enumerate(DIMENSOES):
            reservado = linha[f"estimativa_{nome}"]
            if gasto[indice] > reservado:
                tx.execute(
                    "INSERT INTO orcamento_violacao (workspace_id, orcamento_id, reserva_id, dimensao,"
                    " reservado, gasto, registrada_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (*self._chave(), numero, nome, reservado, gasto[indice], em),
                )
                novas.append(
                    {"dimensao": nome, "reservado": reservado, "gasto": gasto[indice]}
                )
        return novas

    @traduzindo
    def liberar(self, reserva_id: int, *, dono: str) -> bool:
        """Devolve a reserva sem gasto. False se ela já não existia (confirmada, liberada ou vencida)."""
        numero = _inteiro(reserva_id, "reserva_id", 1)
        _texto(dono, "dono")
        with escrita(self._c.tx) as tx:
            apagada = tx.execute(
                "DELETE FROM orcamento_reserva WHERE workspace_id = ? AND orcamento_id = ?"
                " AND reserva_id = ? AND dono = ?",
                (*self._chave(), numero, dono),
            ).rowcount
            return apagada == 1

    @traduzindo
    def encerrar_vez(self, dono: str) -> None:
        """Tira `dono` do rodízio: quem parou de pedir não segura a vez dos outros."""
        _texto(dono, "dono")
        with escrita(self._c.tx) as tx:
            tx.execute(
                "DELETE FROM orcamento_vez WHERE workspace_id = ? AND orcamento_id = ? AND dono = ?",
                (*self._chave(), dono),
            )

    # ------------------------------------------------------------------ leitura
    @traduzindo
    def estado(self) -> dict[str, Any]:
        """Limites, confirmado, reservado (só o que ainda vale), violações e contador de admissões.

        Lê numa transação de escrita para ver o relógio e as reservas sob a mesma trava; apaga as
        reservas que deixaram de valer, como qualquer outra operação.
        """
        with escrita(self._c.tx) as tx:
            agora = self._agora()
            orcamento = self._orcamento(tx)
            validas = self._validas(tx, agora)
            violacoes = todos(
                tx.execute(
                    "SELECT reserva_id, dimensao, reservado, gasto FROM orcamento_violacao"
                    " WHERE workspace_id = ? AND orcamento_id = ? ORDER BY reserva_id, dimensao",
                    self._chave(),
                )
            )
        return {
            "limites": {n: orcamento[f"limite_{n}"] for n in DIMENSOES},
            "confirmado": {n: orcamento[f"confirmado_{n}"] for n in DIMENSOES},
            "reservado": {
                n: sum(linha[f"estimativa_{n}"] for linha in validas) for n in DIMENSOES
            },
            "reservas": len(validas),
            "admissoes": orcamento["admissoes"],
            "violacoes": violacoes,
        }

    @traduzindo
    def listar_gastos(self) -> list[Linha]:
        """Os gastos confirmados, na ordem das admissões (`reserva_id`)."""
        return todos(
            self._c.tx.execute(
                "SELECT reserva_id, dono, work_item_id, gasto_acoes, gasto_ms, gasto_bytes,"
                " gasto_tokens FROM orcamento_gasto WHERE workspace_id = ? AND orcamento_id = ?"
                " ORDER BY reserva_id",
                self._chave(),
            )
        )
