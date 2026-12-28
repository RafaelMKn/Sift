"""Monta a entrada dos oito gates a partir do que a análise já gravou (#428).

Função pura: não lê banco, não usa rede e não grava nada. Quem chama entrega os Claims na
situação atual, o que sobrou da análise e a chave da marca de contato. O contrato está em
`docs/engenharia/gates-da-qualificacao.md`.

Nada aqui escreve contato, CNPJ ou chave em log, erro ou `repr`.
"""

import hashlib
import hmac
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import cast

from raio_x.empresas import Alvo, IdentidadeInvalida, normalizar_cnpj
from raio_x.erros import MARCADOR_DE_CONTATO_APAGADO, ErroSift
from raio_x.evidencias.tipos import (
    EstadoClaim,
    Evidence,
    Natureza,
    SituacaoPorPolitica,
    Veredito,
)
from raio_x.execucao import criterios_icp
from raio_x.frescor import PoliticaFrescor
from raio_x.listas import (
    Bloqueio,
    ContatosDoAlvo,
    ListaRecusada,
    TipoDeBloqueio,
    tipos_bloqueados,
)
from raio_x.listas.normalizacao import (
    normalizar_dominio,
    normalizar_email,
    normalizar_telefone,
)
from raio_x.oportunidades import (
    EstadoDaOportunidade,
    FitDaOferta,
    Oportunidade,
    OportunidadeRecusada,
    montar_briefing,
)
from raio_x.oportunidades.entrada import marca_do_claim
from raio_x.qualificacao import (
    CriterioAvaliado,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    EntradaDaQualificacao,
    Icp,
    Referencia,
    TipoDeReferencia,
)
from raio_x.rubricas import TipoDeNegocio

__all__ = [
    "PROVEDORES_PUBLICOS",
    "CodigoDaMontagem",
    "ConfirmacaoDoSite",
    "DadosDaMontagem",
    "Montada",
    "MontagemRecusada",
    "marca_no_gate",
    "montar",
]

# Lista fechada: e-mail de outro domínio pode ser de quem fez o site.
PROVEDORES_PUBLICOS = frozenset(
    {
        "bol.com.br",
        "gmail.com",
        "hotmail.com",
        "icloud.com",
        "ig.com.br",
        "live.com",
        "outlook.com",
        "terra.com.br",
        "uol.com.br",
        "yahoo.com",
        "yahoo.com.br",
    }
)
_CONTATOS_COM_MARCA_SECRETA = frozenset({"telefone", "email"})
_TAMANHO_DA_CHAVE = 32
_ATIVA = "ativa"


class CodigoDaMontagem(StrEnum):
    ENTRADA_INVALIDA = "entrada_invalida"
    WORKSPACE_DIVERGENTE = "workspace_divergente"
    ALVO_DIVERGENTE = "alvo_divergente"
    OFERTA_DIVERGENTE = "oferta_divergente"
    SEM_CHAVE_DE_MARCA = "sem_chave_de_marca"


class MontagemRecusada(ErroSift, ValueError):
    """A mensagem é só o código: nenhum valor recebido aparece nela."""

    def __init__(self, codigo: CodigoDaMontagem) -> None:
        super().__init__(codigo.value)
        self.codigo = codigo


@dataclass(frozen=True, slots=True)
class ConfirmacaoDoSite:
    """A confirmação vigente de um site sem CNPJ (#372): o trecho, a marca e o prazo."""

    evidencia: Evidence = field(repr=False)
    marca: str
    vence_em: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class DadosDaMontagem:
    """O que se sabe de um alvo para uma oferta.

    `claims_do_site` são os ids registrados pela regra da #326, que só guarda o que é da própria
    empresa. `bloqueios=None` diz que a conferência não foi feita; vazio, que não há bloqueio.
    `sem_site=True` diz que a empresa não tem site; sem isso, domínio ausente é "não sei".
    `contato_apagado=True` diz que há uma exclusão de contato em vigor no alvo (#477).
    `oportunidade_vencida=None` diz que ninguém conferiu. `oferta_do_briefing` vazia: sem briefing.
    """

    workspace_id: str
    alvo: Alvo
    oferta_id: str
    cnpj: str | None = field(default=None, repr=False)
    company_id: str | None = None
    dominio_do_site: str | None = field(default=None, repr=False)
    tipo_negocio: TipoDeNegocio | None = None
    claims: tuple[SituacaoPorPolitica, ...] = field(default=(), repr=False)
    claims_do_site: frozenset[str] = field(default=frozenset(), repr=False)
    icp: Icp | None = None
    fit: FitDaOferta | None = None
    evidencias_do_fit: tuple[Evidence, ...] = field(default=(), repr=False)
    oportunidade: Oportunidade | None = field(default=None, repr=False)
    oportunidade_vencida: bool | None = None
    oferta_do_briefing: str | None = None
    sem_site: bool = False
    bloqueios: tuple[Bloqueio, ...] | None = field(default=None, repr=False)
    confirmacao: ConfirmacaoDoSite | None = field(default=None, repr=False)
    # Trecho do CNPJ que uma pessoa corrigiu para outro no domínio atual do site (#372).
    correcao: Evidence | None = field(default=None, repr=False)
    contato_apagado: bool = False


