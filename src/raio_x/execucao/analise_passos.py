"""Os seis passos retomáveis da análise (#374). Sem agendador, transporte ou SQL."""

import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol

from raio_x import analise, claims_site, oportunidades, proposicao_ia
from raio_x.discovery import Candidato, ResolvedorDeEmpresas
from raio_x.empresas import Alvo, ResourceIdentity, ServicoEmpresas
from raio_x.erros import (
    ContatoApagado,
    ConteudoVencido,
    ConteudoAlterado,
    ConteudoIlegivel,
    ConteudoAusente,
)
from raio_x.evidencias import (
    ServicoEvidencias,
    SituacaoDoClaim,
    SituacaoDoSite,
    TipoEvidencia,
    TrechoNaoEncontrado,
    cita_so_a_unidade,
    situacao_do_site,
)
from raio_x.evidencias.servico import FONTES_SITE
from raio_x.execucao import alvo, cadastro
from raio_x.execucao.analise_modelo import (
    CodigoDaAnalise,
    CodigoDoSite,
    CodigoIA,
    FitAvaliado,
    Passo,
    RegistroDoFit,
    ResultadoDaOferta,
    ResultadoDoPasso,
    id_da_analise,
)
from raio_x.frescor import PoliticaFrescor, Situacao
from raio_x.guardrails_crawl import analisar_conteudo
from raio_x.mascara_cpf import LIMITE_BYTES_PAGINA_EXTRA, cortar_pagina, limpar_contatos
from raio_x.nota_do_fit import SituacaoDoCriterio, nota_do_fit
from raio_x.observacoes import ServicoObservacoes, Snapshot, SourceOccurrence
from raio_x.oportunidades import (
    EntradaDaAnalise,
    FitDaOferta,
    OfertaAnalisada,
    ResultadoDoCriterio,
)
from raio_x.proposicao_ia import CodigoDaProposicao, ResultadoDaProposicao
from raio_x.rubricas import (
    ResultadoDeCobertura,
    TipoDeNegocio,
    avaliar_cobertura,
    rubrica_padrao,
)
from raio_x.site.extracao import (
    LIMITE_TRECHO,
    Campo,
    DadosDoSite,
    ExtracaoInvalida,
    extrair,
)
from raio_x.site.texto import ler_pagina


