"""Leitura em lote do que a qualificação de muitos alvos consulta (#471).

`adiantar` lê de uma vez, por tabela, as linhas dos alvos pedidos e as entrega pelas mesmas
operações das portas. O Domínio não muda: ele pergunta alvo por alvo e a resposta já está na
memória. O que não foi adiantado é lido na hora, uma vez, e guardado; adiantar menos custa
consultas, nunca muda a resposta. Vale só dentro de uma leitura (`ExecucaoSqlite.leitura`).
"""

import json
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from raio_x.db import sqlite_grafo
from raio_x.db.sqlite_analise import AnaliseSqlite
from raio_x.db.sqlite_base import Linha, todos
from raio_x.db.sqlite_confirmacoes import _LEITURA as _CONFIRMACAO
from raio_x.db.sqlite_evidencias import (
    _CLAIM,
    _EVIDENCIA,
    _REF,
    _REVISAO,
    _evidencia,
)
from raio_x.db.sqlite_execucao import _EVENTO, _EXECUCAO, _ITEM, _evento, _item
from raio_x.db.sqlite_grafo import _ARESTA
from raio_x.db.sqlite_observacoes import _OBSERVACAO, _OCORRENCIA, _SNAPSHOT
from raio_x.db.sqlite_oportunidades import _CHAVE, _ORDEM, _TABELAS, _VERSAO
from raio_x.db.sqlite_qualificacao import _TABELAS as _DA_QUALIFICACAO

_LIDAS = (
    "obter",
    "listar",
    "ultima",
    "escopo",
    "resultados",
    "dominios",
    "preparacoes",
)
_NA = "(SELECT value FROM json_each(?))"
_ALVOS = (
    "(SELECT json_extract(value,'$[0]'), json_extract(value,'$[1]') FROM json_each(?))"
)


def _chave(args: tuple[Any, ...]) -> tuple[Any, ...]:
    return tuple(tuple(a) if isinstance(a, list) else a for a in args)


class _Memoria:
    """Uma porta que responde do que já foi lido. Só as operações de leitura são guardadas."""

    def __init__(self, porta: Any) -> None:
        self._porta = porta
        self._lidas: dict[tuple[str, tuple[Any, ...]], Any] = {}

    def semear(self, nome: str, args: tuple[Any, ...], valor: Any) -> None:
        self._lidas[nome, _chave(args)] = valor

    def __getattr__(self, nome: str) -> Any:
        operacao = getattr(self._porta, nome)
        if not nome.startswith(_LIDAS):
            return operacao

        def lida(*args: Any, **opcoes: Any) -> Any:
            if opcoes:
                return operacao(*args, **opcoes)
            chave = nome, _chave(args)
            if chave not in self._lidas:
                self._lidas[chave] = operacao(*args)
            return self._lidas[chave]

        return lida


