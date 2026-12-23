"""Briefing de uma oportunidade: fatos, hipóteses e perguntas, com edição em histórico.

Não há função de envio de mensagem.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from raio_x.empresas import Alvo
from raio_x.evidencias import SituacaoDoClaim
from raio_x.oportunidades.entrada import (
    conferir_claims,
    instante,
    marca_do_claim,
    recusar,
    sustentacao,
    texto,
)
from raio_x.oportunidades.erros import CodigoDeRecusa
from raio_x.oportunidades.regras import (
    EstadoDaOportunidade,
    MotivoDoEstado,
    Oportunidade,
    Sinal,
    motivo_da_lacuna,
)

MAXIMO_DE_AUTOR = 200
MAXIMO_DE_MOTIVO = 2_000


@dataclass(frozen=True, slots=True)
class Fato:
    """Campo e valor vigente de um Claim. O texto é derivado; não há onde escrevê-lo."""

    claim_id: str
    campo: str
    valor: str
    evidence_ids: tuple[str, ...]
    contraindica: bool

    @property
    def texto(self) -> str:
        return f"{self.campo}: {self.valor}"


@dataclass(frozen=True, slots=True)
class Hipotese:
    enunciado: str

    @property
    def texto(self) -> str:
        return f"Hipótese: {self.enunciado}"


@dataclass(frozen=True, slots=True)
class Pergunta:
    texto: str


@dataclass(frozen=True, slots=True)
class Edicao:
    """Texto de uma pessoa, sempre marcado como dela; não entra em fatos nem em citações."""

    autor: str
    motivo: str
    em: str
    texto_da_pessoa: str


@dataclass(frozen=True, slots=True)
class Briefing:
    """Chave `(workspace_id, oportunidade_id, versao)`."""

    workspace_id: str
    oportunidade_id: str
    oferta_id: str
    alvo: Alvo
    estado: EstadoDaOportunidade
    motivos: tuple[MotivoDoEstado, ...]
    fatos: tuple[Fato, ...]
    hipoteses: tuple[Hipotese, ...]
    perguntas: tuple[Pergunta, ...]
    versao: int
    criado_em: str
    edicao: Edicao | None = None


@dataclass(frozen=True, slots=True)
class HistoricoDoBriefing:
    """Versões em ordem; só se acrescenta."""

    versoes: tuple[Briefing, ...]

    @property
    def atual(self) -> Briefing:
        return self.versoes[-1]


def _fato(citacao: Sinal, situacao: SituacaoDoClaim, contraindica: bool) -> Fato:
    if (
        motivo_da_lacuna(situacao) is not None
        or marca_do_claim(situacao) != citacao.marca
        or sustentacao(situacao) != citacao.evidence_ids
    ):
        raise recusar(CodigoDeRecusa.CLAIM_ALTERADO)
    return Fato(
        citacao.claim_id,
        situacao.claim.campo,
        situacao.valor_vigente,
        citacao.evidence_ids,
        contraindica,
    )


def montar_briefing(
    oportunidade: Oportunidade,
    claims: Iterable[SituacaoDoClaim],
    *,
    em: datetime,
) -> Briefing:
    """Briefing de uma só oportunidade, com exatamente os Claims que ela cita."""
    if not isinstance(oportunidade, Oportunidade):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    criado_em = instante(em)
    conferidos = conferir_claims(claims, oportunidade.workspace_id, oportunidade.alvo)
    situacoes = {s.claim.claim_id: s for s in conferidos}
    citacoes = {s.claim_id: s for s in oportunidade.citacoes()}
    if situacoes.keys() - citacoes.keys():
        raise recusar(CodigoDeRecusa.CLAIM_FORA_DA_OPORTUNIDADE)
    if citacoes.keys() - situacoes.keys():
        raise recusar(CodigoDeRecusa.CLAIM_AUSENTE)
    a_favor = {s.claim_id for s in oportunidade.sinais}
    hipotese, pergunta = oportunidade.hipotese, oportunidade.pergunta
    return Briefing(
        workspace_id=oportunidade.workspace_id,
        oportunidade_id=oportunidade.oportunidade_id,
        oferta_id=oportunidade.oferta_id,
        alvo=oportunidade.alvo,
        estado=oportunidade.estado,
        motivos=oportunidade.motivos,
        fatos=tuple(
            _fato(citacoes[i], situacoes[i], i not in a_favor) for i in sorted(citacoes)
        ),
        hipoteses=() if hipotese is None else (Hipotese(hipotese),),
        perguntas=() if pergunta is None else (Pergunta(pergunta),),
        versao=1,
        criado_em=criado_em,
    )


def iniciar_historico(briefing: Briefing) -> HistoricoDoBriefing:
    if not isinstance(briefing, Briefing) or briefing.versao != 1:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    return HistoricoDoBriefing((briefing,))


def editar_briefing(
    historico: HistoricoDoBriefing,
    *,
    autor: str,
    motivo: str,
    texto_da_pessoa: str,
    em: datetime,
) -> HistoricoDoBriefing:
    """Acrescenta uma versão com o texto da pessoa; fatos, hipóteses e perguntas não mudam."""
    if not isinstance(historico, HistoricoDoBriefing) or not historico.versoes:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    anterior = historico.atual
    edicao = Edicao(
        texto(autor, MAXIMO_DE_AUTOR),
        texto(motivo, MAXIMO_DE_MOTIVO),
        instante(em),
        texto(texto_da_pessoa),
    )
    ultima = anterior.edicao.em if anterior.edicao else anterior.criado_em
    if em < datetime.fromisoformat(ultima):
        raise recusar(CodigoDeRecusa.DATA_INVALIDA)
    nova = replace(anterior, versao=anterior.versao + 1, edicao=edicao)
    return HistoricoDoBriefing((*historico.versoes, nova))