@dataclass(frozen=True, slots=True)
class Montada:
    """`valida_ate` é o menor vencimento entre as referências; sem referência, `None`."""

    entrada: EntradaDaQualificacao
    valida_ate: datetime | None


class _Montagem:
    """Guarda o vencimento de cada referência criada, para o `valida_ate`."""

    def __init__(
        self,
        dados: DadosDaMontagem,
        chave: bytes,
        politica: PoliticaFrescor,
        em: datetime,
    ) -> None:
        self.dados = dados
        self.chave = chave
        self.politica = politica
        self.em = em
        self.vencimentos: list[datetime] = []
        # A confirmação que o gate usou: o mesmo trecho no Fit leva a mesma marca.
        self.confirmada: ConfirmacaoDoSite | None = None

    def usaveis(self, *campos: str) -> list[SituacaoPorPolitica]:
        """Os Claims dos campos que valem agora como fato observado."""
        return [
            s for s in self.dados.claims if s.claim.campo in campos and self.usavel(s)
        ]

    def usavel(self, s: SituacaoPorPolitica) -> bool:
        return (
            s.estado is EstadoClaim.OBSERVADO
            and s.claim.natureza is Natureza.FATO
            and s.vence_em is not None
            and self.em <= s.vence_em
        )

    def em_conflito(self, campo: str) -> bool:
        return any(
            s.claim.campo == campo and s.estado is EstadoClaim.CONFLITANTE
            for s in self.dados.claims
        )

    def referencia(self, s: SituacaoPorPolitica) -> Referencia:
        # Só chega aqui Claim usável, que tem vencimento.
        self.vencimentos.append(cast(datetime, s.vence_em))
        return Referencia(
            TipoDeReferencia.CLAIM, s.claim.claim_id, _marca(s, self.chave)
        )

    def referencias(
        self, situacoes: list[SituacaoPorPolitica]
    ) -> tuple[Referencia, ...]:
        return tuple(self.referencia(s) for s in situacoes)

    def evidencia(self, e: Evidence, vence_em: datetime) -> Referencia:
        self.vencimentos.append(vence_em)
        marca, usada = e.trecho_sha256, self.confirmada
        # O motor recusa a mesma referência com duas marcas.
        if usada is not None and usada.evidencia.evidence_id == e.evidence_id:
            marca = usada.marca
        return Referencia(TipoDeReferencia.EVIDENCE, e.evidence_id, marca)

    def dado(
        self, atendido: bool | None, referencias: tuple[Referencia, ...] = ()
    ) -> Dado:
        return Dado(self.dados.oferta_id, atendido, referencias)


def _marca(s: SituacaoPorPolitica, chave: bytes) -> str:
    """Muda com o valor vigente ou o estado, não com uma releitura do mesmo valor.

    Telefone e e-mail usam HMAC: um hash simples do valor poderia ser descoberto por tentativa.
    """
    if s.claim.campo in _CONTATOS_COM_MARCA_SECRETA:
        texto = json.dumps([s.claim.campo, s.valor_vigente, s.estado.value])
        return hmac.new(chave, texto.encode(), hashlib.sha256).hexdigest()
    texto = json.dumps([marca_do_claim(s), s.estado.value])
    return hashlib.sha256(texto.encode()).hexdigest()


def cnpj_normalizado(valor: str | None) -> str | None:
    if valor is None:
        return None
    try:
        return normalizar_cnpj(valor)
    except IdentidadeInvalida:
        return None


