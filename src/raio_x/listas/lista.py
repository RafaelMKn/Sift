"""Listas de Leads, histórico de entrada e saída, entregas e projeção acionável."""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum

from raio_x.empresas import Alvo
from raio_x.listas.base import exigir, exigir_alvo, exigir_data, exigir_texto, recusar
from raio_x.listas.bloqueio import (
    Bloqueio,
    ContatosDoAlvo,
    conferir_bloqueios,
    tipos_bloqueados,
)
from raio_x.listas.erros import CodigoDeRecusa


class EstadoDaQualificacao(StrEnum):
    """Códigos do contrato da M4. O pacote não importa a qualificação."""

    ACTIONABLE = "actionable"
    PENDING = "pending"
    INELIGIBLE = "ineligible"
    BLOCKED = "blocked"
    STALE = "stale"


class MotivoDoHistorico(StrEnum):
    SELECAO = "selecao"
    RESULTADO_CONGELADO = "resultado_congelado"
    INCLUSAO_MANUAL = "inclusao_manual"
    RETIRADA_MANUAL = "retirada_manual"
    CORRECAO = "correcao"


ENTRADAS = (
    MotivoDoHistorico.SELECAO,
    MotivoDoHistorico.RESULTADO_CONGELADO,
    MotivoDoHistorico.INCLUSAO_MANUAL,
)
SAIDAS = (MotivoDoHistorico.RETIRADA_MANUAL, MotivoDoHistorico.CORRECAO)


@dataclass(frozen=True, slots=True)
class Chave:
    """Empresa ou unidade, oferta e escopo (#48)."""

    alvo: Alvo
    oferta_id: str
    escopo: str

    def __post_init__(self) -> None:
        exigir_alvo(self.alvo)
        exigir_texto(self.oferta_id, self.escopo)


@dataclass(frozen=True, slots=True)
class LeadList:
    """Chave `(workspace_id, list_id)`; uma oferta por lista."""

    workspace_id: str
    list_id: str
    oferta_id: str
    nome: str
    criada_em: datetime

    def __post_init__(self) -> None:
        exigir_texto(self.workspace_id, self.list_id, self.oferta_id, self.nome)
        exigir_data(self.criada_em)


@dataclass(frozen=True, slots=True)
class ListMembership:
    """Chave `(workspace_id, membership_id)`, única por lista, alvo, oferta e escopo."""

    workspace_id: str
    membership_id: str
    list_id: str
    chave: Chave
    presente: bool

    def __post_init__(self) -> None:
        _exigir_vinculo(self)


@dataclass(frozen=True, slots=True)
class EventoDaLista:
    """Uma entrada ou saída. `presente` diz o que passou a valer."""

    workspace_id: str
    list_id: str
    membership_id: str
    chave: Chave
    presente: bool
    motivo: MotivoDoHistorico
    em: datetime

    def __post_init__(self) -> None:
        _exigir_vinculo(self)
        exigir(isinstance(self.motivo, MotivoDoHistorico))
        exigir_data(self.em)


def _exigir_vinculo(registro: ListMembership | EventoDaLista) -> None:
    exigir_texto(registro.workspace_id, registro.list_id, registro.membership_id)
    exigir(isinstance(registro.chave, Chave) and isinstance(registro.presente, bool))


def _exigir_da_lista(
    lista: LeadList,
    registros: tuple[ListMembership | EventoDaLista, ...],
    tipo: type[ListMembership | EventoDaLista],
) -> None:
    exigir(isinstance(registros, tuple))
    exigir(all(isinstance(r, tipo) for r in registros))
    exigir(
        {r.workspace_id for r in registros} <= {lista.workspace_id},
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
    )
    exigir(
        {r.list_id for r in registros} <= {lista.list_id},
        CodigoDeRecusa.LISTA_DIVERGENTE,
    )
    exigir(
        {r.chave.oferta_id for r in registros} <= {lista.oferta_id},
        CodigoDeRecusa.OFERTA_DIVERGENTE,
    )


@dataclass(frozen=True, slots=True)
class ListaComHistorico:
    """A lista, os vínculos e o histórico. Cada mudança devolve outra cópia.

    Vínculo ou evento de outro Workspace, lista ou oferta recusa o agregado inteiro.
    """

    lista: LeadList
    membros: tuple[ListMembership, ...] = ()
    historico: tuple[EventoDaLista, ...] = ()

    def __post_init__(self) -> None:
        exigir(isinstance(self.lista, LeadList))
        _exigir_da_lista(self.lista, self.membros, ListMembership)
        _exigir_da_lista(self.lista, self.historico, EventoDaLista)

    def vinculo(self, chave: Chave) -> ListMembership | None:
        return next((m for m in self.membros if m.chave == chave), None)


def _mudar(
    atual: ListaComHistorico,
    vinculo: ListMembership,
    motivo: MotivoDoHistorico,
    em: datetime,
) -> ListaComHistorico:
    anteriores = [e.em for e in atual.historico if e.chave == vinculo.chave]
    exigir_data(em, max(anteriores, default=atual.lista.criada_em))
    evento = EventoDaLista(
        vinculo.workspace_id,
        vinculo.list_id,
        vinculo.membership_id,
        vinculo.chave,
        vinculo.presente,
        motivo,
        em,
    )
    outros = tuple(m for m in atual.membros if m.chave != vinculo.chave)
    return replace(
        atual, membros=(*outros, vinculo), historico=(*atual.historico, evento)
    )


