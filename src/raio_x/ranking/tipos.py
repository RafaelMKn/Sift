"""Tipos de entrada do ranking (#316, parte 1 da #47). Imutáveis e validados na criação.

Contrato e regras: `docs/engenharia/ranking.md`.
"""

from dataclasses import dataclass
from decimal import Context, Decimal, Inexact, InvalidOperation
from enum import StrEnum

from raio_x.empresas import Alvo, IdentidadeInvalida, alvo_valido
from raio_x.ranking.erros import CodigoDeRecusa, RankingRecusado, exigir

# Contexto próprio: a conta não depende do contexto decimal de quem chama, e arredondar é erro.
EXATO = Context(prec=28, traps=[Inexact, InvalidOperation])
_MAXIMO = Decimal(100)
_PASSO = Decimal("0.0001")


class Componente(StrEnum):
    """Os componentes da nota; `Pesos` e `Candidato` têm um campo com cada código."""

    FIT = "fit"
    ICP_OPCIONAL = "icp_opcional"
    FORCA_DA_OPORTUNIDADE = "forca_da_oportunidade"
    COBERTURA = "cobertura"


class EstadoDaQualificacao(StrEnum):
    """Códigos do contrato da M4. O pacote não importa a qualificação."""

    ACTIONABLE = "actionable"
    PENDING = "pending"
    INELIGIBLE = "ineligible"
    BLOCKED = "blocked"
    STALE = "stale"


class TipoDeReferencia(StrEnum):
    CLAIM = "claim"
    EVIDENCE = "evidence"


def _e_texto(valor: object) -> bool:
    return isinstance(valor, str) and bool(valor.strip())


def _e_versao(valor: object) -> bool:
    return type(valor) is int and valor >= 1


@dataclass(frozen=True, slots=True, kw_only=True)
class Pesos:
    """Um peso por componente: inteiros de 0 a 100 que somam 100."""

    fit: int
    icp_opcional: int
    forca_da_oportunidade: int
    cobertura: int

    def __post_init__(self) -> None:
        pesos = [self.de(c) for c in Componente]
        # `type` e não `isinstance`: `True` é um int, mas não é um peso.
        exigir(
            all(type(p) is int and p >= 0 for p in pesos) and sum(pesos) == 100,
            CodigoDeRecusa.PESOS_INVALIDOS,
        )

    def de(self, componente: Componente) -> int:
        peso: int = getattr(self, componente.value)
        return peso


@dataclass(frozen=True, slots=True)
class RankingPolicy:
    """Chave `(workspace_id, policy_id, versao)`. Mudar um peso é criar outra versão."""

    workspace_id: str
    policy_id: str
    versao: int
    pesos: Pesos

    def __post_init__(self) -> None:
        exigir(
            _e_texto(self.workspace_id)
            and _e_texto(self.policy_id)
            and _e_versao(self.versao)
            and isinstance(self.pesos, Pesos)
        )


@dataclass(frozen=True, slots=True)
class Unidade:
    """A unidade única da M4: um alvo e uma oferta num Workspace."""

    workspace_id: str
    alvo: Alvo
    oferta_id: str

    def __post_init__(self) -> None:
        exigir(_e_texto(self.workspace_id) and _e_texto(self.oferta_id))
        exigir(isinstance(self.alvo, Alvo))
        try:
            alvo_valido(self.alvo)
        except IdentidadeInvalida:
            raise RankingRecusado(CodigoDeRecusa.ENTRADA_INVALIDA) from None


@dataclass(frozen=True, slots=True)
class VersaoDoIcp:
    """O ICP que qualificou o candidato e se ele tem algum critério opcional."""

    icp_id: str
    versao: int
    tem_opcional: bool

    def __post_init__(self) -> None:
        exigir(
            _e_texto(self.icp_id)
            and _e_versao(self.versao)
            and type(self.tem_opcional) is bool
        )


@dataclass(frozen=True, slots=True)
class VersaoDaQualificacao:
    """A QualificationPolicy que qualificou o candidato."""

    policy_id: str
    versao: int

    def __post_init__(self) -> None:
        exigir(_e_texto(self.policy_id) and _e_versao(self.versao))


@dataclass(frozen=True, slots=True, order=True)
class Referencia:
    """Um Claim ou uma Evidence que sustenta o valor de um componente."""

    tipo: TipoDeReferencia
    id: str

    def __post_init__(self) -> None:
        exigir(isinstance(self.tipo, TipoDeReferencia) and _e_texto(self.id))


@dataclass(frozen=True, slots=True)
class ValorDoComponente:
    """Valor de 0 a 100 e o que o sustenta. Zero é um valor; ausência é `None` no candidato."""

    valor: Decimal
    referencias: tuple[Referencia, ...] = ()

    def __post_init__(self) -> None:
        exigir(
            type(self.valor) is Decimal
            and self.valor.is_finite()
            and 0 <= self.valor <= _MAXIMO,
            CodigoDeRecusa.VALOR_INVALIDO,
        )
        try:
            canonico = EXATO.quantize(self.valor, _PASSO).copy_abs()
        except (Inexact, InvalidOperation):
            raise RankingRecusado(CodigoDeRecusa.VALOR_INVALIDO) from None
        exigir(
            isinstance(self.referencias, tuple)
            and all(isinstance(r, Referencia) for r in self.referencias)
        )
        # Escrita, ordem e repetição não fazem parte do valor.
        object.__setattr__(self, "valor", canonico)
        object.__setattr__(self, "referencias", tuple(sorted(set(self.referencias))))


@dataclass(frozen=True, slots=True, kw_only=True)
class Candidato:
    """Uma unidade qualificada e o valor de cada componente. `None` é componente ausente."""

    unidade: Unidade
    estado: EstadoDaQualificacao
    icp: VersaoDoIcp
    qualificacao: VersaoDaQualificacao
    fit: ValorDoComponente | None = None
    icp_opcional: ValorDoComponente | None = None
    forca_da_oportunidade: ValorDoComponente | None = None
    cobertura: ValorDoComponente | None = None

    def __post_init__(self) -> None:
        exigir(
            isinstance(self.unidade, Unidade)
            and isinstance(self.estado, EstadoDaQualificacao)
            and isinstance(self.icp, VersaoDoIcp)
            and isinstance(self.qualificacao, VersaoDaQualificacao)
        )
        valores = [self.valor_de(c) for c in Componente]
        exigir(all(v is None or isinstance(v, ValorDoComponente) for v in valores))
        exigir(
            self.icp.tem_opcional or self.icp_opcional is None,
            CodigoDeRecusa.COMPONENTE_NAO_APLICAVEL,
        )

    def valor_de(self, componente: Componente) -> ValorDoComponente | None:
        valor: ValorDoComponente | None = getattr(self, componente.value)
        return valor
