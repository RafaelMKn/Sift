"""A análise durável de uma investigação concluída (#414).

A análise é uma execução própria: seis passos viram WorkItems, o próximo nasce na transação que
conclui o anterior, e os tokens saem do orçamento da prospecção. Antes de chamar a IA, o valor
reservado fica no checkpoint do item; quem retoma cobra esse valor antes de tentar de novo.
"""

import hashlib
import copy
import json
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from itertools import takewhile
from typing import Any

from raio_x import claims_site, proposicao_ia
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_analise import AnaliseSqlite
from raio_x.db.sqlite_base import traduzir_erro
from raio_x.db.sqlite_em_lote import ArmazenamentoEmLote
from raio_x.db.sqlite_orcamento import OrcamentoSqlite
from raio_x.db.sqlite_posse import PosseSqlite
from raio_x.discovery import (
    Candidato,
    Origem as OrigemDoCandidato,
    ResolvedorDeEmpresas,
)
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import BancoOcupado
from raio_x.evidencias import (
    ServicoEvidencias,
    SituacaoDoClaim,
    SituacaoDoSite,
)
from raio_x.evidencias.servico import FONTES_SITE
from raio_x.execucao import alvo, analise_passos, cadastro, reanalise
from raio_x.execucao.analise_modelo import (
    Analise,
    CodigoDaAnalise,
    CodigoDoSite,
    FitAvaliado,
    Passo,
    RegistroDoFit,
    ResultadoDaOferta,
    ResultadoDoPasso,
    id_da_analise,
)
from raio_x.execucao.ciclo import Ciclo
from raio_x.execucao.eventos import agora_utc, instante_iso, novo_id
from raio_x.execucao.exclusao_contato import descartar_lidas
from raio_x.execucao.fila import Fila
from raio_x.execucao.investigacao import ServicoInvestigacao, paginas_reaproveitadas
from raio_x.execucao.investigacao_modelo import (
    ExecucaoDaReanalise,
    ReanaliseDaProspeccao,
)
from raio_x.execucao.modelo import WorkItem
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.frescor import PoliticaFrescor
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades import (
    EntradaDaAnalise,
    EstadoDaOportunidade,
    FitDaOferta,
    MotivoDoEstado,
    OfertaAnalisada,
    ResultadoDoCriterio,
)
from raio_x.oportunidades.entrada import RegistroDoFit as RegistroGravado
from raio_x.oportunidades.servico import (
    CODIGOS_COM_RESPOSTA,
    SEM_IA,
    CodigoDaGravacao,
    GravacaoRecusada,
    RegistroDaProposicao,
    ServicoOportunidades,
)
from raio_x.pistas import fonte_restrita_por_politica
from raio_x.portfolio import oferta_da_versao_1
from raio_x.proposicao_ia import CodigoDaProposicao, ResultadoDaProposicao
from raio_x.rubricas import TipoDeNegocio, rubrica_padrao

__all__ = ["ServicoAnalise", "fonte_restrita_por_politica"]

_LEASE_S = 420
_ABERTAS = frozenset({"na_fila", "rodando", "pausando", "cancelando"})
_LIMITE_TENTATIVAS = 2
_VALIDADE_DA_RESERVA_S = 3600
# A análise não disputa a vez: falta de saldo é o único motivo para não chamar.
_SEM_RODIZIO = 10**9
_EM_VOO = "em_voo"

_RECURSOS = {
    Passo.PREPARAR: "investigacao",
    Passo.CADASTRO: "catalogo",
    Passo.CLAIMS: "snapshot",
    Passo.COBERTURA: "alvo",
    Passo.FIT: "alvo",
    Passo.OPORTUNIDADE: "oferta",
    Passo.QUALIFICAR: "oferta",
    Passo.ORDENAR: "oferta",
}
_DA_QUALIFICACAO = (Passo.QUALIFICAR, Passo.ORDENAR)
# A execução que só requalifica uma prospecção (#327).
_REQUALIFICACAO = "req-"
# A que falhou por banco ocupado volta (#499): 3 tentativas no total, com espera entre elas.
_ESPERAS_DA_REQUALIFICACAO = (timedelta(seconds=30), timedelta(minutes=2))
# O que fica gravado é um código de `MOTIVOS_DE_FALHA`, nunca o texto da exceção.
_FALHA_PASSAGEIRA = "tempo_esgotado"
_FALHA_PERMANENTE = "erro_interno"
_EVENTO_DE_FALHA = "requalificacao_falhou"
_DECISIVOS = (Passo.PREPARAR, Passo.OPORTUNIDADE)
# Falhas que um novo pedido de reanálise tenta de novo, sem a oferta mudar.
_PASSAGEIRAS = frozenset(
    {
        str(CodigoDaAnalise.SEM_SALDO),
        str(CodigoDaAnalise.CRITERIOS_DEMAIS),
        str(CodigoDaProposicao.FALHA_DO_PROVEDOR),
    }
)
_SEM_PROVEDOR = frozenset(
    {str(CodigoDaAnalise.SEM_IA), str(CodigoDaProposicao.PROVEDOR_SEM_TETO)}
)

LerCadastroAberto = Callable[[], AbstractContextManager[cadastro.LerCadastro]]


def _sem_cadastro() -> AbstractContextManager[cadastro.LerCadastro]:
    return nullcontext(lambda _cnpj: None)


class _EvidenciasPorPolitica:
    """O Claim relido pelo serviço de oportunidades vale pelo prazo da política de cada campo.

    `registrar_analise` confere os Claims com um prazo só. A análise os lê pela política, que tem um
    prazo por campo; sem isto, a conferência compararia duas leituras diferentes do mesmo Claim.
    """

    def __init__(self, servico: ServicoEvidencias, politica: PoliticaFrescor) -> None:
        self._servico = servico
        self._politica = politica

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._servico, nome)

    def situacao(
        self, workspace_id: str, claim_id: str, *, prazo: timedelta
    ) -> SituacaoDoClaim:
        return _simples(
            self._servico.situacao_por_politica(
                workspace_id, claim_id, politica=self._politica
            )
        )


def _simples(s: SituacaoDoClaim) -> SituacaoDoClaim:
    return SituacaoDoClaim(s.claim, s.estado, s.valor_vigente, s.evidencias)


def _simples_na(entrada: EntradaDaAnalise) -> EntradaDaAnalise:
    return replace(entrada, claims=tuple(_simples(s) for s in entrada.claims))


# ------------------------------------------------------------------ resultado dos itens (JSON)
def _oferta_de(dados: dict[str, Any]) -> OfertaAnalisada:
    """A oferta do plano gravado; a do plano antigo lê o par pela regra do portfólio."""
    if "criterios" not in dados:
        dados = oferta_da_versao_1(dados)
    return OfertaAnalisada(**{**dados, "criterios": tuple(dados["criterios"])})


