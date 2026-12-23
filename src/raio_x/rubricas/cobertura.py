"""Motor determinístico de cobertura por eixo (#252). Sem IA, banco, rede nem relógio.

Recebe o Tipo de negócio e as `SituacaoDoClaim` de um só Workspace e um só alvo. Devolve, por
eixo e por grupo, o que está sustentado por evidência e o que falta. Não há nota, nível nem
percentual: ausência de informação não é zero nem prova de que a empresa não tem algo.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from raio_x.empresas import Alvo, IdentidadeInvalida, alvo_valido
from raio_x.evidencias import (
    Claim,
    EstadoClaim,
    Evidence,
    EvidenceRef,
    EvidenciaDoClaim,
    Natureza,
    SituacaoDoClaim,
    Veredito,
)
from raio_x.evidencias.relevancia import normalizar
from raio_x.rubricas.configuracao import (
    EixoDaRubrica,
    GrupoDaRubrica,
    Rubrica,
    TipoDeNegocio,
    rubrica_padrao,
)
from raio_x.rubricas.erros import EntradaInvalida, MisturaDeAlvo, MisturaDeWorkspace

_UTILIZAVEIS = (EstadoClaim.OBSERVADO, EstadoClaim.ESTIMADO)

Cobertura = tuple[int, int]


class SituacaoDoEixo(StrEnum):
    COBERTO = "coberto"
    PARCIAL = "parcial"
    DESCONHECIDO = "desconhecido"
    NAO_APLICAVEL = "nao_aplicavel"


class MotivoSemCobertura(StrEnum):
    DESCONHECIDO = "desconhecido"
    CONFLITANTE = "conflitante"
    RESTRITO = "restrito"
    DESATUALIZADO = "desatualizado"
    HIPOTESE = "hipotese"


@dataclass(frozen=True, slots=True)
class ClaimDoEixo:
    """Um Claim de um campo do eixo. `evidencias` são os ids das que o sustentam."""

    claim_id: str
    campo: str
    estado: EstadoClaim
    natureza: Natureza
    motivo: MotivoSemCobertura | None
    evidencias: tuple[str, ...]

    @property
    def cobre(self) -> bool:
        return self.motivo is None


@dataclass(frozen=True, slots=True)
class EixoAvaliado:
    """`cobertura` é `(campos cobertos, campos do eixo)`, ou `None` se o eixo não se aplica.

    `campos_estimados` e `campos_de_terceiro` marcam os campos cobertos só por Claim estimado
    ou só por relato de terceiro. `evidencias` reúne as dos Claims que cobrem.
    """

    nome: str
    situacao: SituacaoDoEixo
    campos_cobertos: tuple[str, ...]
    campos_faltantes: tuple[str, ...]
    campos_estimados: tuple[str, ...]
    campos_de_terceiro: tuple[str, ...]
    claims: tuple[ClaimDoEixo, ...]
    evidencias: tuple[str, ...]
    cobertura: Cobertura | None


@dataclass(frozen=True, slots=True)
class GrupoAvaliado:
    """`cobertura` é `(eixos cobertos, eixos aplicáveis)`; sem eixo aplicável, `None`."""

    nome: str
    eixos: tuple[EixoAvaliado, ...]
    cobertura: Cobertura | None


@dataclass(frozen=True, slots=True)
class ResultadoDeCobertura:
    versao_rubrica: str
    tipo_negocio: TipoDeNegocio
    grupos: tuple[GrupoAvaliado, ...]
    evidencias: tuple[str, ...]


def _tipo_de_negocio(valor: object) -> TipoDeNegocio:
    if isinstance(valor, str):
        for tipo in TipoDeNegocio:
            if tipo.value == valor:
                return tipo
    raise EntradaInvalida("Tipo de negócio desconhecido.")


def _conferir_claim(situacao: object) -> SituacaoDoClaim:
    """Tipos conferidos por classe: um texto igual a um membro do enum não passa."""
    if not (
        isinstance(situacao, SituacaoDoClaim)
        and isinstance(situacao.claim, Claim)
        and isinstance(situacao.claim.alvo, Alvo)
        and isinstance(situacao.claim.workspace_id, str)
        and isinstance(situacao.claim.claim_id, str)
        and isinstance(situacao.claim.campo, str)
        and isinstance(situacao.claim.natureza, Natureza)
        and isinstance(situacao.estado, EstadoClaim)
        and isinstance(situacao.evidencias, tuple)
    ):
        raise EntradaInvalida("Há um item que não é uma SituacaoDoClaim válida.")
    try:
        alvo_valido(situacao.claim.alvo)
    except IdentidadeInvalida:
        raise EntradaInvalida("Há um Claim com alvo fora do contrato.") from None
    return situacao


def _conferir_vinculo(claim: Claim, vinculo: object) -> tuple[str, str]:
    """Devolve os Workspaces do EvidenceRef e da Evidence; a mistura é decidida depois."""
    if not (
        isinstance(vinculo, EvidenciaDoClaim)
        and isinstance(vinculo.ref, EvidenceRef)
        and isinstance(vinculo.evidencia, Evidence)
        and isinstance(vinculo.ref.relevancia, Veredito)
        and isinstance(vinculo.ref.evidence_id, str)
        and isinstance(vinculo.ref.workspace_id, str)
        and isinstance(vinculo.evidencia.workspace_id, str)
    ):
        raise EntradaInvalida("Há uma evidência fora do contrato.")
    ref, evidencia = vinculo.ref, vinculo.evidencia
    if ref.claim_id != claim.claim_id or ref.evidence_id != evidencia.evidence_id:
        raise EntradaInvalida("Há uma evidência ligada a outro Claim ou Evidence.")
    return ref.workspace_id, evidencia.workspace_id


def _sustentacao(situacao: SituacaoDoClaim) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                e.ref.evidence_id
                for e in situacao.evidencias
                if e.ref.relevancia is Veredito.SUSTENTA
            }
        )
    )


def _sem_repeticao(
    vinculos: tuple[EvidenciaDoClaim, ...],
) -> tuple[EvidenciaDoClaim, ...]:
    """Vínculos em ordem estável e sem repetidos; não exige campos com hash."""
    ordenados = sorted(vinculos, key=lambda e: (e.ref.evidence_id, repr(e)))
    return tuple(e for i, e in enumerate(ordenados) if i == 0 or e != ordenados[i - 1])


def _canonica(situacao: object, workspaces: set[str]) -> SituacaoDoClaim:
    """Confere a situação, anota os Workspaces vistos e normaliza as evidências."""
    conferida = _conferir_claim(situacao)
    workspaces.add(conferida.claim.workspace_id)
    for vinculo in conferida.evidencias:
        workspaces.update(_conferir_vinculo(conferida.claim, vinculo))
    if conferida.estado in _UTILIZAVEIS and not _sustentacao(conferida):
        raise EntradaInvalida("Há um Claim utilizável sem evidência que o sustente.")
    return replace(conferida, evidencias=_sem_repeticao(conferida.evidencias))


def _conferir_entrada(situacoes: Iterable[object]) -> list[SituacaoDoClaim]:
    """Valida tudo antes de avaliar; devolve um Claim por `claim_id`, em ordem."""
    unicas: dict[str, SituacaoDoClaim] = {}
    workspaces: set[str] = set()
    alvos: set[Alvo] = set()
    divergente = False
    if not isinstance(situacoes, Iterable):
        raise EntradaInvalida("situacoes deve ser uma sequência de SituacaoDoClaim.")
    for bruta in situacoes:
        situacao = _canonica(bruta, workspaces)
        alvos.add(situacao.claim.alvo)
        claim_id = situacao.claim.claim_id
        divergente |= unicas.setdefault(claim_id, situacao) != situacao
    # A mistura é decidida depois de ler tudo, para o erro não depender da ordem.
    if len(workspaces) > 1:
        raise MisturaDeWorkspace("A entrada traz registros de mais de um Workspace.")
    if len(alvos) > 1:
        raise MisturaDeAlvo("A entrada traz Claims de mais de um alvo.")
    if divergente:
        raise EntradaInvalida("O mesmo Claim veio com conteúdos diferentes.")
    return [unicas[claim_id] for claim_id in sorted(unicas)]


def _motivo(
    situacao: SituacaoDoClaim, campo_em_conflito: bool
) -> MotivoSemCobertura | None:
    if situacao.estado not in _UTILIZAVEIS:
        return MotivoSemCobertura(situacao.estado.value)
    if situacao.claim.natureza is Natureza.HIPOTESE:
        return MotivoSemCobertura.HIPOTESE
    return MotivoSemCobertura.CONFLITANTE if campo_em_conflito else None


def _por_campo(
    situacoes: list[SituacaoDoClaim],
) -> dict[str, tuple[ClaimDoEixo, ...]]:
    em_conflito = {
        normalizar(s.claim.campo)
        for s in situacoes
        if s.estado is EstadoClaim.CONFLITANTE
    }
    campos: dict[str, list[ClaimDoEixo]] = {}
    for situacao in situacoes:
        claim = situacao.claim
        campo = normalizar(claim.campo)
        campos.setdefault(campo, []).append(
            ClaimDoEixo(
                claim.claim_id,
                campo,
                situacao.estado,
                claim.natureza,
                _motivo(situacao, campo in em_conflito),
                _sustentacao(situacao),
            )
        )
    return {campo: tuple(claims) for campo, claims in campos.items()}


def _unicos(grupos: Iterable[Iterable[str]]) -> tuple[str, ...]:
    return tuple(sorted({item for grupo in grupos for item in grupo}))


def _situacao_do_eixo(cobertos: int, total: int) -> SituacaoDoEixo:
    if cobertos == total:
        return SituacaoDoEixo.COBERTO
    return SituacaoDoEixo.PARCIAL if cobertos else SituacaoDoEixo.DESCONHECIDO


def _avaliar_eixo(
    eixo: EixoDaRubrica,
    tipo: TipoDeNegocio,
    claims: Mapping[str, tuple[ClaimDoEixo, ...]],
) -> EixoAvaliado:
    if tipo not in eixo.tipos_negocio:
        return EixoAvaliado(
            eixo.nome, SituacaoDoEixo.NAO_APLICAVEL, (), (), (), (), (), (), None
        )
    cobrem = {c: [x for x in claims.get(c, ()) if x.cobre] for c in eixo.campos}
    cobertos = tuple(c for c in eixo.campos if cobrem[c])
    return EixoAvaliado(
        nome=eixo.nome,
        situacao=_situacao_do_eixo(len(cobertos), len(eixo.campos)),
        campos_cobertos=cobertos,
        campos_faltantes=tuple(c for c in eixo.campos if not cobrem[c]),
        campos_estimados=tuple(
            c
            for c in cobertos
            if all(x.estado is EstadoClaim.ESTIMADO for x in cobrem[c])
        ),
        campos_de_terceiro=tuple(
            c
            for c in cobertos
            if all(x.natureza is Natureza.RELATO_DE_TERCEIRO for x in cobrem[c])
        ),
        claims=tuple(
            sorted(
                (x for c in eixo.campos for x in claims.get(c, ())),
                key=lambda x: x.claim_id,
            )
        ),
        evidencias=_unicos(x.evidencias for lista in cobrem.values() for x in lista),
        cobertura=(len(cobertos), len(eixo.campos)),
    )


def _avaliar_grupo(
    grupo: GrupoDaRubrica,
    tipo: TipoDeNegocio,
    claims: Mapping[str, tuple[ClaimDoEixo, ...]],
) -> GrupoAvaliado:
    eixos = tuple(_avaliar_eixo(e, tipo, claims) for e in grupo.eixos)
    aplicaveis = [e for e in eixos if e.situacao is not SituacaoDoEixo.NAO_APLICAVEL]
    cobertos = sum(e.situacao is SituacaoDoEixo.COBERTO for e in aplicaveis)
    cobertura = (cobertos, len(aplicaveis)) if aplicaveis else None
    return GrupoAvaliado(grupo.nome, eixos, cobertura)


def avaliar_cobertura(
    tipo_negocio: TipoDeNegocio | str,
    situacoes: Iterable[SituacaoDoClaim],
    rubrica: Rubrica | None = None,
) -> ResultadoDeCobertura:
    """Avalia a cobertura de um alvo; sem `rubrica`, usa a distribuída com o pacote."""
    tipo = _tipo_de_negocio(tipo_negocio)
    if rubrica is None:
        rubrica = rubrica_padrao()
    elif not isinstance(rubrica, Rubrica):
        raise EntradaInvalida("A rubrica precisa ser uma Rubrica validada.")
    claims = _por_campo(_conferir_entrada(situacoes))
    grupos = tuple(_avaliar_grupo(g, tipo, claims) for g in rubrica.grupos)
    return ResultadoDeCobertura(
        versao_rubrica=rubrica.versao,
        tipo_negocio=tipo,
        grupos=grupos,
        evidencias=_unicos(e.evidencias for g in grupos for e in g.eixos),
    )
