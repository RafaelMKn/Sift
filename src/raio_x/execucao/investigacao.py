"""Investigação de candidatos selecionados. Uma instância por conexão, no Workspace da CLI."""

import copy
import json
import logging
import time
from collections.abc import Callable, Sequence
from contextlib import nullcontext, suppress
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpcore
import httpx

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_analise import AnaliseSqlite
from raio_x.db.sqlite_base import Linha, todos, um
from raio_x.db.sqlite_disjuntor import DisjuntorSqlite
from raio_x.db.sqlite_em_lote import ArmazenamentoEmLote
from raio_x.db.sqlite_leituras import LeiturasSqlite
from raio_x.db.sqlite_orcamento import OrcamentoSqlite, _reserva_vale
from raio_x.db.sqlite_posse import PosseSqlite
from raio_x.empresas import ServicoEmpresas
from raio_x.erros import ReferenciaInexistente
from raio_x.execucao.captura import (
    LeitorComCaptura,
    conteudo_para_snapshot,
    limites_do_transporte,
    registrar_leitura,
)
from raio_x.execucao.ciclo import Ciclo
from raio_x.execucao.eventos import agora_utc, instante_iso, novo_id
from raio_x.execucao.exclusao_contato import (
    PrazoDaConferenciaVencido,
    Reconhecedor,
    cnpjs_da_pagina,
    descartar_lidas,
    retomar_descarte,
)
from raio_x.execucao.fila import Fila
from raio_x.execucao.grafo import ServicoGrafo
from raio_x.execucao.investigacao_limites import LimitesDaInvestigacao
from raio_x.execucao.investigacao_modelo import (
    LIMITE_DE_DOMINIOS,
    Aguardando,
    AlvoComContatoApagado,
    CandidatoDaInvestigacao,
    CandidatoNaoSelecionado,
    ConflitoAtualizacao,
    ConsultaDaInvestigacao,
    InicioDaAtualizacao,
    InvestigacaoIndisponivel,
    InvestigacaoInexistente,
    id_da_atualizacao,
    InicioDaInvestigacao,
    Investigacao,
    InvestigacaoJaIniciada,
    MetaDaInvestigacao,
    OrcamentoDaInvestigacao,
    OrcamentoInvalido,
    OrcamentoJaConfirmado,
    PaginaDeInvestigacoes,
    ParadaDaInvestigacao,
    PortaDaAnalise,
    ProspeccaoNaoSelecionada,
    ReanaliseDaProspeccao,
    ResumoDaMeta,
    SiteInformado,
    SiteInvalido,
    UsoDaDimensao,
    UsoDoOrcamento,
)
from raio_x.execucao.investigacao_objetivo import OBJETIVO, CnpjConfirmadoNoSite
from raio_x.execucao.modelo import ESTADOS_TERMINAIS, WorkItem
from raio_x.execucao.prospeccao_modelo import (
    CursorInvalidoNaPrevia,
    ProspeccaoInexistente,
)
from raio_x.guardrails_url import avaliar_url
from raio_x.observabilidade import NOME_LOGGER
from raio_x.observacoes import ServicoObservacoes
from raio_x.orquestracao import (
    BudgetLedger,
    Calibracao,
    Dimensoes,
    Disjuntor,
    ExecucaoComOrquestrador,
    OrquestradorDuravel,
    PartidaRecusada,
    PosseDoOrquestradorPerdida,
)
from raio_x.orquestracao.disjuntor import EVENTO_DE_ADIAMENTO, chave_da_fonte
from raio_x.pistas import Node, PolicyGate
from raio_x.site.reuso import Modo
from raio_x.site.conector import LeituraDoSite, ResolvedorNoPrazo, abrir_transporte
from raio_x.site.extracao import Campo
from raio_x.site.manifesto import FONTE_SITES, MANIFESTO
from raio_x.site.rede import Resolvedor, resolver_sistema
from raio_x.site.transporte import EstadoPorDominio, Limites, Transporte

_LOG = logging.getLogger(f"{NOME_LOGGER}.execucao")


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