def _plano_de(dados: dict[str, Any]) -> analise_passos.Plano:
    r = dados["resolucao"]
    tipo = dados["tipo_negocio"]
    return analise_passos.Plano(
        alvo.AlvoResolvido(
            alvo.SituacaoDoAlvo(r["situacao"]),
            alvo.IdentidadeDoAlvo(r["identidade"]),
            None if r["alvo"] is None else Alvo(*r["alvo"]),
            r["company_id"],
            None if r["origem"] is None else alvo.OrigemDaIdentidade(r["origem"]),
            None if r["motivo"] is None else alvo.MotivoDaIdentidade(r["motivo"]),
            r["cnpj"],
        ),
        tuple(dados["snapshot_ids"]),
        tuple(_oferta_de(o) for o in dados["ofertas"]),
        None if tipo is None else TipoDeNegocio(tipo),
        tuple(dados["reaproveitados"]),
    )


def _serializar(conteudo: analise_passos.Conteudo) -> Any:
    match conteudo:
        case analise_passos.Plano():
            r = conteudo.resolucao
            return {
                "resolucao": {
                    "situacao": r.situacao,
                    "identidade": r.identidade,
                    "alvo": None if r.alvo is None else [r.alvo.tipo, r.alvo.id],
                    "company_id": r.company_id,
                    "origem": r.origem,
                    "motivo": r.motivo,
                    "cnpj": r.cnpj,
                },
                "snapshot_ids": list(conteudo.snapshot_ids),
                "ofertas": [asdict(o) for o in conteudo.ofertas],
                "tipo_negocio": conteudo.tipo_negocio,
                "reaproveitados": list(conteudo.reaproveitados),
            }
        case cadastro.ResultadoDoCadastro():
            return {
                "situacao": conteudo.situacao,
                "claims": [
                    [c.campo, c.claim_id, c.evidence_id] for c in conteudo.claims
                ],
            }
        case analise_passos.ClaimsDaPagina():
            return {
                "situacao_do_site": conteudo.situacao_do_site,
                "identidade_completa": conteudo.identidade_completa,
                "registradas": [asdict(r) for r in conteudo.registro.registradas],
                "codigo": conteudo.codigo,
            }
        case tuple():
            return [
                {
                    "oferta_id": c.fit.oferta_id,
                    "estado": c.fit.estado,
                    "nota": c.fit.nota,
                    "criterios": [asdict(r) for r in c.fit.criterios],
                    "chave_do_fit": c.registro_do_fit.chave_do_fit,
                    "codigo": c.registro_do_fit.codigo,
                    "evidence_ids": list(c.registro_do_fit.evidence_ids),
                }
                for c in conteudo
            ]
        case analise_passos.Montagem() | None:
            return None
        case _:  # cobertura: só o resumo por grupo
            return {g.nome: g.cobertura for g in conteudo.grupos}


# ------------------------------------------------------------------ requalificação
def requalificacao_devida(
    arm: ArmazenamentoSqlite,
    workspace_id: str,
    prospecting_run_id: str,
    ofertas: Sequence[OfertaAnalisada],
) -> tuple[str, datetime | None] | None:
    """A requalificação que a prospecção ainda pede: o id e desde quando pode rodar.

    O id leva a marca do contexto e das ofertas que os alvos usam, com ou sem mudança, e um número
    que só cresce: a oferta que volta ao que era pede outra. `None` quando não há o que fazer.
    """
    db = AnaliseSqlite(arm, workspace_id)
    marcas = {o.oferta_id: reanalise.marca(o) for o in ofertas}
    lidas = db.ofertas_usadas(prospecting_run_id, Passo.PREPARAR)
    partes = json.dumps(
        [
            workspace_id,
            prospecting_run_id,
            db.contexto_da_qualificacao(),
            [[o, marcas.get(o)] for o in sorted({oferta for *_, oferta in lidas})],
        ]
    )
    marca = _REQUALIFICACAO + hashlib.sha256(partes.encode()).hexdigest() + "-"
    anteriores = db.requalificacoes_da_prospeccao(prospecting_run_id)
    nova = f"{marca}{len(anteriores) + 1}"
    ultima = (
        arm.execucao.obter_execucao(workspace_id, anteriores[0]) if anteriores else None
    )
    # Tentativas já feitas deste pedido: as mais novas, em sequência, com a mesma marca.
    feitas = sum(1 for _ in takewhile(lambda run: run.startswith(marca), anteriores))
    if ultima is None or not feitas:
        return nova, None
    if (
        ultima["estado"] != "falhou"
        or ultima["motivo"] != _FALHA_PASSAGEIRA
        or feitas > len(_ESPERAS_DA_REQUALIFICACAO)
    ):
        return None
    fim = datetime.fromisoformat(str(ultima["terminada_em"]))
    return nova, fim + _ESPERAS_DA_REQUALIFICACAO[feitas - 1]


def _motivo_da_falha(erro: Exception) -> str:
    # A renovação da posse, por exemplo, levanta o erro do SQLite sem traduzir.
    lido = traduzir_erro(erro) if isinstance(erro, sqlite3.Error) else erro
    return _FALHA_PASSAGEIRA if isinstance(lido, BancoOcupado) else _FALHA_PERMANENTE


def _tentar(
    falhas: dict[Alvo | None, str], alvo: Alvo | None, passo: Callable[[], object]
) -> None:
    """Roda o passo e guarda só o código da falha; a passageira vale sobre a permanente."""
    try:
        passo()
    except Exception as erro:  # noqa: BLE001 — nem a exceção nem a entrada saem da execução.
        if falhas.get(alvo) != _FALHA_PASSAGEIRA:
            falhas[alvo] = _motivo_da_falha(erro)


