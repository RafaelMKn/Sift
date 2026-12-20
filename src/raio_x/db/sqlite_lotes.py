"""Adaptador SQLite dos lotes e do lote ativo (#195, migração 0006).

O banco é a fonte única do histórico dos lotes e do ponteiro do lote ativo; `lotes/historico.json`
é só derivado (`raio_x.web.lotes_duraveis`). Toda escrita roda em `escrita` (`BEGIN IMMEDIATE`) e,
dentro de `ExecucaoSqlite.transacao()`, junta-se à transação de fora: é assim que a conclusão do lote, o
ponteiro ativo e a transição da tarefa ficam numa transação só. Toda consulta e toda chave começam por
`workspace_id`. Os lotes saem no formato do histórico em JSON (onze campos), mais `ativo`.

A camada de Aplicação não é importada aqui (a Infraestrutura não depende dela): por isso os métodos
devolvem `None`, `False` ou um código em vez de levantar `LoteNaoEncontrado` ou `LoteNaoAtivavel`;
quem chama traduz. Nenhuma mensagem de erro traz caminho nem valor gravado.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.erros import ErroPersistencia

CAMPOS_DO_LOTE = (
    "lote_id",
    "arquivo_original",
    "criado_em",
    "terminado_em",
    "total_urls",
    "ignoradas",
    "coluna_url",
    "estado",
    "erro",
    "tarefa_id",
    "pasta",
)
_COLUNAS = ", ".join(f"l.{c}" for c in CAMPOS_DO_LOTE)
_SELECAO = (
    f"SELECT {_COLUNAS}, COALESCE(a.lote_id = l.lote_id, 0) AS ativo FROM lote AS l"  # noqa: S608 — colunas fixas.
    " LEFT JOIN lote_ativo AS a ON a.workspace_id = l.workspace_id"
)
# Os campos que `atualizar_lote` aceita, como o histórico em JSON sempre aceitou.
CAMPOS_ATUALIZAVEIS = ("estado", "erro", "terminado_em", "tarefa_id")
ATIVAR_OK = "ok"
ATIVAR_INEXISTENTE = "inexistente"
ATIVAR_NAO_CONCLUIDO = "nao_concluido"


def _lote(linha: Linha | None) -> Linha | None:
    if linha is not None:
        linha["ativo"] = bool(linha["ativo"])
    return linha


class LotesSqlite:
    """Os métodos de lote do adaptador de execução (`ExecucaoSqlite` herda desta classe)."""

    _c: Conexoes

    @traduzindo
    def lotes_importados(self, workspace_id: str) -> bool:
        """Verdadeiro depois que o histórico em JSON foi importado para este Workspace."""
        return (
            um(
                self._c.tx.execute(
                    "SELECT 1 AS x FROM lote_ativo WHERE workspace_id = ?",
                    (workspace_id,),
                )
            )
            is not None
        )

    @traduzindo
    def importar_lotes(
        self,
        workspace_id: str,
        lotes: Sequence[Mapping[str, Any]],
        ativo: str | None,
        em: str,
    ) -> int:
        """Importa o histórico em JSON, uma vez por Workspace, e devolve quantos lotes entraram.

        Tudo ou nada, e sem efeito depois da primeira vez: com a linha do ponteiro já criada, o banco
        é a fonte e nada do arquivo volta (devolve 0). Um lote já presente não é alterado. A linha
        entra com `importado = 1`: só ela pode trazer o `tarefa_id` vazio que o validador legado aceita.
        """
        with escrita(self._c.tx) as tx:
            if self.lotes_importados(workspace_id):
                return 0
            entraram = 0
            for lote in lotes:
                entraram += tx.execute(
                    f"INSERT INTO lote (workspace_id, {', '.join(CAMPOS_DO_LOTE)}, importado)"  # noqa: S608 — colunas fixas.
                    f" VALUES (?, {', '.join('?' for _ in CAMPOS_DO_LOTE)}, 1)"
                    " ON CONFLICT DO NOTHING",
                    (workspace_id, *(lote[c] for c in CAMPOS_DO_LOTE)),
                ).rowcount
            tx.execute(
                "INSERT INTO lote_ativo (workspace_id, lote_id, importado_em) VALUES (?, ?, ?)",
                (workspace_id, ativo, em),
            )
            return entraram

    @traduzindo
    def registrar_lote(self, workspace_id: str, lote: Mapping[str, Any]) -> None:
        """Acrescenta um lote. Um `lote_id` repetido é recusado (`ErroPersistencia`), sem gravar."""
        with escrita(self._c.tx) as tx:
            self._exigir_importacao(workspace_id)
            tx.execute(
                f"INSERT INTO lote (workspace_id, {', '.join(CAMPOS_DO_LOTE)})"  # noqa: S608 — colunas fixas.
                f" VALUES (?, {', '.join('?' for _ in CAMPOS_DO_LOTE)})",
                (workspace_id, *(lote[c] for c in CAMPOS_DO_LOTE)),
            )

    @traduzindo
    def listar_lotes(self, workspace_id: str) -> list[Linha]:
        """Todos os lotes na ordem em que entraram no banco, com `ativo`."""
        linhas = todos(
            self._c.tx.execute(
                f"{_SELECAO} WHERE l.workspace_id = ? ORDER BY l.rowid",
                (workspace_id,),
            )
        )
        return [_lote(linha) or {} for linha in linhas]

    @traduzindo
    def obter_lote(self, workspace_id: str, lote_id: str) -> Linha | None:
        return _lote(
            um(
                self._c.tx.execute(
                    f"{_SELECAO} WHERE l.workspace_id = ? AND l.lote_id = ?",
                    (workspace_id, lote_id),
                )
            )
        )

    @traduzindo
    def lote_ativo(self, workspace_id: str) -> str | None:
        linha = um(
            self._c.tx.execute(
                "SELECT lote_id FROM lote_ativo WHERE workspace_id = ?",
                (workspace_id,),
            )
        )
        return None if linha is None else linha["lote_id"]

    @traduzindo
    def atualizar_lote(
        self, workspace_id: str, lote_id: str, campos: Mapping[str, Any]
    ) -> bool:
        """Muda só `estado`, `erro`, `terminado_em` e `tarefa_id`. Falso se o lote não existe."""
        if not campos or campos.keys() - set(CAMPOS_ATUALIZAVEIS):
            raise ValueError("Campos de lote não permitidos.")
        with escrita(self._c.tx) as tx:
            alterados = tx.execute(
                f"UPDATE lote SET {', '.join(f'{c} = ?' for c in campos)}"  # noqa: S608 — nomes de coluna conferidos acima.
                " WHERE workspace_id = ? AND lote_id = ?",
                (*campos.values(), workspace_id, lote_id),
            ).rowcount
            return alterados == 1

    @traduzindo
    def iniciar_lote(self, workspace_id: str, lote_id: str) -> bool:
        """`rodando`, só de um lote ainda aberto: nunca desfaz um lote concluído ou que falhou."""
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    "UPDATE lote SET estado = 'rodando', terminado_em = NULL"
                    " WHERE workspace_id = ? AND lote_id = ? AND estado IN ('na_fila', 'rodando')",
                    (workspace_id, lote_id),
                ).rowcount
                == 1
            )

    @traduzindo
    def concluir_lote(self, workspace_id: str, lote_id: str, em: str) -> bool:
        """Conclui o lote e o torna o ativo, numa escrita só. Idempotente: concluído, não muda nada.

        Devolve se esta chamada concluiu. Quem chega depois da conclusão de outro não toma o ponteiro
        de volta, nem sobre uma ativação manual feita no meio.
        """
        with escrita(self._c.tx) as tx:
            self._exigir_importacao(workspace_id)
            atual = um(
                tx.execute(
                    "SELECT estado FROM lote WHERE workspace_id = ? AND lote_id = ?",
                    (workspace_id, lote_id),
                )
            )
            if atual is None or atual["estado"] == "concluido":
                return False
            tx.execute(
                "UPDATE lote SET estado = 'concluido', terminado_em = ?"
                " WHERE workspace_id = ? AND lote_id = ?",
                (em, workspace_id, lote_id),
            )
            tx.execute(
                "UPDATE lote_ativo SET lote_id = ? WHERE workspace_id = ?",
                (lote_id, workspace_id),
            )
            return True

    @traduzindo
    def falhar_lote(self, workspace_id: str, lote_id: str, erro: str, em: str) -> bool:
        """Marca `falhou`. Um lote que falhou nunca fica como o ativo."""
        with escrita(self._c.tx) as tx:
            self._exigir_importacao(workspace_id)
            tx.execute(
                "UPDATE lote_ativo SET lote_id = NULL WHERE workspace_id = ? AND lote_id = ?",
                (workspace_id, lote_id),
            )
            return (
                tx.execute(
                    "UPDATE lote SET estado = 'falhou', terminado_em = ?, erro = ?"
                    " WHERE workspace_id = ? AND lote_id = ?",
                    (em, erro, workspace_id, lote_id),
                ).rowcount
                == 1
            )

    @traduzindo
    def ativar_lote(self, workspace_id: str, lote_id: str) -> str:
        """Ativa o lote se ele e a execução ligada a ele estão concluídos.

        Devolve `ok`, `inexistente` ou `nao_concluido`. Um lote concluído no histórico herdado, cuja
        execução ligada (`tarefa_id`) existe no banco e não terminou, ainda não é ativável: é o que o
        arquivo antigo respondia com 409. Sem execução no banco (lote anterior à execução durável),
        vale só o estado do lote.
        """
        with escrita(self._c.tx) as tx:
            self._exigir_importacao(workspace_id)
            atual = um(
                tx.execute(
                    "SELECT l.estado, e.estado AS estado_da_execucao FROM lote AS l"
                    " LEFT JOIN investigation_run AS e ON e.workspace_id = l.workspace_id"
                    " AND e.investigation_run_id = l.tarefa_id"
                    " WHERE l.workspace_id = ? AND l.lote_id = ?",
                    (workspace_id, lote_id),
                )
            )
            if atual is None:
                return ATIVAR_INEXISTENTE
            if atual["estado"] != "concluido":
                return ATIVAR_NAO_CONCLUIDO
            if atual["estado_da_execucao"] not in (None, "concluida"):
                return ATIVAR_NAO_CONCLUIDO
            tx.execute(
                "UPDATE lote_ativo SET lote_id = ? WHERE workspace_id = ?",
                (lote_id, workspace_id),
            )
            return ATIVAR_OK

    def _exigir_importacao(self, workspace_id: str) -> None:
        if not self.lotes_importados(workspace_id):
            raise ErroPersistencia(
                "O histórico de lotes ainda não foi importado para este Workspace."
            )
