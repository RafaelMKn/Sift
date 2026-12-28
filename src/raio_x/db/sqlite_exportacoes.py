"""Adaptador SQLite da porta `raio_x.exportar.armazenamento` (#331, migração 0016).

Toda leitura e toda chave começam por `workspace_id`. `lendo` é uma leitura com o mesmo estado do
começo ao fim e não segura a escrita. `escrevendo` é `BEGIN IMMEDIATE`: o registro da entrega e a
releitura do que pode impedir a saída acontecem sobre o mesmo estado (#509). O adaptador não
importa a Aplicação nem o Domínio. Nenhuma mensagem de erro traz valor gravado.
"""

import json
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from raio_x.db.sqlite_base import (
    Conexoes,
    Linha,
    escrita,
    todos,
    traduzindo,
    traduzir_erro,
    um,
)
from raio_x.db.sqlite_empresas import COM_EVIDENCIA_RESTRITA
from raio_x.db.sqlite_listas import ListasSqlite
from raio_x.erros import ErroPersistencia

_CAMPOS: dict[str, tuple[str, ...]] = {
    "export_run": (
        "export_id",
        "finalidade",
        "direitos",
        "versao_das_colunas",
        "incluidos",
        "excluidos",
        "campos_omitidos",
        "criado_em",
        "criado_por",
    ),
    "export_member": (
        "export_id",
        "ordem",
        "alvo_tipo",
        "alvo_id",
        "oferta_id",
        "motivo",
        "detalhe",
        "qualification_id",
        "ranking_id",
        "posicao",
        "ranking_versao",
    ),
    "export_member_campo": (
        "export_id",
        "ordem",
        "sequencia",
        "campo",
        "claim_id",
        "claim_versao",
        "evidence_id",
        "politica_fonte",
        "motivo",
    ),
}


class ExportacoesSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    @contextmanager
    def lendo(self) -> Iterator[None]:
        conexao = self._c.tx
        if conexao.in_transaction:
            yield
            return
        try:
            conexao.execute("BEGIN")
            try:
                yield
            finally:
                if conexao.in_transaction:
                    conexao.execute("ROLLBACK")
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro

    @contextmanager
    def escrevendo(self) -> Iterator[None]:
        try:
            with escrita(self._c.tx):
                yield
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro

    def _inserir(self, tabela: str, workspace_id: str, linha: Linha) -> None:
        if set(linha) != set(_CAMPOS[tabela]):
            raise ErroPersistencia(
                "A linha não tem exatamente os campos do contrato; nada foi gravado."
            )
        colunas = ("workspace_id", *linha)
        with escrita(self._c.tx) as tx:
            tx.execute(
                f"INSERT INTO {tabela} ({', '.join(colunas)})"  # noqa: S608 — tabela e colunas fixas.
                f" VALUES ({', '.join('?' * len(colunas))})",
                (workspace_id, *linha.values()),
            )

    @traduzindo
    def inserir_execucao(self, workspace_id: str, linha: Linha) -> None:
        self._inserir("export_run", workspace_id, linha)

    @traduzindo
    def inserir_membro(self, workspace_id: str, linha: Linha) -> None:
        self._inserir("export_member", workspace_id, linha)

    @traduzindo
    def inserir_campo(self, workspace_id: str, linha: Linha) -> None:
        self._inserir("export_member_campo", workspace_id, linha)

    @traduzindo
    def obter_execucao(self, workspace_id: str, export_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                "SELECT * FROM export_run WHERE workspace_id = ? AND export_id = ?",
                (workspace_id, export_id),
            )
        )

    @traduzindo
    def listar_execucoes(
        self, workspace_id: str, limite: int, depois_de: tuple[str, str] | None
    ) -> list[Linha]:
        # O `export_id` desempata duas exportações do mesmo instante.
        corte = "" if depois_de is None else " AND (criado_em, export_id) < (?, ?)"
        return todos(
            self._c.tx.execute(
                f"SELECT * FROM export_run WHERE workspace_id = ?{corte}"  # noqa: S608 — trecho fixo.
                " ORDER BY criado_em DESC, export_id DESC LIMIT ?",
                (workspace_id, *(depois_de or ()), limite),
            )
        )

    @traduzindo
    def listar_membros(self, workspace_id: str, export_id: str) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                "SELECT * FROM export_member WHERE workspace_id = ? AND export_id = ?"
                " ORDER BY ordem",
                (workspace_id, export_id),
            )
        )

    @traduzindo
    def listar_campos(self, workspace_id: str, export_id: str) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                "SELECT * FROM export_member_campo"
                " WHERE workspace_id = ? AND export_id = ? ORDER BY ordem, sequencia",
                (workspace_id, export_id),
            )
        )

    @traduzindo
    def claims_do_alvo(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str, campos: Sequence[str]
    ) -> list[str]:
        linhas = self._c.tx.execute(
            "SELECT claim_id FROM claim WHERE workspace_id = ? AND alvo_tipo = ?"
            " AND alvo_id = ? AND campo IN (SELECT value FROM json_each(?))"
            " ORDER BY criado_em, claim_id",
            (workspace_id, alvo_tipo, alvo_id, json.dumps(list(campos))),
        )
        return [str(x[0]) for x in linhas]

    @traduzindo
    def politicas_do_claim(self, workspace_id: str, claim_id: str) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                "SELECT so.politica_fonte, ce.restrita FROM claim_evidence_ref r"
                " JOIN claim_evidence ce"
                "   ON ce.workspace_id = r.workspace_id AND ce.evidence_id = r.evidence_id"
                " JOIN snapshot sn"
                "   ON sn.workspace_id = ce.workspace_id AND sn.snapshot_id = ce.snapshot_id"
                " JOIN source_occurrence so"
                "   ON so.workspace_id = sn.workspace_id AND so.occurrence_id = sn.occurrence_id"
                " WHERE r.workspace_id = ? AND r.claim_id = ?"
                " ORDER BY ce.coletada_em DESC, ce.evidence_id",
                (workspace_id, claim_id),
            )
        )

    @traduzindo
    def politicas_com_evidencia_restrita(self, workspace_id: str) -> list[str]:
        linhas = self._c.tx.execute(COM_EVIDENCIA_RESTRITA, {"ws": workspace_id})
        return [str(x[0]) for x in linhas]

    @traduzindo
    def escopos_na_lista(
        self, workspace_id: str, list_id: str
    ) -> dict[tuple[str, str], list[str]]:
        """Por alvo presente na lista, os escopos dele, pela mesma leitura da tela da lista."""
        escopos: dict[tuple[str, str], list[str]] = {}
        # Limite -1 no SQLite é sem limite.
        listas = ListasSqlite(self._c)
        for x in listas.listar_presentes(workspace_id, list_id, None, -1):
            alvo = str(x["alvo_tipo"]), str(x["alvo_id"])
            escopos.setdefault(alvo, []).append(str(x["escopo"]))
        return escopos

    def contatos_dos_alvos(
        self,
        workspace_id: str,
        alvos: Sequence[tuple[str, str]],
        de_plataforma: Callable[[str], bool],
    ) -> dict[str, list[Linha]]:
        """Contatos e domínios dos alvos, pela mesma leitura com que a lista confere o bloqueio."""
        listas = ListasSqlite(self._c).para_bloqueio(de_plataforma)
        return listas.ler_contatos_dos_alvos(workspace_id, alvos)
