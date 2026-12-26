"""Investigação de candidatos selecionados. Uma instância por conexão, no Workspace da CLI."""

import json
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_base import Linha, todos, um
from raio_x.db.sqlite_disjuntor import DisjuntorSqlite
from raio_x.db.sqlite_leituras import LeiturasSqlite
from raio_x.db.sqlite_orcamento import OrcamentoSqlite, _reserva_vale
from raio_x.db.sqlite_posse import PosseSqlite
from raio_x.empresas import ServicoEmpresas
from raio_x.erros import ReferenciaInexistente
from raio_x.execucao.captura import LeitorComCaptura, limites_do_transporte
from raio_x.execucao.ciclo import Ciclo
from raio_x.execucao.eventos import agora_utc, instante_iso, novo_id
from raio_x.execucao.fila import Fila
from raio_x.execucao.grafo import ServicoGrafo
from raio_x.execucao.investigacao_limites import LimitesDaInvestigacao
from raio_x.execucao.investigacao_modelo import (
    LIMITE_DE_DOMINIOS,
    Aguardando,
    CandidatoDaInvestigacao,
    CandidatoNaoSelecionado,
    ConsultaDaInvestigacao,
    InicioDaInvestigacao,
    Investigacao,
    InvestigacaoJaIniciada,
    MetaDaInvestigacao,
    OrcamentoDaInvestigacao,
    OrcamentoInvalido,
    OrcamentoJaConfirmado,
    PaginaDeInvestigacoes,
    ParadaDaInvestigacao,
    ProspeccaoNaoSelecionada,
    SiteInformado,
    SiteInvalido,
    UsoDaDimensao,
    UsoDoOrcamento,
)
from raio_x.execucao.investigacao_objetivo import OBJETIVO, CnpjConfirmadoNoSite
from raio_x.execucao.modelo import WorkItem
from raio_x.execucao.prospeccao_modelo import (
    CursorInvalidoNaPrevia,
    ProspeccaoInexistente,
)
from raio_x.guardrails_url import avaliar_url
from raio_x.observacoes import ServicoObservacoes
from raio_x.orquestracao import (
    BudgetLedger,
    Calibracao,
    Dimensoes,
    Disjuntor,
    ExecucaoComOrquestrador,
    OrquestradorDuravel,
    PosseDoOrquestradorPerdida,
)
from raio_x.orquestracao.disjuntor import EVENTO_DE_ADIAMENTO, chave_da_fonte
from raio_x.pistas import Node, PolicyGate
from raio_x.site.conector import abrir_transporte
from raio_x.site.manifesto import MANIFESTO
from raio_x.site.transporte import EstadoPorDominio, Limites, Transporte


class _FilaInvestigacao(Fila):
    """Vincula as páginas ao item na transação de conclusão do orquestrador."""

    def __init__(
        self,
        arm: ArmazenamentoSqlite,
        ws: str,
        agora: Callable[[], datetime],
        leitor: LeitorComCaptura,
    ) -> None:
        super().__init__(arm.execucao, ws, relogio=agora)
        self._leitor = leitor

    def gravar_checkpoint(
        self, item: WorkItem, *, checkpoint: Any, resultado_parcial: Any
    ) -> WorkItem:
        atual = super().gravar_checkpoint(
            item, checkpoint=checkpoint, resultado_parcial=resultado_parcial
        )
        self._leitor._iniciar_tentativa(atual)
        return atual

    def concluir(self, item: WorkItem, *, resultado: Any) -> WorkItem:
        ids = self._leitor._retirar_ids(item)
        if ids:
            leitura = {"tentativa": item.tentativas, "snapshot_ids": ids}
            item = super().gravar_checkpoint(
                item,
                checkpoint={**item.checkpoint, "leitura_site": leitura},
                resultado_parcial=item.resultado_parcial,
            )
        return super().concluir(item, resultado=resultado)


def _dns_simulado(_host: str, _porta: int = 443) -> list[str]:
    return ["93.184.216.34"]


class TransporteDeTeste:
    """Até a guarda de páginas, só respostas em memória. O chamador não fornece cliente nem política."""

    def __init__(self, responder: Callable[[httpx.Request], httpx.Response]) -> None:
        self._rede = httpx.MockTransport(responder)
        self._tempo = 0.0
        self._estado = EstadoPorDominio(self._relogio, self._dormir)

    def _relogio(self) -> float:
        return self._tempo

    def _dormir(self, segundos: float) -> None:
        self._tempo += segundos

    def abrir(self, cliente: httpx.Client, limites: Limites) -> Transporte:
        return abrir_transporte(
            limites,
            cliente=cliente,
            resolvedor_dns=_dns_simulado,
            relogio=self._relogio,
            dormir=self._dormir,
            estado=self._estado,
        )

    def cliente(self) -> httpx.Client:
        return httpx.Client(
            transport=self._rede, trust_env=False, timeout=Limites().tempo_por_pagina_s
        )