class _Vistos:
    """Os sites que o transporte de uma leitura pediu, redirecionamentos inclusive (#477)."""

    def __init__(self) -> None:
        self._hosts: set[str] = set()

    def avaliar(self, url: str) -> dict[str, Any]:
        """O guardrail de URL, anotando o site pedido."""
        with suppress(ValueError):
            if host := urlsplit(url).hostname:
                self._hosts.add(host)
        return avaliar_url(url)

    def retirar(self) -> set[str]:
        hosts, self._hosts = self._hosts, set()
        return hosts


def _dns_simulado(_host: str, _porta: int = 443) -> list[str]:
    return ["93.184.216.34"]


# Por quanto tempo um robots.txt lido e um domínio encerrado valem no servidor (RFC 9309).
_VALIDADE_DO_ESTADO_S = 24 * 60 * 60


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

    def abrir(
        self,
        cliente: httpx.Client | None,
        limites: Limites,
        *,
        guardrail_url: Callable[[str], dict[str, Any]] = avaliar_url,
    ) -> Transporte:
        return abrir_transporte(
            limites,
            cliente=cliente,
            resolvedor_dns=_dns_simulado,
            relogio=self._relogio,
            dormir=self._dormir,
            estado=self._estado,
            guardrail_url=guardrail_url,
        )

    def cliente(self) -> httpx.Client:
        return httpx.Client(
            transport=self._rede, trust_env=False, timeout=Limites().tempo_por_pagina_s
        )

    def resolvedor_do_gate(self) -> Callable[[str], list[str]]:
        return _dns_simulado


class TransporteReal:
    """A rede pública pelo transporte protegido do site (#447).

    Não recebe cliente nem política: o `Transporte` cria o próprio cliente, que só conecta a
    endereço público. `rede` e `resolvedor_dns` trocam o socket e o DNS, para os testes.
    """

    def __init__(
        self,
        *,
        rede: httpcore.NetworkBackend | None = None,
        resolvedor_dns: Resolvedor = resolver_sistema,
    ) -> None:
        self._rede = rede
        self._dns = resolvedor_dns
        self._renovar_estado()

    def _renovar_estado(self) -> None:
        self._desde = time.monotonic()
        self._estado = EstadoPorDominio(time.monotonic, time.sleep)

    def abrir(
        self,
        _cliente: httpx.Client | None,
        limites: Limites,
        *,
        guardrail_url: Callable[[str], dict[str, Any]] = avaliar_url,
    ) -> Transporte:
        if time.monotonic() - self._desde >= _VALIDADE_DO_ESTADO_S:
            self._renovar_estado()
        return abrir_transporte(
            limites,
            resolvedor_dns=self._dns,
            rede=self._rede,
            estado=self._estado,
            guardrail_url=guardrail_url,
        )

    def cliente(self) -> nullcontext[None]:
        return nullcontext()

    def resolvedor_do_gate(self) -> Callable[[str], list[str]]:
        return ResolvedorNoPrazo(lambda: Limites().tempo_por_pagina_s, self._dns)


# Só estes dois: o de teste (em memória) e o real protegido.
TRANSPORTES_PERMITIDOS: tuple[type, ...] = (TransporteDeTeste, TransporteReal)


def _codigo(estado: str, eventos: list[Linha], itens: list[Linha]) -> str | None:
    if estado in {"na_fila", "rodando", "pausando", "cancelando"}:
        return None
    if any(
        e["evento"] == "leitura_do_site" and e["carga"]["codigo"] == "contato_apagado"
        for e in eventos
    ):
        return "contato_apagado"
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


