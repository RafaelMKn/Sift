"""Dossiê da empresa (#328): o que o banco já grava sobre ela, com a Evidence de cada afirmação.

A leitura usa as portas e os serviços do Domínio, sempre com o Workspace do servidor. Valor que só
fonte restrita sustenta não sai daqui. O contrato está em `docs/engenharia/base-de-empresas.md`.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from pydantic import BaseModel, Field

from raio_x.empresas import Alvo
from raio_x.erros import ErroSift
from raio_x.evidencias import (
    ArmazenamentoEvidencias,
    EstadoClaim,
    EvidenciaDoClaim,
    LeituraDeObservacoes,
    ServicoEvidencias,
    SituacaoDoClaim,
    SituacaoPorPolitica,
    Veredito,
)
from raio_x.evidencias.estado import estado_antes_do_frescor, sustentam
from raio_x.evidencias.relevancia import normalizar
from raio_x.frescor import FrescorRecusado, PoliticaFrescor
from raio_x.mascara_cpf import mascarar_cpf_no_nome
from raio_x.oportunidades import (
    AnaliseGravada,
    ArmazenamentoOportunidades,
    ServicoOportunidades,
)
from raio_x.rubricas import rubrica_padrao

__all__ = [
    "BaseDoDossie",
    "Dossie",
    "EdicaoDoBriefing",
    "PortasDoDossie",
    "editar",
    "montar",
]

_OUTROS = "outros"
_ENDERECO = "endereco"


# ---------------------------------------------------------------------- portas
class _Empresas(Protocol):
    def ler_empresa(
        self, workspace_id: str, company_id: str, campos: Sequence[str]
    ) -> dict[str, list[dict[str, Any]]] | None: ...


class _Execucoes(Protocol):
    def obter_execucao(
        self, workspace_id: str, investigation_run_id: str
    ) -> dict[str, Any] | None: ...

    def listar_eventos(
        self, workspace_id: str, tipo_execucao: str, execucao_id: str
    ) -> list[dict[str, Any]]: ...


class PortasDoDossie(Protocol):
    """O armazenamento aberto para um pedido."""

    @property
    def empresas(self) -> _Empresas: ...
    @property
    def evidencias(self) -> ArmazenamentoEvidencias: ...
    @property
    def observacoes(self) -> LeituraDeObservacoes: ...
    @property
    def oportunidades(self) -> ArmazenamentoOportunidades: ...
    @property
    def execucao(self) -> _Execucoes: ...


def _sem_decisao(
    _company_id: str, _politica: PoliticaFrescor, _agora: datetime
) -> bool:
    """Sem a regra da página ligada, o endereço não sai."""
    return True


@dataclass(frozen=True, slots=True)
class BaseDoDossie:
    """`edicao_habilitada` fica desligada até haver a prova de eliminação do texto livre (#328)."""

    abrir: Callable[[], AbstractContextManager[PortasDoDossie]]
    ofertas: Callable[[], list[dict[str, Any]]]
    fonte_restrita: Callable[[str], bool]
    edicao_habilitada: bool = False
    #: A regra de endereço da página da empresa (#457); quem liga é `BaseDeEmpresas`.
    oculta_endereco: Callable[[str, PoliticaFrescor, datetime], bool] = _sem_decisao


# ---------------------------------------------------------------------- resposta
class EvidenciaDoDossie(BaseModel):
    evidence_id: str
    trecho: str | None = Field(description="Nulo quando a fonte é restrita.")
    endereco: str | None = Field(description="Nulo quando a fonte é restrita.")
    coletada_em: str
    restrita: bool
    sustenta: bool
    substituida: bool = Field(
        description="Uma coleta mais nova da mesma página tomou o lugar desta prova."
    )


class AfirmacaoDoDossie(BaseModel):
    claim_id: str
    establishment_id: str | None
    campo: str
    grupo: str = Field(description="Grupo da rubrica em que o campo está, ou `outros`.")
    estado: str
    natureza: str
    valor: str | None = Field(description="Nulo quando só fonte restrita o sustenta.")
    corrigido: bool
    evidencias: list[EvidenciaDoDossie]


class FatoDoBriefing(BaseModel):
    claim_id: str
    campo: str
    valor: str | None
    contraindica: bool
    corrigido_depois: bool


class EdicaoDeBriefing(BaseModel):
    autor: str
    motivo: str
    em: str
    texto: str


class BriefingDoDossie(BaseModel):
    versao: int
    criado_em: str
    fatos: list[FatoDoBriefing]
    hipoteses: list[str]
    perguntas: list[str]
    edicoes: list[EdicaoDeBriefing]


class ContraindicacaoDoDossie(BaseModel):
    descricao: str
    claim_ids: list[str]


class AnaliseDoDossie(BaseModel):
    oportunidade_id: str
    criada_em: str
    estado: str
    motivos: list[str]
    fit_estado: str
    fit_nota: int | None
    fit_evidencias: list[EvidenciaDoDossie]
    condicoes: list[str]
    contraindicacoes: list[ContraindicacaoDoDossie]
    briefing: BriefingDoDossie


class OfertaDoDossie(BaseModel):
    oferta_id: str
    nome: str | None = Field(description="Nulo quando a oferta saiu do Portfólio.")
    establishment_id: str | None
    analises: list[AnaliseDoDossie] = Field(
        description="Na ordem de gravação; a última é a vigente."
    )


class EventoDoDossie(BaseModel):
    investigacao: int = Field(description="Ordinal da investigação nesta empresa.")
    quando: str
    evento: str
    motivo: str | None


class Dossie(BaseModel):
    edicao_habilitada: bool
    afirmacoes: list[AfirmacaoDoDossie]
    ofertas: list[OfertaDoDossie]
    linha_do_tempo: list[EventoDoDossie]


class EdicaoDoBriefing(BaseModel):
    autor: str
    motivo: str
    texto: str


# ---------------------------------------------------------------------- leitura
def _sem_escrita(_politica: str) -> bool:
    raise ErroSift("A leitura do dossiê não grava Evidence.")


def _servicos(
    portas: PortasDoDossie, agora: Callable[[], datetime]
) -> tuple[ServicoEvidencias, ServicoOportunidades]:
    evidencias = ServicoEvidencias(
        portas.evidencias,
        portas.observacoes,
        fonte_restrita=_sem_escrita,
        agora=agora,
    )
    servico = ServicoOportunidades(portas.oportunidades, evidencias, agora=agora)
    return evidencias, servico


def _alvos(portas: PortasDoDossie, ws: str, company_id: str) -> list[Alvo] | None:
    linhas = portas.empresas.ler_empresa(ws, company_id, ("nome",))
    if linhas is None:
        return None
    unidades = (u["establishment_id"] for u in linhas["unidades"])
    return [Alvo("company", company_id)] + [Alvo("establishment", i) for i in unidades]


def _unidade(alvo: Alvo) -> str | None:
    return alvo.id if alvo.tipo == "establishment" else None


def _grupo_por_campo() -> dict[str, str]:
    return {
        normalizar(campo): grupo.nome
        for grupo in rubrica_padrao().grupos
        for eixo in grupo.eixos
        for campo in eixo.campos
    }


def _oculta(
    atuais: Sequence[EvidenciaDoClaim], historico: Sequence[EvidenciaDoClaim]
) -> bool:
    """Decide pelos apoios que dão o estado; sem nenhum, qualquer restrita do histórico oculta."""
    apoios = sustentam(atuais)
    if apoios:
        return all(v.evidencia.restrita for v in apoios)
    return any(v.evidencia.restrita for v in historico)


def _pela_politica(
    portas: PortasDoDossie,
    ws: str,
    vinculo: EvidenciaDoClaim,
    fonte_restrita: Callable[[str], bool],
) -> EvidenciaDoClaim:
    """A Evidence cuja política não libera a fonte vale como restrita (#414)."""
    snapshot = portas.observacoes.obter_snapshot(ws, vinculo.evidencia.snapshot_id)
    origem = snapshot and portas.observacoes.obter_ocorrencia(
        ws, snapshot["occurrence_id"]
    )
    # Só um `False` explícito libera; sem a origem, a fonte é desconhecida.
    if origem and fonte_restrita(str(origem["politica_fonte"])) is False:
        return vinculo
    return replace(vinculo, evidencia=replace(vinculo.evidencia, restrita=True))


def _evidencia(
    vinculo: EvidenciaDoClaim, oculta: bool, substituida: bool
) -> EvidenciaDoDossie:
    """De um valor oculto, nem a leitura antiga sai: o trecho dela o repetiria."""
    e = vinculo.evidencia
    aberta = not oculta and not e.restrita and e.trecho is not None
    return EvidenciaDoDossie(
        evidence_id=e.evidence_id,
        trecho=mascarar_cpf_no_nome(e.trecho or "") if aberta else None,
        endereco=mascarar_cpf_no_nome(e.url_origem) if aberta else None,
        coletada_em=e.coletada_em,
        restrita=not aberta,
        sustenta=vinculo.ref.relevancia is Veredito.SUSTENTA,
        substituida=substituida,
    )


@dataclass(slots=True)
class _Lidas:
    """O que as seções seguintes precisam das afirmações."""

    afirmacoes: list[AfirmacaoDoDossie]
    ocultas: set[str]
    evidencias: dict[str, EvidenciaDoDossie]
    snapshots: set[str]


def _ler_afirmacoes(
    portas: PortasDoDossie,
    servico: ServicoEvidencias,
    ws: str,
    alvos: list[Alvo],
    politica: PoliticaFrescor,
    fonte_restrita: Callable[[str], bool],
    *,
    sem_endereco: bool,
) -> _Lidas:
    lidas = _Lidas([], set(), {}, set())
    grupos = _grupo_por_campo()
    for alvo in alvos:
        for linha in portas.evidencias.listar_claims_do_alvo(ws, alvo.tipo, alvo.id):
            claim_id = linha["claim_id"]
            situacao = _situacao(servico, ws, claim_id, politica)
            vinculos = servico.evidencias_do_claim(ws, claim_id)
            atuais, historico = (
                [_pela_politica(portas, ws, v, fonte_restrita) for v in grupo]
                for grupo in (situacao.evidencias, vinculos)
            )
            campo = normalizar(situacao.claim.campo)
            _ler_afirmacao(
                situacao,
                atuais,
                historico,
                grupos,
                lidas,
                vedada=sem_endereco and campo == _ENDERECO,
            )
    _ocultar_em_todas(lidas)
    return lidas


def _ocultar_em_todas(lidas: _Lidas) -> None:
    """A mesma Evidence apoia mais de uma afirmação: oculta numa, não sai em nenhuma."""
    ocultas = {
        e.evidence_id: e for a in lidas.afirmacoes for e in a.evidencias if e.restrita
    }
    for a in lidas.afirmacoes:
        a.evidencias = [
            e.model_copy(update={"trecho": None, "endereco": None, "restrita": True})
            if e.evidence_id in ocultas
            else e
            for e in a.evidencias
        ]
        lidas.evidencias.update({e.evidence_id: e for e in a.evidencias})


def _situacao(
    servico: ServicoEvidencias, ws: str, claim_id: str, politica: PoliticaFrescor
) -> SituacaoPorPolitica | SituacaoDoClaim:
    try:
        return servico.situacao_por_politica(ws, claim_id, politica=politica)
    except FrescorRecusado:
        # Como na identidade: leitura que a política não sabe datar não está vencida.
        return servico.situacao(ws, claim_id, prazo=timedelta(days=36500))


def _estado(situado: EstadoClaim, atuais: Sequence[EvidenciaDoClaim]) -> EstadoClaim:
    """A regra do Domínio de novo, agora com o que a política diz dos apoios atuais."""
    apoios = sustentam(atuais)
    if not apoios:
        return situado
    conflito = situado is EstadoClaim.CONFLITANTE
    return estado_antes_do_frescor(apoios, conflito=conflito) or situado


def _ler_afirmacao(
    situacao: SituacaoPorPolitica | SituacaoDoClaim,
    atuais: Sequence[EvidenciaDoClaim],
    vinculos: Sequence[EvidenciaDoClaim],
    grupos: dict[str, str],
    lidas: _Lidas,
    *,
    vedada: bool,
) -> None:
    """`vedada` trata o valor como o de fonte restrita, seja qual for a fonte dele."""
    claim = situacao.claim
    claim_id = claim.claim_id
    oculta = vedada or _oculta(atuais, vinculos)
    estado = EstadoClaim.RESTRITO if vedada else _estado(situacao.estado, atuais)
    if oculta:
        lidas.ocultas.add(claim_id)
    vigentes = {v.ref.evidence_id for v in atuais}
    evidencias = [
        _evidencia(v, oculta, v.ref.evidence_id not in vigentes) for v in vinculos
    ]
    lidas.evidencias.update({e.evidence_id: e for e in evidencias})
    lidas.snapshots.update(v.evidencia.snapshot_id for v in vinculos)
    lidas.afirmacoes.append(
        AfirmacaoDoDossie(
            claim_id=claim_id,
            establishment_id=_unidade(claim.alvo),
            campo=claim.campo,
            grupo=grupos.get(normalizar(claim.campo), _OUTROS),
            estado=estado.value,
            natureza=claim.natureza.value,
            valor=None if oculta else mascarar_cpf_no_nome(situacao.valor_vigente),
            corrigido=situacao.valor_vigente != claim.valor,
            evidencias=evidencias,
        )
    )


def _briefing(analise: AnaliseGravada, ocultas: set[str]) -> BriefingDoDossie:
    b = analise.briefing
    return BriefingDoDossie(
        versao=b.versao,
        criado_em=b.criado_em,
        fatos=[
            FatoDoBriefing(
                claim_id=f.claim_id,
                campo=f.campo,
                valor=None if f.claim_id in ocultas else mascarar_cpf_no_nome(f.valor),
                contraindica=f.contraindica,
                corrigido_depois=f.corrigido_depois,
            )
            for f in b.fatos
        ],
        hipoteses=[mascarar_cpf_no_nome(h.texto) for h in b.hipoteses],
        perguntas=[mascarar_cpf_no_nome(p.texto) for p in b.perguntas],
        edicoes=[
            EdicaoDeBriefing(
                autor=mascarar_cpf_no_nome(e.autor),
                motivo=mascarar_cpf_no_nome(e.motivo),
                em=e.em,
                texto=mascarar_cpf_no_nome(e.texto_da_pessoa),
            )
            for e in b.edicoes
        ],
    )


def _analise(analise: AnaliseGravada, lidas: _Lidas) -> AnaliseDoDossie:
    o = analise.oportunidade
    return AnaliseDoDossie(
        oportunidade_id=o.oportunidade_id,
        criada_em=o.criada_em,
        estado=o.estado.value,
        motivos=[m.value for m in o.motivos],
        fit_estado=o.fit_estado,
        fit_nota=o.fit_nota,
        fit_evidencias=[
            lidas.evidencias[i]
            for i in analise.fit.evidence_ids
            if i in lidas.evidencias
        ],
        condicoes=[mascarar_cpf_no_nome(c) for c in o.condicoes],
        contraindicacoes=[
            ContraindicacaoDoDossie(
                descricao=mascarar_cpf_no_nome(c.descricao),
                claim_ids=[s.claim_id for s in c.citacoes],
            )
            for c in o.contraindicacoes
        ],
        briefing=_briefing(analise, lidas.ocultas),
    )


def _ofertas(
    portas: PortasDoDossie,
    servico: ServicoOportunidades,
    ws: str,
    alvos: list[Alvo],
    nomes: dict[str, str],
    lidas: _Lidas,
) -> list[OfertaDoDossie]:
    do_alvo = {(a.tipo, a.id) for a in alvos}
    pares = sorted(
        {
            (v["alvo_tipo"], v["alvo_id"], v["oferta_id"])
            for v in portas.oportunidades.listar_vigentes(ws)
            if (v["alvo_tipo"], v["alvo_id"]) in do_alvo
        }
    )
    return [
        OfertaDoDossie(
            oferta_id=oferta_id,
            nome=nomes.get(oferta_id),
            establishment_id=_unidade(Alvo(tipo, alvo_id)),
            analises=[
                _analise(a, lidas)
                for a in servico.historico(ws, Alvo(tipo, alvo_id), oferta_id)
            ],
        )
        for tipo, alvo_id, oferta_id in pares
    ]


def _motivo(evento: dict[str, Any]) -> str | None:
    """Só os códigos de vocabulário fechado da carga; o resto dela não sai."""
    carga = evento.get("carga") or {}
    valor = carga.get("motivo") or carga.get("codigo")
    return valor if isinstance(valor, str) else None


def _linha_do_tempo(
    portas: PortasDoDossie, ws: str, snapshots: set[str]
) -> list[EventoDoDossie]:
    """As investigações que deixaram Evidence: a origem de cada Snapshot diz qual foi."""
    execucoes: set[str] = set()
    for snapshot_id in snapshots:
        snapshot = portas.observacoes.obter_snapshot(ws, snapshot_id)
        if snapshot is None:
            continue
        origem = portas.observacoes.obter_ocorrencia(ws, snapshot["occurrence_id"])
        if origem and portas.execucao.obter_execucao(ws, origem["execucao"]):
            execucoes.add(origem["execucao"])
    por_execucao = [
        portas.execucao.listar_eventos(ws, "investigation_run", e) for e in execucoes
    ]
    por_execucao.sort(key=lambda eventos: eventos[0]["ts"] if eventos else "")
    return [
        EventoDoDossie(
            investigacao=ordinal,
            quando=e["ts"],
            evento=e["evento"],
            motivo=_motivo(e),
        )
        for ordinal, eventos in enumerate(por_execucao, start=1)
        for e in eventos
    ]


def montar(
    base: BaseDoDossie,
    workspace_id: str,
    company_id: str,
    *,
    politica: PoliticaFrescor,
    agora: Callable[[], datetime],
) -> Dossie | None:
    """O dossiê, ou `None` se a empresa não é deste Workspace."""
    nomes = {o["id"]: o["nome"] for o in base.ofertas()}
    sem_endereco = base.oculta_endereco(company_id, politica, agora())
    with base.abrir() as portas:
        alvos = _alvos(portas, workspace_id, company_id)
        if alvos is None:
            return None
        evidencias, oportunidades = _servicos(portas, agora)
        lidas = _ler_afirmacoes(
            portas,
            evidencias,
            workspace_id,
            alvos,
            politica,
            base.fonte_restrita,
            sem_endereco=sem_endereco,
        )
        return Dossie(
            edicao_habilitada=base.edicao_habilitada,
            afirmacoes=lidas.afirmacoes,
            ofertas=_ofertas(portas, oportunidades, workspace_id, alvos, nomes, lidas),
            linha_do_tempo=_linha_do_tempo(portas, workspace_id, lidas.snapshots),
        )


def editar(
    base: BaseDoDossie,
    workspace_id: str,
    company_id: str,
    oportunidade_id: str,
    edicao: EdicaoDoBriefing,
    *,
    agora: Callable[[], datetime],
) -> bool:
    """Acrescenta a versão; `False` se a análise não é desta empresa neste Workspace."""
    with base.abrir() as portas:
        alvos = _alvos(portas, workspace_id, company_id)
        if alvos is None:
            return False
        _, oportunidades = _servicos(portas, agora)
        analise = oportunidades.obter(workspace_id, oportunidade_id)
        if analise is None or analise.oportunidade.alvo not in alvos:
            return False
        oportunidades.editar_briefing(
            workspace_id,
            oportunidade_id,
            autor=mascarar_cpf_no_nome(edicao.autor),
            motivo=mascarar_cpf_no_nome(edicao.motivo),
            texto_da_pessoa=mascarar_cpf_no_nome(edicao.texto),
        )
        return True
