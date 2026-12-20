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
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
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
        self._blocos = 0  # `transacao()` abertas nesta conexão (#147: ações pós-commit)
        self._ao_confirmar: list[Callable[[], None]] = []
        self._savepoints = 0

    @contextmanager
    def transacao(self) -> Iterator[None]:
        """Agrupa várias operações deste adaptador numa só transação de escrita (`BEGIN IMMEDIATE`).

        Confirma tudo ao sair do bloco ou desfaz tudo se algo levantar erro. Dentro dele, cada
        operação se junta à transação em vez de abrir outra. É assim que uma transição e o seu
        RunEvent (ou um item concluído e o evento dele) ficam juntos, sem que a camada de
        Aplicação precise importar `raio_x.db`. Não segure o bloco durante trabalho de rede ou de IA.

        As ações registradas por `ao_confirmar` rodam só depois do COMMIT do bloco de fora; um
        erro as descarta (#147).
        """
        raiz = self._blocos == 0
        self._blocos += 1
        try:
            with escrita(self._c.tx):
                yield
        except sqlite3.Error as erro:
            if raiz:
                self._ao_confirmar = []
            raise traduzir_erro(erro) from erro
        except BaseException:
            if raiz:
                self._ao_confirmar = []
            raise
        finally:
            self._blocos -= 1
        if raiz:
            acoes, self._ao_confirmar = self._ao_confirmar, []
            for acao in acoes:
                acao()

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

    # ------------------------------------------------------------------ ciclo e eventos (#147)
    # Acréscimo: a recuperação após reinício lê (nada aqui grava) e o RunEvent precisa de duas
    # garantias da transação: um bloco aninhado que falha se desfaz sozinho (SAVEPOINT) e o log só
    # sai depois do COMMIT real. O ajuste em `__init__` e `transacao()` acima é só o contador de
    # blocos e a descarga das ações pós-commit.
    def ao_confirmar(self, acao: Callable[[], None]) -> None:
        """Roda `acao` depois do COMMIT da transação aberta por `transacao()`; fora dela, já.

        Rollback, erro ou a volta de um `transacao_atomica` que falhou descartam a ação. Serve
        para efeitos que não se desfazem, como a linha de log de um RunEvent.
        """
        self._recusar_transacao_de_fora()
        if self._blocos == 0:
            acao()
        else:
            self._ao_confirmar.append(acao)

    def _recusar_transacao_de_fora(self) -> None:
        """Uma transação aberta fora de `transacao()` (por exemplo, `transacao_unica`) não é composta.

        Quem confirma essa transação não é este adaptador, então a ação pós-COMMIT não teria o
        que esperar e a linha de log sairia antes do COMMIT, sobrevivendo a um rollback. A recusa
        vem antes de qualquer escrita.
        """
        if self._blocos == 0 and self._c.tx.in_transaction:
            raise ErroPersistencia(
                "Há uma transação aberta fora de `transacao()` (por exemplo, `transacao_unica`):"
                " o ciclo e os eventos de execução não se compõem com ela."
            )

    @contextmanager
    def transacao_atomica(self) -> Iterator[None]:
        """Como `transacao()`, mas dentro de uma transação aberta vira um SAVEPOINT.

        Se o bloco levanta erro, as escritas dele (e as ações `ao_confirmar` dele) são desfeitas
        e o erro segue; quem o trata na transação de fora ainda confirma o que veio antes. Sem
        transação aberta, é a própria `transacao()`. Com uma transação aberta fora de
        `transacao()` (como a `transacao_unica`), recusa com `ErroPersistencia` antes de gravar.
        """
        self._recusar_transacao_de_fora()
        if not self._c.tx.in_transaction:
            with self.transacao():
                yield
            return
        self._savepoints += 1
        nome = f"sift_sp_{self._savepoints}"
        marca = len(self._ao_confirmar)
        try:
            self._c.tx.execute(f"SAVEPOINT {nome}")
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro
        try:
            yield
        except BaseException:
            del self._ao_confirmar[marca:]
            # Um erro grave do SQLite pode ter desfeito a transação inteira: aí não há o que voltar.
            if self._c.tx.in_transaction:
                self._c.tx.execute(f"ROLLBACK TO {nome}")
                self._c.tx.execute(f"RELEASE {nome}")
            raise
        try:
            self._c.tx.execute(f"RELEASE {nome}")
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro

    # Leituras da recuperação (#147):
    _ESTADOS_DA_EXECUCAO = (
        "na_fila",
        "rodando",
        "pausando",
        "pausada",
        "cancelando",
        "cancelada",
        "concluida",
        "falhou",
    )

    @classmethod
    def _estados_validos(cls, estados: tuple[str, ...]) -> tuple[str, ...]:
        validos = tuple(estados)
        if not validos or any(e not in cls._ESTADOS_DA_EXECUCAO for e in validos):
            raise ExecucaoInvalida("Estado de execução inválido.")
        return validos

    @traduzindo
    def listar_execucoes_por_estado(
        self, workspace_id: str, estados: tuple[str, ...]
    ) -> list[Linha]:
        """Execuções do Workspace nos estados dados, da mais antiga para a mais nova."""
        validos = self._estados_validos(estados)
        marcas = ", ".join("?" for _ in validos)
        return todos(
            self._c.tx.execute(
                f"SELECT {_EXECUCAO} FROM investigation_run WHERE workspace_id = ?"  # noqa: S608 — colunas e marcas fixas.
                f" AND estado IN ({marcas}) ORDER BY criada_em, investigation_run_id",
                (workspace_id, *validos),
            )
        )

    @traduzindo
    def listar_workspaces_com_execucao_em(self, estados: tuple[str, ...]) -> list[str]:
        """Os Workspaces que têm alguma execução nos estados dados. Só devolve os ids, em ordem."""
        validos = self._estados_validos(estados)
        marcas = ", ".join("?" for _ in validos)
        return [
            linha[0]
            for linha in self._c.tx.execute(
                "SELECT DISTINCT workspace_id FROM investigation_run"  # noqa: S608 — marcas fixas.
                f" WHERE estado IN ({marcas}) ORDER BY workspace_id",
                validos,
            ).fetchall()
        ]