def _identidade(m: _Montagem) -> Dado:
    """Pelo CNPJ que o site mostra; sem ele, pela confirmação de uma pessoa (#372)."""
    cnpj = cnpj_normalizado(m.dados.cnpj)
    if m.dados.alvo.tipo != "establishment" or cnpj is None:
        return m.dado(None)
    # O CNPJ do cadastro não conta: é o site que precisa mostrá-lo.
    do_site = [
        s for s in m.usaveis("cnpj") if s.claim.claim_id in m.dados.claims_do_site
    ]
    mostram = [s for s in do_site if cnpj_normalizado(s.claim.valor) == cnpj]
    corrigidos = [
        s for s in mostram if cnpj_normalizado(s.valor_vigente) not in (None, cnpj)
    ]
    if corrigidos:
        return _por_evidencia(m, False, corrigidos[0])
    # A correção feita numa leitura anterior do mesmo site continua contando (#372).
    if m.dados.correcao is not None:
        return m.dado(False, (_sem_prazo(m.dados.correcao),))
    confirmados = [s for s in mostram if cnpj_normalizado(s.valor_vigente) == cnpj]
    if confirmados:
        return _por_evidencia(m, True, confirmados[0])
    return _por_confirmacao(m)


def _sem_prazo(e: Evidence) -> Referencia:
    """Uma correção humana não vence: a referência não entra no prazo da qualificação."""
    return Referencia(TipoDeReferencia.EVIDENCE, e.evidence_id, e.trecho_sha256)


def _por_confirmacao(m: _Montagem) -> Dado:
    confirmacao = m.dados.confirmacao
    if confirmacao is None:
        return m.dado(None)
    m.confirmada = confirmacao
    referencia = m.evidencia(confirmacao.evidencia, confirmacao.vence_em)
    return m.dado(True, (referencia,))


def _por_evidencia(m: _Montagem, atendido: bool, s: SituacaoPorPolitica) -> Dado:
    """Cita a Evidence mais recente que sustenta o Claim, com o vencimento dele."""
    apoios = [e for e in s.evidencias if e.ref.relevancia is Veredito.SUSTENTA]
    if not apoios:
        return m.dado(None)
    ultima = max(
        apoios,
        key=lambda e: (
            datetime.fromisoformat(e.evidencia.coletada_em),
            e.evidencia.evidence_id,
        ),
    )
    vence_em = cast(datetime, s.vence_em)
    return m.dado(atendido, (m.evidencia(ultima.evidencia, vence_em),))


def _cadastro_ativo(m: _Montagem) -> Dado:
    situacoes = m.usaveis("situacao_cadastral")
    respostas = {s.valor_vigente == _ATIVA for s in situacoes}
    if m.em_conflito("situacao_cadastral") or len(respostas) != 1:
        return m.dado(None)
    return m.dado(respostas.pop(), m.referencias(situacoes))


def _criterio(m: _Montagem, criterio_id: str) -> CriterioAvaliado:
    criterio = criterios_icp.ler(criterio_id)
    if criterio is None or m.em_conflito(criterio.campo):
        return CriterioAvaliado(criterio_id, None)
    if criterio.campo == "tipo_negocio":
        return _criterio_do_tipo(m, criterio_id, criterio)
    situacoes = m.usaveis(criterio.campo)
    atendido = criterios_icp.avaliar(criterio, [s.valor_vigente for s in situacoes])
    if atendido is None:
        return CriterioAvaliado(criterio_id, None)
    return CriterioAvaliado(criterio_id, atendido, m.referencias(situacoes))


def _criterio_do_tipo(
    m: _Montagem, criterio_id: str, criterio: criterios_icp.Criterio
) -> CriterioAvaliado:
    """O tipo de negócio vem da pesquisa, não de um Claim: não há o que citar."""
    tipo = m.dados.tipo_negocio
    # `presente` pede um Claim observado.
    if tipo is None or criterio.operador is criterios_icp.Operador.PRESENTE:
        return CriterioAvaliado(criterio_id, None)
    return CriterioAvaliado(criterio_id, criterios_icp.avaliar(criterio, [tipo.value]))


def _icp(m: _Montagem) -> DadoDeIcp | None:
    icp = m.dados.icp
    if icp is None:
        return None
    ids = (*icp.obrigatorios, *icp.impeditivos, *icp.opcionais)
    return DadoDeIcp(m.dados.oferta_id, tuple(_criterio(m, i) for i in ids))


def _fit(m: _Montagem) -> DadoDeFit:
    fit, oferta = m.dados.fit, m.dados.oferta_id
    evidencias = m.dados.evidencias_do_fit
    if fit is None or fit.nota is None or not evidencias:
        return DadoDeFit(oferta, None)
    vencimentos: list[datetime] = []
    for e in evidencias:
        avaliacao = m.politica.avaliar(
            "evidencia_de_fit",
            "site",
            coletado_em=datetime.fromisoformat(e.coletada_em),
            agora=m.em,
        )
        # Um apoio vencido ou restrito derruba a nota inteira, como na análise.
        if e.restrita or m.em > avaliacao.vence_em:
            return DadoDeFit(oferta, None)
        vencimentos.append(avaliacao.vence_em)
    referencias = tuple(map(m.evidencia, evidencias, vencimentos))
    return DadoDeFit(oferta, fit.nota, referencias)