def _codigo(estado: str, eventos: list[Linha], itens: list[Linha]) -> str | None:
    if estado in {"na_fila", "rodando", "pausando", "cancelando"}:
        return None
    if estado == "cancelada":
        return estado
    if estado == "falhou":
        return "erro"
    ultimo = eventos[-1] if eventos else {}
    if ultimo.get("evento") != "orquestracao_parada":
        return estado
    codigo = str(ultimo["carga"]["codigo"])
    if codigo == "sem_pistas":
        if any(
            i["estado"] == "concluido" and (i["resultado_parcial"] or {}).get("falha")
            for i in itens
        ):
            return "site_nao_respondeu"
        if any(e["evento"] == EVENTO_DE_ADIAMENTO for e in eventos):
            return "fonte_indisponivel"
    return codigo


def _uso(saldo: Linha | None, run: str) -> UsoDoOrcamento | None:
    if saldo is None:
        return None
    gastos = saldo["gastos"].get(run, {})

    def dimensao(nome: str) -> UsoDaDimensao:
        return UsoDaDimensao(
            saldo["limite_" + nome],
            saldo["confirmado_" + nome],
            gastos.get("gasto_" + nome, 0),
            sum(r["estimativa_" + nome] for r in saldo["reservas"]),
        )

    return UsoDoOrcamento(
        dimensao("acoes"), dimensao("bytes"), dimensao("tokens"), saldo["fechado"]
    )