def incluir(
    atual: ListaComHistorico,
    chave: Chave,
    *,
    membership_id: str,
    motivo: MotivoDoHistorico,
    em: datetime,
) -> ListaComHistorico:
    """Lista de pesquisa: aceita qualquer alvo. Quem já está não muda nada.

    Quem saiu volta no mesmo vínculo, com o mesmo `membership_id`.
    """
    exigir(isinstance(atual, ListaComHistorico) and isinstance(chave, Chave))
    exigir(motivo in ENTRADAS)
    exigir_texto(membership_id)
    exigir(chave.oferta_id == atual.lista.oferta_id, CodigoDeRecusa.OFERTA_DIVERGENTE)
    vinculo = atual.vinculo(chave)
    if vinculo is None:
        exigir(
            all(m.membership_id != membership_id for m in atual.membros),
            CodigoDeRecusa.ID_REPETIDO,
        )
        vinculo = ListMembership(
            atual.lista.workspace_id, membership_id, atual.lista.list_id, chave, False
        )
    if vinculo.presente:
        return atual
    return _mudar(atual, replace(vinculo, presente=True), motivo, em)


def remover(
    atual: ListaComHistorico,
    chave: Chave,
    *,
    motivo: MotivoDoHistorico,
    em: datetime,
) -> ListaComHistorico:
    """Marca a saída; vínculo e histórico ficam. Repetir não muda nada."""
    exigir(isinstance(atual, ListaComHistorico) and isinstance(chave, Chave))
    exigir(motivo in SAIDAS)
    vinculo = atual.vinculo(chave)
    if vinculo is None:
        raise recusar(CodigoDeRecusa.VINCULO_AUSENTE)
    if not vinculo.presente:
        return atual
    return _mudar(atual, replace(vinculo, presente=False), motivo, em)


@dataclass(frozen=True, slots=True)
class DeliveryHistory:
    """Entrega é um fato: um por `(workspace_id, alvo, oferta_id, escopo)`."""

    workspace_id: str
    chave: Chave
    entregue_em: datetime

    def __post_init__(self) -> None:
        exigir_texto(self.workspace_id)
        exigir(isinstance(self.chave, Chave))
        exigir_data(self.entregue_em)


def _conferir_entregas(
    entregas: Iterable[DeliveryHistory], workspace_id: str
) -> tuple[DeliveryHistory, ...]:
    todas = tuple(entregas)
    exigir(all(isinstance(e, DeliveryHistory) for e in todas))
    exigir(
        all(e.workspace_id == workspace_id for e in todas),
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
    )
    return todas


def registrar_entrega(
    entregas: tuple[DeliveryHistory, ...], nova: DeliveryHistory
) -> tuple[DeliveryHistory, ...]:
    """A primeira entrega fica; repetir a chave não acrescenta."""
    exigir(isinstance(nova, DeliveryHistory))
    feitas = _conferir_entregas(entregas, nova.workspace_id)
    repetida = any(e.chave == nova.chave for e in feitas)
    return feitas if repetida else (*feitas, nova)


@dataclass(frozen=True, slots=True)
class SituacaoDoLead:
    """O que se sabe agora de um alvo para uma oferta."""

    workspace_id: str
    alvo: Alvo
    oferta_id: str
    estado: EstadoDaQualificacao
    company_id: str | None = None
    contatos: ContatosDoAlvo = field(default_factory=ContatosDoAlvo)

    def __post_init__(self) -> None:
        exigir_texto(self.workspace_id, self.oferta_id)
        exigir_alvo(self.alvo)
        exigir(isinstance(self.estado, EstadoDaQualificacao))


@dataclass(frozen=True, slots=True)
class LeadAcionavel:
    """Um Lead conhecido que está acionável agora; `ja_entregue` separa o já entregue."""

    vinculo: ListMembership
    ja_entregue: bool


def _por_alvo(
    situacoes: Iterable[SituacaoDoLead], workspace_id: str
) -> dict[tuple[Alvo, str], SituacaoDoLead]:
    unicas: dict[tuple[Alvo, str], SituacaoDoLead] = {}
    for s in situacoes:
        exigir(isinstance(s, SituacaoDoLead))
        exigir(s.workspace_id == workspace_id, CodigoDeRecusa.WORKSPACE_DIVERGENTE)
        anterior = unicas.setdefault((s.alvo, s.oferta_id), s)
        exigir(anterior == s, CodigoDeRecusa.SITUACAO_DIVERGENTE)
    return unicas


def projetar_acionaveis(
    atual: ListaComHistorico,
    *,
    situacoes: Iterable[SituacaoDoLead],
    bloqueios: Iterable[Bloqueio],
    entregas: Iterable[DeliveryHistory],
) -> tuple[LeadAcionavel, ...]:
    """Calculada na leitura: presente, `actionable` e sem bloqueio ativo. Não grava nada.

    Sem situação informada, o Lead fica de fora. Sai em ordem de alvo e escopo.
    """
    exigir(isinstance(atual, ListaComHistorico))
    workspace_id = atual.lista.workspace_id
    conhecidas = _por_alvo(situacoes, workspace_id)
    ativos = conferir_bloqueios(bloqueios, workspace_id)
    entregues = {e.chave for e in _conferir_entregas(entregas, workspace_id)}
    saida = []
    for vinculo in sorted(
        atual.membros,
        key=lambda m: (m.chave.alvo.tipo, m.chave.alvo.id, m.chave.escopo),
    ):
        chave = vinculo.chave
        situacao = conhecidas.get((chave.alvo, chave.oferta_id))
        if (
            vinculo.presente
            and situacao is not None
            and situacao.estado is EstadoDaQualificacao.ACTIONABLE
            and not tipos_bloqueados(
                ativos,
                workspace_id,
                chave.alvo,
                company_id=situacao.company_id,
                contatos=situacao.contatos,
            )
        ):
            saida.append(LeadAcionavel(vinculo, chave in entregues))
    return tuple(saida)