class ArmazenamentoEmLote:
    """O armazenamento de um pedido de leitura, com memória. O que não lê em lote passa direto."""

    def __init__(self, arm: Any, workspace_id: str) -> None:
        self._arm = arm
        self.ws = workspace_id
        self.qualificacoes = _Memoria(arm.qualificacoes)
        self.evidencias = _Memoria(arm.evidencias)
        self.observacoes = _Memoria(arm.observacoes)
        self.oportunidades = _Memoria(arm.oportunidades)
        self.chaves_de_marca = _Memoria(arm.chaves_de_marca)
        self.analise = _Memoria(AnaliseSqlite(arm, workspace_id))
        self.execucao = _Memoria(arm.execucao)
        self.grafo = _Memoria(arm.grafo)
        self.listas = _Memoria(arm.listas)
        self.rankings = _Memoria(arm.rankings)
        self.confirmacoes_de_site = _Memoria(arm.confirmacoes_de_site)
        self._vistos: set[tuple[str, str]] = set()
        self._ofertas: set[str] = set()
        # Alvos cujo CNPJ uma pessoa corrigiu: a leitura deles olha o histórico.
        self._corrigidos: set[tuple[str, str]] = set()

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._arm, nome)

    def _linhas(self, sql: str, *valores: Sequence[Any]) -> list[Linha]:
        parametros = (self.ws, *(json.dumps(list(v)) for v in valores))
        return todos(self._arm.tx.execute(sql, parametros))

    def _por(
        self,
        porta: _Memoria,
        operacao: str,
        chaves: Iterable[str],
        coluna: str,
        linhas: list[Linha],
    ) -> None:
        """Semeia uma lista por chave; chave sem linha fica com a lista vazia."""
        juntas: dict[str, list[Linha]] = {c: [] for c in chaves}
        for linha in linhas:
            juntas[linha[coluna]].append(linha)
        for chave, lidas in juntas.items():
            porta.semear(operacao, (self.ws, chave), lidas)

    def _um(
        self,
        porta: _Memoria,
        operacao: str,
        ids: Iterable[str],
        coluna: str,
        linhas: list[Linha],
    ) -> None:
        """Semeia uma linha por id; id sem linha fica `None`."""
        achadas = {linha[coluna]: linha for linha in linhas}
        for id_ in ids:
            porta.semear(operacao, (self.ws, id_), achadas.get(id_))

    def adiantar(
        self,
        alvos: Iterable[tuple[str, str]],
        ofertas: Iterable[str],
        *,
        preparar: str,
        claims_do_site: str,
        origem_de: Callable[[str], str | None],
    ) -> None:
        """Lê de uma vez o que a situação de cada alvo para cada oferta consulta.

        `preparar` e `claims_do_site` são os passos da análise que a coleta lê; `origem_de`
        diz a análise de origem de um escopo de preparação, se ele for de uma refeita.
        """
        novos = sorted(set(alvos) - self._vistos)
        self._ofertas.update(ofertas)
        if not novos:
            return
        self._vistos.update(novos)
        unidades = [(t, i, o) for t, i in novos for o in sorted(self._ofertas)]
        dos_gates = self._qualificacoes(novos, unidades)
        do_fit = self._oportunidades_de(novos, unidades)
        self._evidencias_de(novos, {*dos_gates, *do_fit})
        self._chaves(novos)
        self._preparacoes(novos, preparar, claims_do_site, origem_de)

    def _qualificacoes(
        self,
        alvos: list[tuple[str, str]],
        unidades: list[tuple[str, str, str]],
    ) -> set[str]:
        """Devolve os ids de Evidence citados pelos gates."""
        linhas = self._linhas(
            "SELECT alvo_tipo, alvo_id, oferta_id, qualification_id FROM qualification"  # noqa: S608
            " JOIN qualification_vigencia USING (workspace_id, qualification_id)"
            f" WHERE workspace_id = ? AND (alvo_tipo, alvo_id) IN {_ALVOS}"  # noqa: S608
            " GROUP BY qualification_id ORDER BY MAX(sequencia)",
            alvos,
        )
        ids: dict[tuple[str, str, str], list[str]] = {u: [] for u in unidades}
        for x in linhas:
            unidade = x["alvo_tipo"], x["alvo_id"], x["oferta_id"]
            ids.setdefault(unidade, []).append(x["qualification_id"])
        for unidade, da_unidade in ids.items():
            self.qualificacoes.semear(
                "listar_qualificacoes", (self.ws, *unidade), da_unidade
            )
        # Só a última de cada unidade é lida.
        vigentes = [x[-1] for x in ids.values() if x]
        inteiras: dict[str, dict[str, list[Linha]]] = {
            i: {tabela: [] for tabela in _DA_QUALIFICACAO} for i in vigentes
        }
        for tabela, campos in _DA_QUALIFICACAO.items():
            colunas = ", ".join(f"t.{c}" for c in campos)
            if "qualification_id" in campos:
                sql = (
                    f"SELECT {colunas}, t.qualification_id AS de FROM {tabela} t"  # noqa: S608
                    f" WHERE t.workspace_id = ? AND t.qualification_id IN {_NA}"
                )
            else:
                sql = (
                    f"SELECT {colunas}, g.qualification_id AS de FROM {tabela} t"  # noqa: S608
                    " JOIN gate_result g USING (workspace_id, gate_result_id)"
                    f" WHERE t.workspace_id = ? AND g.qualification_id IN {_NA}"
                )
            for x in self._linhas(sql, vigentes):
                inteiras[x.pop("de")][tabela].append(x)
        for i, inteira in inteiras.items():
            self.qualificacoes.semear("obter_qualificacao", (self.ws, i), inteira)
        return {
            x["evidence_id"]
            for inteira in inteiras.values()
            for x in inteira["gate_result_evidencia"]
        }

    def _oportunidades_de(
        self,
        alvos: list[tuple[str, str]],
        unidades: list[tuple[str, str, str]],
    ) -> set[str]:
        """Devolve os ids de Evidence do Fit das análises vigentes."""
        linhas = todos(
            self._arm.tx.execute(
                "SELECT alvo_tipo, alvo_id, oferta_id, oportunidade_id FROM oportunidade"  # noqa: S608
                f" JOIN ({_ORDEM}) USING (workspace_id, oportunidade_id)"
                f" WHERE (alvo_tipo, alvo_id) IN {_ALVOS} ORDER BY sequencia",
                (self.ws, json.dumps(alvos)),
            )
        )
        ids: dict[tuple[str, str, str], list[str]] = {u: [] for u in unidades}
        for x in linhas:
            unidade = x["alvo_tipo"], x["alvo_id"], x["oferta_id"]
            ids.setdefault(unidade, []).append(x["oportunidade_id"])
        for unidade, da_unidade in ids.items():
            self.oportunidades.semear(
                "listar_analises", (self.ws, *unidade), da_unidade
            )
        vigentes = [x[-1] for x in ids.values() if x]
        inteiras: dict[str, dict[str, list[Linha]]] = {
            i: {tabela: [] for tabela in _TABELAS} for i in vigentes
        }
        for tabela, campos in _TABELAS.items():
            sql = (
                f"SELECT {', '.join((*_CHAVE, *campos))} FROM {tabela}"  # noqa: S608
                f" WHERE workspace_id = ? AND oportunidade_id IN {_NA}"
            )
            for x in self._linhas(sql, vigentes):
                inteiras[x["oportunidade_id"]][tabela].append(x)
        for i, inteira in inteiras.items():
            self.oportunidades.semear("obter_analise", (self.ws, i), inteira)
        self._por(
            self.oportunidades,
            "listar_versoes",
            vigentes,
            "oportunidade_id",
            self._linhas(
                f"SELECT {', '.join((*_CHAVE, 'versao', *_VERSAO))} FROM briefing_versao"  # noqa: S608
                f" WHERE workspace_id = ? AND oportunidade_id IN {_NA} ORDER BY versao",
                vigentes,
            ),
        )
        return {
            x["evidence_id"]
            for inteira in inteiras.values()
            for x in inteira["oportunidade_fit_evidencia"]
        }

    def _evidencias_de(self, alvos: list[tuple[str, str]], citadas: set[str]) -> None:
        claims = self._linhas(
            f"SELECT {_CLAIM} FROM claim WHERE workspace_id = ?"  # noqa: S608
            f" AND (alvo_tipo, alvo_id) IN {_ALVOS} ORDER BY rowid",
            alvos,
        )
        do_alvo: dict[tuple[str, str], list[Linha]] = {a: [] for a in alvos}
        for x in claims:
            do_alvo[x["alvo_tipo"], x["alvo_id"]].append(x)
        for alvo, lidas in do_alvo.items():
            self.evidencias.semear("listar_claims_do_alvo", (self.ws, *alvo), lidas)
        ids = [x["claim_id"] for x in claims]
        self._um(self.evidencias, "obter_claim", ids, "claim_id", claims)
        refs = self._linhas(
            f"SELECT {_REF} FROM claim_evidence_ref WHERE workspace_id = ?"  # noqa: S608
            f" AND claim_id IN {_NA} ORDER BY rowid",
            ids,
        )
        self._por(self.evidencias, "listar_refs", ids, "claim_id", refs)
        revisoes = self._linhas(
            f"SELECT {_REVISAO} FROM claim_revision WHERE workspace_id = ?"  # noqa: S608
            f" AND claim_id IN {_NA} ORDER BY versao",
            ids,
        )
        self._por(self.evidencias, "listar_revisoes", ids, "claim_id", revisoes)
        revisados = {x["claim_id"] for x in revisoes}
        self._corrigidos |= {
            (x["alvo_tipo"], x["alvo_id"])
            for x in claims
            if x["campo"] == "cnpj" and x["claim_id"] in revisados
        }
        de_evidence = sorted(citadas | {x["evidence_id"] for x in refs})
        evidencias = self._linhas(
            f"SELECT {_EVIDENCIA} FROM claim_evidence WHERE workspace_id = ?"  # noqa: S608
            f" AND evidence_id IN {_NA}",
            de_evidence,
        )
        for x in evidencias:
            _evidencia(x)
        self._um(
            self.evidencias, "obter_evidencia", de_evidence, "evidence_id", evidencias
        )
        observacoes = sorted(
            {x["observation_id"] for x in evidencias if x["observation_id"]}
        )
        self._um(
            self.observacoes,
            "obter_observacao",
            observacoes,
            "observation_id",
            self._linhas(
                f"SELECT {_OBSERVACAO} FROM field_observation WHERE workspace_id = ?"  # noqa: S608
                f" AND observation_id IN {_NA}",
                observacoes,
            ),
        )
        ids_de_snapshot = sorted({x["snapshot_id"] for x in evidencias})
        snapshots = self._linhas(
            f"SELECT {_SNAPSHOT} FROM snapshot WHERE workspace_id = ?"  # noqa: S608
            f" AND snapshot_id IN {_NA}",
            ids_de_snapshot,
        )
        self._um(
            self.observacoes,
            "obter_snapshot",
            ids_de_snapshot,
            "snapshot_id",
            snapshots,
        )
        ocorrencias = sorted({x["occurrence_id"] for x in snapshots})
        self._um(
            self.observacoes,
            "obter_ocorrencia",
            ocorrencias,
            "occurrence_id",
            self._linhas(
                f"SELECT {_OCORRENCIA} FROM source_occurrence WHERE workspace_id = ?"  # noqa: S608
                f" AND occurrence_id IN {_NA}",
                ocorrencias,
            ),
        )

    def _chaves(self, alvos: list[tuple[str, str]]) -> None:
        linhas = self._linhas(
            "SELECT alvo_tipo, alvo_id, chave FROM chave_de_marca WHERE workspace_id = ?"  # noqa: S608
            f" AND (alvo_tipo, alvo_id) IN {_ALVOS}",  # noqa: S608
            alvos,
        )
        chaves = {(x["alvo_tipo"], x["alvo_id"]): bytes(x["chave"]) for x in linhas}
        for alvo in alvos:
            self.chaves_de_marca.semear("obter", (self.ws, *alvo), chaves.get(alvo))

    def _preparacoes(
        self,
        alvos: list[tuple[str, str]],
        preparar: str,
        claims_do_site: str,
        origem_de: Callable[[str], str | None],
    ) -> None:
        """A última preparação de cada alvo, a cadeia até a origem e o que ela registrou."""
        linhas = todos(
            self._arm.tx.execute(
                "SELECT * FROM ("  # noqa: S608
                " SELECT w.investigation_run_id, w.escopo, i.criada_em, w.resultado_parcial,"
                " json_extract(w.resultado_parcial,'$.conteudo.resolucao.alvo[0]') AS tipo,"
                " json_extract(w.resultado_parcial,'$.conteudo.resolucao.alvo[1]') AS id,"
                " ROW_NUMBER() OVER (PARTITION BY"
                " json_extract(w.resultado_parcial,'$.conteudo.resolucao.alvo[0]'),"
                " json_extract(w.resultado_parcial,'$.conteudo.resolucao.alvo[1]')"
                " ORDER BY w.rowid DESC) AS ordem"
                " FROM work_item w JOIN investigation_run i"
                " USING (workspace_id, investigation_run_id)"
                " WHERE w.workspace_id=? AND w.acao=? AND w.estado='concluido'"
                f") WHERE ordem = 1 AND (tipo, id) IN {_ALVOS}",  # noqa: S608
                (self.ws, preparar, json.dumps(alvos)),
            )
        )
        preparadas = {(x["tipo"], x["id"]): x for x in linhas}
        analises, escopos, snapshots = set(), [], []
        por_alvo: dict[tuple[str, str], list[str]] = {}
        for alvo in alvos:
            x = preparadas.get(alvo)
            preparada = None
            if x is not None:
                resultado = json.loads(x["resultado_parcial"])
                preparada = (
                    str(x["investigation_run_id"]),
                    str(x["escopo"]),
                    str(x["criada_em"]),
                    resultado,
                )
                analises.add(preparada[0])
                escopos.append(preparada[1])
                por_alvo[alvo] = resultado["conteudo"]["snapshot_ids"]
                snapshots.append(por_alvo[alvo])
            self.analise.semear("ultima_preparacao", (preparar, *alvo), preparada)
        confirmadas = self._confirmacoes(alvos)
        com_historico = set(confirmadas) | self._corrigidos
        for analise, _, resultado in self._historicos(com_historico, preparar):
            analises.add(analise)
            snapshots.append(resultado["conteudo"]["snapshot_ids"])
        analises |= self._origens(escopos, preparar, origem_de)
        self._claims_registrados(analises, claims_do_site)
        dominios = self._dominios(snapshots)
        for (tipo, id_), pedido in por_alvo.items():
            if tipo != "establishment":
                continue
            # O domínio do site é o do primeiro snapshot que tem um, como em `ler_site`.
            dominio = next((dominios[i] for i in pedido if i in dominios), None)
            if dominio is None:
                continue
            do_dominio = [
                x for x in confirmadas.get((tipo, id_), []) if x["dominio"] == dominio
            ]
            self.confirmacoes_de_site.semear(
                "ultima",
                (self.ws, id_, dominio),
                do_dominio[-1] if do_dominio else None,
            )

    def _confirmacoes(
        self, alvos: list[tuple[str, str]]
    ) -> dict[tuple[str, str], list[Linha]]:
        """As confirmações de site (#372) das unidades, da mais antiga à mais nova."""
        unidades = [i for t, i in alvos if t == "establishment"]
        linhas = self._linhas(
            f"{_CONFIRMACAO} AND c.establishment_id IN {_NA} ORDER BY c.ordem",
            unidades,
        )
        da_unidade: dict[tuple[str, str], list[Linha]] = {}
        for x in linhas:
            da_unidade.setdefault(("establishment", x["establishment_id"]), []).append(
                x
            )
        # Um trecho pode confirmar outra unidade: a consulta por Evidence é completa.
        trechos = sorted({x["evidence_id"] for x in linhas})
        self._por(
            self.confirmacoes_de_site,
            "listar_da_evidencia",
            trechos,
            "evidence_id",
            self._linhas(f"{_CONFIRMACAO} AND c.evidence_id IN {_NA}", trechos),
        )
        return da_unidade

    def _historicos(
        self, alvos: set[tuple[str, str]], preparar: str
    ) -> list[tuple[str, str, Any]]:
        """Todas as preparações destes alvos, e as posteriores a cada confirmação."""
        linhas = todos(
            self._arm.tx.execute(
                "SELECT * FROM (SELECT investigation_run_id, escopo, resultado_parcial,"  # noqa: S608
                " json_extract(resultado_parcial,'$.conteudo.resolucao.alvo[0]') AS tipo,"
                " json_extract(resultado_parcial,'$.conteudo.resolucao.alvo[1]') AS id,"
                " rowid AS ordem FROM work_item"
                " WHERE workspace_id=? AND acao=? AND estado='concluido')"
                f" WHERE (tipo, id) IN {_ALVOS} ORDER BY ordem",  # noqa: S608
                (self.ws, preparar, json.dumps(sorted(alvos))),
            )
        )
        do_alvo: dict[tuple[str, str], list[tuple[str, str, Any]]] = {
            a: [] for a in alvos
        }
        for x in linhas:
            do_alvo[x["tipo"], x["id"]].append(
                (
                    str(x["investigation_run_id"]),
                    str(x["escopo"]),
                    json.loads(x["resultado_parcial"]),
                )
            )
        for alvo, lidas in do_alvo.items():
            chave = (preparar, *alvo)
            self.analise.semear("preparacoes_do_alvo", chave, lidas)
            self.analise.semear("preparacoes_do_alvo", (*chave, None), lidas)
            for posicao, (analise, _, _) in enumerate(lidas):
                self.analise.semear(
                    "preparacoes_do_alvo", (*chave, analise), lidas[posicao + 1 :]
                )
        return [x for lidas in do_alvo.values() for x in lidas]

    def _origens(
        self, escopos: list[str], preparar: str, origem_de: Callable[[str], str | None]
    ) -> set[str]:
        """As análises por trás das refeitas (#326), um nível por consulta."""
        vistas: set[str] = set()
        while pedidas := {o for e in escopos if (o := origem_de(e))} - vistas:
            vistas |= pedidas
            linhas = todos(
                self._arm.tx.execute(
                    "SELECT w.investigation_run_id, w.escopo, i.criada_em FROM work_item w"  # noqa: S608
                    " JOIN investigation_run i USING (workspace_id, investigation_run_id)"
                    " WHERE w.workspace_id=? AND w.acao=?"
                    f" AND w.investigation_run_id IN {_NA}",  # noqa: S608
                    (self.ws, preparar, json.dumps(sorted(pedidas))),
                )
            )
            escopos = []
            for x in linhas:
                lido = str(x["escopo"]), str(x["criada_em"])
                self.analise.semear(
                    "escopo_da_preparacao",
                    (x["investigation_run_id"], preparar),
                    lido,
                )
                escopos.append(lido[0])
        return vistas

    def _claims_registrados(self, analises: set[str], passo: str) -> None:
        resultados: dict[str, list[Any]] = {run: [] for run in analises}
        for x in self._linhas(
            "SELECT investigation_run_id, resultado_parcial FROM work_item"  # noqa: S608
            f" WHERE workspace_id=? AND investigation_run_id IN {_NA}"  # noqa: S608
            f" AND acao='{passo}' AND estado='concluido'"
            " AND resultado_parcial IS NOT NULL ORDER BY rowid",
            sorted(analises),
        ):
            resultados[x["investigation_run_id"]].append(
                json.loads(x["resultado_parcial"])
            )
        for run, lidos in resultados.items():
            self.analise.semear("resultados_da_analise", (run, passo), lidos)

    def _dominios(self, pedidos: list[list[str]]) -> dict[str, str]:
        """O domínio de cada snapshot das preparações, e o que `ler_site` consulta dele."""
        ids = sorted({i for pedido in pedidos for i in pedido})
        snapshots = self._linhas(
            f"SELECT {_SNAPSHOT} FROM snapshot WHERE workspace_id = ?"  # noqa: S608
            f" AND snapshot_id IN {_NA}",
            ids,
        )
        self._um(self.observacoes, "obter_snapshot", ids, "snapshot_id", snapshots)
        ocorrencias = sorted({x["occurrence_id"] for x in snapshots})
        lidas = self._linhas(
            f"SELECT {_OCORRENCIA} FROM source_occurrence WHERE workspace_id = ?"  # noqa: S608
            f" AND occurrence_id IN {_NA}",
            ocorrencias,
        )
        self._um(
            self.observacoes,
            "obter_ocorrencia",
            ocorrencias,
            "occurrence_id",
            lidas,
        )
        do_recurso = {
            x["occurrence_id"]: str(x["recurso_valor"])
            for x in lidas
            if x["recurso_tipo"] == "dominio"
        }
        dominio = {
            x["snapshot_id"]: do_recurso[x["occurrence_id"]]
            for x in snapshots
            if x["occurrence_id"] in do_recurso
        }
        for pedido in pedidos:
            self.analise.semear(
                "dominios_dos_snapshots",
                (pedido,),
                [dominio[i] for i in pedido if i in dominio],
            )
        return dominio

    def adiantar_monitor(self, runs: Sequence[str], analises: Sequence[str]) -> None:
        """Lê de uma vez o que a listagem consulta de cada investigação e da análise dela.

        `runs` são as investigações da página e `analises`, os ids das análises delas.
        """
        todas = [*runs, *analises]
        itens: dict[str, list[Linha]] = {r: [] for r in todas}
        for x in self._linhas(
            f"SELECT {_ITEM} FROM work_item WHERE workspace_id = ?"  # noqa: S608
            f" AND investigation_run_id IN {_NA} ORDER BY rowid",
            todas,
        ):
            itens[x["investigation_run_id"]].append(_item(x) or x)
        for run, lidos in itens.items():
            self.execucao.semear("listar_work_items", (self.ws, run), lidos)
        execucoes = self._linhas(
            f"SELECT {_EXECUCAO} FROM investigation_run WHERE workspace_id = ?"  # noqa: S608
            f" AND investigation_run_id IN {_NA}",
            analises,
        )
        self._um(
            self.execucao,
            "obter_execucao",
            analises,
            "investigation_run_id",
            execucoes,
        )
        eventos: dict[str, list[Linha]] = {r: [] for r in runs}
        for x in self._linhas(
            f"SELECT {_EVENTO} FROM run_event WHERE workspace_id = ?"  # noqa: S608
            " AND tipo_execucao = 'investigation_run'"
            f" AND execucao_id IN {_NA} ORDER BY sequencia",
            runs,
        ):
            eventos[x["execucao_id"]].append(_evento(x))
        for run, lidos in eventos.items():
            # O mesmo recorte do padrão de `listar_eventos`.
            self.execucao.semear(
                "listar_eventos", (self.ws, "investigation_run", run), lidos[:1000]
            )
        self._adiantar_grafo(runs)

    def _adiantar_grafo(self, runs: Sequence[str]) -> None:
        """O grafo das investigações, sem passar do teto de linhas de uma leitura (#152).

        Se a página inteira passa do teto, nada é adiantado: cada investigação é lida, e
        recusada se passar sozinha, como sem o lote.
        """
        teto = sqlite_grafo.LIMITE_DA_LEITURA
        lidos = self._linhas(
            "SELECT investigation_run_id, tipo, valor FROM grafo_no"  # noqa: S608
            f" WHERE workspace_id = ? AND investigation_run_id IN {_NA}"
            f" ORDER BY tipo, valor LIMIT {teto + 1}",
            runs,
        )
        if len(lidos) <= teto:
            nos: dict[str, list[tuple[str, str]]] = {r: [] for r in runs}
            for x in lidos:
                nos[x["investigation_run_id"]].append((x["tipo"], x["valor"]))
            for run in runs:
                self.grafo.semear("listar_nos", (self.ws, run), nos[run])
        lidas = self._linhas(
            f"SELECT {_ARESTA}, investigation_run_id AS de FROM grafo_aresta"  # noqa: S608
            f" WHERE workspace_id = ? AND investigation_run_id IN {_NA} LIMIT {teto + 1}",
            runs,
        )
        if len(lidas) <= teto:
            arestas: dict[str, list[Linha]] = {r: [] for r in runs}
            for x in lidas:
                x["identidades"] = json.loads(x["identidades"])
                arestas[x.pop("de")].append(x)
            for run in runs:
                self.grafo.semear("listar_arestas", (self.ws, run), arestas[run])
