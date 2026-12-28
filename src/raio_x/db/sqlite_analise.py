"""Leituras da fila de análises (#414). Só textos e dicionários; o domínio fica acima."""

import json
from typing import Any

from raio_x.db.sqlite_base import Conexoes, todos, traduzindo, um


class AnaliseSqlite:
    """Uma instância por Workspace, sobre as conexões do `ArmazenamentoSqlite`."""

    def __init__(self, conexoes: Conexoes, workspace_id: str) -> None:
        self._c = conexoes
        self._ws = workspace_id

    def investigacoes_sem_analise(self, acao_inicial: str) -> list[str]:
        """Investigações concluídas ainda sem item inicial de análise.

        A de candidato selecionado e a atualização que leu o site. O vínculo da atualização com o
        candidato não é conferido aqui: quem chama usa a conferência da investigação.
        """
        return [
            str(linha[0])
            for linha in self._c.tx.execute(
                "SELECT i.investigation_run_id FROM investigation_run i"
                " WHERE i.workspace_id=? AND i.tipo_origem='prospeccao'"
                " AND i.estado='concluida'"
                " AND (EXISTS (SELECT 1 FROM prospecting_candidate c"
                " WHERE c.workspace_id=i.workspace_id"
                " AND c.prospecting_run_id=i.prospecting_run_id"
                " AND c.investigation_run_id=i.investigation_run_id AND c.selecionado=1)"
                " OR (i.investigation_run_id GLOB 'atu-*' AND EXISTS (SELECT 1 FROM work_item l"
                " WHERE l.workspace_id=i.workspace_id"
                " AND l.investigation_run_id=i.investigation_run_id"
                " AND json_type(l.checkpoint,'$.leitura_site') IS NOT NULL)))"
                " AND NOT EXISTS (SELECT 1 FROM work_item w WHERE w.workspace_id=i.workspace_id"
                " AND w.acao=? AND w.escopo=i.investigation_run_id)"
                " ORDER BY i.terminada_em,i.rowid",
                (self._ws, acao_inicial),
            )
        ]

    def analises_abertas(
        self, acao_inicial: str, agora_us: int, agora: str
    ) -> list[str]:
        """Análises por terminar que ninguém conduz: sem posse e sem lease no prazo."""
        return [
            str(linha[0])
            for linha in self._c.tx.execute(
                "SELECT i.investigation_run_id FROM investigation_run i"
                " JOIN work_item a ON a.workspace_id=i.workspace_id"
                " AND a.investigation_run_id=i.investigation_run_id AND a.acao=?"
                " LEFT JOIN posse_orquestrador p ON p.workspace_id=i.workspace_id"
                " AND p.investigation_run_id=i.investigation_run_id"
                " WHERE i.workspace_id=?"
                " AND i.estado IN ('na_fila','rodando','pausando','cancelando')"
                " AND (p.expira_us IS NULL OR p.expira_us<=?)"
                " AND NOT EXISTS (SELECT 1 FROM work_item w WHERE w.workspace_id=i.workspace_id"
                " AND w.investigation_run_id=i.investigation_run_id"
                " AND w.estado='em_execucao' AND w.lease_expira_em>?)"
                " ORDER BY i.criada_em,i.rowid",
                (acao_inicial, self._ws, agora_us, agora),
            )
        ]

    @traduzindo
    def analises_da_prospeccao(
        self, prospecting_run_id: str, acao_inicial: str
    ) -> list[Any]:
        """As análises de uma prospecção com o item inicial, da mais antiga à mais nova."""
        return todos(
            self._c.tx.execute(
                "SELECT i.investigation_run_id,i.estado,a.escopo,a.resultado_parcial"
                " FROM investigation_run i JOIN work_item a"
                " USING(workspace_id,investigation_run_id)"
                " WHERE i.workspace_id=? AND i.prospecting_run_id=? AND a.acao=?"
                " ORDER BY a.rowid",
                (self._ws, prospecting_run_id, acao_inicial),
            )
        )

    def contexto_da_qualificacao(self) -> list[int]:
        """Contagens que só crescem: mudam quando a qualificação precisa ser refeita.

        Ativações de ICP, política e pesos, bloqueios e confirmações de site criados e
        desfeitos, e correções de Claim.
        """
        ws = self._ws
        linha = self._c.tx.execute(
            "SELECT (SELECT count(*) FROM icp_ativacao WHERE workspace_id=?),"
            " (SELECT count(*) FROM qualification_policy_ativacao WHERE workspace_id=?),"
            " (SELECT count(*) FROM ranking_policy_ativacao WHERE workspace_id=?),"
            " (SELECT count(*) FROM contact_block WHERE workspace_id=?),"
            " (SELECT count(desfeito_em) FROM contact_block WHERE workspace_id=?),"
            " (SELECT count(*) FROM claim_revision WHERE workspace_id=?),"
            " (SELECT count(*) FROM confirmacao_de_site WHERE workspace_id=?)"
            " + (SELECT count(*) FROM confirmacao_de_site_desfeita"
            " WHERE workspace_id=?)",
            (ws, ws, ws, ws, ws, ws, ws, ws),
        ).fetchone()
        return [int(n) for n in linha]

    def prospeccoes_analisadas(self, acao_inicial: str) -> list[str]:
        """Prospecções com ao menos uma preparação de análise concluída."""
        return [
            str(linha[0])
            for linha in self._c.tx.execute(
                "SELECT i.prospecting_run_id FROM investigation_run i JOIN work_item a"
                " USING(workspace_id,investigation_run_id)"
                " WHERE i.workspace_id=? AND a.acao=? AND a.estado='concluido'"
                " GROUP BY i.prospecting_run_id ORDER BY min(a.rowid)",
                (self._ws, acao_inicial),
            )
        ]

    @traduzindo
    def ofertas_usadas(
        self, prospecting_run_id: str, acao_inicial: str
    ) -> list[tuple[str, str, str]]:
        """(alvo_tipo, alvo_id, oferta_id) com oportunidade gravada para um alvo da prospecção."""
        return [
            (str(tipo), str(alvo_id), str(oferta_id))
            for tipo, alvo_id, oferta_id in self._c.tx.execute(
                "SELECT DISTINCT o.alvo_tipo,o.alvo_id,o.oferta_id FROM investigation_run i"
                " JOIN work_item a USING(workspace_id,investigation_run_id)"
                " JOIN oportunidade o ON o.workspace_id=i.workspace_id"
                " AND o.alvo_tipo=json_extract(a.resultado_parcial,'$.conteudo.resolucao.alvo[0]')"
                " AND o.alvo_id=json_extract(a.resultado_parcial,'$.conteudo.resolucao.alvo[1]')"
                " WHERE i.workspace_id=? AND i.prospecting_run_id=? AND a.acao=?"
                " ORDER BY 1,2,3",
                (self._ws, prospecting_run_id, acao_inicial),
            )
        ]

    def requalificacoes_da_prospeccao(self, prospecting_run_id: str) -> list[str]:
        """Os ids das requalificações da prospecção, da mais nova para a mais antiga."""
        return [
            str(linha[0])
            for linha in self._c.tx.execute(
                "SELECT investigation_run_id FROM investigation_run"
                " WHERE workspace_id=? AND prospecting_run_id=?"
                " AND investigation_run_id GLOB 'req-*' ORDER BY rowid DESC",
                (self._ws, prospecting_run_id),
            )
        ]

    def requalificacoes_abertas(self, agora_us: int) -> list[str]:
        """Requalificações por terminar que ninguém conduz."""
        return [
            str(linha[0])
            for linha in self._c.tx.execute(
                "SELECT i.investigation_run_id FROM investigation_run i"
                " LEFT JOIN posse_orquestrador p USING(workspace_id,investigation_run_id)"
                " WHERE i.workspace_id=? AND i.investigation_run_id GLOB 'req-*'"
                " AND i.estado IN ('na_fila','rodando')"
                " AND (p.expira_us IS NULL OR p.expira_us<=?)"
                " ORDER BY i.criada_em,i.rowid",
                (self._ws, agora_us),
            )
        ]

    def candidato(self, investigation_run_id: str) -> tuple[str, dict[str, Any]] | None:
        """A prospecção e o candidato de uma investigação concluída."""
        linha = um(
            self._c.tx.execute(
                "SELECT i.prospecting_run_id,c.dados FROM investigation_run i"
                " JOIN prospecting_candidate c"
                " USING(workspace_id,prospecting_run_id,investigation_run_id)"
                " WHERE i.workspace_id=? AND i.investigation_run_id=?"
                " AND i.estado='concluida' AND c.selecionado=1",
                (self._ws, investigation_run_id),
            )
        )
        if linha is None:
            return None
        return str(linha["prospecting_run_id"]), json.loads(linha["dados"])["candidato"]

    def leu_o_site(self, investigation_run_id: str) -> bool:
        """Se a investigação gravou páginas: sem isso, a atualização não trouxe leitura nova."""
        return (
            self._c.tx.execute(
                "SELECT 1 FROM work_item WHERE workspace_id=? AND investigation_run_id=?"
                " AND json_type(checkpoint,'$.leitura_site') IS NOT NULL LIMIT 1",
                (self._ws, investigation_run_id),
            ).fetchone()
            is not None
        )

    def snapshots(
        self, investigation_run_id: str, fontes_do_site: tuple[str, ...]
    ) -> list[str]:
        """Os Snapshots das páginas do site lidas na investigação, na ordem da captura.

        Vale o vínculo que o item de leitura gravou ao concluir: uma página igual à de outra
        investigação reaproveita o Snapshot, cuja ocorrência aponta para a primeira.
        """
        return [
            str(linha[0])
            for linha in self._c.tx.execute(
                "SELECT s.snapshot_id FROM snapshot s JOIN source_occurrence o"
                " USING(workspace_id,occurrence_id)"
                " WHERE s.workspace_id=? AND s.snapshot_id IN ("
                "SELECT lido.value FROM work_item w,"
                " json_each(w.checkpoint,'$.leitura_site.snapshot_ids') lido"
                " WHERE w.workspace_id=? AND w.investigation_run_id=?)"
                " AND o.fonte IN (SELECT value FROM json_each(?))"
                " ORDER BY s.capturado_em,s.rowid",
                (self._ws, self._ws, investigation_run_id, json.dumps(fontes_do_site)),
            )
        ]

    def dominios_sem_vinculo(self, investigation_run_id: str) -> list[str]:
        """Sites cuja leitura concluiu sem falha e sem gravar página: candidatos a reaproveitada."""
        return [
            str(linha[0]).removeprefix("dominio:")
            for linha in self._c.tx.execute(
                "SELECT recurso FROM work_item WHERE workspace_id=?"
                " AND investigation_run_id=? AND acao='ler_site' AND estado='concluido'"
                " AND json_extract(resultado_parcial,'$.falha') IS NULL"
                " AND json_type(checkpoint,'$.leitura_site') IS NULL ORDER BY rowid",
                (self._ws, investigation_run_id),
            )
        ]

    def resultados(self, acao: str) -> list[Any]:
        """Os resultados gravados dos itens concluídos desta ação, do mais antigo ao mais novo."""
        return [
            json.loads(linha["resultado_parcial"])
            for linha in todos(
                self._c.tx.execute(
                    "SELECT resultado_parcial FROM work_item WHERE workspace_id=?"
                    " AND acao=? AND estado='concluido' AND resultado_parcial IS NOT NULL"
                    " ORDER BY rowid",
                    (self._ws, acao),
                )
            )
        ]

    def ultima_preparacao(
        self, acao: str, alvo_tipo: str, alvo_id: str
    ) -> tuple[str, str, str, Any] | None:
        """A preparação concluída mais nova deste alvo.

        Devolve a execução da análise, a investigação, o instante e o resultado do item.
        """
        linha = um(
            self._c.tx.execute(
                "SELECT w.investigation_run_id,w.escopo,i.criada_em,w.resultado_parcial"
                " FROM work_item w JOIN investigation_run i"
                " USING(workspace_id,investigation_run_id)"
                " WHERE w.workspace_id=? AND w.acao=? AND w.estado='concluido'"
                " AND json_extract(w.resultado_parcial,'$.conteudo.resolucao.alvo[0]')=?"
                " AND json_extract(w.resultado_parcial,'$.conteudo.resolucao.alvo[1]')=?"
                " ORDER BY w.rowid DESC LIMIT 1",
                (self._ws, acao, alvo_tipo, alvo_id),
            )
        )
        if linha is None:
            return None
        return (
            str(linha["investigation_run_id"]),
            str(linha["escopo"]),
            str(linha["criada_em"]),
            json.loads(linha["resultado_parcial"]),
        )

    def preparacoes_do_alvo(
        self, acao: str, alvo_tipo: str, alvo_id: str, depois_de: str | None = None
    ) -> list[tuple[str, str, Any]]:
        """As preparações concluídas do alvo, na ordem de criação: análise, escopo e resultado.

        Com `depois_de`, só as criadas depois da preparação dessa análise.
        """
        return [
            (
                str(linha["investigation_run_id"]),
                str(linha["escopo"]),
                json.loads(linha["resultado_parcial"]),
            )
            for linha in todos(
                self._c.tx.execute(
                    "SELECT investigation_run_id,escopo,resultado_parcial"
                    " FROM work_item WHERE workspace_id=? AND acao=?"
                    " AND estado='concluido'"
                    " AND json_extract(resultado_parcial,'$.conteudo.resolucao.alvo[0]')=?"
                    " AND json_extract(resultado_parcial,'$.conteudo.resolucao.alvo[1]')=?"
                    " AND (? IS NULL OR rowid>(SELECT max(rowid) FROM work_item"
                    " WHERE workspace_id=? AND acao=? AND investigation_run_id=?))"
                    " ORDER BY rowid",
                    (
                        self._ws,
                        acao,
                        alvo_tipo,
                        alvo_id,
                        depois_de,
                        self._ws,
                        acao,
                        depois_de,
                    ),
                )
            )
        ]

    def escopo_da_preparacao(
        self, investigation_run_id: str, acao: str
    ) -> tuple[str, str] | None:
        """O escopo e o instante da preparação desta execução de análise."""
        linha = um(
            self._c.tx.execute(
                "SELECT w.escopo,i.criada_em FROM work_item w JOIN investigation_run i"
                " USING(workspace_id,investigation_run_id)"
                " WHERE w.workspace_id=? AND w.investigation_run_id=? AND w.acao=?",
                (self._ws, investigation_run_id, acao),
            )
        )
        return (
            None if linha is None else (str(linha["escopo"]), str(linha["criada_em"]))
        )

    def resultados_da_analise(self, investigation_run_id: str, acao: str) -> list[Any]:
        """Os resultados dos itens concluídos desta ação numa análise."""
        return [
            json.loads(linha["resultado_parcial"])
            for linha in todos(
                self._c.tx.execute(
                    "SELECT resultado_parcial FROM work_item WHERE workspace_id=?"
                    " AND investigation_run_id=? AND acao=? AND estado='concluido'"
                    " AND resultado_parcial IS NOT NULL ORDER BY rowid",
                    (self._ws, investigation_run_id, acao),
                )
            )
        ]

    def dominios_dos_snapshots(self, snapshot_ids: list[str]) -> list[str]:
        """O domínio de onde veio cada página, na ordem pedida."""
        return [
            str(linha[0])
            for linha in self._c.tx.execute(
                "SELECT o.recurso_valor FROM json_each(?) pedido"
                " JOIN snapshot s ON s.workspace_id=? AND s.snapshot_id=pedido.value"
                " JOIN source_occurrence o USING(workspace_id,occurrence_id)"
                " WHERE o.recurso_tipo='dominio' ORDER BY pedido.key",
                (json.dumps(snapshot_ids), self._ws),
            )
        ]

    def baixar_em_voo(self, work_item_id: str) -> None:
        """Apaga o valor em voo de um item. Quem chama já o cobrou, na mesma transação."""
        self._c.tx.execute(
            "UPDATE work_item SET checkpoint=json_remove(checkpoint,'$.em_voo')"
            " WHERE workspace_id=? AND work_item_id=?",
            (self._ws, work_item_id),
        )