def _sha(*partes: object) -> str:
    return hashlib.sha256(json.dumps(partes, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class Origem:
    """A porta fornece a investigação concluída inteira, inicial primeiro, e ofertas ativas."""

    candidato: Candidato
    snapshot_ids: tuple[str, ...]
    ofertas: tuple[OfertaAnalisada, ...]
    tipo_negocio: TipoDeNegocio | None
    # Snapshots que a investigação reaproveitou: a ocorrência é de outra execução.
    reaproveitados: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, repr=False)
class Plano:
    resolucao: alvo.AlvoResolvido
    snapshot_ids: tuple[str, ...]
    ofertas: tuple[OfertaAnalisada, ...]
    tipo_negocio: TipoDeNegocio | None
    reaproveitados: tuple[str, ...] = ()

    @property
    def escopo_cadastro(self) -> str:
        return hashlib.sha256((self.resolucao.cnpj or "").encode()).hexdigest()

    @property
    def alvo(self) -> Alvo:
        if self.resolucao.alvo is None:
            raise ValueError("Alvo ambíguo.")
        return self.resolucao.alvo

    @property
    def alvos_reconhecidos(self) -> tuple[Alvo, ...]:
        """O alvo resolvido e a empresa dele: a exclusão de um deles vale para a análise."""
        resolvido, empresa = self.resolucao.alvo, self.resolucao.company_id
        achados = (resolvido, Alvo("company", empresa) if empresa else None)
        return tuple(dict.fromkeys(a for a in achados if a))


@dataclass(frozen=True, slots=True, repr=False)
class ClaimsDaPagina:
    situacao_do_site: SituacaoDoSite
    identidade_completa: bool
    registro: claims_site.ResultadoDoRegistro
    codigo: CodigoDoSite | None = None


@dataclass(frozen=True, slots=True, repr=False)
class Montagem:
    entrada: EntradaDaAnalise
    registro_do_fit: RegistroDoFit
    proposta: ResultadoDaProposicao | None
    oportunidade: oportunidades.Oportunidade
    briefing: oportunidades.Briefing
    leitura: ResultadoDaOferta


type Conteudo = (
    Plano
    | cadastro.ResultadoDoCadastro
    | ClaimsDaPagina
    | ResultadoDeCobertura
    | tuple[FitAvaliado, ...]
    | Montagem
    | None
)


@dataclass(frozen=True, slots=True, repr=False)
class Item:
    resultado: ResultadoDoPasso
    conteudo: Conteudo = None


@dataclass(frozen=True, slots=True, repr=False)
class Chave:
    workspace_id: str
    analise_id: str
    passo: Passo
    escopo: str


class Armazenamento(Protocol):
    """A transação abrange os serviços injetados, a conclusão e o acerto de tokens."""

    def origem(self, workspace_id: str, investigacao: str) -> Origem: ...
    def transacao(self) -> AbstractContextManager[None]: ...
    def obter(self, chave: Chave) -> Item | None: ...
    def concluir(self, chave: Chave, item: Item) -> None: ...
    def buscar_fit(
        self, workspace_id: str, chave_do_fit: str
    ) -> FitAvaliado | None: ...
    def resposta(
        self, entrada: EntradaDaAnalise, registro_do_fit: RegistroDoFit
    ) -> ResultadoDaProposicao | None:
        """A proposta que esta IA já deu a esta entrada, se há uma gravada."""
        ...

    def descartar_apagado(self, investigacao: str, plano: Plano) -> None:
        """Descarta as páginas de uma investigação de alvo com exclusão em vigor."""
        ...


class Tokens(Protocol):
    """Reserva pelo máximo. O dono é a análise. A porta liga o orçamento da prospecção."""

    def reservar(self, dono: str, maximo: int) -> bool: ...
    def confirmar(self, dono: str, gasto: int) -> None: ...
    def liberar(self, dono: str) -> None: ...


@dataclass(frozen=True, slots=True, repr=False)
class IA:
    provedor: str
    modelo: str
    cliente_fit: Callable[[str, str], str]
    executar: proposicao_ia.Executor


@dataclass(frozen=True, slots=True, repr=False)
class _Pagina:
    snapshot: Snapshot
    origem: SourceOccurrence
    html: str

    def dados(self) -> DadosDoSite:
        return extrair(self.origem.referencia_de_origem, self.html)


def _filtrar(
    dados: DadosDoSite, situacao: SituacaoDoSite, completa: bool, cnpj: str | None
) -> DadosDoSite:
    """A decisão usa o contexto em memória, antes de qualquer strip ou recorte."""

    def contatos(campos: tuple[Campo, ...]) -> tuple[Campo, ...]:
        if not completa:
            return ()
        if situacao != SituacaoDoSite.VARIAS_UNIDADES:
            return campos
        return tuple(
            c
            for c in campos
            if cnpj
            and (t := c.origem.trecho)
            and len(t) < LIMITE_TRECHO
            and t.strip()
            and cita_so_a_unidade(t, cnpj)
        )

    return replace(
        dados,
        cnpjs=tuple(c for c in dados.cnpjs if c.valor == cnpj),
        emails=contatos(dados.emails),
        telefones=contatos(dados.telefones),
        whatsapps=contatos(dados.whatsapps),
        perfis_json=contatos(dados.perfis_json),
        perfis_declarados=contatos(dados.perfis_declarados),
    )


@dataclass(frozen=True, slots=True, repr=False)
class Passos:
    workspace_id: str
    investigacao: str
    arm: Armazenamento
    empresas: ServicoEmpresas
    observacoes: ServicoObservacoes
    evidencias: ServicoEvidencias
    resolvedor: ResolvedorDeEmpresas
    ler_cadastro: cadastro.LerCadastro
    fonte_restrita: Callable[[str], bool]
    politica: PoliticaFrescor
    agora: Callable[[], datetime]
    tokens: Tokens
    ia: IA | None
    # A nota mínima em uso: a proposta só roda a partir dela.
    nota_minima: int

    @property
    def id(self) -> str:
        return id_da_analise(self.workspace_id, self.investigacao)

    def _chave(self, passo: Passo, escopo: str) -> Chave:
        return Chave(self.workspace_id, self.id, passo, escopo)

    def _reler(self, item: Item) -> Item:
        if isinstance(item.conteudo, tuple):
            plano = self._plano()
            em = self.agora()
            return replace(
                item,
                conteudo=tuple(_vigente(self, plano, c, em) for c in item.conteudo),
            )
        return item

    def _executar(
        self,
        passo: Passo,
        escopo: str | Callable[[], str],
        fazer: Callable[[], Conteudo],
    ) -> Item:
        try:
            chave = self._chave(passo, escopo() if callable(escopo) else escopo)
            if anterior := self.arm.obter(chave):
                return self._reler(anterior)
            with self.arm.transacao():
                if anterior := self.arm.obter(chave):
                    return self._reler(anterior)
                valor = fazer()
                codigo = valor.codigo if isinstance(valor, ClaimsDaPagina) else None
                item = Item(ResultadoDoPasso(passo, codigo=codigo), valor)
                self.arm.concluir(chave, item)
            return item
        except ConteudoVencido as exc:
            return Item(ResultadoDoPasso(passo, "precisa_nova_leitura", exc.codigo))
        except ContatoApagado as exc:
            try:  # Fora da transação do passo, que já foi desfeita.
                self.arm.descartar_apagado(self.investigacao, self._plano())
            except Exception:  # noqa: BLE001 — nem a exceção nem a entrada saem do passo.
                return Item(ResultadoDoPasso.falha(passo))
            return Item(ResultadoDoPasso(passo, "falhou", exc.codigo))
        except (ConteudoAlterado, ConteudoIlegivel, ConteudoAusente) as exc:
            return Item(ResultadoDoPasso(passo, "falhou", exc.codigo))
        except Exception:  # noqa: BLE001 — nem a exceção nem a entrada saem do passo.
            return Item(ResultadoDoPasso.falha(passo))

    def _pagina(self, sid: str, reaproveitados: tuple[str, ...]) -> _Pagina:
        ws = self.workspace_id
        snap = self.observacoes.obter_snapshot(ws, sid)
        if snap is None:
            raise ValueError("Snapshot indisponível.")
        fonte = self.observacoes.obter_ocorrencia(ws, snap.occurrence_id)
        if (
            not fonte
            or (fonte.execucao != self.investigacao and sid not in reaproveitados)
            or fonte.fonte not in FONTES_SITE
        ):
            raise ValueError("Origem inválida.")
        bruto = self.observacoes.ler_conteudo(ws, sid)
        if not bruto or hashlib.sha256(bruto).hexdigest() != snap.sha256:
            raise ValueError("Conteúdo indisponível.")
        return _Pagina(snap, fonte, bruto.decode())

    def preparar_analise(self) -> Item:
        return self._executar(Passo.PREPARAR, self.investigacao, self._preparar)

    def _preparar(self) -> Plano:
        ws = self.workspace_id
        origem = self.arm.origem(ws, self.investigacao)
        ofertas: dict[str, OfertaAnalisada] = {}
        for o in origem.ofertas:
            if (
                o.workspace_id != ws
                or not o.oferta_id.strip()
                or ofertas.setdefault(o.oferta_id, o) != o
            ):
                raise ValueError("Oferta incompatível.")
        ids = tuple(dict.fromkeys(origem.snapshot_ids))
        cnpjs: list[str] = []
        for sid in ids:
            pagina = self._pagina(sid, origem.reaproveitados)
            try:
                dados = pagina.dados()
            except ExtracaoInvalida:
                continue  # A recusa será do item desta página.
            cnpjs.extend(c.valor for c in dados.cnpjs if isinstance(c, Campo))
        resolucao = alvo.resolver(
            origem.candidato,
            workspace_id=ws,
            empresas=self.empresas,
            resolvedor=self.resolvedor,
            cnpjs_do_site=cnpjs,
            ler_cadastro=self.ler_cadastro,
            transacao=nullcontext,
        )
        return Plano(
            resolucao,
            ids,
            tuple(ofertas.values()),
            origem.tipo_negocio,
            origem.reaproveitados,
        )

    def _plano(self) -> Plano:
        item = self.arm.obter(self._chave(Passo.PREPARAR, self.investigacao))
        if not item or not isinstance(item.conteudo, Plano):
            raise ValueError("Análise não preparada.")
        return item.conteudo

    def registrar_cadastro(self) -> Item:

        def registrar() -> cadastro.ResultadoDoCadastro | None:
            plano = self._plano()
            self._conferir_exclusao(plano)
            if not plano.resolucao.cnpj:
                return None
            return cadastro.registrar(
                workspace_id=self.workspace_id,
                alvo=plano.alvo,
                execucao=self.id,
                ler_cadastro=self.ler_cadastro,
                empresas=self.empresas,
                observacoes=self.observacoes,
                evidencias=self.evidencias,
                fonte_restrita=self.fonte_restrita,
                transacao=nullcontext,
                agora=self.agora,
            )

        return self._executar(
            Passo.CADASTRO, lambda: self._plano().escopo_cadastro, registrar
        )

    def registrar_claims(self, snapshot_id: str) -> Item:
        return self._executar(
            Passo.CLAIMS, snapshot_id, lambda: self._claims(snapshot_id)
        )

    def _identidade(
        self, plano: Plano, atual: _Pagina, dados: DadosDoSite
    ) -> tuple[SituacaoDoSite, bool]:
        cnpjs: list[str] = []
        completa = True
        for sid in plano.snapshot_ids:
            pagina = (
                atual
                if sid == atual.snapshot.snapshot_id
                else self._pagina(sid, plano.reaproveitados)
            )
            if (pagina.origem.recurso_tipo, pagina.origem.recurso_valor) != (
                atual.origem.recurso_tipo,
                atual.origem.recurso_valor,
            ):
                continue
            try:
                pagina_lida = dados if pagina is atual else pagina.dados()
            except ExtracaoInvalida:
                completa = False
                continue
            if not isinstance(pagina_lida.cnpjs, tuple):
                raise ValueError("Coleção de identidade inválida.")
            completa &= pagina_lida.identidade_completa is True
            cnpjs.extend(c.valor for c in pagina_lida.cnpjs)
        return situacao_do_site(cnpjs, plano.resolucao.cnpj), completa

    def _conferir_exclusao(self, plano: Plano) -> None:
        """Nada novo é gravado para um alvo com exclusão de contato em vigor (#477, item 7)."""
        if any(
            self.evidencias.contato_apagado(self.workspace_id, a)
            for a in plano.alvos_reconhecidos
        ):
            raise ContatoApagado(
                "O contato deste alvo foi apagado a pedido; nada foi gravado."
            )

    def _claims(self, sid: str) -> ClaimsDaPagina:
        plano = self._plano()
        if sid not in plano.snapshot_ids:
            raise ValueError("Página fora da investigação.")
        self._conferir_exclusao(plano)
        pagina = self._pagina(sid, plano.reaproveitados)
        dados = pagina.dados()
        situacao, completa = self._identidade(plano, pagina, dados)
        cnpj = plano.resolucao.cnpj
        if situacao == SituacaoDoSite.DIVERGENTE:
            codigo = CodigoDoSite.OUTRO_CNPJ if cnpj else CodigoDoSite.CNPJ_SEM_VINCULO
            return ClaimsDaPagina(
                situacao, completa, claims_site.ResultadoDoRegistro(), codigo
            )
        fonte = pagina.origem
        recurso = ResourceIdentity(
            self.workspace_id, fonte.recurso_tipo, fonte.recurso_valor, fonte.criado_em
        )
        registro = claims_site.registrar(
            self.workspace_id,
            _filtrar(dados, situacao, completa, cnpj),
            plano.alvo,
            snapshot=pagina.snapshot,
            ocorrencia=fonte,
            recurso=recurso,
            evidencias=self.evidencias,
            observacoes=self.observacoes,
            empresas=self.empresas,
            fonte_restrita=self.fonte_restrita,
        )
        return ClaimsDaPagina(situacao, completa, registro)

    def _situacoes(self, plano: Plano) -> tuple[SituacaoDoClaim, ...]:
        cadastral = self.arm.obter(self._chave(Passo.CADASTRO, plano.escopo_cadastro))
        ids: set[str] = set()
        if cadastral and isinstance(cadastral.conteudo, cadastro.ResultadoDoCadastro):
            ids.update(c.claim_id for c in cadastral.conteudo.claims)
        for sid in plano.snapshot_ids:
            item = self.arm.obter(self._chave(Passo.CLAIMS, sid))
            if item and isinstance(item.conteudo, ClaimsDaPagina):
                ids.update(r.claim_id for r in item.conteudo.registro.registradas)
        return tuple(
            self.evidencias.situacao_por_politica(
                self.workspace_id, cid, politica=self.politica
            )
            for cid in sorted(ids)
        )

    def avaliar_cobertura(self) -> Item:
        def avaliar() -> ResultadoDeCobertura | None:
            plano = self._plano()
            if plano.tipo_negocio is None:
                return None
            return avaliar_cobertura(plano.tipo_negocio, self._situacoes(plano))

        return self._executar(Passo.COBERTURA, lambda: rubrica_padrao().versao, avaliar)

    def avaliar_fit(self) -> Item:
        return self._executar(
            Passo.FIT,
            lambda: escopo_fit(self._plano()),
            lambda: _avaliar(self, self._plano()),
        )

    def montar_oportunidade(self, oferta_id: str) -> Item:
        return self._executar(
            Passo.OPORTUNIDADE, oferta_id, lambda: self._montar(oferta_id)
        )

    def _montar(self, oferta_id: str) -> Montagem:
        plano = self._plano()
        oferta = next(o for o in plano.ofertas if o.oferta_id == oferta_id)
        item = self.arm.obter(self._chave(Passo.FIT, escopo_fit(plano)))
        em = self.agora()
        if item and isinstance(item.conteudo, tuple):
            salvo = next(c for c in item.conteudo if c.fit.oferta_id == oferta_id)
            calculo = _vigente(self, plano, salvo, em)
        else:
            calculo = _nulo(
                self, plano, oferta, _sha(self.id, oferta_id), "avaliar_fit_falhou"
            )
        entrada = EntradaDaAnalise(
            self.workspace_id,
            plano.alvo,
            oferta,
            calculo.fit,
            # A entrada vai completa ao gravador, que recusa texto da IA que copie um contato.
            self._situacoes(plano),
        )
        oid = _sha(self.id, oferta_id, calculo.registro_do_fit.chave_do_fit)
        base = oportunidades.montar_oportunidade(entrada, oportunidade_id=oid, em=em)
        codigo, proposta = _propor(self, calculo, entrada, base)
        if proposta and proposta.codigo == CodigoDaProposicao.PROPOSTA:
            base = oportunidades.montar_oportunidade(
                entrada, proposta.proposicao, oportunidade_id=oid, em=em
            )
        ids = {s.claim_id for s in base.citacoes()}
        briefing = oportunidades.montar_briefing(
            base, (s for s in entrada.claims if s.claim.claim_id in ids), em=em
        )
        leitura = ResultadoDaOferta(oferta_id, base.estado, base.motivos, codigo)
        return Montagem(
            entrada, calculo.registro_do_fit, proposta, base, briefing, leitura
        )


_CONTATOS = frozenset({"telefone", "email", "perfil_social", "cnpj"})


def escopo_fit(plano: Plano) -> str:
    # A versão sobe com o formato do Fit gravado: o formato antigo é refeito.
    return _sha("fit-v2", sorted(o.oferta_id for o in plano.ofertas))


def _sem_contatos(p: Passos, plano: Plano) -> tuple[SituacaoDoClaim, ...]:
    return tuple(s for s in p._situacoes(plano) if s.claim.campo not in _CONTATOS)


def _sem_resposta(oferta: OfertaAnalisada) -> tuple[ResultadoDoCriterio, ...]:
    return tuple(ResultadoDoCriterio(c, "sem_informacao") for c in oferta.criterios)


def _nulo(
    p: Passos, plano: Plano, oferta: OfertaAnalisada, chave: str, codigo: str
) -> FitAvaliado:
    return FitAvaliado(
        FitDaOferta(
            p.workspace_id,
            plano.alvo,
            oferta.oferta_id,
            "sem_dados",
            None,
            _sem_resposta(oferta),
        ),
        RegistroDoFit(chave, codigo),
    )


def _chave_fit(
    p: Passos,
    plano: Plano,
    oferta: OfertaAnalisada,
    claims: tuple[SituacaoDoClaim, ...],
) -> str:
    fit = _nulo(p, plano, oferta, "", "").fit
    entrada = EntradaDaAnalise(p.workspace_id, plano.alvo, oferta, fit, claims)
    ia = p.ia
    return _sha(
        oportunidades.chave_de_entrada(entrada),
        plano.snapshot_ids,
        (analise.LIMITES.bytes_texto_das_paginas, LIMITE_BYTES_PAGINA_EXTRA),
        plano.tipo_negocio,
        (ia.provedor, ia.modelo) if ia else None,
        analise.PROMPT_SISTEMA,
        "fit-por-oferta-v3",
    )


def _impedimento(ia: IA | None) -> CodigoIA | None:
    if ia is None or not callable(ia.cliente_fit) or not callable(ia.executar):
        return CodigoDaAnalise.SEM_IA
    if ia.provedor not in proposicao_ia.PROVEDORES_COM_TETO:
        return CodigoDaProposicao.PROVEDOR_SEM_TETO
    return None


def _preparar_texto(texto: str) -> str | CodigoDaAnalise:
    """Os filtros da página que vai à IA: erro, ordens à IA e contatos."""
    diagnostico, limpo = analisar_conteudo(texto)  # type: ignore[no-untyped-call]
    if diagnostico["sinais_erro"]:
        return CodigoDaAnalise.PAGINA_DE_ERRO
    return limpar_contatos(limpo).strip() or CodigoDaAnalise.SEM_PAGINA


def _texto_inicial(p: Passos, pagina: _Pagina) -> str | CodigoDaAnalise:
    if p.fonte_restrita(pagina.origem.politica_fonte) is not False:
        return CodigoDaAnalise.SEM_PAGINA
    texto = ler_pagina(pagina.origem.referencia_de_origem, pagina.html).markdown
    return _preparar_texto(texto)


def _extras(
    p: Passos, plano: Plano, inicial: _Pagina, lidas: dict[str, _Pagina]
) -> Iterator[tuple[str, str]]:
    """As outras páginas do mesmo site, uma por vez e já cortadas; a que falha fica de fora."""
    site = (inicial.origem.recurso_tipo, inicial.origem.recurso_valor)
    do_site = 0
    for sid in plano.snapshot_ids[1:]:
        if do_site == analise.MAXIMO_DE_PAGINAS - 1:
            return
        try:
            pagina = p._pagina(sid, plano.reaproveitados)
            if (pagina.origem.recurso_tipo, pagina.origem.recurso_valor) != site:
                continue
            do_site += 1
            if p.fonte_restrita(pagina.origem.politica_fonte) is not False or _venceu(
                p, pagina.snapshot.capturado_em, p.agora()
            ):
                continue
            url = pagina.origem.referencia_de_origem
            texto = cortar_pagina(ler_pagina(url, pagina.html).markdown)
        except ContatoApagado:
            raise
        except Exception:  # noqa: BLE001, S112 — a página extra que falha não derruba a análise.
            continue
        lidas[sid] = replace(pagina, html="")
        yield sid, texto


def _preparar_extra(texto: str) -> str | None:
    pronto = _preparar_texto(texto)
    return None if isinstance(pronto, CodigoDaAnalise) else pronto


def _referencia(p: Passos, pagina: _Pagina, trecho: str) -> str | None:
    sid = pagina.snapshot.snapshot_id
    try:
        gravada = p.evidencias.registrar_evidencia(
            p.workspace_id,
            snapshot_id=sid,
            trecho=trecho,
            url_origem=pagina.origem.referencia_de_origem,
            tipo=TipoEvidencia.OBSERVADO,
            evidence_id="fit-" + _sha(sid, trecho),
        )
    except TrechoNaoEncontrado:
        return None  # O trecho mascarado também precisa existir no Snapshot.
    return gravada.entidade.evidence_id


def _registrar_fit(
    p: Passos,
    plano: Plano,
    paginas: dict[str, _Pagina],
    oferta: OfertaAnalisada,
    chave: str,
    fit: dict[str, Any],
) -> FitAvaliado:
    estado, nota = fit["estado"], fit["nota"]
    criterios: list[ResultadoDoCriterio] = []
    # Em revisão não há nota, e o registro sem nota não aponta evidência.
    apoios = [] if estado == "revisao" else fit["evidencias"]
    em = p.agora()
    if any(_venceu(p, paginas[a["fonte"]].snapshot.capturado_em, em) for a in apoios):
        return _nulo(p, plano, oferta, chave, CodigoDaAnalise.SEM_TRECHO)
    gravadas = {
        (a["trecho"], a["fonte"]): _referencia(p, paginas[a["fonte"]], a["trecho"])
        for a in apoios
    }
    ids = tuple(sorted({eid for eid in gravadas.values() if eid}))
    if estado in ("pontuado", "sem_dados"):
        for texto, c in zip(oferta.criterios, fit["criterios"], strict=True):
            eid = gravadas.get((c["trecho"], c["fonte"]))
            situacao: SituacaoDoCriterio = c["situacao"] if eid else "sem_informacao"
            criterios.append(ResultadoDoCriterio(texto, situacao, eid))
        nota = nota_do_fit([c.situacao for c in criterios])
    if nota is not None and not ids:
        return _nulo(p, plano, oferta, chave, CodigoDaAnalise.SEM_TRECHO)
    if estado == "pontuado" and nota is None:
        return _nulo(p, plano, oferta, chave, CodigoDaAnalise.SEM_TRECHO)
    valor = FitDaOferta(
        p.workspace_id,
        plano.alvo,
        oferta.oferta_id,
        estado,
        nota,
        tuple(criterios),
    )
    codigo = CodigoDaAnalise.AVALIADO if ids else CodigoDaAnalise.SEM_DADOS
    return FitAvaliado(valor, RegistroDoFit(chave, codigo, ids))


def _consultar(
    p: Passos,
    ia: IA,
    plano: Plano,
    paginas: list[tuple[str, str]],
    ofertas: list[OfertaAnalisada],
) -> list[dict[str, Any]] | CodigoIA:
    # O domínio associa a resposta pelo nome normalizado. A posição local
    # distingue até nomes que a máscara ou a normalização tornam iguais.
    produtos = [
        {
            "nome": (f"Oferta {i}: " if len(ofertas) > 1 else "")
            + limpar_contatos(o.nome),
            "criterios": [limpar_contatos(c) for c in o.criterios],
        }
        for i, o in enumerate(ofertas, 1)
    ]
    # A fonte é o Snapshot: vale para a conferência e não vai à IA.
    entrada = {
        "markdown": paginas[0][1],
        "paginas": [{"fonte": sid, "markdown": texto} for sid, texto in paginas],
        "ocultar_fontes": True,
        "tipo_negocio": plano.tipo_negocio,
        "produtos": produtos,
    }
    esquema = json.dumps(analise.AnaliseLLM.model_json_schema(), ensure_ascii=False)
    pedido = analise.PROMPT_SISTEMA + analise.montar_user(entrada) + esquema
    unidade = (
        len(pedido.encode())
        + proposicao_ia.MARGEM_DO_PROVEDOR
        + proposicao_ia.TETO_DE_SAIDA
    )
    if not p.tokens.reservar(p.id, analise.TENTATIVAS_LLM * unidade):
        return CodigoDaAnalise.SEM_SALDO
    feitas = 0

    def chamar(sistema: str, usuario: str) -> str:
        nonlocal feitas
        feitas += 1
        return ia.cliente_fit(sistema, usuario)

    resposta = analise.analisar(
        entrada, cliente=chamar, provedor=ia.provedor, modelo=ia.modelo
    )
    _acertar(p, feitas * unidade)
    if resposta["fit"] is None:
        return CodigoDaProposicao.FALHA_DO_PROVEDOR
    avaliados: list[dict[str, Any]] = resposta["fit"]
    return avaliados


def _acertar(p: Passos, gasto: int) -> None:
    if gasto:
        p.tokens.confirmar(p.id, gasto)
    else:
        p.tokens.liberar(p.id)


def _venceu(p: Passos, instante: str, em: datetime) -> bool:
    avaliacao = p.politica.avaliar(
        "evidencia_de_fit",
        "site",
        coletado_em=datetime.fromisoformat(instante),
        agora=em,
    )
    return avaliacao.situacao is Situacao.VENCIDO


def _vigente(
    p: Passos, plano: Plano, calculo: FitAvaliado, em: datetime
) -> FitAvaliado:
    registro = calculo.registro_do_fit
    for eid in registro.evidence_ids:
        ev = p.evidencias.obter_evidencia(p.workspace_id, eid)
        if not ev or ev.snapshot_id not in plano.snapshot_ids or ev.restrita:
            raise ValueError("Evidência indisponível.")
        if _venceu(p, ev.coletada_em, em):
            oferta = next(
                o for o in plano.ofertas if o.oferta_id == calculo.fit.oferta_id
            )
            return _nulo(
                p,
                plano,
                oferta,
                _sha(registro.chave_do_fit, "vencido"),
                CodigoDaAnalise.SEM_TRECHO,
            )
    return calculo


def _conferir_fit(
    p: Passos, plano: Plano, oferta: OfertaAnalisada, chave: str, calculo: FitAvaliado
) -> None:
    fit, registro = calculo.fit, calculo.registro_do_fit
    if (fit.workspace_id, fit.alvo, fit.oferta_id, registro.chave_do_fit) != (
        p.workspace_id,
        plano.alvo,
        oferta.oferta_id,
        chave,
    ) or (fit.nota is not None) != bool(registro.evidence_ids):
        raise ValueError("Fit incompatível.")


def _avaliar(p: Passos, plano: Plano) -> tuple[FitAvaliado, ...]:
    prontos: dict[str, FitAvaliado] = {}
    faltam: list[OfertaAnalisada] = []
    claims = _sem_contatos(p, plano)
    chaves = {o.oferta_id: _chave_fit(p, plano, o, claims) for o in plano.ofertas}
    # A soma vale para o portfólio inteiro, mesmo com o Fit de alguma oferta já gravado.
    if analise.recusa_por_tamanho([{"criterios": o.criterios} for o in plano.ofertas]):
        return tuple(
            _nulo(p, plano, o, chaves[o.oferta_id], CodigoDaAnalise.CRITERIOS_DEMAIS)
            for o in plano.ofertas
        )
    for o in plano.ofertas:
        anterior = p.arm.buscar_fit(p.workspace_id, chaves[o.oferta_id])
        if anterior is None:
            faltam.append(o)
        else:
            _conferir_fit(p, plano, o, chaves[o.oferta_id], anterior)
            prontos[o.oferta_id] = _vigente(p, plano, anterior, p.agora())
    if faltam:
        prontos.update(_calcular(p, plano, faltam, chaves))
    return tuple(prontos[o.oferta_id] for o in plano.ofertas)


def _calcular(
    p: Passos, plano: Plano, ofertas: list[OfertaAnalisada], chaves: dict[str, str]
) -> dict[str, FitAvaliado]:
    def nulos(codigo: CodigoIA) -> dict[str, FitAvaliado]:
        return {
            o.oferta_id: _nulo(p, plano, o, chaves[o.oferta_id], codigo)
            for o in ofertas
        }

    bloqueio = _impedimento(p.ia)
    if bloqueio or p.ia is None:
        return nulos(bloqueio or CodigoDaAnalise.SEM_IA)
    if not plano.snapshot_ids:
        return nulos(CodigoDaAnalise.SEM_PAGINA)
    inicial = p._pagina(plano.snapshot_ids[0], plano.reaproveitados)
    if _venceu(p, inicial.snapshot.capturado_em, p.agora()):
        return nulos(CodigoDaAnalise.SEM_TRECHO)
    texto = _texto_inicial(p, inicial)
    if isinstance(texto, CodigoDaAnalise):
        return nulos(texto)
    sid = inicial.snapshot.snapshot_id
    lidas = {sid: replace(inicial, html="")}
    escolhidas = analise.escolher_paginas(
        (sid, texto), _extras(p, plano, inicial, lidas), _preparar_extra
    )
    resposta = _consultar(p, p.ia, plano, escolhidas, ofertas)
    if not isinstance(resposta, list):
        return nulos(resposta)
    return {
        o.oferta_id: _registrar_fit(p, plano, lidas, o, chaves[o.oferta_id], fit)
        for o, fit in zip(ofertas, resposta, strict=True)
    }


def _para_ia(entrada: EntradaDaAnalise) -> EntradaDaAnalise:
    o = entrada.oferta
    oferta = replace(
        o,
        nome=limpar_contatos(o.nome),
        categoria=limpar_contatos(o.categoria),
        descricao=limpar_contatos(o.descricao),
        criterios=tuple(limpar_contatos(c) for c in o.criterios),
    )
    claims = tuple(
        replace(s, valor_vigente=limpar_contatos(s.valor_vigente))
        for s in entrada.claims
    )
    return replace(entrada, oferta=oferta, claims=claims)


def _propor(
    p: Passos,
    calculo: FitAvaliado,
    entrada: EntradaDaAnalise,
    base: oportunidades.Oportunidade,
) -> tuple[CodigoIA, ResultadoDaProposicao | None]:
    bloqueio = _impedimento(p.ia)
    if bloqueio or p.ia is None:
        return bloqueio or CodigoDaAnalise.SEM_IA, None
    nota = calculo.fit.nota
    if calculo.fit.estado != "pontuado" or nota is None or nota < p.nota_minima:
        for motivo in (
            CodigoDaAnalise.SEM_SALDO,
            CodigoDaProposicao.FALHA_DO_PROVEDOR,
            CodigoDaAnalise.PAGINA_DE_ERRO,
            CodigoDaAnalise.SEM_PAGINA,
            CodigoDaAnalise.CRITERIOS_DEMAIS,
        ):
            if calculo.registro_do_fit.codigo == motivo:
                return motivo, None
        return CodigoDaAnalise.ABAIXO, None
    contatos = {s.claim.claim_id for s in entrada.claims if s.claim.campo in _CONTATOS}
    sinais = tuple(s.claim_id for s in base.sinais if s.claim_id not in contatos)
    if not sinais:
        return CodigoDaProposicao.SEM_SINAL, None
    if anterior := p.arm.resposta(entrada, calculo.registro_do_fit):
        return anterior.codigo, anterior
    # Contato não vai à IA: só o gravador o vê.
    segura = _para_ia(
        replace(
            entrada,
            claims=tuple(s for s in entrada.claims if s.claim.campo not in _CONTATOS),
        )
    )
    pedido = proposicao_ia.mensagem(segura, sinais)
    limite = 2 * proposicao_ia.reserva_por_tentativa(pedido)
    if not p.tokens.reservar(p.id, limite):
        return CodigoDaAnalise.SEM_SALDO, None
    resultado = proposicao_ia.propor(
        segura,
        limite_de_tokens=limite,
        tentativas=2,
        prazo=120,
        provedor=p.ia.provedor,
        modelo=p.ia.modelo,
        executar=p.ia.executar,
    )
    _acertar(p, resultado.tokens_reservados)
    return resultado.codigo, resultado