class ServicoInvestigacao:
    def __init__(
        self,
        arm: ArmazenamentoSqlite,
        workspace_id: str,
        *,
        transporte: TransporteDeTeste | None = None,
        ia_com_limite: bool | Callable[[], bool] = False,
        agora: Callable[[], datetime] = agora_utc,
    ) -> None:
        if transporte is not None and type(transporte) is not TransporteDeTeste:
            raise ValueError(
                "A investigação só aceita o transporte protegido de teste."
            )
        self.arm = arm
        self.ws = workspace_id
        self.agora = agora
        self.transporte = transporte
        self.ia_com_limite = ia_com_limite
        self.limites = LimitesDaInvestigacao.ler()
        self.calibracao = Calibracao.ler()
        self.ciclo = Ciclo(
            arm.execucao,
            agora=agora,
            posse_de=lambda ws: PosseSqlite(arm, workspace_id=ws, relogio=agora),
        )
        self.eventos = self.ciclo.eventos
        self.disjuntor = Disjuntor(
            DisjuntorSqlite(arm, workspace_id=workspace_id, relogio=agora),
            self.calibracao.disjuntor,
        )

    def _livro(self, p: str) -> OrcamentoSqlite:
        return OrcamentoSqlite(
            self.arm,
            workspace_id=self.ws,
            orcamento_id="prospeccao:" + p,
            relogio=self.agora,
        )

    def _total(self, p: str) -> int:
        pro = self.arm.prospeccao.obter_prospeccao(self.ws, p)
        if not pro:
            raise ProspeccaoInexistente("Prospecção não encontrada.")
        if not pro["total_selecionados"]:
            raise ProspeccaoNaoSelecionada
        return int(pro["total_selecionados"])

    def _confirmado(self, p: str) -> OrcamentoDaInvestigacao | None:
        linha = self.arm.tx.execute(
            "SELECT limite_acoes,limite_bytes,limite_tokens FROM orcamento WHERE workspace_id=? AND orcamento_id=?",
            (self.ws, "prospeccao:" + p),
        ).fetchone()
        return OrcamentoDaInvestigacao(*linha) if linha else None

    def _sugestao(self, n: int) -> tuple[OrcamentoDaInvestigacao, bool]:
        provedor = self.ia_com_limite
        com_teto = provedor() if callable(provedor) else provedor
        return self.limites.sugestao(n, ia_com_teto_de_saida=com_teto), com_teto

    def consultar(self, prospecting_run_id: str) -> ConsultaDaInvestigacao:
        n = self._total(prospecting_run_id)
        sugestao, com_teto = self._sugestao(n)
        return ConsultaDaInvestigacao(
            n, sugestao, com_teto, self._confirmado(prospecting_run_id)
        )

    def iniciar(
        self,
        prospecting_run_id: str,
        *,
        orcamento: OrcamentoDaInvestigacao,
        sites: Sequence[SiteInformado],
    ) -> InicioDaInvestigacao:
        p = prospecting_run_id
        with self.eventos.transacao():
            candidatos = self._total(p)
            confirmado = self._confirmado(p)
            criada = confirmado is None
            if criada:
                sugestao, _ = self._sugestao(candidatos)
                teto = sugestao.como_dict()
                if any(v > teto[k] for k, v in orcamento.como_dict().items()):
                    raise OrcamentoInvalido
                self._livro(p).abrir({**orcamento.como_dict(), "ms": 1})
            elif confirmado != orcamento:
                raise OrcamentoJaConfirmado
            novos = self._gravar(p, sites)
            if criada:
                self.eventos.registrar(
                    self.ws,
                    p,
                    "investigacao_iniciada",
                    {
                        **orcamento.como_dict(),
                        "sites_gravados": novos,
                        "candidatos": candidatos,
                    },
                    tipo_execucao="prospecting_run",
                )
            return InicioDaInvestigacao(p, orcamento, criada, novos)

    def informar_sites(
        self, prospecting_run_id: str, sites: Sequence[SiteInformado]
    ) -> int:
        with self.eventos.transacao():
            self._total(prospecting_run_id)
            if self._confirmado(prospecting_run_id) is None:
                raise OrcamentoInvalido
            return self._gravar(prospecting_run_id, sites)

    def _gravar(self, p: str, sites: Sequence[SiteInformado]) -> int:
        candidatos = self.arm.prospeccao.obter_por_identidade(
            self.ws, p, [s.identidade for s in sites]
        )
        novos = 0
        for site in sites:
            candidato = candidatos.get(site.identidade)
            if not candidato or not candidato["selecionado"]:
                raise CandidatoNaoSelecionado
            run = candidato["investigation_run_id"]
            anteriores = set(self._dominios(run))
            incluir = [("dominio", d) for d in site.dominios if d not in anteriores]
            if not incluir:
                continue
            linha = self.arm.execucao.obter_execucao(self.ws, run)
            if not linha or linha["estado"] != "na_fila" or linha["iniciada_em"]:
                raise InvestigacaoJaIniciada
            if len(anteriores) + len(incluir) > LIMITE_DE_DOMINIOS:
                raise SiteInvalido
            novos += self.arm.grafo.gravar_nos(
                self.ws, run, incluir, em=instante_iso(self.agora())
            )
        return novos

    def _dominios(self, run: str) -> list[str]:
        destinos = {
            a["para_valor"]
            for a in self.arm.grafo.listar_arestas(self.ws, run)
            if a["para_tipo"] == "dominio"
        }
        return [
            d
            for tipo, d in self.arm.grafo.listar_nos(self.ws, run)
            if tipo == "dominio" and d not in destinos
        ]

    def _saldo(self, p: str) -> Linha | None:
        # estado() limpa reservas expiradas. No monitor aplicar a mesma regra sem a limpeza.
        chave = (self.ws, "prospeccao:" + p)
        tx = self.arm.tx
        saldo = um(
            tx.execute(
                "SELECT * FROM orcamento WHERE workspace_id=? AND orcamento_id=?", chave
            )
        )
        if saldo is None:
            return None
        agora = self.agora()
        saldo["reservas"] = [
            r for r in self._livro(p)._reservas(tx) if _reserva_vale(r, agora)
        ]
        saldo["fechado"] = (
            tx.execute(
                "SELECT 1 FROM orcamento_violacao WHERE workspace_id=? AND orcamento_id=? LIMIT 1",
                chave,
            ).fetchone()
            is not None
        )
        gastos = todos(
            tx.execute(
                "SELECT dono,sum(gasto_acoes) AS gasto_acoes,sum(gasto_bytes) AS gasto_bytes,sum(gasto_tokens) AS gasto_tokens FROM orcamento_gasto WHERE workspace_id=? AND orcamento_id=? GROUP BY dono",
                chave,
            )
        )
        saldo["gastos"] = {g["dono"]: g for g in gastos}
        return saldo

    def _alvo(self, run: str) -> Linha | None:
        return um(
            self.arm.tx.execute(
                "SELECT i.*,c.identidade,c.dados FROM investigation_run i JOIN prospecting_candidate c USING(workspace_id,prospecting_run_id,investigation_run_id) WHERE i.workspace_id=? AND i.investigation_run_id=? AND i.tipo_origem='prospeccao' AND c.selecionado=1",
                (self.ws, run),
            )
        )

    def _monitor(self, linha: Linha, saldo: Linha | None) -> Investigacao:
        run = linha["investigation_run_id"]
        estado = linha["estado"]
        candidato = json.loads(linha["dados"])["candidato"]
        espera = None
        if estado == "na_fila":
            if saldo is None:
                espera = Aguardando.CONFIRMACAO
            elif not self._dominios(run):
                espera = Aguardando.SITE
        eventos = self.arm.execucao.listar_eventos(self.ws, "investigation_run", run)
        codigo = _codigo(
            estado, eventos, self.arm.execucao.listar_work_items(self.ws, run)
        )
        atingida = (
            codigo == "meta_atingida"
            if any(e["evento"] == "execucao_iniciada" for e in eventos)
            else None
        )
        return Investigacao(
            run,
            linha["prospecting_run_id"],
            estado,
            CandidatoDaInvestigacao(
                candidato.get("nome"),
                candidato.get("uf"),
                candidato.get("municipio_nome"),
                linha["identidade"],
            ),
            espera,
            MetaDaInvestigacao(("cnpj",), atingida),
            _uso(saldo, run),
            ParadaDaInvestigacao(codigo) if codigo else None,
            linha["criada_em"],
            linha["iniciada_em"],
            linha["terminada_em"],
        )

    def ler(self, investigation_run_id: str) -> Investigacao | None:
        with self.eventos.transacao():
            linha = self._alvo(investigation_run_id)
            return (
                self._monitor(linha, self._saldo(linha["prospecting_run_id"]))
                if linha
                else None
            )

    def listar(
        self, prospecting_run_id: str, *, depois: str | None, limite: int
    ) -> PaginaDeInvestigacoes:
        p = prospecting_run_id
        with self.eventos.transacao():
            total = self._total(p)
            pos = -1
            if depois:
                cursor = self.arm.tx.execute(
                    "SELECT posicao FROM prospecting_candidate WHERE workspace_id=? AND prospecting_run_id=? AND investigation_run_id=? AND selecionado=1",
                    (self.ws, p, depois),
                ).fetchone()
                if not cursor:
                    raise CursorInvalidoNaPrevia("Cursor inválido.")
                pos = cursor[0]
            if type(limite) is not int or not 1 <= limite <= 1000:
                raise CursorInvalidoNaPrevia("Limite de página inválido.")
            linhas = todos(
                self.arm.tx.execute(
                    "SELECT i.*,c.identidade,c.dados FROM prospecting_candidate c JOIN investigation_run i USING(workspace_id,prospecting_run_id,investigation_run_id) WHERE c.workspace_id=? AND c.prospecting_run_id=? AND c.selecionado=1 AND c.posicao>? ORDER BY c.posicao LIMIT ?",
                    (self.ws, p, pos, limite + 1),
                )
            )
            saldo = self._saldo(p)
            itens = tuple(self._monitor(linha, saldo) for linha in linhas[:limite])
            return PaginaDeInvestigacoes(
                itens,
                itens[-1].investigation_run_id if len(linhas) > limite else None,
                total,
            )

    def _pedido(
        self, run: str, acao: Callable[[str, str], object], repeticoes: set[str]
    ) -> Investigacao:
        with self.eventos.transacao():
            linha = self._alvo(run)
            if not linha:
                raise ReferenciaInexistente("Investigação não encontrada.")
            if linha["estado"] not in repeticoes:
                acao(self.ws, run)
            resultado = self.ler(run)
            if resultado is None:
                raise ReferenciaInexistente("Investigação não encontrada.")
            return resultado

    def pausar(self, investigation_run_id: str) -> Investigacao:
        return self._pedido(
            investigation_run_id, self.ciclo.pedir_pausa, {"pausada", "pausando"}
        )

    def cancelar(self, investigation_run_id: str) -> Investigacao:
        return self._pedido(
            investigation_run_id,
            self.ciclo.pedir_cancelamento,
            {"cancelada", "cancelando"},
        )

    def retomar(self, investigation_run_id: str) -> Investigacao:
        return self._pedido(
            investigation_run_id, self.ciclo.retomar, {"na_fila", "rodando"}
        )

    def _livre(self, dominios: list[str]) -> bool:
        return any(
            not self.disjuntor.bloqueada(chave_da_fonte(MANIFESTO, Node("dominio", d)))
            for d in dominios
        )

    def proxima(self) -> str | None:
        if self.transporte is None:
            return None
        agora = self.agora()
        micros = (agora - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
        linhas = self.arm.tx.execute(
            """
            SELECT i.investigation_run_id FROM investigation_run i
            JOIN orcamento o ON o.workspace_id=i.workspace_id AND o.orcamento_id='prospeccao:'||i.prospecting_run_id
            LEFT JOIN posse_orquestrador p USING(workspace_id,investigation_run_id)
            WHERE i.workspace_id=? AND i.tipo_origem='prospeccao'
              AND i.estado IN ('na_fila','rodando','pausando','cancelando')
              AND (p.expira_us IS NULL OR p.expira_us<=?)
              AND EXISTS (SELECT 1 FROM grafo_no n WHERE n.workspace_id=i.workspace_id
                  AND n.investigation_run_id=i.investigation_run_id AND n.tipo='dominio')
              AND NOT EXISTS (SELECT 1 FROM work_item w WHERE w.workspace_id=i.workspace_id
                  AND w.investigation_run_id=i.investigation_run_id AND w.estado='em_execucao'
                  AND w.lease_expira_em>?)
            ORDER BY i.criada_em,i.rowid""",
            (self.ws, micros, instante_iso(agora)),
        )
        for (run,) in linhas:
            if self._livre(self._dominios(run)):
                return str(run)
        return None

    def executar(self, investigation_run_id: str) -> None:
        run = investigation_run_id
        if self.transporte is None:
            return
        with self.eventos.transacao():
            linha = self._alvo(run)
            if not linha or linha["estado"] not in {
                "na_fila",
                "rodando",
                "pausando",
                "cancelando",
            }:
                return
            p = linha["prospecting_run_id"]
            confirmado = self._confirmado(p)
            dominios = self._dominios(run)
            if not confirmado or not self._livre(dominios):
                return
            if linha["estado"] == "na_fila":
                self.ciclo.iniciar(self.ws, run)
        livro = BudgetLedger(
            Dimensoes(ms=1, **confirmado.como_dict()),
            armazenamento=self._livro(p),
            dono=run,
            compartilhamento=self.calibracao.duravel.compartilhamento,
        )
        cnpj = json.loads(linha["dados"])["candidato"].get("cnpj")
        with self.transporte.cliente() as cliente:
            orq = self._orquestrador(
                run, cliente, livro, CnpjConfirmadoNoSite(dominios, cnpj)
            )
            try:
                orq.executar([Node("dominio", d) for d in dominios])
            except (ExecucaoComOrquestrador, PosseDoOrquestradorPerdida):
                return

    def _orquestrador(
        self,
        run: str,
        cliente: httpx.Client,
        livro: BudgetLedger,
        extrator: CnpjConfirmadoNoSite,
    ) -> OrquestradorDuravel[Any]:
        transporte = self.transporte
        if transporte is None:
            raise ValueError("Transporte não configurado.")
        leitor = LeitorComCaptura(
            leituras=LeiturasSqlite(self.arm),
            eventos=self.eventos,
            workspace_id=self.ws,
            investigation_run_id=run,
            abrir=lambda limites: transporte.abrir(cliente, limites),
            limites=limites_do_transporte(self.limites),
            empresas=ServicoEmpresas(self.arm.empresas, agora=self.agora),
            observacoes=ServicoObservacoes(self.arm.observacoes, agora=self.agora),
            transacao=self.eventos.transacao,
            agora=self.agora,
        )
        return OrquestradorDuravel(
            workspace_id=self.ws,
            investigation_run_id=run,
            consumidor=novo_id(),
            fila=_FilaInvestigacao(self.arm, self.ws, self.agora, leitor),
            grafo=ServicoGrafo(
                workspace_id=self.ws,
                execucao=self.arm.execucao,
                grafo=self.arm.grafo,
                agora=self.agora,
            ),
            eventos=self.eventos,
            ciclo=self.ciclo,
            execucoes=self.arm.execucao,
            calibracao=self.calibracao.duravel,
            posse=PosseSqlite(self.arm, workspace_id=self.ws, relogio=self.agora),
            esperar=lambda: time.sleep(0.05),
            alvo=run,
            adaptadores=[leitor],
            avaliador_de_politica=PolicyGate(
                resolvedor=_dns_simulado, guardrail_url=avaliar_url
            ),
            limite_de_acoes=self.limites.acoes_por_candidato,
            objetivo=OBJETIVO,
            heuristica=self.calibracao.heuristica,
            capacidades=self.calibracao.capacidades,
            orcamento=livro,
            limite_de_passos=self.limites.acoes_por_candidato,
            estimador=leitor,
            medidor=leitor,
            extrator=extrator,
            disjuntor=self.disjuntor,
        )
