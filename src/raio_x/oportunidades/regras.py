"""Regras puras de uma oportunidade: sinais, lacunas, contraindicações e estado."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from raio_x.empresas import Alvo
from raio_x.evidencias import EstadoClaim, Natureza, SituacaoDoClaim
from raio_x.evidencias.relevancia import normalizar
from raio_x.oportunidades.entrada import (
    VERSAO_REGRAS,
    EntradaDaAnalise,
    ResultadoDoCriterio,
    chave_conferida,
    chave_de_entrada,
    conferir_entrada,
    instante,
    marca_do_claim,
    recusar,
    sustentacao,
    texto,
)
from raio_x.oportunidades.erros import CodigoDeRecusa


class EstadoDaOportunidade(StrEnum):
    FUNDAMENTADA = "fundamentada"
    PENDENTE = "pendente"
    CONTRAINDICADA = "contraindicada"


class MotivoDoEstado(StrEnum):
    COMPLETA = "completa"
    CONTRAINDICACAO_SUSTENTADA = "contraindicacao_sustentada"
    FIT_PROIBIDO = "fit_proibido"
    FIT_NULO = "fit_nulo"
    SEM_SINAL = "sem_sinal"
    SEM_HIPOTESE = "sem_hipotese"
    SEM_PERGUNTA = "sem_pergunta"


class MotivoDaLacuna(StrEnum):
    ESTIMADO = "estimado"
    DESCONHECIDO = "desconhecido"
    CONFLITANTE = "conflitante"
    RESTRITO = "restrito"
    DESATUALIZADO = "desatualizado"
    RELATO_DE_TERCEIRO = "relato_de_terceiro"
    HIPOTESE = "hipotese"


# Uma decisão por valor. Valor novo no enum sem linha aqui falha (`KeyError`), nunca fundamenta.
_PELO_ESTADO: dict[EstadoClaim, MotivoDaLacuna | None] = {
    EstadoClaim.OBSERVADO: None,
    EstadoClaim.ESTIMADO: MotivoDaLacuna.ESTIMADO,
    EstadoClaim.DESCONHECIDO: MotivoDaLacuna.DESCONHECIDO,
    EstadoClaim.CONFLITANTE: MotivoDaLacuna.CONFLITANTE,
    EstadoClaim.RESTRITO: MotivoDaLacuna.RESTRITO,
    EstadoClaim.DESATUALIZADO: MotivoDaLacuna.DESATUALIZADO,
}
_PELA_NATUREZA: dict[Natureza, MotivoDaLacuna | None] = {
    Natureza.FATO: None,
    Natureza.RELATO_DE_TERCEIRO: MotivoDaLacuna.RELATO_DE_TERCEIRO,
    Natureza.HIPOTESE: MotivoDaLacuna.HIPOTESE,
}


@dataclass(frozen=True, slots=True)
class Contraindicacao:
    """Proposta de contraindicação. Só vale com ao menos um Claim citado que fundamente."""

    descricao: str
    claim_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Proposicao:
    """O que vem de fora das regras (IA ou pessoa). Vazia é o caso sem IA."""

    hipotese: str | None = None
    pergunta: str | None = None
    condicoes: tuple[str, ...] = ()
    contraindicacoes: tuple[Contraindicacao, ...] = ()


@dataclass(frozen=True, slots=True)
class Sinal:
    """Citação de um Claim `fato` e `observado`. Não guarda o valor, só a impressão dele."""

    claim_id: str
    evidence_ids: tuple[str, ...]
    marca: str


@dataclass(frozen=True, slots=True)
class ContraindicacaoSustentada:
    descricao: str
    citacoes: tuple[Sinal, ...]


@dataclass(frozen=True, slots=True)
class Lacuna:
    """Claim que não fundamenta. Não leva o valor: lacuna não é afirmação nem negação."""

    claim_id: str
    campo: str
    motivo: MotivoDaLacuna


@dataclass(frozen=True, slots=True)
class Oportunidade:
    """Chave `(workspace_id, oportunidade_id)`; há uma por alvo e oferta."""

    workspace_id: str
    oportunidade_id: str
    alvo: Alvo
    oferta_id: str
    fit_estado: str
    fit_nota: int | None
    estado: EstadoDaOportunidade
    motivos: tuple[MotivoDoEstado, ...]
    sinais: tuple[Sinal, ...]
    hipotese: str | None
    condicoes: tuple[str, ...]
    contraindicacoes: tuple[ContraindicacaoSustentada, ...]
    pergunta: str | None
    lacunas: tuple[Lacuna, ...]
    versao_regras: str
    chave_de_entrada: str
    criada_em: str
    fit_criterios: tuple[ResultadoDoCriterio, ...] = ()

    def citacoes(self) -> tuple[Sinal, ...]:
        """Todos os Claims citados, de sinais e de contraindicações, sem repetição."""
        todas = [*self.sinais]
        todas += [s for c in self.contraindicacoes for s in c.citacoes]
        return tuple({s.claim_id: s for s in todas}.values())


def motivo_da_lacuna(
    situacao: SituacaoDoClaim, campo_em_conflito: bool = False
) -> MotivoDaLacuna | None:
    """`None` só para o Claim que fundamenta."""
    motivo = _PELO_ESTADO[situacao.estado] or _PELA_NATUREZA[situacao.claim.natureza]
    if motivo is None and campo_em_conflito:
        return MotivoDaLacuna.CONFLITANTE
    return motivo


def _separar(
    claims: tuple[SituacaoDoClaim, ...],
) -> tuple[dict[str, Sinal], tuple[Lacuna, ...]]:
    em_conflito = {
        normalizar(s.claim.campo) for s in claims if s.estado is EstadoClaim.CONFLITANTE
    }
    validos: dict[str, Sinal] = {}
    lacunas: list[Lacuna] = []
    for s in claims:
        claim_id, campo = s.claim.claim_id, s.claim.campo
        motivo = motivo_da_lacuna(s, normalizar(campo) in em_conflito)
        if motivo is None:
            validos[claim_id] = Sinal(claim_id, sustentacao(s), marca_do_claim(s))
        else:
            lacunas.append(Lacuna(claim_id, campo, motivo))
    return validos, tuple(lacunas)


def _opcional(valor: object) -> str | None:
    return None if valor is None else texto(valor)


def _conferir_proposicao(proposicao: object) -> Proposicao:
    if not (
        isinstance(proposicao, Proposicao)
        and isinstance(proposicao.condicoes, tuple)
        and isinstance(proposicao.contraindicacoes, tuple)
    ):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    _opcional(proposicao.hipotese)
    _opcional(proposicao.pergunta)
    for condicao in proposicao.condicoes:
        texto(condicao)
    for item in proposicao.contraindicacoes:
        if not (
            isinstance(item, Contraindicacao)
            and isinstance(item.claim_ids, tuple)
            and item.claim_ids
        ):
            raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
        texto(item.descricao)
        for claim_id in item.claim_ids:
            texto(claim_id)
    return proposicao


def _contraindicacoes(
    propostas: tuple[Contraindicacao, ...],
    presentes: set[str],
    validos: dict[str, Sinal],
) -> tuple[ContraindicacaoSustentada, ...]:
    """Fica só o que tem Claim que fundamenta; o resto já está nas lacunas."""
    if any(set(p.claim_ids) - presentes for p in propostas):
        raise recusar(CodigoDeRecusa.CLAIM_FORA_DA_ENTRADA)
    sustentadas = []
    for proposta in propostas:
        citacoes = tuple(
            validos[i] for i in sorted(set(proposta.claim_ids)) if i in validos
        )
        if citacoes:
            sustentadas.append(ContraindicacaoSustentada(proposta.descricao, citacoes))
    return tuple(sustentadas)


def _presentes(
    pares: tuple[tuple[bool, MotivoDoEstado], ...],
) -> tuple[MotivoDoEstado, ...]:
    return tuple(motivo for vale, motivo in pares if vale)


def _decidir(
    entrada: EntradaDaAnalise,
    proposicao: Proposicao,
    tem_sinal: bool,
    contraindicada: bool,
) -> tuple[EstadoDaOportunidade, tuple[MotivoDoEstado, ...]]:
    contra = _presentes(
        (
            (contraindicada, MotivoDoEstado.CONTRAINDICACAO_SUSTENTADA),
            (entrada.fit.estado == "proibido", MotivoDoEstado.FIT_PROIBIDO),
        )
    )
    if contra:
        return EstadoDaOportunidade.CONTRAINDICADA, contra
    faltas = _presentes(
        (
            (entrada.fit.nota is None, MotivoDoEstado.FIT_NULO),
            (not tem_sinal, MotivoDoEstado.SEM_SINAL),
            (proposicao.hipotese is None, MotivoDoEstado.SEM_HIPOTESE),
            (proposicao.pergunta is None, MotivoDoEstado.SEM_PERGUNTA),
        )
    )
    if faltas:
        return EstadoDaOportunidade.PENDENTE, faltas
    return EstadoDaOportunidade.FUNDAMENTADA, (MotivoDoEstado.COMPLETA,)


def montar_oportunidade(
    entrada: EntradaDaAnalise,
    proposicao: Proposicao | None = None,
    *,
    oportunidade_id: str,
    em: datetime,
) -> Oportunidade:
    """Uma oportunidade para o alvo e a oferta da entrada; sem `proposicao`, é o caso sem IA.

    Um Claim citado por contraindicação sustentada não conta como sinal a favor.
    """
    conferida = conferir_entrada(entrada)
    proposta = _conferir_proposicao(Proposicao() if proposicao is None else proposicao)
    identificador, criada_em = texto(oportunidade_id), instante(em)
    validos, lacunas = _separar(conferida.claims)
    presentes = {s.claim.claim_id for s in conferida.claims}
    contra = _contraindicacoes(proposta.contraindicacoes, presentes, validos)
    contrarios = {s.claim_id for c in contra for s in c.citacoes}
    sinais = tuple(s for i, s in validos.items() if i not in contrarios)
    estado, motivos = _decidir(conferida, proposta, bool(sinais), bool(contra))
    return Oportunidade(
        workspace_id=conferida.workspace_id,
        oportunidade_id=identificador,
        alvo=conferida.alvo,
        oferta_id=conferida.oferta.oferta_id,
        fit_estado=conferida.fit.estado,
        fit_nota=conferida.fit.nota,
        estado=estado,
        motivos=motivos,
        sinais=sinais,
        hipotese=proposta.hipotese,
        condicoes=proposta.condicoes,
        contraindicacoes=contra,
        pergunta=proposta.pergunta,
        lacunas=lacunas,
        versao_regras=VERSAO_REGRAS,
        chave_de_entrada=chave_conferida(conferida),
        criada_em=criada_em,
        fit_criterios=conferida.fit.criterios,
    )


def oportunidade_vencida(oportunidade: Oportunidade, entrada: EntradaDaAnalise) -> bool:
    """A entrada atual, do mesmo Workspace, alvo e oferta, já não é a que gerou a oportunidade."""
    if not isinstance(oportunidade, Oportunidade):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    chave = chave_de_entrada(entrada)
    if entrada.workspace_id != oportunidade.workspace_id:
        raise recusar(CodigoDeRecusa.WORKSPACE_DIVERGENTE)
    if entrada.alvo != oportunidade.alvo:
        raise recusar(CodigoDeRecusa.ALVO_DIVERGENTE)
    if entrada.oferta.oferta_id != oportunidade.oferta_id:
        raise recusar(CodigoDeRecusa.OFERTA_DIVERGENTE)
    return chave != oportunidade.chave_de_entrada
