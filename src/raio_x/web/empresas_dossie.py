"""Dossiê da empresa (#328): o que o banco já grava sobre ela, com a Evidence de cada afirmação.

A leitura usa as portas e os serviços do Domínio, sempre com o Workspace do servidor. Valor que só
fonte restrita sustenta não sai daqui, e, quando a regra da página oculta o endereço, nem o texto que
pareça trazê-lo (#459). As investigações da empresa vêm de uma consulta própria (#511). O contrato
está em `docs/engenharia/base-de-empresas.md`.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from pydantic import BaseModel, Field

from raio_x.empresas import Alvo
from raio_x.erros import ErroSift
from raio_x.evidencias import (
    ArmazenamentoEvidencias,
    EstadoClaim,
    Evidence,
    EvidenciaDoClaim,
    LeituraDeObservacoes,
    ServicoEvidencias,
    SituacaoDoClaim,
    SituacaoPorPolitica,
    Veredito,
)
from raio_x.evidencias.estado import estado_antes_do_frescor, sustentam
from raio_x.evidencias.relevancia import normalizar
from raio_x.exportar.endereco import parece_endereco
from raio_x.frescor import FrescorRecusado, PoliticaFrescor
from raio_x.mascara_cpf import mascarar_cpf_no_nome
from raio_x.oportunidades import (
    AnaliseGravada,
    ArmazenamentoOportunidades,
    ServicoOportunidades,
)
from raio_x.rubricas import TipoDeNegocio, avaliar_cobertura, rubrica_padrao
from raio_x.web.empresas_contatos import (
    CONTATOS,
    TEXTO_BLOQUEADO,
    ContatosBloqueados,
)

__all__ = [
    "AvaliacaoDoAlvo",
    "BaseDoDossie",
    "Dossie",
    "EdicaoDoBriefing",
    "PortasDoDossie",
    "editar",
    "montar",
    "texto_livre",
]

_OUTROS = "outros"
_ENDERECO = "endereco"
_TEXTO_OCULTO = "Texto oculto: pode conter o endereço."


# ---------------------------------------------------------------------- portas
class _Empresas(Protocol):
    def ler_empresa(
        self, workspace_id: str, company_id: str, campos: Sequence[str]
    ) -> dict[str, list[dict[str, Any]]] | None: ...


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


def _sem_decisao(
    _company_id: str, _politica: PoliticaFrescor, _agora: datetime
) -> bool:
    """Sem a regra da página ligada, o endereço não sai."""
    return True


def _sem_investigacoes(
    _portas: "PortasDoDossie", _ws: str, _company_id: str, _snapshots: list[str]
) -> tuple[int, list[dict[str, Any]]]:
    """Sem a porta ligada, nenhuma."""
    return 0, []


@dataclass(frozen=True, slots=True)
class AvaliacaoDoAlvo:
    """O que a análise gravou de um alvo: a leitura da qualificação e o tipo de negócio."""

    alvo: Alvo
    qualificacao: dict[str, Any]
    tipo_negocio: str | None
    #: Os domínios dos Snapshots da preparação, conferidos nos bloqueios como o gate faz (#511).
    dominios_do_site: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BaseDoDossie:
    """`edicao_habilitada` fica desligada até haver a prova de eliminação do texto livre (#328)."""

    abrir: Callable[[], AbstractContextManager[PortasDoDossie]]
    ofertas: Callable[[], list[dict[str, Any]]]
    fonte_restrita: Callable[[str], bool]
    edicao_habilitada: bool = False
    #: A regra de endereço da página da empresa (#457); quem liga é `BaseDeEmpresas`.
    oculta_endereco: Callable[[str, PoliticaFrescor, datetime], bool] = _sem_decisao
    #: A qualificação vigente de cada alvo (#431), lida no armazenamento aberto do pedido.
    avaliar: (
        Callable[[PortasDoDossie, str, list[Alvo], datetime], list[AvaliacaoDoAlvo]]
        | None
    ) = None
    #: Os contatos bloqueados da empresa (`workspace_id`, `company_id`); `None`: nenhum.
    bloqueados: Callable[[str, str], ContatosBloqueados | None] | None = None
    #: Quantas investigações a empresa tem e as 20 mais novas (#511), no armazenamento aberto do
    #: pedido. Recebe o Workspace, a empresa e os Snapshots das afirmações.
    investigacoes: Callable[
        [PortasDoDossie, str, str, list[str]], tuple[int, list[dict[str, Any]]]
    ] = _sem_investigacoes


# ---------------------------------------------------------------------- resposta
class EvidenciaDoDossie(BaseModel):
    evidence_id: str
    trecho: str | None = Field(description="Nulo quando a prova sai como restrita.")
    endereco: str | None = Field(description="Nulo quando a prova sai como restrita.")
    coletada_em: str
    restrita: bool
    sustenta: bool
    substituida: bool = Field(
        description="Uma coleta mais nova da mesma página tomou o lugar desta prova."
    )
    contato_bloqueado: bool = Field(
        default=False, description="Oculta porque traz um contato bloqueado."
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
    contato_bloqueado: bool = Field(
        default=False, description="O valor é um contato bloqueado e não sai."
    )


class FatoDoBriefing(BaseModel):
    claim_id: str
    campo: str
    valor: str | None
    contraindica: bool
    corrigido_depois: bool
    contato_bloqueado: bool = False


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


class CriterioDoDossie(BaseModel):
    posicao: int
    criterio: str
    situacao: str = Field(description="`atende`, `nao_atende` ou `sem_informacao`.")
    evidencia: EvidenciaDoDossie | None = Field(description="Nula em `sem_informacao`.")


class AnaliseDoDossie(BaseModel):
    oportunidade_id: str
    criada_em: str
    estado: str
    motivos: list[str]
    fit_estado: str
    fit_nota: int | None
    fit_evidencias: list[EvidenciaDoDossie]
    fit_criterios: list[CriterioDoDossie] = Field(
        default_factory=list, description="Vazia nas análises antigas."
    )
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


class DescarteDaInvestigacao(BaseModel):
    decisao: str = Field(description="`descartada` ou `negada`.")
    codigo: str
    quantidade: int


class InvestigacaoDoDossie(BaseModel):
    numero: int = Field(description="Ordem nesta empresa; 1 é a mais antiga.")
    investigation_run_id: str
    original_id: str | None = Field(
        description="A investigação que o Atualizar aceita: ela mesma ou, na atualização, a"
        " original. Nulo quando não há o que atualizar."
    )
    prospecting_run_id: str | None
    tipo: str = Field(description="`prospeccao`, `avulsa`, `atualizacao` ou `migrada`.")
    estado: str = Field(
        description="`na_fila`, `rodando`, `pausando`, `pausada`, `cancelando`, `cancelada`,"
        " `concluida` ou `falhou`."
    )
    data: str | None = Field(
        description="Quando foi criada; na migrada, quando começou. Nulo sem data legível."
    )
    descartes: list[DescarteDaInvestigacao] = Field(
        description="Pistas descartadas ou negadas; vazia quando nada foi gravado."
    )


class EventoDoDossie(BaseModel):
    investigacao: int = Field(description="Ordinal da investigação nesta empresa.")
    quando: str
    evento: str
    motivo: str | None


class GateDoDossie(BaseModel):
    """Códigos como a qualificação os grava; a tela traduz e tolera um que não conheça."""

    gate: str
    resultado: str
    codigo: str
    acao: str | None


class GatesDaOferta(BaseModel):
    oferta_id: str
    nome: str | None
    establishment_id: str | None
    estado: str
    motivos_de_stale: list[str]
    gates: list[GateDoDossie]
    bloqueio_ativo: bool = Field(
        description="Há agora um bloqueio na empresa, na unidade, no domínio do site ou num"
        " telefone ou e-mail do alvo. Os gates seguem como foram gravados."
    )


class CoberturaDoGrupo(BaseModel):
    grupo: str
    cobertos: int | None = Field(description="Nulo quando não há o que medir.")
    aplicaveis: int | None


class CoberturaDoAlvo(BaseModel):
    establishment_id: str | None
    tipo_negocio: str | None = Field(
        description="Nulo quando não foi gravado: a cobertura fica indisponível."
    )
    grupos: list[CoberturaDoGrupo]


class Dossie(BaseModel):
    edicao_habilitada: bool
    afirmacoes: list[AfirmacaoDoDossie]
    ofertas: list[OfertaDoDossie]
    linha_do_tempo: list[EventoDoDossie]
    gates: list[GatesDaOferta] | None = Field(
        default=None, description="Nulo quando a qualificação não está ligada."
    )
    cobertura: list[CoberturaDoAlvo] | None = None
    investigacoes: list[InvestigacaoDoDossie] = Field(
        description="As 20 mais novas, da mais nova à mais antiga."
    )
    investigacoes_total: int = Field(description="Quantas há, antes do corte.")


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


@dataclass(frozen=True, slots=True)
class _Regra:
    """O que a regra de endereço da página manda esconder; sem ela valendo, nada (#459)."""

    vale: bool
    enderecos: tuple[str, ...] = field(default=(), repr=False)
    contatos: ContatosBloqueados | None = None
    unidades: tuple[str, ...] = ()

    def contato(self, unidade: str | None, campo: str, valor: str) -> bool:
        """Valor de contato bloqueado, ou texto de outro campo que traz um."""
        if self.contatos is None:
            return False
        if normalizar(campo) in CONTATOS:
            return self.contatos.contato(unidade, normalizar(campo), valor)
        return self.contatos.no_texto(valor, unidades=self.unidades)

    def contato_na_prova(self, *textos: str | None) -> bool:
        return self.contatos is not None and any(
            self.contatos.no_texto(t, dominios=False, unidades=self.unidades)
            for t in textos
            if t
        )

    def veda(self, texto: str | None) -> bool:
        return self.vale and parece_endereco(texto, self.enderecos)

    def veda_o_valor(self, campo: str, valor: str) -> bool:
        return self.vale and (normalizar(campo) == _ENDERECO or self.veda(valor))

    def texto(self, texto: str) -> str:
        if self.contatos is not None and self.contatos.no_texto(
            texto, unidades=self.unidades
        ):
            return TEXTO_BLOQUEADO
        return _TEXTO_OCULTO if self.veda(texto) else mascarar_cpf_no_nome(texto)


def _das_afirmacoes(portas: PortasDoDossie, ws: str, alvo: Alvo) -> list[str]:
    """O valor e as correções de cada Claim de endereço, de fonte aberta ou restrita."""
    valores: list[str] = []
    for linha in portas.evidencias.listar_claims_do_alvo(ws, alvo.tipo, alvo.id):
        if normalizar(linha["campo"]) == _ENDERECO:
            revisoes = portas.evidencias.listar_revisoes(ws, linha["claim_id"])
            valores.append(linha["valor"])
            valores += [r["valor_corrigido"] for r in revisoes]
    return valores


def _enderecos(
    portas: PortasDoDossie, ws: str, company_id: str, alvos: list[Alvo]
) -> tuple[str, ...]:
    """Todo endereço guardado ou lido da empresa e das unidades. Só serve para comparar."""
    do_alvo = {(a.tipo, a.id) for a in alvos}
    linhas = portas.empresas.ler_empresa(ws, company_id, (_ENDERECO,)) or {
        "unidades": [],
        "leituras": [],
    }
    valores = [u["endereco"] for u in linhas["unidades"]]
    valores += [
        o["valor"]
        for o in linhas["leituras"]
        if (o["alvo_tipo"], o["alvo_id"]) in do_alvo
    ]
    for alvo in alvos:
        valores += _das_afirmacoes(portas, ws, alvo)
    return tuple(v for v in valores if v)


def _oculta(
    atuais: Sequence[EvidenciaDoClaim], historico: Sequence[EvidenciaDoClaim]
) -> bool:
    """Decide pelos apoios que dão o estado; sem nenhum, qualquer restrita do histórico oculta."""
    apoios = sustentam(atuais)
    if apoios:
        return all(v.evidencia.restrita for v in apoios)
    return any(v.evidencia.restrita for v in historico)


class _Fontes:
    """O que a política diz de cada página, lida uma vez por pedido."""

    def __init__(
        self,
        portas: PortasDoDossie,
        ws: str,
        fonte_restrita: Callable[[str], bool],
    ) -> None:
        self._observacoes = portas.observacoes
        self._ws = ws
        self._fonte_restrita = fonte_restrita
        self._liberadas: dict[str, bool] = {}

    def pela_politica(self, evidencia: Evidence) -> Evidence:
        """A Evidence cuja política não libera a fonte vale como restrita (#414)."""
        snapshot_id = evidencia.snapshot_id
        if snapshot_id not in self._liberadas:
            snapshot = self._observacoes.obter_snapshot(self._ws, snapshot_id)
            origem = snapshot and self._observacoes.obter_ocorrencia(
                self._ws, snapshot["occurrence_id"]
            )
            # Só um `False` explícito libera; sem a origem, a fonte é desconhecida.
            self._liberadas[snapshot_id] = origem is not None and (
                self._fonte_restrita(str(origem["politica_fonte"])) is False
            )
        if self._liberadas[snapshot_id]:
            return evidencia
        return replace(evidencia, restrita=True)


def _evidencia(
    e: Evidence, *, sustenta: bool, oculta: bool, substituida: bool, regra: _Regra
) -> EvidenciaDoDossie:
    """De um valor oculto, nem a leitura antiga sai: o trecho dela o repetiria."""
    aberta = not oculta and not e.restrita and e.trecho is not None
    aberta = aberta and not regra.veda(e.trecho) and not regra.veda(e.url_origem)
    bloqueada = regra.contato_na_prova(e.trecho, e.url_origem)
    aberta = aberta and not bloqueada
    return EvidenciaDoDossie(
        evidence_id=e.evidence_id,
        trecho=mascarar_cpf_no_nome(e.trecho or "") if aberta else None,
        endereco=mascarar_cpf_no_nome(e.url_origem) if aberta else None,
        coletada_em=e.coletada_em,
        restrita=not aberta,
        sustenta=sustenta,
        substituida=substituida,
        contato_bloqueado=bloqueada,
    )


@dataclass(slots=True)
class _Lidas:
    """O que as seções seguintes precisam das afirmações."""

    afirmacoes: list[AfirmacaoDoDossie]
    ocultas: set[str]
    evidencias: dict[str, EvidenciaDoDossie]
    snapshots: set[str]
    #: Cada Evidence lida neste pedido, como o banco a guarda.
    gravadas: dict[str, Evidence] = field(default_factory=dict)
    #: As situações de cada alvo, para a cobertura por rubrica.
    situacoes: dict[Alvo, list[SituacaoDoClaim]] = field(default_factory=dict)


def _ler_afirmacoes(
    portas: PortasDoDossie,
    servico: ServicoEvidencias,
    ws: str,
    alvos: list[Alvo],
    politica: PoliticaFrescor,
    fontes: _Fontes,
    *,
    regra: _Regra,
) -> _Lidas:
    lidas = _Lidas([], set(), {}, set())
    grupos = _grupo_por_campo()
    for alvo in alvos:
        for linha in portas.evidencias.listar_claims_do_alvo(ws, alvo.tipo, alvo.id):
            claim_id = linha["claim_id"]
            situacao = _situacao(servico, ws, claim_id, politica)
            lidas.situacoes.setdefault(alvo, []).append(situacao)
            vinculos = servico.evidencias_do_claim(ws, claim_id)
            lidas.gravadas.update(
                {v.evidencia.evidence_id: v.evidencia for v in vinculos}
            )
            atuais, historico = (
                [replace(v, evidencia=fontes.pela_politica(v.evidencia)) for v in grupo]
                for grupo in (situacao.evidencias, vinculos)
            )
            _ler_afirmacao(situacao, atuais, historico, grupos, lidas, regra=regra)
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
    regra: _Regra,
) -> None:
    """O valor vedado pela regra sai como o de fonte restrita, seja qual for a fonte dele."""
    claim = situacao.claim
    vedada = regra.veda_o_valor(claim.campo, situacao.valor_vigente)
    claim_id = claim.claim_id
    unidade = _unidade(claim.alvo)
    bloqueado = regra.contato(unidade, claim.campo, situacao.valor_vigente)
    oculta = vedada or bloqueado or _oculta(atuais, vinculos)
    estado = EstadoClaim.RESTRITO if vedada else _estado(situacao.estado, atuais)
    if oculta:
        lidas.ocultas.add(claim_id)
    vigentes = {v.ref.evidence_id for v in atuais}
    evidencias = [
        _evidencia(
            v.evidencia,
            sustenta=v.ref.relevancia is Veredito.SUSTENTA,
            oculta=oculta,
            substituida=v.ref.evidence_id not in vigentes,
            regra=regra,
        )
        for v in vinculos
    ]
    lidas.evidencias.update({e.evidence_id: e for e in evidencias})
    lidas.snapshots.update(v.evidencia.snapshot_id for v in vinculos)
    lidas.afirmacoes.append(
        AfirmacaoDoDossie(
            claim_id=claim_id,
            establishment_id=unidade,
            campo=claim.campo,
            grupo=grupos.get(normalizar(claim.campo), _OUTROS),
            estado=estado.value,
            natureza=claim.natureza.value,
            valor=None if oculta else mascarar_cpf_no_nome(situacao.valor_vigente),
            corrigido=situacao.valor_vigente != claim.valor,
            evidencias=evidencias,
            contato_bloqueado=bloqueado,
        )
    )


def _fato(
    fato: Any, unidade: str | None, lidas: _Lidas, regra: _Regra
) -> FatoDoBriefing:
    """O briefing guarda o valor da análise, que pode não ser mais o da afirmação."""
    bloqueado = regra.contato(unidade, fato.campo, fato.valor)
    oculto = (
        bloqueado
        or fato.claim_id in lidas.ocultas
        or regra.veda_o_valor(fato.campo, fato.valor)
    )
    return FatoDoBriefing(
        claim_id=fato.claim_id,
        campo=fato.campo,
        valor=None if oculto else mascarar_cpf_no_nome(fato.valor),
        contraindica=fato.contraindica,
        corrigido_depois=fato.corrigido_depois,
        contato_bloqueado=bloqueado,
    )


def _briefing(
    analise: AnaliseGravada, lidas: _Lidas, regra: _Regra
) -> BriefingDoDossie:
    b = analise.briefing
    return BriefingDoDossie(
        versao=b.versao,
        criado_em=b.criado_em,
        fatos=[
            _fato(f, _unidade(analise.oportunidade.alvo), lidas, regra) for f in b.fatos
        ],
        hipoteses=[regra.texto(h.texto) for h in b.hipoteses],
        perguntas=[regra.texto(p.texto) for p in b.perguntas],
        edicoes=[
            EdicaoDeBriefing(
                autor=regra.texto(e.autor),
                motivo=regra.texto(e.motivo),
                em=e.em,
                texto=regra.texto(e.texto_da_pessoa),
            )
            for e in b.edicoes
        ],
    )


def _trecho_na_pagina_de_origem(e: Evidence) -> tuple[str, str]:
    """O mesmo trecho da mesma página, qualquer que seja o identificador."""
    return (e.url_origem, e.trecho_sha256)


def _das_notas(
    servico: ServicoEvidencias,
    ws: str,
    analises: list[AnaliseGravada],
    lidas: _Lidas,
    fontes: _Fontes,
    regra: _Regra,
) -> dict[str, EvidenciaDoDossie]:
    """As Evidences que a nota de cada análise cita, ligadas ou não a uma afirmação.

    O que sai oculto numa afirmação sai oculto na nota.
    """
    ocultas = {i for i, e in lidas.evidencias.items() if e.restrita}
    trechos = {_trecho_na_pagina_de_origem(lidas.gravadas[i]) for i in ocultas}
    citadas: dict[str, None] = {}
    for a in analises:
        citadas.update(dict.fromkeys(a.fit.evidence_ids))
        citadas.update(
            dict.fromkeys(
                c.evidence_id
                for c in a.oportunidade.fit_criterios
                if c.evidence_id is not None
            )
        )
    saida = {}
    for evidence_id in citadas:
        e = lidas.gravadas.get(evidence_id) or servico.obter_evidencia(ws, evidence_id)
        if e is None:
            continue
        oculta = evidence_id in ocultas or _trecho_na_pagina_de_origem(e) in trechos
        # Ligada a uma afirmação, a Evidence leva as marcas lidas lá.
        lida = lidas.evidencias.get(evidence_id)
        if lida is None:
            saida[evidence_id] = _evidencia(
                fontes.pela_politica(e),
                sustenta=True,
                oculta=oculta,
                substituida=False,
                regra=regra,
            )
        elif oculta:
            saida[evidence_id] = lida.model_copy(
                update={"trecho": None, "endereco": None, "restrita": True}
            )
        else:
            saida[evidence_id] = lida
    return saida


def _analise(
    analise: AnaliseGravada,
    notas: dict[str, EvidenciaDoDossie],
    lidas: _Lidas,
    regra: _Regra,
) -> AnaliseDoDossie:
    o = analise.oportunidade
    return AnaliseDoDossie(
        oportunidade_id=o.oportunidade_id,
        criada_em=o.criada_em,
        estado=o.estado.value,
        motivos=[m.value for m in o.motivos],
        fit_estado=o.fit_estado,
        fit_nota=o.fit_nota,
        fit_evidencias=[notas[i] for i in analise.fit.evidence_ids if i in notas],
        fit_criterios=[
            CriterioDoDossie(
                posicao=posicao,
                criterio=regra.texto(c.texto),
                situacao=c.situacao,
                evidencia=None if c.evidence_id is None else notas.get(c.evidence_id),
            )
            for posicao, c in enumerate(o.fit_criterios, 1)
        ],
        condicoes=[regra.texto(c) for c in o.condicoes],
        contraindicacoes=[
            ContraindicacaoDoDossie(
                descricao=regra.texto(c.descricao),
                claim_ids=[s.claim_id for s in c.citacoes],
            )
            for c in o.contraindicacoes
        ],
        briefing=_briefing(analise, lidas, regra),
    )


def _ofertas(
    servico: ServicoOportunidades,
    evidencias: ServicoEvidencias,
    ws: str,
    alvos: list[Alvo],
    nomes: dict[str, str],
    lidas: _Lidas,
    fontes: _Fontes,
    regra: _Regra,
) -> list[OfertaDoDossie]:
    """Só o que é desta empresa: um alvo e uma oferta do Portfólio por leitura (#431).

    O Portfólio arquiva e não apaga, então `nomes`, com as arquivadas, cobre toda oferta.
    """
    historicos = [
        (alvo, oferta_id, nome, analises)
        for alvo in alvos
        for oferta_id, nome in sorted(nomes.items())
        if (analises := servico.historico(ws, alvo, oferta_id))
    ]
    todas = [a for *_, analises in historicos for a in analises]
    notas = _das_notas(evidencias, ws, todas, lidas, fontes, regra)
    return [
        OfertaDoDossie(
            oferta_id=oferta_id,
            nome=nome,
            establishment_id=_unidade(alvo),
            analises=[_analise(a, notas, lidas, regra) for a in analises],
        )
        for alvo, oferta_id, nome, analises in historicos
    ]


def _bloqueio_ativo(
    a: AvaliacaoDoAlvo,
    bloqueados: ContatosBloqueados | None,
    situacoes: dict[Alvo, list[SituacaoDoClaim]],
) -> bool:
    """Os bloqueios de agora, pela regra do gate (#511): os gates gravados não mudam."""
    if bloqueados is None:
        return False
    # Como o gate: só `telefone` e `email`, o valor lido e o corrigido.
    contatos = [
        (s.claim.campo, valor)
        for s in situacoes.get(a.alvo, [])
        if s.claim.campo in ("telefone", "email")
        for valor in (s.claim.valor, s.valor_vigente)
    ]
    return bloqueados.no_gate(_unidade(a.alvo), contatos, a.dominios_do_site)


def _gates(
    avaliacoes: list[AvaliacaoDoAlvo],
    nomes: dict[str, str],
    bloqueados: ContatosBloqueados | None,
    situacoes: dict[Alvo, list[SituacaoDoClaim]],
) -> list[GatesDaOferta]:
    saida = []
    for a in avaliacoes:
        bloqueio = _bloqueio_ativo(a, bloqueados, situacoes)
        for oferta in a.qualificacao["ofertas"]:
            saida.append(
                GatesDaOferta(
                    nome=nomes.get(oferta["oferta_id"]),
                    establishment_id=_unidade(a.alvo),
                    bloqueio_ativo=bloqueio,
                    **{
                        c: oferta[c]
                        for c in ("oferta_id", "estado", "motivos_de_stale", "gates")
                    },
                )
            )
    return saida


def _tipo_gravado(valor: str | None) -> TipoDeNegocio | None:
    return next((t for t in TipoDeNegocio if t.value == valor), None)


def _cobertura(
    alvos: list[Alvo], avaliacoes: list[AvaliacaoDoAlvo], lidas: _Lidas
) -> list[CoberturaDoAlvo]:
    """Por alvo que tem afirmação ou análise. Sem tipo de negócio, sem número, nunca zero."""
    tipos = {a.alvo: a.tipo_negocio for a in avaliacoes}
    saida = []
    for alvo in alvos:
        if alvo not in tipos and alvo not in lidas.situacoes:
            continue
        tipo = _tipo_gravado(tipos.get(alvo))
        medidas: dict[str, tuple[int, int] | None] = {}
        if tipo is not None:
            avaliada = avaliar_cobertura(tipo, lidas.situacoes.get(alvo, []))
            medidas = {g.nome: g.cobertura for g in avaliada.grupos}
        grupos = []
        for grupo in rubrica_padrao().grupos:
            medida = medidas.get(grupo.nome)
            grupos.append(
                CoberturaDoGrupo(
                    grupo=grupo.nome,
                    cobertos=None if medida is None else medida[0],
                    aplicaveis=None if medida is None else medida[1],
                )
            )
        saida.append(
            CoberturaDoAlvo(
                establishment_id=_unidade(alvo),
                tipo_negocio=None if tipo is None else tipo.value,
                grupos=grupos,
            )
        )
    return saida


def _motivo(evento: dict[str, Any]) -> str | None:
    """Só os códigos de vocabulário fechado da carga; o resto dela não sai."""
    carga = evento.get("carga") or {}
    valor = carga.get("motivo") or carga.get("codigo")
    return valor if isinstance(valor, str) else None


def _linha_do_tempo(investigacoes: list[dict[str, Any]]) -> list[EventoDoDossie]:
    """Execução e parada das investigações listadas, da mais antiga à mais nova (#511)."""
    return [
        EventoDoDossie(
            investigacao=i["numero"],
            quando=e["ts"],
            evento=e["evento"],
            motivo=_motivo(e),
        )
        for i in reversed(investigacoes)
        for e in i["eventos"]
    ]


def _regra(
    base: BaseDoDossie,
    portas: PortasDoDossie,
    ws: str,
    company_id: str,
    alvos: list[Alvo],
    sem_endereco: bool,
) -> _Regra:
    enderecos = _enderecos(portas, ws, company_id, alvos) if sem_endereco else ()
    bloqueados = base.bloqueados and base.bloqueados(ws, company_id)
    unidades = tuple(a.id for a in alvos if a.tipo == "establishment")
    return _Regra(sem_endereco, enderecos, bloqueados, unidades)


def texto_livre(
    base: BaseDoDossie,
    workspace_id: str,
    company_id: str,
    *,
    politica: PoliticaFrescor,
    agora: Callable[[], datetime],
) -> Callable[[str], str] | None:
    """A regra do texto livre do dossiê, para um texto de fora dele (#511): o nome e o motivo da
    confirmação de site. Contato bloqueado e endereço saem ocultos; o CPF, mascarado. `None` se a
    empresa não é deste Workspace."""
    sem_endereco = base.oculta_endereco(company_id, politica, agora())
    with base.abrir() as portas:
        alvos = _alvos(portas, workspace_id, company_id)
        if alvos is None:
            return None
        regra = _regra(base, portas, workspace_id, company_id, alvos, sem_endereco)
        return regra.texto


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
        regra = _regra(base, portas, workspace_id, company_id, alvos, sem_endereco)
        fontes = _Fontes(portas, workspace_id, base.fonte_restrita)
        lidas = _ler_afirmacoes(
            portas,
            evidencias,
            workspace_id,
            alvos,
            politica,
            fontes,
            regra=regra,
        )
        avaliacoes = base.avaliar and base.avaliar(portas, workspace_id, alvos, agora())
        total, investigacoes = base.investigacoes(
            portas, workspace_id, company_id, sorted(lidas.snapshots)
        )
        return Dossie(
            gates=None
            if avaliacoes is None
            else _gates(avaliacoes, nomes, regra.contatos, lidas.situacoes),
            cobertura=None
            if avaliacoes is None
            else _cobertura(alvos, avaliacoes, lidas),
            edicao_habilitada=base.edicao_habilitada,
            afirmacoes=lidas.afirmacoes,
            ofertas=_ofertas(
                oportunidades,
                evidencias,
                workspace_id,
                alvos,
                nomes,
                lidas,
                fontes,
                regra,
            ),
            linha_do_tempo=_linha_do_tempo(investigacoes),
            investigacoes=[
                InvestigacaoDoDossie.model_validate(i) for i in investigacoes
            ],
            investigacoes_total=total,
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