class ServicoAnalise:
    """Uma instância por conexão e por Workspace. Também é a porta de armazenamento e de tokens."""

    def __init__(
        self,
        arm: ArmazenamentoSqlite,
        workspace_id: str,
        *,
        ofertas: Callable[[], Sequence[OfertaAnalisada]],
        fonte_restrita: Callable[[str], bool],
        ler_cadastro: LerCadastroAberto = _sem_cadastro,
        ia: Callable[[], analise_passos.IA | None] = lambda: None,
        agora: Callable[[], datetime] = agora_utc,
    ) -> None:
        self.arm = arm
        self.ws = workspace_id
        self.agora = agora
        self._ofertas = ofertas
        self._ler_cadastro = ler_cadastro
        self._fabrica_de_ia = ia
        self._fonte_restrita = fonte_restrita
        self._db = AnaliseSqlite(arm, workspace_id)
        # Só para conferir o vínculo da atualização: sem transporte, não lê site.
        self._investigacoes = ServicoInvestigacao(arm, workspace_id, agora=agora)
        self._politica = PoliticaFrescor.ler()
        self.ciclo = Ciclo(
            arm.execucao,
            agora=agora,
            posse_de=lambda ws: PosseSqlite(arm, workspace_id=ws, relogio=agora),
        )
        self._fila = Fila(arm.execucao, workspace_id, relogio=agora)
        self._empresas = ServicoEmpresas(arm.empresas, agora=agora)
        self._observacoes = ServicoObservacoes(arm.observacoes, agora=agora)
        self._evidencias = ServicoEvidencias(
            arm.evidencias,
            arm.observacoes,
            fonte_restrita=fonte_restrita,
            agora=agora,
        )
        self._oportunidades = ServicoOportunidades(
            arm.oportunidades,
            _EvidenciasPorPolitica(self._evidencias, self._politica),  # type: ignore[arg-type]
            agora=agora,
            novo_id=novo_id,
        )
        self._qualificacao = ServicoQualificacao(
            arm,
            workspace_id,
            ofertas=ofertas,
            fonte_restrita=fonte_restrita,
            agora=agora,
            frescor=self._politica,
        )
        # O item em execução, a IA em uso e a transação aberta: valem só dentro de `executar`.
        self._item: WorkItem | None = None
        self._run = ""
        self._ia: analise_passos.IA | None = None
        self._transacao: AbstractContextManager[None] | None = None
        self._escritas = 0
        self._reserva = 0

    # ------------------------------------------------------------------ o que há a fazer
    def pendente(self) -> str | None:
        """A análise aberta mais antiga ou, sem ela, a investigação concluída sem análise."""
        agora = self.agora()
        micros = (agora - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
        abertas = self._db.analises_abertas(Passo.PREPARAR, micros, instante_iso(agora))
        if abertas:
            return abertas[0]
        for investigacao in self._db.investigacoes_sem_analise(Passo.PREPARAR):
            # A de vínculo inválido é pulada, e a fila segue.
            if self._candidato(investigacao) is not None:
                return investigacao
        abertas = self._db.requalificacoes_abertas(micros)
        return abertas[0] if abertas else self._criar_requalificacao()

    def _criar_requalificacao(self) -> str | None:
        """Uma execução por prospecção, contexto e ofertas usadas. Sem ICP ativo, nenhuma."""
        with self.arm.execucao.transacao():
            if not self._qualificacao.icp_ativo():
                return None
            ofertas = self._ofertas()
            for p in self._db.prospeccoes_analisadas(Passo.PREPARAR):
                devida = requalificacao_devida(self.arm, self.ws, p, ofertas)
                if devida is None:
                    continue
                run, desde = devida
                # Em espera da nova tentativa: as outras prospecções seguem.
                if desde is not None and self.agora() < desde:
                    continue
                self.arm.execucao.inserir_execucao(
                    self.ws, run, "prospeccao", p, instante_iso(self.agora())
                )
                self.ciclo.eventos.registrar_criacao(self.ws, run)
                return run
        return None

    def _requalificar(self, run: str) -> None:
        """Refaz a qualificação e o ranking do que a prospecção analisou, sem rede nem IA.

        Cada gravação é a sua própria transação e repetir não grava nada: quem retoma recomeça.
        """
        linha = self.arm.execucao.obter_execucao(self.ws, run)
        if linha is None or linha["estado"] not in ("na_fila", "rodando"):
            return
        posse = PosseSqlite(self.arm, workspace_id=self.ws, relogio=self.agora)
        geracao = posse.assumir(run, _LEASE_S)
        if geracao is None:
            return
        try:
            if linha["estado"] == "na_fila":
                self.ciclo.iniciar(self.ws, run)
            prospeccao = str(linha["prospecting_run_id"])
            falhas = self._requalificar_alvos(prospeccao, run, posse, geracao)
            if falhas is not None:
                self._encerrar_requalificacao(run, falhas)
        except Exception as erro:  # noqa: BLE001 — nem a exceção nem a entrada saem da execução.
            self._encerrar_requalificacao(run, {None: _motivo_da_falha(erro)})
        finally:
            posse.soltar(run, geracao)

    def _alvos_da_prospeccao(self, prospeccao: str) -> dict[Alvo, str]:
        """Cada alvo analisado e o escopo da análise mais nova dele: a ligação é dela."""
        alvos: dict[Alvo, str] = {}
        for analise in self._db.analises_da_prospeccao(prospeccao, Passo.PREPARAR):
            gravado = analise["resultado_parcial"]
            if gravado is None:
                continue
            alvo_lido = _plano_de(json.loads(gravado)["conteudo"]).resolucao.alvo
            if alvo_lido is not None:
                alvos[alvo_lido] = str(analise["escopo"])
        return alvos

    def _requalificar_alvos(
        self, prospeccao: str, run: str, posse: PosseSqlite, geracao: int
    ) -> dict[Alvo | None, str] | None:
        """O código da falha de cada alvo, ou `None` para o que não é de um alvo só.

        Um alvo que falha não impede os seguintes. Devolve `None`, sem mais nada, quando a posse
        se perdeu no meio: outro condutor recomeça.
        """
        alvos = self._alvos_da_prospeccao(prospeccao)
        atuais = [o.oferta_id for o in self._ofertas()]
        # Oferta que saiu do Portfólio: quem a usa é requalificado para ela também.
        sairam: dict[Alvo, list[str]] = {}
        for tipo, alvo_id, oferta_id in self._db.ofertas_usadas(
            prospeccao, Passo.PREPARAR
        ):
            if oferta_id not in atuais:
                sairam.setdefault(Alvo(tipo, alvo_id), []).append(oferta_id)
        falhas: dict[Alvo | None, str] = {}
        for alvo_da_vez, escopo in alvos.items():
            if not posse.renovar(run, geracao, _LEASE_S):
                return None
            for oferta_id in [*atuais, *sairam.get(alvo_da_vez, [])]:
                passo = partial(
                    self._qualificacao.qualificar,
                    alvo_da_vez,
                    oferta_id,
                    escopo=escopo,
                )
                _tentar(falhas, alvo_da_vez, passo)
        for oferta_id in atuais:
            _tentar(falhas, None, partial(self._qualificacao.ranquear, oferta_id))
        return falhas

    def _encerrar_requalificacao(
        self, run: str, falhas: dict[Alvo | None, str]
    ) -> None:
        """Conclui, ou falha gravando um evento por alvo que falhou, só com ids e códigos."""
        with self.ciclo.eventos.transacao():
            if not falhas:
                self.ciclo.concluir(self.ws, run)
                return
            for alvo_falho, motivo in falhas.items():
                de_quem = (
                    {}
                    if alvo_falho is None
                    else {"alvo_tipo": alvo_falho.tipo, "alvo_id": alvo_falho.id}
                )
                self.ciclo.eventos.registrar(
                    self.ws, run, _EVENTO_DE_FALHA, {"motivo": motivo} | de_quem
                )
            self.ciclo.falhar(
                self.ws,
                run,
                _FALHA_PASSAGEIRA
                if _FALHA_PASSAGEIRA in falhas.values()
                else _FALHA_PERMANENTE,
            )

    def _passo_da_qualificacao(self, run: str, item: WorkItem) -> ResultadoDoPasso:
        passo = Passo(item.acao)
        try:
            with self.transacao():
                if passo is Passo.ORDENAR:
                    self._qualificacao.ranquear(item.escopo)
                else:
                    alvo_do_plano = self._plano(run).resolucao.alvo
                    assert alvo_do_plano is not None  # noqa: S101 — sem alvo não há passo
                    self._qualificacao.qualificar(
                        alvo_do_plano,
                        item.escopo,
                        escopo=self._investigacao_de(run),
                    )
                self._fila.concluir(item, resultado={"conteudo": None})
                self._enfileirar_seguinte(run)
        except Exception:  # noqa: BLE001 — nem a exceção nem a entrada saem do passo.
            return ResultadoDoPasso.falha(passo)
        return ResultadoDoPasso(passo)

    # ------------------------------------------------------------------ qualificação
    def em_lote(self, investigacoes: Sequence[str]) -> "ServicoAnalise":
        """Este serviço, com as análises destas investigações já na memória (#471).

        Vale para uma leitura só: use dentro de `arm.execucao.leitura()` e descarte.
        """
        analises = [id_da_analise(self.ws, i) for i in investigacoes]
        arm: Any = ArmazenamentoEmLote(self.arm, self.ws)
        arm.adiantar_monitor(investigacoes, analises)
        servico = copy.copy(self)
        servico.arm = arm
        alvos = [
            alvo
            for run in analises
            for i in arm.execucao.listar_work_items(self.ws, run)
            if i["acao"] == Passo.PREPARAR and i["estado"] == "concluido"
            if (alvo := _plano_de(i["resultado_parcial"]["conteudo"]).resolucao.alvo)
        ]
        servico._qualificacao = ServicoQualificacao(
            arm,
            self.ws,
            ofertas=self._ofertas,
            fonte_restrita=self._fonte_restrita,
            agora=self.agora,
            frescor=self._politica,
        ).em_lote(alvos)
        return servico

    def qualificacao_de(self, investigation_run_id: str) -> dict[str, Any]:
        """O campo `qualificacao` da investigação. Sem análise do alvo, sem ofertas."""
        run = id_da_analise(self.ws, investigation_run_id)
        with self.arm.execucao.transacao():
            resolucao = next(
                (
                    _plano_de(i["resultado_parcial"]["conteudo"]).resolucao
                    for i in self._itens(run)
                    if i["acao"] == Passo.PREPARAR and i["estado"] == "concluido"
                ),
                None,
            )
            lida = self._qualificacao.leitura(
                None if resolucao is None else resolucao.alvo
            )
            if resolucao is not None and "confirmacao" in lida:
                # Fora da API: a web tira a chave ao aplicar a regra do dossiê (#499).
                lida["confirmacao"]["company_id"] = resolucao.company_id
            return lida

    def acionaveis(self, prospecting_run_id: str) -> tuple[int, int]:
        lidos = self._qualificacao.acionaveis(prospecting_run_id)
        return lidos.unidades_acionaveis, lidos.leads_acionaveis

    def _candidato(self, investigacao: str) -> tuple[str, dict[str, Any]] | None:
        """A prospecção e o candidato de uma investigação que pode ser analisada."""
        if not investigacao.startswith("atu-"):
            return self._db.candidato(investigacao)
        atualizacao = self._investigacoes.atualizacao_vinculada(investigacao)
        if (
            atualizacao is None
            or atualizacao["estado"] != "concluida"
            or not self._db.leu_o_site(investigacao)
        ):
            return None
        return (
            str(atualizacao["prospecting_run_id"]),
            json.loads(atualizacao["dados"])["candidato"],
        )

    def criar(self, investigation_run_id: str) -> str | None:
        """Cria a análise de uma investigação concluída. Repetir não cria nada novo."""
        with self.arm.execucao.transacao():
            achado = self._candidato(investigation_run_id)
            if achado is None:
                return None
            run = id_da_analise(self.ws, investigation_run_id)
            if self.arm.execucao.inserir_execucao(
                self.ws, run, "prospeccao", achado[0], instante_iso(self.agora())
            ):
                self.ciclo.eventos.registrar_criacao(self.ws, run)
                self._enfileirar(run, Passo.PREPARAR, investigation_run_id)
            return run

    def _analises_anteriores(
        self, prospecting_run_id: str
    ) -> tuple[
        dict[Alvo, str],
        dict[tuple[Alvo, str], str],
        list[tuple[str, str, Alvo, dict[str, str]]],
    ]:
        """Das análises da prospecção: origens, últimas tentativas e reanálises abertas."""
        origens: dict[Alvo, str] = {}
        tentativas: dict[tuple[Alvo, str], str] = {}
        abertas: list[tuple[str, str, Alvo, dict[str, str]]] = []
        for linha in self._db.analises_da_prospeccao(
            prospecting_run_id, Passo.PREPARAR
        ):
            run, estado = linha["investigation_run_id"], linha["estado"]
            pedido = reanalise.ler_escopo(linha["escopo"])
            gravado = linha["resultado_parcial"]
            plano = (
                None if gravado is None else _plano_de(json.loads(gravado)["conteudo"])
            )
            if pedido and estado in _ABERTAS:
                # Antes do passo 1, vale o que o pedido anotou; depois, o congelado.
                cobertas = (
                    pedido.ofertas
                    if plano is None
                    else {o.oferta_id: reanalise.marca(o) for o in plano.ofertas}
                )
                abertas.append((run, estado, pedido.alvo, cobertas))
            elif estado not in _ABERTAS and plano and plano.resolucao.alvo:
                itens = self._itens(run)
                # Sem chegar à cobertura, a análise não registrou os Claims da origem.
                if not pedido and any(i["acao"] == Passo.COBERTURA for i in itens):
                    origens[plano.resolucao.alvo] = run
                for i in itens:
                    if i["acao"] == Passo.OPORTUNIDADE and i["estado"] == "concluido":
                        tentativas[plano.resolucao.alvo, i["escopo"]] = i[
                            "resultado_parcial"
                        ]["oferta"]["codigo_da_ia"]
        return origens, tentativas, abertas

    def reanalisar(
        self, prospecting_run_id: str, *, tokens: int
    ) -> ReanaliseDaProspeccao:
        """Uma execução por alvo com oferta mudada, num orçamento só deste pedido (#326).

        Tudo numa transação de escrita: o pedido concorrente espera e já acha a execução aberta.
        """
        p = prospecting_run_id
        with self.arm.execucao.transacao():
            atuais = {o.oferta_id: o for o in self._ofertas()}
            origens, tentativas, abertas = self._analises_anteriores(p)
            faltam: dict[Alvo, dict[str, str]] = {}
            execucoes: dict[str, ExecucaoDaReanalise] = {}
            a_refazer = {
                (m.alvo, m.oferta_id)
                for m in self._oportunidades.ofertas_mudadas(self.ws, atuais.values())
                if m.alvo in origens
            } | self._que_falharam(origens, atuais, tentativas)
            for alvo_da_oferta, oferta_id in sorted(
                a_refazer, key=lambda x: (x[0].tipo, x[0].id, x[1])
            ):
                marca = reanalise.marca(atuais[oferta_id])
                cobre = [
                    a
                    for a in abertas
                    if a[2] == alvo_da_oferta and a[3].get(oferta_id) == marca
                ]
                if cobre:
                    run, estado, _, cobertas = cobre[0]
                    execucoes[run] = ExecucaoDaReanalise(
                        run, estado, tuple(sorted(cobertas))
                    )
                else:
                    faltam.setdefault(alvo_da_oferta, {})[oferta_id] = marca
            if faltam:
                pedido_id = novo_id()
                self._orcamento(reanalise.orcamento_id(pedido_id)).abrir(
                    self._tokens(tokens)
                )
                for alvo_novo, ofertas in faltam.items():
                    escopo = reanalise.escrever_escopo(
                        origens[alvo_novo], pedido_id, alvo_novo, ofertas
                    )
                    run = id_da_analise(self.ws, escopo)
                    self.arm.execucao.inserir_execucao(
                        self.ws, run, "prospeccao", p, instante_iso(self.agora())
                    )
                    self.ciclo.eventos.registrar_criacao(self.ws, run)
                    self._enfileirar(run, Passo.PREPARAR, escopo)
                    execucoes[run] = ExecucaoDaReanalise(
                        run, "na_fila", tuple(sorted(ofertas))
                    )
        return ReanaliseDaProspeccao(p, bool(faltam), tuple(execucoes.values()))

    def _que_falharam(
        self,
        origens: dict[Alvo, str],
        ofertas: dict[str, OfertaAnalisada],
        tentativas: dict[tuple[Alvo, str], str],
    ) -> set[tuple[Alvo, str]]:
        """Ofertas cuja análise vigente parou por falta de saldo ou por falha do provedor.

        Uma tentativa posterior que concluiu com outro resultado tira a oferta da lista, mesmo
        quando a análise gravada não muda. Um pedido sem IA disponível não conta como tentativa.
        """
        falharam = set()
        for alvo_da_oferta in origens:
            for oferta_id in ofertas:
                vigente = self._oportunidades.vigente(
                    self.ws, alvo_da_oferta, oferta_id
                )
                if vigente is None:
                    continue
                codigo = vigente.codigo_da_proposicao
                ultima = tentativas.get((alvo_da_oferta, oferta_id), codigo)
                if codigo in _PASSAGEIRAS and ultima in _PASSAGEIRAS | _SEM_PROVEDOR:
                    falharam.add((alvo_da_oferta, oferta_id))
        return falharam

    def _reanalise_de(self, run: str) -> reanalise.Pedido | None:
        escopo = self._investigacao_de(run)
        return None if escopo is None else reanalise.ler_escopo(escopo)

    def _preparar_reanalise(
        self, run: str, escopo: str, pedido: reanalise.Pedido
    ) -> ResultadoDoPasso:
        """Congela o plano sobre o da origem: as mesmas páginas e só as ofertas pedidas."""
        try:
            with self.transacao():
                origem = self._plano(pedido.origem)
                plano = replace(
                    origem,
                    ofertas=tuple(
                        o for o in self._ofertas() if o.oferta_id in pedido.ofertas
                    ),
                    # As páginas são da investigação de origem: aqui todas são reaproveitadas.
                    reaproveitados=origem.snapshot_ids,
                )
                self.concluir(
                    analise_passos.Chave(self.ws, run, Passo.PREPARAR, escopo),
                    analise_passos.Item(ResultadoDoPasso(Passo.PREPARAR), plano),
                )
        except Exception:  # noqa: BLE001 — nem a exceção nem a entrada saem do passo.
            return ResultadoDoPasso.falha(Passo.PREPARAR)
        return ResultadoDoPasso(Passo.PREPARAR)

    def _enfileirar(self, run: str, passo: Passo, escopo: str) -> None:
        self._fila.enfileirar(
            run,
            passo,
            _RECURSOS[passo],
            escopo,
            limite_tentativas=_LIMITE_TENTATIVAS,
        )

    def _itens(self, run: str) -> list[dict[str, Any]]:
        return self.arm.execucao.listar_work_items(self.ws, run)

    def _investigacao_de(self, run: str) -> str | None:
        return next(
            (str(i["escopo"]) for i in self._itens(run) if i["acao"] == Passo.PREPARAR),
            None,
        )

    def _seguinte(self, run: str) -> tuple[Passo, str] | None:
        """O primeiro passo da sequência ainda sem item. A sequência sai do plano congelado."""
        itens = self._itens(run)
        feitos = {(i["acao"], i["escopo"]) for i in itens}
        preparado = next(
            (
                i["resultado_parcial"]
                for i in itens
                if i["acao"] == Passo.PREPARAR and i["estado"] == "concluido"
            ),
            None,
        )
        if preparado is None:
            return None
        plano = _plano_de(preparado["conteudo"])
        if plano.resolucao.alvo is None:
            return None  # alvo ambíguo: não há o que analisar sem escolher a empresa
        # A reanálise não relê fonte: usa os Claims que a origem registrou.
        leitura = [
            (Passo.CADASTRO, plano.escopo_cadastro),
            *((Passo.CLAIMS, sid) for sid in plano.snapshot_ids),
        ]
        sequencia = [
            *([] if self._reanalise_de(run) else leitura),
            (Passo.COBERTURA, rubrica_padrao().versao),
            (Passo.FIT, analise_passos.escopo_fit(plano)),
            *((Passo.OPORTUNIDADE, o.oferta_id) for o in plano.ofertas),
        ]
        # Sem ICP ativo não há o que gravar; ativar depois requalifica.
        if self._qualificacao.icp_ativo():
            sequencia += [
                (passo, o.oferta_id)
                for passo in _DA_QUALIFICACAO
                for o in plano.ofertas
            ]
        return next((s for s in sequencia if s not in feitos), None)

    def _enfileirar_seguinte(self, run: str) -> bool:
        execucao = self.arm.execucao.obter_execucao(self.ws, run)
        if execucao is None or execucao["estado"] == "cancelando":
            return False
        seguinte = self._seguinte(run)
        if seguinte is None:
            return False
        self._enfileirar(run, *seguinte)
        return True

    # ------------------------------------------------------------------ execução
    def executar(self, run_id: str) -> None:
        """Conduz a análise até terminar, pausar ou perder a vez. Aceita a investigação de origem."""
        if run_id.startswith(_REQUALIFICACAO):
            self._requalificar(run_id)
            return
        investigacao = self._investigacao_de(run_id)
        run = run_id
        if investigacao is None:
            criada = self.criar(run_id)
            if criada is None:
                return
            run, investigacao = criada, run_id
        linha = self.arm.execucao.obter_execucao(self.ws, run)
        if linha is None or linha["estado"] not in {
            "na_fila",
            "rodando",
            "pausando",
            "cancelando",
        }:
            return
        posse = PosseSqlite(self.arm, workspace_id=self.ws, relogio=self.agora)
        geracao = posse.assumir(run, _LEASE_S)
        if geracao is None:
            return
        self._run = run
        try:
            self._ia = self._fabrica_de_ia()
            with self._ler_cadastro() as ler:
                passos = analise_passos.Passos(
                    self.ws,
                    investigacao,
                    self,
                    self._empresas,
                    self._observacoes,
                    self._evidencias,
                    ResolvedorDeEmpresas(self.arm.empresas, self.ws),
                    ler,
                    self._fonte_restrita,
                    self._politica,
                    self.agora,
                    self,
                    self._ia,
                    self._qualificacao.nota_minima_em_uso(),
                )
                consumidor = novo_id()
                while posse.renovar(run, geracao, _LEASE_S):
                    if not self._um_passo(run, passos, consumidor):
                        return
        finally:
            self._item = None
            posse.soltar(run, geracao)

    def _um_passo(
        self, run: str, passos: analise_passos.Passos, consumidor: str
    ) -> bool:
        """Faz um item. `False` quando não há mais o que fazer agora."""
        self._fila.liberar_vencidos(run)
        self._cobrar_em_voo(run)
        estado = self.ciclo.fechar_pedido(self.ws, run).estado
        if estado == "na_fila":
            estado = self.ciclo.iniciar(self.ws, run).estado
        if estado != "rodando":
            return False
        itens = self._itens(run)
        if any(i["estado"] == "falhou" and i["acao"] in _DECISIVOS for i in itens):
            self.ciclo.falhar(self.ws, run, "erro_interno")
            return False
        item = self._fila.tomar(
            consumidor, duracao_lease_s=_LEASE_S, investigation_run_id=run
        )
        if item is None:
            if any(i["estado"] in ("pendente", "em_execucao") for i in itens):
                return False
            with self.arm.execucao.transacao():
                if not self._enfileirar_seguinte(run):
                    self.ciclo.concluir(self.ws, run)
                    return False
            return True
        if item.acao == Passo.OPORTUNIDADE:
            self._refazer_fit_antigo(run, consumidor, passos)
        self._item = item
        feito = self._fazer_item(run, item, passos)
        if feito.estado == "concluido":
            return True
        self._guardar_codigo(run, item, feito.codigo)
        self._fila.falhar(item)
        # Cobra já: a execução pode encerrar aqui e ninguém voltaria a este item.
        self._cobrar_em_voo(run)
        if feito.estado == "precisa_nova_leitura":
            # A página foi descartada: repetir não a traz de volta.
            self.ciclo.falhar(self.ws, run, "erro_interno")
            return False
        return True

    def _refazer_fit_antigo(
        self, run: str, consumidor: str, passos: analise_passos.Passos
    ) -> None:
        """A análise retomada com o Fit no formato antigo faz o Fit de novo antes da oferta."""
        escopo = analise_passos.escopo_fit(self._plano(run))
        if any(
            i["acao"] == Passo.FIT and i["escopo"] == escopo for i in self._itens(run)
        ):
            return
        self._enfileirar(run, Passo.FIT, escopo)
        self._item = self._fila.tomar(
            consumidor, duracao_lease_s=_LEASE_S, investigation_run_id=run
        )
        if self._item and passos.avaliar_fit().resultado.estado != "concluido":
            self._fila.falhar(self._item)
            self._cobrar_em_voo(run)

    def _fazer_item(
        self, run: str, item: WorkItem, passos: analise_passos.Passos
    ) -> ResultadoDoPasso:
        """Reanálise, qualificação ou passo comum, pelo que o item pede."""
        pedido = (
            reanalise.ler_escopo(item.escopo)
            if item.acao == "preparar_analise"
            else None
        )
        if pedido:
            return self._preparar_reanalise(run, item.escopo, pedido)
        if item.acao in _DA_QUALIFICACAO:
            return self._passo_da_qualificacao(run, item)
        return self._fazer(passos, item)

    def _guardar_codigo(self, run: str, item: WorkItem, codigo: str | None) -> None:
        """Guarda o código fixo da falha, sem apagar o valor em voo."""
        if codigo is None:
            return
        atual = next(
            i["checkpoint"] or {}
            for i in self._itens(run)
            if i["work_item_id"] == item.work_item_id
        )
        self._fila.gravar_checkpoint(
            item, checkpoint={**atual, "codigo": codigo}, resultado_parcial=None
        )

    @staticmethod
    def _fazer(passos: analise_passos.Passos, item: WorkItem) -> ResultadoDoPasso:
        match Passo(item.acao):
            case Passo.PREPARAR:
                feito = passos.preparar_analise()
            case Passo.CADASTRO:
                feito = passos.registrar_cadastro()
            case Passo.CLAIMS:
                feito = passos.registrar_claims(item.escopo)
            case Passo.COBERTURA:
                feito = passos.avaliar_cobertura()
            case Passo.FIT:
                feito = passos.avaliar_fit()
            case Passo.OPORTUNIDADE:
                feito = passos.montar_oportunidade(item.escopo)
            case Passo.QUALIFICAR | Passo.ORDENAR:
                raise ValueError("Passo da qualificação não passa por aqui.")
        return feito.resultado

    # ------------------------------------------------------------------ porta Armazenamento
    def origem(self, workspace_id: str, investigacao: str) -> analise_passos.Origem:
        achado = self._candidato(investigacao) if workspace_id == self.ws else None
        if achado is None:
            raise ValueError("Investigação indisponível.")
        dados = dict(achado[1])
        dados["origens"] = tuple(OrigemDoCandidato(**o) for o in dados["origens"])
        candidato = Candidato(**dados)
        tipo = candidato.tipo_negocio
        reaproveitados = tuple(
            paginas_reaproveitadas(self.arm, self.ws, self._db, investigacao)
        )
        return analise_passos.Origem(
            candidato,
            (
                *self._db.snapshots(investigacao, tuple(FONTES_SITE)),
                *reaproveitados,
            ),
            tuple(self._ofertas()),
            TipoDeNegocio(tipo) if tipo in set(TipoDeNegocio) else None,
            reaproveitados,
        )

    def descartar_apagado(self, investigacao: str, plano: analise_passos.Plano) -> None:
        """A análise reconheceu um alvo com exclusão em vigor: as páginas dela saem (#477)."""
        apagados = self.arm.evidencias.listar_alvos_apagados(self.ws)
        ligados = {(a.tipo, a.id) for a in plano.alvos_reconhecidos} & apagados
        if ligados:
            descartar_lidas(
                self.arm,
                self.ws,
                ligados,
                investigacao,
                agora=self.agora,
                reaproveitadas=plano.snapshot_ids,
            )

    @contextmanager
    def transacao(self) -> Iterator[None]:
        self._abrir()
        self._escritas = self.arm.tx.total_changes
        try:
            yield
        except BaseException as erro:
            self._fechar(erro)
            raise
        self._fechar(None)

    def _abrir(self) -> None:
        if self._transacao is None:
            transacao = self.arm.execucao.transacao()
            transacao.__enter__()
            self._transacao = transacao

    def _fechar(self, erro: BaseException | None) -> None:
        transacao, self._transacao = self._transacao, None
        if transacao is None:
            return
        if erro is None:
            transacao.__exit__(None, None, None)
        else:
            transacao.__exit__(type(erro), erro, erro.__traceback__)

    def obter(self, chave: analise_passos.Chave) -> analise_passos.Item | None:
        if chave.workspace_id != self.ws:
            return None
        run = chave.analise_id
        if chave.passo in (Passo.CADASTRO, Passo.CLAIMS) and (
            pedido := self._reanalise_de(run)
        ):
            run = pedido.origem
        linha = self.arm.execucao.obter_work_item_por_chave(
            self.ws,
            run,
            chave.passo,
            _RECURSOS[chave.passo],
            chave.escopo,
        )
        if linha is None or linha["estado"] != "concluido":
            return None
        gravado = linha["resultado_parcial"]
        dados = gravado["conteudo"]
        conteudo: analise_passos.Conteudo = None
        codigo = None
        if dados is not None:
            if chave.passo == Passo.PREPARAR:
                conteudo = _plano_de(dados)
            elif chave.passo == Passo.CADASTRO:
                conteudo = cadastro.ResultadoDoCadastro(
                    cadastro.SituacaoDoCadastro(dados["situacao"]),
                    tuple(cadastro.ClaimDoCadastro(*c) for c in dados["claims"]),
                )
            elif chave.passo == Passo.CLAIMS:
                codigo = (
                    None if dados["codigo"] is None else CodigoDoSite(dados["codigo"])
                )
                conteudo = analise_passos.ClaimsDaPagina(
                    SituacaoDoSite(dados["situacao_do_site"]),
                    dados["identidade_completa"],
                    claims_site.ResultadoDoRegistro(
                        tuple(claims_site.Registrada(**r) for r in dados["registradas"])
                    ),
                    codigo,
                )
            elif chave.passo == Passo.FIT:
                alvo_do_plano = self._plano(chave.analise_id).alvo
                conteudo = tuple(self._fit(alvo_do_plano, c) for c in dados)
        return analise_passos.Item(
            ResultadoDoPasso(chave.passo, codigo=codigo), conteudo
        )

    def _plano(self, run: str) -> analise_passos.Plano:
        return _plano_de(
            next(
                i["resultado_parcial"]["conteudo"]
                for i in self._itens(run)
                if i["acao"] == Passo.PREPARAR
            )
        )

    def _fit(self, alvo_do_fit: Alvo, dados: dict[str, Any]) -> FitAvaliado:
        return FitAvaliado(
            FitDaOferta(
                self.ws,
                alvo_do_fit,
                dados["oferta_id"],
                dados["estado"],
                dados["nota"],
                tuple(ResultadoDoCriterio(**c) for c in dados["criterios"]),
            ),
            RegistroDoFit(
                dados["chave_do_fit"], dados["codigo"], tuple(dados["evidence_ids"])
            ),
        )

    def concluir(self, chave: analise_passos.Chave, item: analise_passos.Item) -> None:
        atual = self._item
        if atual is None or atual.acao != chave.passo:
            raise ValueError("Item não tomado.")
        conteudo = item.conteudo
        resultado: dict[str, Any] = {"conteudo": _serializar(conteudo)}
        if isinstance(conteudo, analise_passos.ClaimsDaPagina):
            # A confirmação de site vê o CNPJ que só ficou lido depois dela (#499).
            resultado["conteudo"]["concluida_em"] = self.agora().isoformat()
        if isinstance(conteudo, analise_passos.Montagem):
            resultado["oferta"] = self._gravar(conteudo)
        self._fila.concluir(atual, resultado=resultado)
        self._enfileirar_seguinte(chave.analise_id)

    def buscar_fit(self, workspace_id: str, chave_do_fit: str) -> FitAvaliado | None:
        if workspace_id != self.ws:
            return None
        plano = self._plano(self._run)
        for resultado in reversed(self._db.resultados(Passo.FIT)):
            for c in resultado["conteudo"]:
                if (
                    isinstance(c, dict)  # a lista por posição é do formato antigo
                    and c["chave_do_fit"] == chave_do_fit
                    and c["codigo"] in ("avaliado", "sem_dados")
                ):
                    return self._fit(plano.alvo, c)
        return None

    # ------------------------------------------------------------------ oportunidade
    def _chave_da_ia(self) -> str:
        if self._ia is None:
            return SEM_IA
        partes = [self._ia.provedor, self._ia.modelo, proposicao_ia.PROMPT_SISTEMA]
        return hashlib.sha256(json.dumps(partes).encode()).hexdigest()

    def resposta(
        self, entrada: EntradaDaAnalise, registro_do_fit: RegistroDoFit
    ) -> ResultadoDaProposicao | None:
        if self._ia is None:
            return None
        gravada = self._oportunidades.buscar_resposta(
            _simples_na(entrada),
            self._chave_da_ia(),
            fit=RegistroGravado(**asdict(registro_do_fit)),
        )
        if gravada is None:
            return None
        lido = gravada.proposicao
        return ResultadoDaProposicao(
            CodigoDaProposicao(lido.codigo), lido.proposicao, lido.claim_ids
        )

    def _gravar(self, m: analise_passos.Montagem) -> dict[str, Any]:
        codigo = str(m.leitura.codigo_da_ia)
        proposta = m.proposta
        registro = RegistroDaProposicao(codigo)
        if proposta is not None and codigo in CODIGOS_COM_RESPOSTA:
            registro = RegistroDaProposicao(
                codigo, proposta.proposicao, proposta.claim_ids
            )
        entrada = _simples_na(m.entrada)
        fit = RegistroGravado(**asdict(m.registro_do_fit))
        prazo = timedelta(days=1)  # sem efeito: os Claims são relidos pela política
        chave = self._chave_da_ia() if codigo in CODIGOS_COM_RESPOSTA else SEM_IA
        try:
            gravada = self._oportunidades.registrar_analise(
                entrada, fit=fit, proposicao=registro, chave_da_ia=chave, prazo=prazo
            )
        except GravacaoRecusada as erro:
            if erro.codigo != CodigoDaGravacao.CONTATO_NO_TEXTO:
                raise
            codigo = str(CodigoDaProposicao.TEXTO_RECUSADO)
            gravada = self._oportunidades.registrar_analise(
                entrada,
                fit=fit,
                proposicao=RegistroDaProposicao(codigo),
                chave_da_ia=SEM_IA,
                prazo=prazo,
            )
        o = gravada.analise.oportunidade
        return {
            "oferta_id": m.leitura.oferta_id,
            "estado": o.estado,
            "motivos": list(o.motivos),
            "codigo_da_ia": codigo,
        }

    # ------------------------------------------------------------------ porta Tokens
    def _livro(self, run: str) -> OrcamentoSqlite:
        linha = self.arm.execucao.obter_execucao(self.ws, run)
        if linha is None:
            raise ValueError("Análise indisponível.")
        pedido = self._reanalise_de(run)
        if pedido:
            return self._orcamento(reanalise.orcamento_id(pedido.pedido))
        # A análise de uma atualização gasta o orçamento que a pessoa confirmou para ela.
        investigacao = self._investigacao_de(run)
        return self._orcamento(
            "atualizacao:" + investigacao
            if investigacao is not None and investigacao.startswith("atu-")
            else "prospeccao:" + str(linha["prospecting_run_id"])
        )

    def _orcamento(self, orcamento_id: str) -> OrcamentoSqlite:
        return OrcamentoSqlite(
            self.arm,
            workspace_id=self.ws,
            orcamento_id=orcamento_id,
            relogio=self.agora,
        )

    @staticmethod
    def _tokens(valor: int) -> dict[str, int]:
        return {"acoes": 0, "ms": 0, "bytes": 0, "tokens": valor}

    def _pedir(self, livro: OrcamentoSqlite, dono: str, valor: int) -> dict[str, Any]:
        return livro.reservar(
            dono,
            self._tokens(valor),
            max_sem_admissao=_SEM_RODIZIO,
            validade_da_vez_s=1,
            validade_da_reserva_s=_VALIDADE_DA_RESERVA_S,
        )

    def reservar(self, dono: str, maximo: int) -> bool:
        """Reserva, marca o valor em voo e confirma, para a chamada correr sem a trava."""
        item = self._item
        if item is None or self.arm.tx.total_changes != self._escritas:
            raise ValueError("A reserva vem antes de qualquer escrita do passo.")
        pedido = self._pedir(self._livro(dono), dono, maximo)
        if pedido["situacao"] != "reservada":
            return False
        self._reserva = int(pedido["reserva_id"])
        self._fila.gravar_checkpoint(
            item,
            checkpoint={_EM_VOO: {"reserva_id": self._reserva, "tokens": maximo}},
            resultado_parcial=None,
        )
        self._fechar(None)
        return True

    def confirmar(self, dono: str, gasto: int) -> None:
        self._abrir()
        self._cobrar(dono, self._reserva, gasto)
        self._baixar()

    def liberar(self, dono: str) -> None:
        self._abrir()
        self._livro(dono).liberar(self._reserva, dono=dono)
        self._baixar()

    def _baixar(self) -> None:
        if self._item is not None:
            self._db.baixar_em_voo(self._item.work_item_id)

    def _cobrar(self, dono: str, reserva_id: int, valor: int) -> None:
        livro = self._livro(dono)
        if (
            livro.confirmar(reserva_id, dono=dono, gasto=self._tokens(valor))
            is not None
        ):
            return
        # A reserva venceu: o gasto continua devido. Sem saldo para ele, o orçamento fecha.
        pedido = self._pedir(livro, dono, valor)
        if pedido["situacao"] == "sem_saldo":
            estado = livro.estado()
            resto = (
                estado["limites"]["tokens"]
                - estado["confirmado"]["tokens"]
                - estado["reservado"]["tokens"]
            )
            pedido = self._pedir(livro, dono, max(resto, 0))
        if pedido["situacao"] == "reservada":
            livro.confirmar(
                int(pedido["reserva_id"]), dono=dono, gasto=self._tokens(valor)
            )

    def _cobrar_em_voo(self, run: str) -> None:
        """Cobra o que ficou em voo numa queda ou numa falha, antes de qualquer tentativa nova."""
        for item in self._itens(run):
            voo = (item["checkpoint"] or {}).get(_EM_VOO)
            if voo and item["estado"] != "em_execucao":
                with self.arm.execucao.transacao():
                    self._cobrar(run, voo["reserva_id"], voo["tokens"])
                    self._db.baixar_em_voo(item["work_item_id"])

    # ------------------------------------------------------------------ leitura
    def ler(self, investigation_run_id: str) -> Analise | None:
        """A análise da investigação, só com códigos fixos. `None` se não há neste Workspace."""
        run = id_da_analise(self.ws, investigation_run_id)
        with self.arm.execucao.transacao():
            execucao = self.arm.execucao.obter_execucao(self.ws, run)
            if execucao is None:
                return None
            itens = self._itens(run)
        passos: list[ResultadoDoPasso] = []
        ofertas: list[ResultadoDaOferta] = []
        situacao_do_alvo = None
        sites: list[SituacaoDoSite] = []
        for i in itens:
            passo = Passo(i["acao"])
            codigo_da_falha = (i["checkpoint"] or {}).get("codigo")
            if i["estado"] == "falhou" or (
                codigo_da_falha and execucao["estado"] == "falhou"
            ):
                passos.append(
                    ResultadoDoPasso(passo, "falhou", codigo_da_falha)
                    if codigo_da_falha
                    else ResultadoDoPasso.falha(passo)
                )
                continue
            if i["estado"] != "concluido":
                continue
            gravado = i["resultado_parcial"]
            dados = gravado["conteudo"]
            codigo = None
            if passo == Passo.PREPARAR:
                situacao_do_alvo = dados["resolucao"]["situacao"]
            elif passo == Passo.CLAIMS:
                codigo = dados["codigo"]
                sites.append(SituacaoDoSite(dados["situacao_do_site"]))
            elif passo == Passo.OPORTUNIDADE:
                o = gravado["oferta"]
                ofertas.append(
                    ResultadoDaOferta(
                        o["oferta_id"],
                        EstadoDaOportunidade(o["estado"]),
                        tuple(MotivoDoEstado(m) for m in o["motivos"]),
                        o["codigo_da_ia"],
                    )
                )
            passos.append(ResultadoDoPasso(passo, codigo=codigo))
        gravidade = [
            SituacaoDoSite.DIVERGENTE,
            SituacaoDoSite.VARIAS_UNIDADES,
            SituacaoDoSite.CONFIRMADA,
            SituacaoDoSite.SEM_CNPJ,
        ]
        return Analise(
            run,
            str(execucao["estado"]),
            situacao_do_alvo,
            min(sites, key=gravidade.index) if sites else None,
            tuple(passos),
            tuple(ofertas),
        )