def paginas_reaproveitadas(
    arm: ArmazenamentoSqlite, ws: str, db: AnaliseSqlite, investigacao: str
) -> list[str]:
    """As páginas que a investigação reaproveitou de outra, que o item dela não vincula.

    A consulta é a mesma do reuso, e só vale a leitura da mesma data que o evento gravou:
    uma captura mais nova ou mais velha não é a que esta investigação usou.
    """
    usadas = {
        datetime.fromisoformat(e["carga"]["capturado_em"])
        for e in arm.execucao.listar_eventos(ws, "investigation_run", investigacao)
        if e["evento"] == "leitura_do_site" and e["carga"]["codigo"] == "reaproveitada"
    }
    ids: list[str] = []
    if not usadas:
        return ids
    for dominio in db.dominios_sem_vinculo(investigacao):
        linhas = LeiturasSqlite(arm).ultima(
            ws, dominio, fonte=FONTE_SITES, politica=MANIFESTO.politica
        )
        datas = [datetime.fromisoformat(x["capturado_em"]) for x in linhas]
        if datas and min(datas) in usadas:
            ids.extend(str(x["snapshot_id"]) for x in linhas)
    return ids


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
        transporte: TransporteDeTeste | TransporteReal | None = None,
        ia_com_limite: bool | Callable[[], bool] = False,
        agora: Callable[[], datetime] = agora_utc,
        analise: PortaDaAnalise | None = None,
    ) -> None:
        if transporte is not None and type(transporte) not in TRANSPORTES_PERMITIDOS:
            raise ValueError("A investigação só aceita um transporte protegido.")
        self.arm = arm
        self.ws = workspace_id
        self.agora = agora
        self.transporte = transporte
        self.ia_com_limite = ia_com_limite
        self.analise = analise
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

    def _livro(self, chave: str) -> OrcamentoSqlite:
        return OrcamentoSqlite(
            self.arm,
            workspace_id=self.ws,
            orcamento_id=chave,
            relogio=self.agora,
        )

    def _total(self, p: str) -> int:
        pro = self.arm.prospeccao.obter_prospeccao(self.ws, p)
        if not pro:
            raise ProspeccaoInexistente("Prospecção não encontrada.")
        if not pro["total_selecionados"]:
            raise ProspeccaoNaoSelecionada
        return int(pro["total_selecionados"])

    def _resumo_da_meta(self, p: str) -> ResumoDaMeta | None:
        pro = self.arm.prospeccao.obter_prospeccao(self.ws, p)
        meta = None if not pro else pro["plano"].get("meta")
        if self.analise is None or type(meta) is not int:
            return None
        return ResumoDaMeta(meta, *self.analise.acionaveis(p))

    def _meta_atingida(self, p: str) -> bool:
        resumo = self._resumo_da_meta(p)
        return resumo is not None and resumo.atingida

    def _confirmado(self, chave: str) -> OrcamentoDaInvestigacao | None:
        linha = self.arm.tx.execute(
            "SELECT limite_acoes,limite_bytes,limite_tokens FROM orcamento WHERE workspace_id=? AND orcamento_id=?",
            (self.ws, chave),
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
            n,
            sugestao,
            com_teto,
            self._confirmado("prospeccao:" + prospecting_run_id),
            self.transporte is not None,
        )

    def a_ler(self) -> int:
        """Investigações confirmadas, com site, que o consumidor vai ler."""
        with self.eventos.transacao():
            linhas = self.arm.tx.execute(
                "SELECT investigation_run_id FROM investigation_run WHERE workspace_id=?"
                " AND tipo_origem='prospeccao' AND estado IN ('na_fila','rodando')",
                (self.ws,),
            ).fetchall()
            return sum(
                bool(
                    (alvo := self._alvo(run))
                    and self._confirmado(alvo["livro"])
                    and self._dominios(run)
                )
                for (run,) in linhas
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
            chave = "prospeccao:" + p
            confirmado = self._confirmado(chave)
            criada = confirmado is None
            if criada:
                self._abrir(chave, candidatos, orcamento)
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

    def _abrir(
        self, chave: str, candidatos: int, orcamento: OrcamentoDaInvestigacao
    ) -> None:
        sugestao, _ = self._sugestao(candidatos)
        teto = sugestao.como_dict()
        if any(v > teto[k] for k, v in orcamento.como_dict().items()):
            raise OrcamentoInvalido
        self._livro(chave).abrir({**orcamento.como_dict(), "ms": 1})

    def reanalisar(
        self, prospecting_run_id: str, *, tokens: int
    ) -> ReanaliseDaProspeccao:
        p = prospecting_run_id
        if not self.arm.prospeccao.obter_prospeccao(self.ws, p):
            raise ProspeccaoInexistente("Prospecção não encontrada.")
        if self.analise is None:
            raise InvestigacaoIndisponivel
        return self.analise.reanalisar(p, tokens=tokens)

    def atualizar(
        self,
        prospecting_run_id: str,
        investigation_run_id: str,
        *,
        orcamento: OrcamentoDaInvestigacao,
    ) -> InicioDaAtualizacao:
        p, original = prospecting_run_id, investigation_run_id
        with self.eventos.transacao():
            origem = self._original(original)
            if not origem or origem["prospecting_run_id"] != p:
                raise InvestigacaoInexistente
            sementes = self._sementes(origem)
            if not sementes:
                raise ConflitoAtualizacao
            if self._sem_leitura([original]):
                raise AlvoComContatoApagado
            # A trava de escrita serializa também a escolha do primeiro número livre.
            n = 1
            while True:
                run = id_da_atualizacao(self.ws, original, n)
                linha = self.arm.execucao.obter_execucao(self.ws, run)
                if linha is None:
                    break
                alvo = self._atualizacao(linha)
                if not alvo or alvo["original"] != original:
                    raise ConflitoAtualizacao
                if linha["estado"] not in ESTADOS_TERMINAIS:
                    if self._confirmado(alvo["livro"]) != orcamento:
                        raise ConflitoAtualizacao
                    return InicioDaAtualizacao(p, run, orcamento, False)
                n += 1
            chave = "atualizacao:" + run
            if self.arm.tx.execute(
                "SELECT 1 FROM orcamento WHERE workspace_id=? AND orcamento_id=?",
                (self.ws, chave),
            ).fetchone():
                raise ConflitoAtualizacao
            self._abrir(chave, 1, orcamento)
            em = instante_iso(self.agora())
            self.arm.execucao.inserir_execucao(self.ws, run, "prospeccao", p, em)
            self.eventos.registrar_criacao(
                self.ws, run, {"atualizacao": {"posicao": origem["posicao"], "n": n}}
            )
            self.arm.grafo.gravar_nos(
                self.ws, run, [("dominio", d) for d in sementes], em=em
            )
            return InicioDaAtualizacao(p, run, orcamento, True)

    def informar_sites(
        self, prospecting_run_id: str, sites: Sequence[SiteInformado]
    ) -> int:
        with self.eventos.transacao():
            self._total(prospecting_run_id)
            if self._confirmado("prospeccao:" + prospecting_run_id) is None:
                raise OrcamentoInvalido
            return self._gravar(prospecting_run_id, sites)

    def _gravar(self, p: str, sites: Sequence[SiteInformado]) -> int:
        candidatos = self.arm.prospeccao.obter_por_identidade(
            self.ws, p, [s.identidade for s in sites]
        )
        novos = 0
        a_ler = []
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
            a_ler.append(run)
        # A recusa desfaz a transação de quem chamou: nenhum site do pedido fica gravado.
        if self._sem_leitura(a_ler):
            raise AlvoComContatoApagado
        return novos

    def _reconhecedor(self) -> Reconhecedor:
        return Reconhecedor(
            self.arm,
            self.ws,
            lambda run: (self._alvo(run) or {}).get("identidade"),
            self._dominios,
        )

    def _ligados(self, reconhecedor: Reconhecedor, run: str) -> set[tuple[str, str]]:
        """Os alvos com exclusão em vigor a que os dados e os sites do run já o ligam."""
        linha = self._alvo(run) if reconhecedor.apagados else None
        if not linha:
            return set()
        return reconhecedor.candidato(linha).alvos(self._dominios(run))

    def _sem_leitura(self, runs: Sequence[str]) -> bool:
        """Algum destes runs é de um alvo com exclusão de contato em vigor (#477)."""
        if not runs:
            return False
        reconhecedor = self._reconhecedor()
        return any(self._ligados(reconhecedor, run) for run in runs)

    def _anotar_recusa(self, run: str) -> None:
        """O motivo e o pedido de cancelamento, gravados junto com a anotação das páginas."""
        linha = self.arm.execucao.obter_execucao(self.ws, run)
        if not linha or linha["estado"] in ESTADOS_TERMINAIS:
            return
        registrar_leitura(self.eventos, self.ws, run, "contato_apagado")
        if linha["estado"] != "cancelando":
            self.ciclo.pedir_cancelamento(self.ws, run)

    def _descartar_e_cancelar(
        self, run: str, alvos: set[tuple[str, str]], reaproveitadas: Sequence[str]
    ) -> None:
        descartar_lidas(
            self.arm,
            self.ws,
            alvos,
            run,
            agora=self.agora,
            reaproveitadas=reaproveitadas,
            anotar=lambda: self._anotar_recusa(run),
        )

    def _recusar_leitura(
        self,
        run: str,
        vistos: set[str],
        dominio: str,
        leitura: LeituraDoSite | None,
        reaproveitada: bool,
    ) -> bool:
        """Se a leitura em curso se liga a um alvo com exclusão em vigor (#477, item 7).

        Ligando, descarta as páginas da investigação e pede o cancelamento dela.
        """
        reconhecedor = self._reconhecedor()
        linha = self._alvo(run) if reconhecedor.apagados else None
        if not linha:
            return False
        ligacao = reconhecedor.candidato(linha)
        # Na página, só se procuram os CNPJs das empresas que ainda podem se ligar (#562).
        das_excluidas = {cnpj for cnpj, _ in ligacao.outros.values() if cnpj}
        raizes = {cnpj[:8] for cnpj in das_excluidas}
        cnpjs: set[str] = set()
        for p in leitura.paginas if leitura else ():
            if p.dados:  # só a página que seria guardada, inteira
                cnpjs.update(c.valor for c in p.dados.cnpjs if isinstance(c, Campo))
                conteudo = conteudo_para_snapshot(p.pagina).decode()
                try:
                    cnpjs |= cnpjs_da_pagina(conteudo, raizes)
                except PrazoDaConferenciaVencido:
                    cnpjs |= das_excluidas  # página não conferida conta como dúvida
                    break
        # Uma página só segue redirecionamento dentro do próprio domínio; os de fora estão em `vistos`.
        alvos = ligacao.alvos({dominio, *vistos}, cnpjs)
        if not alvos:
            return False
        analises = AnaliseSqlite(self.arm, self.ws)
        usadas = paginas_reaproveitadas(self.arm, self.ws, analises, run)
        if reaproveitada:
            usadas += [
                str(x["snapshot_id"])
                for x in LeiturasSqlite(self.arm).ultima(
                    self.ws, dominio, fonte=FONTE_SITES, politica=MANIFESTO.politica
                )
            ]
        self._descartar_e_cancelar(run, alvos, usadas)
        return True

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

    def _saldo(self, livro: str) -> Linha | None:
        # estado() limpa reservas expiradas. No monitor aplicar a mesma regra sem a limpeza.
        chave = (self.ws, livro)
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
            r for r in self._livro(livro)._reservas(tx) if _reserva_vale(r, agora)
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

    def _original(self, run: str) -> Linha | None:
        return um(
            self.arm.tx.execute(
                """SELECT i.*, c.identidade, c.dados, c.posicao,
                      'prospeccao:' || i.prospecting_run_id AS livro
               FROM investigation_run i JOIN prospecting_candidate c
                 USING(workspace_id,prospecting_run_id,investigation_run_id)
               WHERE i.workspace_id=? AND i.investigation_run_id=?
                 AND i.tipo_origem='prospeccao' AND c.grupo='candidato' AND c.selecionado=1""",
                (self.ws, run),
            )
        )

    def _sementes(self, origem: Linha) -> list[str]:
        if origem["estado"] not in ESTADOS_TERMINAIS:
            return []
        dominios = self._dominios(origem["investigation_run_id"])
        try:
            site = SiteInformado(origem["identidade"], tuple(dominios))
        except SiteInvalido:
            return []
        return dominios if tuple(dominios) == site.dominios else []

    def _vinculo(self, run: str) -> tuple[int, int] | None:
        eventos = self.arm.execucao.listar_eventos(
            self.ws, "investigation_run", run, limite=1
        )
        if (
            not eventos
            or eventos[0]["sequencia"] != 1
            or eventos[0]["evento"] != "execucao_criada"
        ):
            return None
        carga = eventos[0]["carga"]
        dados = carga.get("atualizacao")
        if (
            carga.get("estado_novo") != "na_fila"
            or not isinstance(dados, dict)
            or dados.keys() != {"posicao", "n"}
        ):
            return None
        posicao, n = dados["posicao"], dados["n"]
        if (
            type(posicao) is not int
            or not 0 <= posicao < 2**63
            or type(n) is not int
            or n < 1
        ):
            return None
        return posicao, n

    def _atualizacao(self, linha: Linha) -> Linha | None:
        """Reconstitui a seleção pela chave imutável da prévia, inclusive após reinício."""
        run = linha["investigation_run_id"]
        vinculo = self._vinculo(run)
        if not vinculo or linha["tipo_origem"] != "prospeccao":
            return None
        posicao, n = vinculo
        candidato = self.arm.tx.execute(
            """SELECT investigation_run_id FROM prospecting_candidate
               WHERE workspace_id=? AND prospecting_run_id=? AND grupo='candidato'
                 AND posicao=? AND selecionado=1""",
            (self.ws, linha["prospecting_run_id"], posicao),
        ).fetchone()
        if not candidato or id_da_atualizacao(self.ws, candidato[0], n) != run:
            return None
        origem = self._original(candidato[0])
        livro = "atualizacao:" + run
        try:
            confirmado = self._confirmado(livro)
        except OrcamentoInvalido:
            return None
        if not origem or confirmado is None:
            return None
        sementes = self._sementes(origem)
        if not sementes or self._dominios(run) != sementes:
            return None
        return dict(
            linha,
            original=candidato[0],
            livro=livro,
            identidade=origem["identidade"],
            dados=origem["dados"],
        )

    def atualizacao_vinculada(self, investigation_run_id: str) -> Linha | None:
        """A atualização com o candidato, pela mesma conferência do detalhe e dos controles."""
        linha = self.arm.execucao.obter_execucao(self.ws, investigation_run_id)
        return self._atualizacao(linha) if linha else None

    def _alvo(self, run: str) -> Linha | None:
        if not run.startswith("atu-"):
            return self._original(run)
        linha = self.arm.execucao.obter_execucao(self.ws, run)
        return self._atualizacao(linha) if linha else None

    def _monitor(
        self, linha: Linha, saldo: Linha | None, *, meta_atingida: bool
    ) -> Investigacao:
        run = linha["investigation_run_id"]
        estado = linha["estado"]
        candidato = json.loads(linha["dados"])["candidato"]
        espera = None
        segurada = False
        if estado == "na_fila":
            if saldo is None:
                espera = Aguardando.CONFIRMACAO
            else:
                segurada = meta_atingida and "original" not in linha
            if saldo is not None and not self._dominios(run):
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
            None if self.analise is None else self.analise.ler(run),
            None if self.analise is None else self.analise.qualificacao_de(run),
            segurada,
        )

    def ler(self, investigation_run_id: str) -> Investigacao | None:
        with self.arm.execucao.leitura():
            linha = self._alvo(investigation_run_id)
            if not linha:
                return None
            return self._monitor(
                linha,
                self._saldo(linha["livro"]),
                meta_atingida=self._meta_atingida(linha["prospecting_run_id"]),
            )

    def _em_lote(self, runs: Sequence[str]) -> "ServicoInvestigacao":
        """Este serviço, com o que o monitor consulta destas investigações já na memória."""
        servico = copy.copy(self)
        if self.analise is not None:
            servico.analise = self.analise.em_lote(runs)
        arm: Any = ArmazenamentoEmLote(self.arm, self.ws)
        arm.adiantar_monitor(runs, [])
        servico.arm = arm
        return servico

    def listar(
        self, prospecting_run_id: str, *, depois: str | None, limite: int
    ) -> PaginaDeInvestigacoes:
        p = prospecting_run_id
        # Uma foto só, sem segurar quem grava; a consulta não cresce com a página (#471).
        with self.arm.execucao.leitura():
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
            saldo = self._saldo("prospeccao:" + p)
            lote = self._em_lote(
                [linha["investigation_run_id"] for linha in linhas[:limite]]
            )
            # A meta e os itens saem do mesmo lote: cada alvo é conferido uma vez (#471).
            resumo = lote._resumo_da_meta(p)
            atingida = resumo is not None and resumo.atingida
            itens = tuple(
                lote._monitor(linha, saldo, meta_atingida=atingida)
                for linha in linhas[:limite]
            )
            return PaginaDeInvestigacoes(
                itens,
                itens[-1].investigation_run_id if len(linhas) > limite else None,
                total,
                resumo,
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
        self._retomar_descarte()
        if self.transporte is None:
            return None
        agora = self.agora()
        micros = (agora - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
        # A leitura termina antes do laço: `_livre` grava nesta conexão, e com o cursor aberto
        # uma escrita de outra conexão vira `BancoOcupado` sem esperar o `busy_timeout` (#416).
        linhas = self.arm.tx.execute(
            """
            SELECT i.investigation_run_id FROM investigation_run i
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
        ).fetchall()
        atingidas: dict[str, bool] = {}
        for (run,) in linhas:
            alvo = self._alvo(run)
            if alvo and self._espera_pela_meta(alvo, atingidas):
                continue
            if (
                alvo
                and self._confirmado(alvo["livro"])
                and self._livre(self._dominios(run))
            ):
                return str(run)
        return None if self.analise is None else self.analise.pendente()

    def _espera_pela_meta(self, linha: Linha, lidas: dict[str, bool]) -> bool:
        """Com a meta alcançada, a que ainda não começou fica na fila.

        A atualização é pedido explícito da pessoa e roda mesmo assim.
        """
        if linha["estado"] != "na_fila" or "original" in linha:
            return False
        p = linha["prospecting_run_id"]
        if p not in lidas:
            lidas[p] = self._meta_atingida(p)
        return lidas[p]

    def _retomar_descarte(self) -> None:
        """A falha fica no log, sem a mensagem, e não segura a fila: a volta seguinte tenta."""
        try:
            retomar_descarte(self.arm, self.ws, agora=self.agora)
        except Exception as erro:  # noqa: BLE001 — a mensagem pode repetir o contato.
            _LOG.warning(
                "descarte_por_exclusao_pendente",
                extra={"tipo_erro": type(erro).__name__},
            )

    def _cancelar_sem_ler(self, run: str, alvos: set[tuple[str, str]]) -> None:
        """Cancela sem ler o site e descarta o que a investigação já tinha guardado (#477)."""
        analises = AnaliseSqlite(self.arm, self.ws)
        usadas = paginas_reaproveitadas(self.arm, self.ws, analises, run)
        self._descartar_e_cancelar(run, alvos, usadas)
        self.ciclo.fechar_pedido(self.ws, run)

    def executar(self, investigation_run_id: str) -> None:
        run = investigation_run_id
        self._retomar_descarte()
        if self.transporte is None:
            return
        if self.analise is not None:
            origem = self._alvo(run)
            if not origem or origem["estado"] == "concluida":
                self.analise.executar(run)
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
            if self._espera_pela_meta(linha, {}):
                return
            chave = linha["livro"]
            confirmado = self._confirmado(chave)
            dominios = self._dominios(run)
            if not confirmado or not self._livre(dominios):
                return
            ligados = self._ligados(self._reconhecedor(), run)
            if not ligados and linha["estado"] == "na_fila":
                self.ciclo.iniciar(self.ws, run)
        # Enfileirada antes de o contato ser apagado: o descarte pede transação própria.
        if ligados:
            self._cancelar_sem_ler(run, ligados)
            return
        livro = BudgetLedger(
            Dimensoes(ms=1, **confirmado.como_dict()),
            armazenamento=self._livro(chave),
            dono=run,
            compartilhamento=self.calibracao.duravel.compartilhamento,
        )
        cnpj = json.loads(linha["dados"])["candidato"].get("cnpj")
        with self.transporte.cliente() as cliente:
            orq = self._orquestrador(
                run,
                cliente,
                livro,
                CnpjConfirmadoNoSite(dominios, cnpj),
                modo="atualizar" if "original" in linha else "normal",
            )
            try:
                orq.executar([Node("dominio", d) for d in dominios])
            except (
                ExecucaoComOrquestrador,
                PosseDoOrquestradorPerdida,
                PartidaRecusada,
            ):
                return

    def _orquestrador(
        self,
        run: str,
        cliente: httpx.Client | None,
        livro: BudgetLedger,
        extrator: CnpjConfirmadoNoSite,
        *,
        modo: Modo,
    ) -> OrquestradorDuravel[Any]:
        transporte = self.transporte
        if transporte is None:
            raise ValueError("Transporte não configurado.")
        vistos = _Vistos()
        leitor = LeitorComCaptura(
            modo=modo,
            leituras=LeiturasSqlite(self.arm),
            eventos=self.eventos,
            workspace_id=self.ws,
            investigation_run_id=run,
            abrir=lambda limites: transporte.abrir(
                cliente, limites, guardrail_url=vistos.avaliar
            ),
            recusar=lambda dominio, leitura, reaproveitada: self._recusar_leitura(
                run, vistos.retirar(), dominio, leitura, reaproveitada
            ),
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
                resolvedor=transporte.resolvedor_do_gate(), guardrail_url=avaliar_url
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
