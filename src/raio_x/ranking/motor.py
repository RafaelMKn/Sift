"""Ordena os candidatos acionáveis e explica a nota. Sem IA, banco, rede nem relógio."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal

from raio_x.ranking.erros import CodigoDeRecusa, RankingRecusado, exigir
from raio_x.ranking.tipos import (
    EXATO,
    Candidato,
    Componente,
    EstadoDaQualificacao,
    RankingPolicy,
    Referencia,
    Unidade,
    VersaoDaQualificacao,
    VersaoDoIcp,
)

_NOTA = Context(prec=28, rounding=ROUND_HALF_UP)
_CENTESIMO = Decimal("0.01")

Desempate = tuple[Decimal, Decimal, Decimal, str, str, str]


@dataclass(frozen=True, slots=True)
class Contribuicao:
    """`pontos` é `peso x valor`, exato."""

    componente: Componente
    valor: Decimal
    peso: int
    pontos: Decimal
    referencias: tuple[Referencia, ...]


@dataclass(frozen=True, slots=True)
class Colocado:
    """Candidato completo. `pontos` soma as contribuições e decide a ordem.

    `nota` é `pontos` dividido pela soma dos pesos do resultado, de 0 a 100, com duas casas:
    serve para mostrar, não para ordenar.
    """

    posicao: int
    unidade: Unidade
    nota: Decimal
    pontos: Decimal
    contribuicoes: tuple[Contribuicao, ...]


@dataclass(frozen=True, slots=True)
class Incompleto:
    """Candidato acionável a que falta componente. Não tem nota nem posição."""

    unidade: Unidade
    faltam: tuple[Componente, ...]
    contribuicoes: tuple[Contribuicao, ...]


@dataclass(frozen=True, slots=True)
class ForaDaOrdem:
    """Candidato que não é `actionable`; o motivo é o estado da qualificação."""

    unidade: Unidade
    motivo: EstadoDaQualificacao


@dataclass(frozen=True, slots=True, kw_only=True)
class RankingResult:
    """Resultado de uma política para candidatos de um só ICP e uma só qualificação.

    Sem candidatos, `icp` e `qualificacao` são `None` e nenhum componente foi aplicado.
    """

    politica: RankingPolicy
    icp: VersaoDoIcp | None = None
    qualificacao: VersaoDaQualificacao | None = None
    componentes: tuple[Componente, ...] = ()
    soma_dos_pesos: int = 0
    ordem: tuple[Colocado, ...] = ()
    incompletos: tuple[Incompleto, ...] = ()
    fora_da_ordem: tuple[ForaDaOrdem, ...] = ()


def _chave(unidade: Unidade) -> tuple[str, str, str]:
    return unidade.alvo.tipo, unidade.alvo.id, unidade.oferta_id


def _conferir(politica: RankingPolicy, candidatos: object) -> list[Candidato]:
    """Um candidato por unidade, em ordem de chave. A recusa não depende da ordem de entrada."""
    if not isinstance(candidatos, Iterable):
        raise RankingRecusado(CodigoDeRecusa.ENTRADA_INVALIDA)
    unicos: dict[Unidade, Candidato] = {}
    workspaces = {politica.workspace_id}
    versoes: set[tuple[VersaoDoIcp, VersaoDaQualificacao]] = set()
    divergente = False
    for candidato in candidatos:
        exigir(isinstance(candidato, Candidato))
        workspaces.add(candidato.unidade.workspace_id)
        versoes.add((candidato.icp, candidato.qualificacao))
        divergente |= unicos.setdefault(candidato.unidade, candidato) != candidato
    exigir(len(workspaces) == 1, CodigoDeRecusa.WORKSPACE_DIVERGENTE)
    exigir(len(versoes) <= 1, CodigoDeRecusa.VERSAO_DIVERGENTE)
    exigir(not divergente, CodigoDeRecusa.CANDIDATO_DIVERGENTE)
    return [unicos[u] for u in sorted(unicos, key=_chave)]


def _contribuicoes(
    candidato: Candidato, politica: RankingPolicy, componentes: tuple[Componente, ...]
) -> tuple[Contribuicao, ...]:
    """Só dos componentes presentes; o que falta não entra como zero."""
    contribuicoes = []
    for componente in componentes:
        valor = candidato.valor_de(componente)
        if valor is not None:
            peso = politica.pesos.de(componente)
            pontos = EXATO.multiply(valor.valor, Decimal(peso))
            contribuicoes.append(
                Contribuicao(componente, valor.valor, peso, pontos, valor.referencias)
            )
    return tuple(contribuicoes)


def _somar(contribuicoes: tuple[Contribuicao, ...]) -> Decimal:
    total = Decimal(0)
    for contribuicao in contribuicoes:
        total = EXATO.add(total, contribuicao.pontos)
    return total


def _desempate(
    unidade: Unidade, pontos: Decimal, contribuicoes: tuple[Contribuicao, ...]
) -> Desempate:
    """Mais pontos, maior Fit, maior cobertura e, por fim, a chave da unidade."""
    valores = {c.componente: c.valor for c in contribuicoes}
    # `copy_negate` e não `-`: o sinal unário arredonda pelo contexto de quem chama.
    return (
        pontos.copy_negate(),
        valores[Componente.FIT].copy_negate(),
        valores[Componente.COBERTURA].copy_negate(),
        *_chave(unidade),
    )


def _nota(pontos: Decimal, soma_dos_pesos: int) -> Decimal:
    return _NOTA.quantize(_NOTA.divide(pontos, Decimal(soma_dos_pesos)), _CENTESIMO)


def _ordenar(
    completos: list[tuple[Unidade, tuple[Contribuicao, ...]]], soma_dos_pesos: int
) -> tuple[Colocado, ...]:
    com_pontos = [(u, _somar(c), c) for u, c in completos]
    com_pontos.sort(key=lambda item: _desempate(*item))
    return tuple(
        Colocado(posicao, unidade, _nota(pontos, soma_dos_pesos), pontos, contribuicoes)
        for posicao, (unidade, pontos, contribuicoes) in enumerate(com_pontos, start=1)
    )


def ranquear(politica: RankingPolicy, candidatos: Iterable[Candidato]) -> RankingResult:
    """Ordena só os `actionable` completos; os demais saem à parte, com o motivo.

    Sem critério opcional no ICP, o componente sai da conta de todos e os pesos que restam
    são divididos pela soma deles.
    """
    exigir(isinstance(politica, RankingPolicy))
    conferidos = _conferir(politica, candidatos)
    if not conferidos:
        return RankingResult(politica=politica)
    icp = conferidos[0].icp
    componentes = tuple(
        c for c in Componente if c is not Componente.ICP_OPCIONAL or icp.tem_opcional
    )
    soma_dos_pesos = sum(politica.pesos.de(c) for c in componentes)
    exigir(soma_dos_pesos > 0, CodigoDeRecusa.PESOS_SEM_APLICACAO)

    completos: list[tuple[Unidade, tuple[Contribuicao, ...]]] = []
    incompletos: list[Incompleto] = []
    fora: list[ForaDaOrdem] = []
    for candidato in conferidos:
        if candidato.estado is not EstadoDaQualificacao.ACTIONABLE:
            fora.append(ForaDaOrdem(candidato.unidade, candidato.estado))
            continue
        contribuicoes = _contribuicoes(candidato, politica, componentes)
        faltam = tuple(c for c in componentes if candidato.valor_de(c) is None)
        if faltam:
            incompletos.append(Incompleto(candidato.unidade, faltam, contribuicoes))
        else:
            completos.append((candidato.unidade, contribuicoes))
    return RankingResult(
        politica=politica,
        icp=icp,
        qualificacao=conferidos[0].qualificacao,
        componentes=componentes,
        soma_dos_pesos=soma_dos_pesos,
        ordem=_ordenar(completos, soma_dos_pesos),
        incompletos=tuple(incompletos),
        fora_da_ordem=tuple(fora),
    )