def _elegivel(m: _Montagem, s: SituacaoPorPolitica) -> bool:
    """Contato mostrado pelo site; e-mail, só do domínio dele ou de provedor público."""
    if s.claim.claim_id not in m.dados.claims_do_site:
        return False
    normalizar = (
        normalizar_telefone if s.claim.campo == "telefone" else normalizar_email
    )
    valor = _normalizado(normalizar, s.valor_vigente)
    if valor is None:
        return False
    if s.claim.campo == "telefone":
        return True
    dominio = valor.split("@")[1]
    if dominio in PROVEDORES_PUBLICOS:
        return True
    site = _normalizado(normalizar_dominio, m.dados.dominio_do_site)
    return site is not None and _normalizado(normalizar_dominio, dominio) == site


def _normalizado(normalizar: Callable[[object], str], valor: object) -> str | None:
    try:
        return normalizar(valor)
    except ListaRecusada:
        return None


def _contato(m: _Montagem) -> Dado:
    elegiveis = [s for s in m.usaveis("telefone", "email") if _elegivel(m, s)]
    # O site não prova que a empresa não tem contato: sem nenhum, é desconhecido.
    return m.dado(True if elegiveis else None, m.referencias(elegiveis))


def _oportunidade_confere(m: _Montagem) -> tuple[SituacaoPorPolitica, ...]:
    """Os Claims citados, se a análise ainda vale sobre eles; senão, nenhum."""
    oportunidade = m.dados.oportunidade
    if oportunidade is None or m.dados.oportunidade_vencida is not False:
        return ()
    citados = {c.claim_id for c in oportunidade.citacoes()}
    situacoes = tuple(
        s for s in m.dados.claims if s.claim.claim_id in citados and m.usavel(s)
    )
    try:
        # A mesma conferência do briefing: valor, estado e evidências dos Claims citados.
        montar_briefing(oportunidade, situacoes, em=m.em)
    except OportunidadeRecusada:
        return ()
    return situacoes


def _oportunidade(m: _Montagem, citados: tuple[SituacaoPorPolitica, ...]) -> Dado:
    oportunidade = m.dados.oportunidade
    if not citados or oportunidade is None:
        return m.dado(None)
    atendido = {
        EstadoDaOportunidade.FUNDAMENTADA: True,
        EstadoDaOportunidade.CONTRAINDICADA: False,
    }.get(oportunidade.estado)
    if atendido is None:
        return m.dado(None)
    return m.dado(atendido, m.referencias(list(citados)))


def _abordagem(m: _Montagem, citados: tuple[SituacaoPorPolitica, ...]) -> Dado:
    if not citados or m.dados.oferta_do_briefing is None:
        return m.dado(None)
    return m.dado(True, m.referencias(list(citados)))


def _contatos_do_alvo(m: _Montagem) -> tuple[ContatosDoAlvo, bool]:
    """Todos os contatos conhecidos, em qualquer estado, e se algum não deu para ler."""
    telefones: set[str] = set()
    emails: set[str] = set()
    dominios: set[str] = set()
    ilegivel = False
    destinos = {
        "telefone": (normalizar_telefone, telefones),
        "email": (normalizar_email, emails),
    }
    for s in m.dados.claims:
        if s.claim.campo not in destinos:
            continue
        normalizar, destino = destinos[s.claim.campo]
        # O valor original também conta: a correção não libera um contato bloqueado.
        for bruto in (s.claim.valor, s.valor_vigente):
            # Apagado a pedido (#477): não há o que conferir.
            if bruto == MARCADOR_DE_CONTATO_APAGADO:
                continue
            valor = _normalizado(normalizar, bruto)
            if valor is None:
                ilegivel = True
            else:
                destino.add(valor)
    if m.dados.dominio_do_site is not None:
        dominio = _normalizado(normalizar_dominio, m.dados.dominio_do_site)
        if dominio is None:
            ilegivel = True
        else:
            dominios.add(dominio)
    elif not m.dados.sem_site:
        ilegivel = True
    contatos = ContatosDoAlvo(
        tuple(sorted(dominios)), tuple(sorted(telefones)), tuple(sorted(emails))
    )
    return contatos, ilegivel


