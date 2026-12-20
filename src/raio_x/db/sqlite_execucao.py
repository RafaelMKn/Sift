"""Adaptador SQLite da porta `raio_x.execucao.modelo.ArmazenamentoExecucao` (#145, migração 0003).

Toda consulta e toda chave começam por `workspace_id`. Toda escrita roda em `BEGIN IMMEDIATE`
(`escrita`): a leitura que decide e a gravação ficam sob a mesma trava, então uma transição pedida
com o estado anterior errado é recusada sem gravar nada (`EstadoAnteriorDivergente`), mesmo que a
outra conexão tenha confirmado agora. A porta é satisfeita por tipagem estrutural; o módulo de
execução não é importado aqui (a Infraestrutura não depende da Aplicação), então os valores
fixos abaixo repetem os dele e `tests/execucao/test_execucao_maquina.py` confere os dois.

A regra de quais transições valem é do banco (gatilho `investigation_run_transicao`) e do modelo
puro; este adaptador só confere o estado anterior e traduz a recusa do gatilho em `TransicaoInvalida`.
Nenhuma mensagem de erro traz caminho nem valor gravado.
"""

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from raio_x.db.sqlite_base import (
    Conexoes,
    Linha,
    escrita,
    todos,
    traduzindo,
    traduzir_erro,
    um,
)
from raio_x.erros import (
    ConflitoDeIdentidade,
    ErroPersistencia,
    EstadoAnteriorDivergente,
    ExecucaoInvalida,
    LeaseInvalido,
    ReferenciaInexistente,
    TransicaoInvalida,
)

_EXECUCAO = (
    "workspace_id, investigation_run_id, estado, tipo_origem, prospecting_run_id, origem,"
    " id_legado, rodada_id, iniciada_em, versao_codigo, migrado_em, criada_em, terminada_em, motivo"
)
_ITEM = (
    "workspace_id, work_item_id, investigation_run_id, acao, recurso, escopo, estado, tentativas,"
    " limite_tentativas, dono, lease_expira_em, checkpoint, resultado_parcial, criado_em, atualizado_em"
)
_EVENTO = (
    "workspace_id, event_id, tipo_execucao, execucao_id, sequencia, ts, evento, carga"
)

_ORIGENS_NOVAS = ("avulsa", "prospeccao")
_TERMINAIS = ("cancelada", "concluida", "falhou")
_TIPOS_DE_EXECUCAO = ("prospecting_run", "investigation_run")
_LIMITE_MOTIVO = 500
_LIMITE_EVENTO = 100
_LIMITE_CARGA = 65536  # caracteres do JSON; o banco confere o mesmo teto
_LIMITE_LISTAGEM = 10_000


def _exigir_texto(valor: object, campo: str) -> None:
    if not isinstance(valor, str) or not valor:
        raise ExecucaoInvalida(f"O campo {campo} é obrigatório e não pode ser vazio.")


def _serializar(valor: object, campo: str, teto: int) -> str:
    try:
        texto = json.dumps(
            valor,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError, RecursionError) as erro:
        raise ExecucaoInvalida(f"O campo {campo} não é um JSON válido.") from erro
    if len(texto) > teto:
        raise ExecucaoInvalida(f"O campo {campo} passa do tamanho máximo.")
    return texto


def _item(linha: Linha | None) -> Linha | None:
    if linha is not None:
        for campo in ("checkpoint", "resultado_parcial"):
            if linha[campo] is not None:
                linha[campo] = json.loads(linha[campo])
    return linha


def _evento(linha: Linha) -> Linha:
    linha["carga"] = json.loads(linha["carga"])
    return linha


class ExecucaoSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    @contextmanager
    def transacao(self) -> Iterator[None]:
        """Agrupa várias operações deste adaptador numa só transação de escrita (`BEGIN IMMEDIATE`).

        Confirma tudo ao sair do bloco ou desfaz tudo se algo levantar erro. Dentro dele, cada
        operação se junta à transação em vez de abrir outra. É assim que uma transição e o seu
        RunEvent (ou um item concluído e o evento dele) ficam juntos, sem que a camada de
        Aplicação precise importar `raio_x.db`. Não segure o bloco durante trabalho de rede ou de IA.
        """
        try:
            with escrita(self._c.tx):
                yield
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro

    # ------------------------------------------------------------------ InvestigationRun
    @traduzindo
    def inserir_execucao(
        self,
        workspace_id: str,
        investigation_run_id: str,
        tipo_origem: str,
        prospecting_run_id: str | None,
        criada_em: str,
    ) -> bool:
        """Cria a execução em `na_fila`. A migrada só nasce na migração dos JSON (#104).

        Repetir o id com os mesmos dados (origem, vínculo de prospecção e `criada_em`) devolve
        `False` e não altera nada; com qualquer dado diferente é `ConflitoDeIdentidade`.
        """
        _exigir_texto(investigation_run_id, "investigation_run_id")
        if tipo_origem not in _ORIGENS_NOVAS:
            raise ExecucaoInvalida("Tipo de origem inválido para uma execução nova.")
        if (tipo_origem == "prospeccao") != (prospecting_run_id is not None):
            raise ExecucaoInvalida(
                "A execução de prospecção exige o id da prospecção, e a avulsa não o aceita."
            )
        with escrita(self._c.tx) as tx:
            criou = (
                tx.execute(
                    "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado,"
                    " tipo_origem, prospecting_run_id, criada_em)"
                    " VALUES (?, ?, 'na_fila', ?, ?, ?) ON CONFLICT DO NOTHING",
                    (
                        workspace_id,
                        investigation_run_id,
                        tipo_origem,
                        prospecting_run_id,
                        criada_em,
                    ),
                ).rowcount
                == 1
            )
            if not criou:
                existente = um(
                    tx.execute(
                        "SELECT tipo_origem, prospecting_run_id, criada_em FROM investigation_run"
                        " WHERE workspace_id = ? AND investigation_run_id = ?",
                        (workspace_id, investigation_run_id),
                    )
                )
                if existente != {
                    "tipo_origem": tipo_origem,
                    "prospecting_run_id": prospecting_run_id,
                    "criada_em": criada_em,
                }:
                    raise ConflitoDeIdentidade(
                        "A execução já existe com outros dados; nada foi alterado."
                    )
            return criou

    @traduzindo
    def obter_execucao(
        self, workspace_id: str, investigation_run_id: str
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_EXECUCAO} FROM investigation_run WHERE workspace_id = ? AND investigation_run_id = ?",  # noqa: S608 — colunas fixas.
                (workspace_id, investigation_run_id),
            )
        )

    @traduzindo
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
        """Grava a transição só se o estado gravado ainda é `estado_anterior`.

        O estado atual é lido já sob a trava de escrita: uma transição concorrente que confirmou
        antes faz esta recusar com `EstadoAnteriorDivergente`, sem gravar. O par que não está no
        contrato é recusado pelo gatilho do banco (`TransicaoInvalida`), também sem gravar. Ao
        entrar em estado terminal grava `terminada_em`; `motivo` só vale nos terminais e é
        obrigatório em `falhou`.
        """
        _exigir_texto(em, "em")
        terminal = estado_novo in _TERMINAIS
        if motivo is not None and (not motivo or len(motivo) > _LIMITE_MOTIVO):
            raise ExecucaoInvalida(
                f"O motivo deve ter de 1 a {_LIMITE_MOTIVO} caracteres."
            )
        if motivo is not None and not terminal:
            raise ExecucaoInvalida("O motivo só vale ao terminar a execução.")
        if estado_novo == "falhou" and motivo is None:
            raise ExecucaoInvalida("A execução que falhou precisa de um motivo.")
        with escrita(self._c.tx) as tx:
            atual = um(
                tx.execute(
                    "SELECT estado FROM investigation_run WHERE workspace_id = ? AND investigation_run_id = ?",
                    (workspace_id, investigation_run_id),
                )
            )
            if atual is None:
                raise ReferenciaInexistente(
                    "A execução não existe neste Workspace; nada foi gravado."
                )
            if atual["estado"] != estado_anterior:
                raise EstadoAnteriorDivergente(
                    "O estado da execução já não é o esperado; nada foi gravado."
                )
            try:
                tx.execute(
                    "UPDATE investigation_run SET estado = ?,"
                    " iniciada_em = CASE WHEN ? = 'rodando' THEN COALESCE(iniciada_em, ?) ELSE iniciada_em END,"
                    " terminada_em = ?, motivo = ?"
                    " WHERE workspace_id = ? AND investigation_run_id = ? AND estado = ?",
                    (
                        estado_novo,
                        estado_novo,
                        em,
                        em if terminal else None,
                        motivo,
                        workspace_id,
                        investigation_run_id,
                        estado_anterior,
                    ),
                )
            except sqlite3.IntegrityError as erro:
                if "transicao_invalida" in str(erro):
                    raise TransicaoInvalida(
                        "Transição de estado fora do contrato; nada foi gravado."
                    ) from erro
                raise
            nova = um(
                tx.execute(
                    f"SELECT {_EXECUCAO} FROM investigation_run WHERE workspace_id = ? AND investigation_run_id = ?",  # noqa: S608
                    (workspace_id, investigation_run_id),
                )
            )
            if nova is None:
                raise ErroPersistencia("Falha no banco de dados.")
            return nova

    # ------------------------------------------------------------------ WorkItem
    @traduzindo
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
        """Cria o item `pendente` ou devolve o que já existe para `(execução, ação, recurso, escopo)`.

        Pedir o mesmo trabalho duas vezes não duplica: devolve a linha existente, com o id que ela
        já tinha, e `False`. A linha existente não é alterada (o limite de tentativas da segunda
        chamada é ignorado). Um `work_item_id` já usado por outro trabalho é `ConflitoDeIdentidade`,
        inclusive quando a chave de idempotência pedida já pertence a um terceiro item: a colisão é
        conferida sob a mesma trava de escrita, antes de devolver qualquer linha.
        """
        for campo, valor in (
            ("work_item_id", work_item_id),
            ("acao", acao),
            ("recurso", recurso),
            ("escopo", escopo),
        ):
            _exigir_texto(valor, campo)
        if (
            not isinstance(limite_tentativas, int)
            or isinstance(limite_tentativas, bool)
            or limite_tentativas < 1
        ):
            raise ExecucaoInvalida(
                "O limite de tentativas deve ser um inteiro de 1 em diante."
            )
        with escrita(self._c.tx) as tx:
            criou = (
                tx.execute(
                    "INSERT INTO work_item (workspace_id, work_item_id, investigation_run_id, acao,"
                    " recurso, escopo, estado, tentativas, limite_tentativas, criado_em, atualizado_em)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'pendente', 0, ?, ?, ?) ON CONFLICT DO NOTHING",
                    (
                        workspace_id,
                        work_item_id,
                        investigation_run_id,
                        acao,
                        recurso,
                        escopo,
                        limite_tentativas,
                        criado_em,
                        criado_em,
                    ),
                ).rowcount
                == 1
            )
            linha = self._por_chave(
                tx, workspace_id, investigation_run_id, acao, recurso, escopo
            )
            # `linha` None: o id pedido é de um trabalho com outra chave. `linha` com outro id: a
            # chave já é de um item; só é a repetição legítima se o id pedido está livre. Ambos
            # leem sob a trava de escrita, na mesma transação do INSERT.
            if linha is None or (
                linha["work_item_id"] != work_item_id
                and self._id_em_uso(tx, workspace_id, work_item_id)
            ):
                raise ConflitoDeIdentidade(
                    "O id do item já pertence a outro trabalho; nada foi alterado."
                )
            return linha, criou

    @staticmethod
    def _id_em_uso(
        conexao: sqlite3.Connection, workspace_id: str, work_item_id: str
    ) -> bool:
        return (
            conexao.execute(
                "SELECT 1 FROM work_item WHERE workspace_id = ? AND work_item_id = ?",
                (workspace_id, work_item_id),
            ).fetchone()
            is not None
        )

    @traduzindo
    def obter_work_item(self, workspace_id: str, work_item_id: str) -> Linha | None:
        return _item(
            um(
                self._c.tx.execute(
                    f"SELECT {_ITEM} FROM work_item WHERE workspace_id = ? AND work_item_id = ?",  # noqa: S608
                    (workspace_id, work_item_id),
                )
            )
        )

    @traduzindo
    def obter_work_item_por_chave(
        self,
        workspace_id: str,
        investigation_run_id: str,
        acao: str,
        recurso: str,
        escopo: str,
    ) -> Linha | None:
        return self._por_chave(
            self._c.tx, workspace_id, investigation_run_id, acao, recurso, escopo
        )

    @staticmethod
    def _por_chave(
        conexao: sqlite3.Connection,
        workspace_id: str,
        investigation_run_id: str,
        acao: str,
        recurso: str,
        escopo: str,
    ) -> Linha | None:
        return _item(
            um(
                conexao.execute(
                    f"SELECT {_ITEM} FROM work_item WHERE workspace_id = ? AND investigation_run_id = ?"  # noqa: S608
                    " AND acao = ? AND recurso = ? AND escopo = ?",
                    (workspace_id, investigation_run_id, acao, recurso, escopo),
                )
            )
        )

    @traduzindo
    def listar_work_items(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[Linha]:
        linhas = todos(
            self._c.tx.execute(
                f"SELECT {_ITEM} FROM work_item WHERE workspace_id = ? AND investigation_run_id = ? ORDER BY rowid",  # noqa: S608
                (workspace_id, investigation_run_id),
            )
        )
        return [_item(linha) or linha for linha in linhas]

    # ------------------------------------------------------------------ RunEvent
    @traduzindo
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
        """Acrescenta o evento com a próxima sequência da execução (1, 2, 3, ... sem buraco).

        A sequência é lida sob a trava de escrita e o gatilho do banco só aceita a seguinte. Evento
        de execução que não existe no Workspace é `ReferenciaInexistente`. Enquanto a ProspectingRun
        não tem tabela (#154), um evento de `prospecting_run` também é recusado assim.
        """
        if tipo_execucao not in _TIPOS_DE_EXECUCAO:
            raise ExecucaoInvalida("Tipo de execução inválido.")
        for campo, valor in (
            ("execucao_id", execucao_id),
            ("event_id", event_id),
            ("ts", ts),
            ("evento", evento),
        ):
            _exigir_texto(valor, campo)
        if len(evento) > _LIMITE_EVENTO:
            raise ExecucaoInvalida("O nome do evento passa do tamanho máximo.")
        if not isinstance(carga, Mapping):
            raise ExecucaoInvalida("A carga do evento deve ser um objeto JSON.")
        texto = _serializar(dict(carga), "carga", _LIMITE_CARGA)
        with escrita(self._c.tx) as tx:
            sequencia = tx.execute(
                "SELECT COALESCE(MAX(sequencia), 0) + 1 FROM run_event WHERE workspace_id = ?"
                " AND tipo_execucao = ? AND execucao_id = ?",
                (workspace_id, tipo_execucao, execucao_id),
            ).fetchone()[0]
            tx.execute(
                f"INSERT INTO run_event ({_EVENTO}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",  # noqa: S608
                (
                    workspace_id,
                    event_id,
                    tipo_execucao,
                    execucao_id,
                    sequencia,
                    ts,
                    evento,
                    texto,
                ),
            )
            gravado = um(
                tx.execute(
                    f"SELECT {_EVENTO} FROM run_event WHERE workspace_id = ? AND event_id = ?",  # noqa: S608
                    (workspace_id, event_id),
                )
            )
            if gravado is None:
                raise ErroPersistencia("Falha no banco de dados.")
            return _evento(gravado)

    @traduzindo
    def listar_eventos(
        self,
        workspace_id: str,
        tipo_execucao: str,
        execucao_id: str,
        *,
        depois_de: int = 0,
        limite: int = 1000,
    ) -> list[Linha]:
        """Eventos da execução em ordem de sequência, a partir da seguinte a `depois_de`."""
        if not 1 <= limite <= _LIMITE_LISTAGEM or depois_de < 0:
            raise ExecucaoInvalida("Limite ou ponto de partida da listagem inválido.")
        linhas = todos(
            self._c.tx.execute(
                f"SELECT {_EVENTO} FROM run_event WHERE workspace_id = ? AND tipo_execucao = ?"  # noqa: S608
                " AND execucao_id = ? AND sequencia > ? ORDER BY sequencia LIMIT ?",
                (workspace_id, tipo_execucao, execucao_id, depois_de, limite),
            )
        )
        return [_evento(linha) for linha in linhas]

    # ------------------------------------------------------------------ fila (#146)
    # Operações da fila durável (`raio_x.execucao.fila`). Cada uma é uma transação curta em
    # `BEGIN IMMEDIATE`: o dono e a validade do lease são conferidos na própria transação que
    # grava, então um item nunca tem dois donos válidos. Uma recusa levanta antes de gravar. O
    # relógio é de quem chama: `agora` e `lease_expira_em` chegam no formato canônico
    # (`AAAA-MM-DDTHH:MM:SS.ffffff+00:00`, UTC), o único em que a ordem do texto é a do tempo.
    _LIMITE_JSON_DO_ITEM = 1_048_576  # caracteres do JSON; o banco confere o mesmo teto
    _LIMITE_DO_DONO = 200
    _ESTADOS_DE_EXECUCAO_DA_FILA = frozenset(
        {"rodando"}
    )  # execuções que entregam itens

    @staticmethod
    def _instante(valor: object, campo: str) -> str:
        if not isinstance(valor, str) or len(valor) != 32:
            raise ExecucaoInvalida(
                f"O campo {campo} deve ser um instante UTC canônico."
            )
        try:
            datetime.strptime(valor, "%Y-%m-%dT%H:%M:%S.%f+00:00")
        except ValueError:
            raise ExecucaoInvalida(
                f"O campo {campo} deve ser um instante UTC canônico."
            ) from None
        return valor

    @classmethod
    def _dono(cls, valor: object) -> str:
        if not isinstance(valor, str) or not valor or len(valor) > cls._LIMITE_DO_DONO:
            raise ExecucaoInvalida(
                f"O dono deve ser um texto de 1 a {cls._LIMITE_DO_DONO} caracteres."
            )
        return valor

    @staticmethod
    def _tentativa(valor: object) -> int:
        if not isinstance(valor, int) or isinstance(valor, bool) or valor < 1:
            raise ExecucaoInvalida("A tentativa deve ser um inteiro de 1 em diante.")
        return valor

    @classmethod
    def _janela_do_lease(
        cls, agora: object, lease_expira_em: object
    ) -> tuple[str, str]:
        inicio = cls._instante(agora, "agora")
        fim = cls._instante(lease_expira_em, "lease_expira_em")
        if fim <= inicio:
            raise ExecucaoInvalida("A validade do lease deve ser posterior a agora.")
        return inicio, fim

    @staticmethod
    def _item_por_id(
        conexao: sqlite3.Connection, workspace_id: str, work_item_id: str
    ) -> Linha | None:
        return _item(
            um(
                conexao.execute(
                    f"SELECT {_ITEM} FROM work_item WHERE workspace_id = ? AND work_item_id = ?",  # noqa: S608 — colunas fixas.
                    (workspace_id, work_item_id),
                )
            )
        )

    def _conferir_posse(
        self,
        tx: sqlite3.Connection,
        workspace_id: str,
        work_item_id: str,
        dono: str,
        tentativa: int,
        agora: str,
    ) -> None:
        """Dono vigente: item em execução, mesmo dono, mesma tentativa e lease ainda válido."""
        linha = self._item_por_id(tx, workspace_id, work_item_id)
        if linha is None:
            raise ReferenciaInexistente(
                "O item não existe neste Workspace; nada foi gravado."
            )
        if (
            linha["estado"] != "em_execucao"
            or linha["dono"] != dono
            or linha["tentativas"] != tentativa
            or linha["lease_expira_em"] <= agora
        ):
            raise LeaseInvalido(
                "Quem pediu não é o dono vigente do item; nada foi gravado."
            )

    def _gravar_posse(
        self,
        tx: sqlite3.Connection,
        workspace_id: str,
        work_item_id: str,
        dono: str,
        tentativa: int,
        agora: str,
        mudanca: str,
        parametros: tuple[Any, ...],
    ) -> Linha:
        """Confere a posse e grava `mudanca` (um trecho `SET`) na mesma transação; devolve a linha nova."""
        self._conferir_posse(tx, workspace_id, work_item_id, dono, tentativa, agora)
        gravado = tx.execute(
            f"UPDATE work_item SET {mudanca}, atualizado_em = ?"  # noqa: S608 — `mudanca` é fixo e interno.
            " WHERE workspace_id = ? AND work_item_id = ? AND estado = 'em_execucao'"
            " AND dono = ? AND tentativas = ?",
            (*parametros, agora, workspace_id, work_item_id, dono, tentativa),
        )
        if gravado.rowcount != 1:
            raise LeaseInvalido(
                "Quem pediu não é o dono vigente do item; nada foi gravado."
            )
        nova = self._item_por_id(tx, workspace_id, work_item_id)
        if nova is None:
            raise ErroPersistencia("Falha no banco de dados.")
        return nova

    def _liberar_vencidos(
        self,
        tx: sqlite3.Connection,
        workspace_id: str,
        agora: str,
        investigation_run_id: str | None,
    ) -> list[Linha]:
        filtro = " AND investigation_run_id = ?" if investigation_run_id else ""
        parametros: tuple[Any, ...] = (workspace_id, agora)
        if investigation_run_id:
            parametros += (investigation_run_id,)
        ids = [
            linha[0]
            for linha in tx.execute(
                "SELECT work_item_id FROM work_item WHERE workspace_id = ?"  # noqa: S608 — `filtro` é fixo.
                f" AND estado = 'em_execucao' AND lease_expira_em <= ?{filtro} ORDER BY rowid",
                parametros,
            ).fetchall()
        ]
        if not ids:
            return []
        tx.execute(
            "UPDATE work_item SET estado = CASE WHEN tentativas >= limite_tentativas"  # noqa: S608
            " THEN 'falhou' ELSE 'pendente' END, dono = NULL, lease_expira_em = NULL,"
            " atualizado_em = ? WHERE workspace_id = ? AND estado = 'em_execucao'"
            f" AND lease_expira_em <= ?{filtro}",
            (agora, workspace_id, agora, *parametros[2:]),
        )
        linhas = [self._item_por_id(tx, workspace_id, item) for item in ids]
        return [linha for linha in linhas if linha is not None]

    @traduzindo
    def tomar_work_item(
        self,
        workspace_id: str,
        consumidor: str,
        *,
        agora: str,
        lease_expira_em: str,
        investigation_run_id: str | None = None,
    ) -> Linha | None:
        """Entrega ao `consumidor` o item pendente mais antigo, com lease até `lease_expira_em`.

        Na mesma transação, primeiro devolve à fila (ou dá por `falhou`) os leases já vencidos, e só
        então escolhe: um item com lease vencido volta a ser tomado, e um item com lease válido
        nunca. Só entram execuções que entregam itens (`rodando`). Cada tomada soma uma tentativa
        e nunca passa de `limite_tentativas`. Sem item pronto devolve `None`.
        """
        self._dono(consumidor)
        self._janela_do_lease(agora, lease_expira_em)
        if investigation_run_id is not None:
            _exigir_texto(investigation_run_id, "investigation_run_id")
        marcas = ", ".join("?" for _ in self._ESTADOS_DE_EXECUCAO_DA_FILA)
        filtro = " AND w.investigation_run_id = ?" if investigation_run_id else ""
        parametros: tuple[Any, ...] = (
            workspace_id,
            *sorted(self._ESTADOS_DE_EXECUCAO_DA_FILA),
        )
        if investigation_run_id:
            parametros += (investigation_run_id,)
        with escrita(self._c.tx) as tx:
            self._liberar_vencidos(tx, workspace_id, agora, investigation_run_id)
            escolhido = tx.execute(
                "SELECT w.work_item_id FROM work_item w JOIN investigation_run r"  # noqa: S608 — `marcas` e `filtro` são fixos.
                " ON r.workspace_id = w.workspace_id AND r.investigation_run_id = w.investigation_run_id"
                " WHERE w.workspace_id = ? AND w.estado = 'pendente'"
                f" AND w.tentativas < w.limite_tentativas AND r.estado IN ({marcas}){filtro}"
                " ORDER BY w.criado_em, w.rowid LIMIT 1",
                parametros,
            ).fetchone()
            if escolhido is None:
                return None
            tx.execute(
                "UPDATE work_item SET estado = 'em_execucao', dono = ?, lease_expira_em = ?,"
                " tentativas = tentativas + 1, atualizado_em = ?"
                " WHERE workspace_id = ? AND work_item_id = ? AND estado = 'pendente'",
                (consumidor, lease_expira_em, agora, workspace_id, escolhido[0]),
            )
            tomado = self._item_por_id(tx, workspace_id, escolhido[0])
            if tomado is None:
                raise ErroPersistencia("Falha no banco de dados.")
            return tomado

    @traduzindo
    def renovar_lease(
        self,
        workspace_id: str,
        work_item_id: str,
        *,
        dono: str,
        tentativa: int,
        agora: str,
        lease_expira_em: str,
    ) -> Linha:
        """Estende o lease do dono vigente; nunca o encurta. Recusa quem não é o dono vigente."""
        _exigir_texto(work_item_id, "work_item_id")
        self._dono(dono)
        self._tentativa(tentativa)
        self._janela_do_lease(agora, lease_expira_em)
        with escrita(self._c.tx) as tx:
            return self._gravar_posse(
                tx,
                workspace_id,
                work_item_id,
                dono,
                tentativa,
                agora,
                "lease_expira_em = MAX(lease_expira_em, ?)",
                (lease_expira_em,),
            )

    @traduzindo
    def gravar_checkpoint(
        self,
        workspace_id: str,
        work_item_id: str,
        *,
        dono: str,
        tentativa: int,
        agora: str,
        checkpoint: Any,
        resultado_parcial: Any,
    ) -> Linha:
        """Substitui o checkpoint (obrigatório) e o resultado parcial (`None` o limpa) do dono vigente."""
        _exigir_texto(work_item_id, "work_item_id")
        self._dono(dono)
        self._tentativa(tentativa)
        self._instante(agora, "agora")
        if checkpoint is None:
            raise ExecucaoInvalida("O checkpoint é obrigatório.")
        texto_checkpoint = _serializar(
            checkpoint, "checkpoint", self._LIMITE_JSON_DO_ITEM
        )
        texto_resultado = (
            None
            if resultado_parcial is None
            else _serializar(
                resultado_parcial, "resultado_parcial", self._LIMITE_JSON_DO_ITEM
            )
        )
        with escrita(self._c.tx) as tx:
            return self._gravar_posse(
                tx,
                workspace_id,
                work_item_id,
                dono,
                tentativa,
                agora,
                "checkpoint = ?, resultado_parcial = ?",
                (texto_checkpoint, texto_resultado),
            )

    @traduzindo
    def concluir_work_item(
        self,
        workspace_id: str,
        work_item_id: str,
        *,
        dono: str,
        tentativa: int,
        agora: str,
        resultado: Any,
    ) -> Linha:
        """Conclui o item do dono vigente: o resultado substitui o parcial e o lease é liberado."""
        _exigir_texto(work_item_id, "work_item_id")
        self._dono(dono)
        self._tentativa(tentativa)
        self._instante(agora, "agora")
        texto = (
            None
            if resultado is None
            else _serializar(resultado, "resultado", self._LIMITE_JSON_DO_ITEM)
        )
        with escrita(self._c.tx) as tx:
            return self._gravar_posse(
                tx,
                workspace_id,
                work_item_id,
                dono,
                tentativa,
                agora,
                "estado = 'concluido', dono = NULL, lease_expira_em = NULL, resultado_parcial = ?",
                (texto,),
            )

    @traduzindo
    def falhar_work_item(
        self,
        workspace_id: str,
        work_item_id: str,
        *,
        dono: str,
        tentativa: int,
        agora: str,
    ) -> Linha:
        """Registra a falha do dono vigente: volta a `pendente` se sobra tentativa, senão `falhou`."""
        _exigir_texto(work_item_id, "work_item_id")
        self._dono(dono)
        self._tentativa(tentativa)
        self._instante(agora, "agora")
        with escrita(self._c.tx) as tx:
            return self._gravar_posse(
                tx,
                workspace_id,
                work_item_id,
                dono,
                tentativa,
                agora,
                "estado = CASE WHEN tentativas >= limite_tentativas THEN 'falhou' ELSE 'pendente' END,"
                " dono = NULL, lease_expira_em = NULL",
                (),
            )

    @traduzindo
    def liberar_leases_vencidos(
        self,
        workspace_id: str,
        *,
        agora: str,
        investigation_run_id: str | None = None,
    ) -> list[Linha]:
        """Devolve à fila os itens com lease vencido (ou `falhou`, se acabaram as tentativas)."""
        self._instante(agora, "agora")
        if investigation_run_id is not None:
            _exigir_texto(investigation_run_id, "investigation_run_id")
        with escrita(self._c.tx) as tx:
            return self._liberar_vencidos(tx, workspace_id, agora, investigation_run_id)
