"""Adaptador SQLite do grafo de pistas (#152, migração 0005).

Toda consulta e toda chave começam por `workspace_id` e `investigation_run_id`. Toda escrita roda em
`BEGIN IMMEDIATE` (`escrita`) e, dentro de `ExecucaoSqlite.transacao()`, se junta à transação aberta:
é assim que o grafo, os WorkItems e os RunEvents confirmam juntos ou não confirmam. Cada gravação é
`INSERT ... ON CONFLICT DO NOTHING` e devolve se criou a linha: repetir não duplica, e só quem criou
a linha registra o evento dela. Este adaptador não decide nada de domínio (o que entra no grafo e o
que vira WorkItem é do serviço); o banco é a última barreira: chaves, origem e evidência obrigatórias,
vínculo com o Workspace e a execução, e o grafo só de acréscimo são restrições e gatilhos da migração.
Nenhuma mensagem de erro traz caminho nem valor gravado.
"""

import json
from collections.abc import Sequence
from typing import Any

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.erros import ConflitoDeIdentidade, ErroPersistencia, ExecucaoInvalida

_DECISOES = ("descartada", "negada")
LIMITE_DA_LEITURA = 100_000
_ARESTA = (
    "relacao, de_tipo, de_valor, para_tipo, para_valor, origem_adaptador, origem_fonte,"
    " origem_recurso_tipo, origem_recurso_valor, evidence_id, escopo, identidades"
)


_MARCAS_DA_ARESTA = ", ".join(
    "?" for _ in range(15)
)  # 2 de chave, 12 de _ARESTA e criada_em


def _dentro_do_limite[T](linhas: list[T]) -> list[T]:
    """As linhas lidas, ou recusa se a tabela tem mais que o limite (a leitura nunca trunca em silêncio)."""
    if len(linhas) > LIMITE_DA_LEITURA:
        raise ErroPersistencia(
            "O grafo passa do limite de linhas de uma leitura; nada foi devolvido."
        )
    return linhas


def _exigir_texto(valor: object, campo: str) -> None:
    if not isinstance(valor, str) or not valor:
        raise ExecucaoInvalida(f"O campo {campo} é obrigatório e não pode ser vazio.")


class GrafoSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    # ------------------------------------------------------------------ nós
    @traduzindo
    def gravar_nos(
        self,
        workspace_id: str,
        investigation_run_id: str,
        nos: Sequence[tuple[str, str]],
        *,
        em: str,
    ) -> int:
        """Grava os nós `(tipo, valor)` que ainda não existem e devolve quantos criou."""
        _exigir_texto(investigation_run_id, "investigation_run_id")
        _exigir_texto(em, "em")
        criados = 0
        with escrita(self._c.tx) as tx:
            for tipo, valor in nos:
                criados += tx.execute(
                    "INSERT INTO grafo_no (workspace_id, investigation_run_id, tipo, valor, criado_em)"
                    " VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                    (workspace_id, investigation_run_id, tipo, valor, em),
                ).rowcount
        return criados

    @traduzindo
    def listar_nos(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[tuple[str, str]]:
        linhas = self._c.tx.execute(
            "SELECT tipo, valor FROM grafo_no WHERE workspace_id = ? AND investigation_run_id = ?"
            " ORDER BY tipo, valor LIMIT ?",
            (workspace_id, investigation_run_id, LIMITE_DA_LEITURA + 1),
        ).fetchall()
        return [(linha[0], linha[1]) for linha in _dentro_do_limite(linhas)]

    # ------------------------------------------------------------------ arestas
    @traduzindo
    def gravar_arestas(
        self,
        workspace_id: str,
        investigation_run_id: str,
        arestas: Sequence[dict[str, Any]],
        *,
        em: str,
    ) -> int:
        """Grava as arestas que ainda não existem e devolve quantas criou.

        Cada aresta traz as colunas de `_ARESTA` (`identidades` como lista). Origem e evidência são
        obrigatórias no banco: uma aresta sem elas é recusada sem gravar nada. Os nós das pontas e o
        da origem já têm de estar gravados (chave estrangeira).
        """
        _exigir_texto(investigation_run_id, "investigation_run_id")
        _exigir_texto(em, "em")
        criadas = 0
        with escrita(self._c.tx) as tx:
            for aresta in arestas:
                criadas += tx.execute(
                    f"INSERT INTO grafo_aresta (workspace_id, investigation_run_id, {_ARESTA}, criada_em)"  # noqa: S608 — colunas fixas.
                    f" VALUES ({_MARCAS_DA_ARESTA}) ON CONFLICT DO NOTHING",
                    (
                        workspace_id,
                        investigation_run_id,
                        aresta["relacao"],
                        aresta["de_tipo"],
                        aresta["de_valor"],
                        aresta["para_tipo"],
                        aresta["para_valor"],
                        aresta["origem_adaptador"],
                        aresta["origem_fonte"],
                        aresta["origem_recurso_tipo"],
                        aresta["origem_recurso_valor"],
                        aresta["evidence_id"],
                        aresta["escopo"],
                        json.dumps(
                            list(aresta["identidades"]),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        em,
                    ),
                ).rowcount
        return criadas

    @traduzindo
    def listar_arestas(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[Linha]:
        linhas = _dentro_do_limite(
            todos(
                self._c.tx.execute(
                    f"SELECT {_ARESTA} FROM grafo_aresta"  # noqa: S608 — colunas fixas.
                    " WHERE workspace_id = ? AND investigation_run_id = ? LIMIT ?",
                    (workspace_id, investigation_run_id, LIMITE_DA_LEITURA + 1),
                )
            )
        )
        for linha in linhas:
            linha["identidades"] = json.loads(linha["identidades"])
        return linhas

    # ------------------------------------------------------------------ ações
    @traduzindo
    def vincular_acao(  # noqa: PLR0913 — a tríade, o adaptador e o item, campo a campo.
        self,
        workspace_id: str,
        investigation_run_id: str,
        *,
        acao: str,
        recurso_tipo: str,
        recurso_valor: str,
        escopo: str,
        adaptador: str,
        work_item_id: str,
        em: str,
    ) -> bool:
        """Liga a Action ao WorkItem. `False` se a mesma ligação já existia; outra é `ConflitoDeIdentidade`.

        A tríade já ligada a outro adaptador ou a outro item não é sobrescrita: nada é alterado.
        """
        for campo, valor in (
            ("investigation_run_id", investigation_run_id),
            ("work_item_id", work_item_id),
            ("em", em),
        ):
            _exigir_texto(valor, campo)
        with escrita(self._c.tx) as tx:
            criou = (
                tx.execute(
                    "INSERT INTO grafo_acao (workspace_id, investigation_run_id, acao, recurso_tipo,"
                    " recurso_valor, escopo, adaptador, work_item_id, criada_em)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                    (
                        workspace_id,
                        investigation_run_id,
                        acao,
                        recurso_tipo,
                        recurso_valor,
                        escopo,
                        adaptador,
                        work_item_id,
                        em,
                    ),
                ).rowcount
                == 1
            )
            if not criou:
                ligada = um(
                    tx.execute(
                        "SELECT adaptador, work_item_id FROM grafo_acao WHERE workspace_id = ?"
                        " AND investigation_run_id = ? AND acao = ? AND recurso_tipo = ?"
                        " AND recurso_valor = ? AND escopo = ?",
                        (
                            workspace_id,
                            investigation_run_id,
                            acao,
                            recurso_tipo,
                            recurso_valor,
                            escopo,
                        ),
                    )
                )
                if ligada != {"adaptador": adaptador, "work_item_id": work_item_id}:
                    raise ConflitoDeIdentidade(
                        "A ação já está ligada a outro item ou adaptador; nada foi alterado."
                    )
            return criou

    @traduzindo
    def listar_acoes(self, workspace_id: str, investigation_run_id: str) -> list[Linha]:
        return _dentro_do_limite(
            todos(
                self._c.tx.execute(
                    "SELECT acao, recurso_tipo, recurso_valor, escopo, adaptador, work_item_id"
                    " FROM grafo_acao WHERE workspace_id = ? AND investigation_run_id = ?"
                    " ORDER BY acao, recurso_tipo, recurso_valor, escopo LIMIT ?",
                    (workspace_id, investigation_run_id, LIMITE_DA_LEITURA + 1),
                )
            )
        )

    # ------------------------------------------------------------------ descartes e negações
    @traduzindo
    def registrar_descarte(  # noqa: PLR0913 — a chave da decisão, campo a campo.
        self,
        workspace_id: str,
        investigation_run_id: str,
        *,
        decisao: str,
        codigo: str,
        recurso_tipo: str,
        recurso_sha256: str,
        em: str,
    ) -> bool:
        """Registra a decisão se ainda não existe e devolve se criou. Só código e hash, nunca o recurso."""
        _exigir_texto(investigation_run_id, "investigation_run_id")
        _exigir_texto(em, "em")
        if decisao not in _DECISOES:
            raise ExecucaoInvalida("Decisão de pista inválida.")
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    "INSERT INTO grafo_descarte (workspace_id, investigation_run_id, decisao, codigo,"
                    " recurso_tipo, recurso_sha256, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT DO NOTHING",
                    (
                        workspace_id,
                        investigation_run_id,
                        decisao,
                        codigo,
                        recurso_tipo,
                        recurso_sha256,
                        em,
                    ),
                ).rowcount
                == 1
            )

    @traduzindo
    def listar_descartes(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[Linha]:
        return _dentro_do_limite(
            todos(
                self._c.tx.execute(
                    "SELECT decisao, codigo, recurso_tipo, recurso_sha256 FROM grafo_descarte"
                    " WHERE workspace_id = ? AND investigation_run_id = ?"
                    " ORDER BY decisao, codigo, recurso_tipo, recurso_sha256 LIMIT ?",
                    (workspace_id, investigation_run_id, LIMITE_DA_LEITURA + 1),
                )
            )
        )


__all__ = ["GrafoSqlite"]