def _bloqueios(m: _Montagem) -> Dado:
    if m.dados.contato_apagado:
        # Até desfazer, o alvo não é acionável (#477).
        return Dado(m.dados.oferta_id, None, bloqueado=True)
    if m.dados.bloqueios is None:
        return m.dado(None)
    contatos, ilegivel = _contatos_do_alvo(m)
    bloqueios, company_id = m.dados.bloqueios, m.dados.company_id
    # Unidade sem Company: o bloqueio de empresa não dá para conferir; os outros, sim.
    sem_company = m.dados.alvo.tipo != "company" and not company_id
    if sem_company:
        bloqueios = tuple(b for b in bloqueios if b.tipo is not TipoDeBloqueio.COMPANY)
        company_id = m.dados.alvo.id
        ilegivel = ilegivel or len(bloqueios) != len(m.dados.bloqueios)
    achados = tipos_bloqueados(
        bloqueios,
        m.dados.workspace_id,
        m.dados.alvo,
        company_id=company_id,
        contatos=contatos,
    )
    if achados:
        return Dado(m.dados.oferta_id, None, bloqueado=True)
    # Contato que não deu para conferir não vale como contato livre.
    return m.dado(None if ilegivel else True)


def _exigir(vale: bool, codigo: CodigoDaMontagem) -> None:
    if not vale:
        raise MontagemRecusada(codigo)


def _conferir(dados: DadosDaMontagem, chave: object, em: datetime) -> None:
    _exigir(
        isinstance(chave, bytes) and len(chave) >= _TAMANHO_DA_CHAVE,
        CodigoDaMontagem.SEM_CHAVE_DE_MARCA,
    )
    _exigir(
        isinstance(dados, DadosDaMontagem)
        and isinstance(em, datetime)
        and em.utcoffset() is not None,
        CodigoDaMontagem.ENTRADA_INVALIDA,
    )
    _conferir_donos(dados)
    _exigir(
        len({s.claim.claim_id for s in dados.claims}) == len(set(dados.claims)),
        CodigoDaMontagem.ENTRADA_INVALIDA,
    )


def _conferir_donos(dados: DadosDaMontagem) -> None:
    """Dado de outro Workspace, alvo ou oferta é erro, nunca "desconhecido"."""
    com_alvo = [s.claim for s in dados.claims]
    da_oferta = [x for x in (dados.fit, dados.oportunidade) if x is not None]
    workspaces = [x.workspace_id for x in (*com_alvo, *da_oferta)]
    workspaces += [e.workspace_id for e in dados.evidencias_do_fit]
    workspaces += [e.evidencia.workspace_id for s in dados.claims for e in s.evidencias]
    if dados.confirmacao is not None:
        workspaces.append(dados.confirmacao.evidencia.workspace_id)
    if dados.correcao is not None:
        workspaces.append(dados.correcao.workspace_id)
    if dados.icp is not None:
        workspaces.append(dados.icp.workspace_id)
    _exigir(
        all(w == dados.workspace_id for w in workspaces),
        CodigoDaMontagem.WORKSPACE_DIVERGENTE,
    )
    _exigir(
        all(x.alvo == dados.alvo for x in (*com_alvo, *da_oferta)),
        CodigoDaMontagem.ALVO_DIVERGENTE,
    )
    _exigir(
        all(x.oferta_id == dados.oferta_id for x in da_oferta)
        and dados.oferta_do_briefing in (None, dados.oferta_id),
        CodigoDaMontagem.OFERTA_DIVERGENTE,
    )


def marca_no_gate(s: SituacaoPorPolitica, chave_de_marca: bytes) -> str:
    """A marca que o gate grava para o Claim; quem relê compara com ela."""
    _exigir(
        len(chave_de_marca) >= _TAMANHO_DA_CHAVE, CodigoDaMontagem.SEM_CHAVE_DE_MARCA
    )
    return _marca(s, chave_de_marca)


def montar(
    dados: DadosDaMontagem,
    *,
    chave_de_marca: bytes,
    politica: PoliticaFrescor,
    em: datetime,
) -> Montada:
    """Os oito gates no instante `em`. Sem chave, nada é montado."""
    _conferir(dados, chave_de_marca, em)
    m = _Montagem(dados, chave_de_marca, politica, em)
    citados = _oportunidade_confere(m)
    entrada = EntradaDaQualificacao(
        workspace_id=dados.workspace_id,
        alvo=dados.alvo,
        oferta_id=dados.oferta_id,
        identidade=_identidade(m),
        cadastro_ativo=_cadastro_ativo(m),
        icp=_icp(m),
        fit=_fit(m),
        oportunidade=_oportunidade(m, citados),
        contato=_contato(m),
        abordagem=_abordagem(m, citados),
        bloqueios=_bloqueios(m),
    )
    return Montada(entrada, min(m.vencimentos, default=None))
