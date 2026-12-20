"""Compara duas rodadas sintéticas e devolve somente agregados."""

import re
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from typing import Literal

type Par = tuple[int, int]
type Natureza = Literal["observado", "estimativa"]


@dataclass(frozen=True, slots=True)
class Gasto:
    chamadas: Decimal
    repeticoes: Decimal
    verificacao: Decimal
    infraestrutura: Decimal
    creditos: Decimal

    def liquido(self) -> Decimal:
        custos = (self.chamadas, self.repeticoes, self.verificacao, self.infraestrutura)
        for valor in (*custos, self.creditos):
            if type(valor) is not Decimal or not valor.is_finite() or valor < 0:
                raise ValueError("componente de gasto inválido")
            expoente = valor.as_tuple().exponent
            if not isinstance(expoente, int) or valor.adjusted() > 17 or expoente < -8:
                raise ValueError("componente de gasto fora da escala")
        # Até 26 algarismos por parcela, mais folga para as somas e a diferença.
        with localcontext(Context(prec=32)):
            bruto = sum(custos, Decimal(0))
            if self.creditos > bruto:
                raise ValueError("créditos acima do gasto bruto")
            return bruto - self.creditos


@dataclass(frozen=True, slots=True)
class Rodada:
    amostra: tuple[int, ...]
    referencia: tuple[Par, ...]
    janela: Par
    limite_consultas: int
    natureza: Natureza
    moeda: str
    vinculos: tuple[tuple[int, int, bool], ...]
    consultas: int
    sem_retorno: int
    motores: tuple[tuple[int, int, int], ...]
    gasto: Gasto


@dataclass(frozen=True, slots=True)
class Totais:
    alvos: int
    cobertos: int
    pares: int
    corretos: int
    dominios: int
    precisao: Fraction | None
    cobertura: Fraction | None
    consultas: int
    sem_retorno: int
    por_motor: tuple[Par, ...]
    requisicoes: int
    repeticoes: int
    gasto: Gasto
    total: Decimal


@dataclass(frozen=True, slots=True)
class Comparacao:
    natureza: Natureza
    moeda: str
    base: Totais
    opcao: Totais
    novos: int
    marginal: Decimal
    por_consulta: Fraction | None
    por_dominio_novo: Fraction | None


def _quantidade(n: int) -> bool:
    return type(n) is int and n >= 0


def _chave(n: int) -> bool:
    return _quantidade(n) and n > 0


def _pares(itens: tuple[Par, ...]) -> bool:
    return type(itens) is tuple and all(
        type(p) is tuple and len(p) == 2 and all(map(_chave, p)) for p in itens
    )


def _contexto(r: Rodada) -> tuple[object, ...]:
    if type(r) is not Rodada or type(r.gasto) is not Gasto:
        raise ValueError("rodada incompleta")
    if type(r.amostra) is not tuple or not r.amostra or not all(map(_chave, r.amostra)):
        raise ValueError("amostra inválida")
    alvos = frozenset(r.amostra)
    if len(alvos) != len(r.amostra):
        raise ValueError("alvo duplicado")
    if (
        not _pares(r.referencia)
        or len(r.referencia) != len(alvos)
        or dict(r.referencia).keys() != alvos
    ):
        raise ValueError("referência incompleta ou ambígua")
    if not _pares((r.janela,)) or r.janela[0] > r.janela[1]:
        raise ValueError("janela inválida")
    if not _quantidade(r.limite_consultas):
        raise ValueError("limite inválido")
    if type(r.natureza) is not str or r.natureza not in ("observado", "estimativa"):
        raise ValueError("natureza inválida")
    if type(r.moeda) is not str or not re.fullmatch("[A-Z]{3}", r.moeda):
        raise ValueError("moeda inválida")
    return (
        alvos,
        frozenset(r.referencia),
        r.janela,
        r.limite_consultas,
        r.natureza,
        r.moeda,
    )


def _confirmados(r: Rodada) -> set[Par]:
    if type(r.vinculos) is not tuple:
        raise ValueError("vínculos ausentes")
    alvos = set(r.amostra)
    pares = set()
    for item in r.vinculos:
        if type(item) is not tuple or len(item) != 3:
            raise ValueError("vínculo incompleto")
        alvo, dominio, confirmado = item
        if (
            not _chave(alvo)
            or alvo not in alvos
            or not _chave(dominio)
            or type(confirmado) is not bool
        ):
            raise ValueError("vínculo inválido")
        if confirmado:
            pares.add((alvo, dominio))
    return pares


def _trafego(r: Rodada) -> tuple[Par, ...]:
    if not _quantidade(r.consultas) or not _quantidade(r.sem_retorno):
        raise ValueError("quantidade inválida")
    if not r.sem_retorno <= r.consultas <= r.limite_consultas:
        raise ValueError("consultas fora dos limites")
    if type(r.motores) is not tuple:
        raise ValueError("motores ausentes")
    motores: dict[int, Par] = {}
    for item in r.motores:
        if type(item) is not tuple or len(item) != 3:
            raise ValueError("motor incompleto")
        motor, iniciais, extras = item
        if not _chave(motor) or motor in motores:
            raise ValueError("motor inválido ou duplicado")
        if (
            not _quantidade(iniciais)
            or not 0 < iniciais <= r.consultas
            or not _quantidade(extras)
        ):
            raise ValueError("requisições inválidas")
        motores[motor] = (iniciais + extras, extras)
    if sum(total - extras for total, extras in motores.values()) < r.consultas:
        raise ValueError("faltam requisições iniciais")
    return tuple(sorted(motores.values()))


def _razao(valor: int | Decimal, divisor: int) -> Fraction | None:
    return Fraction(valor) / divisor if divisor else None


def _resumir(r: Rodada) -> tuple[Totais, set[int]]:
    pares = _confirmados(r)
    dominios = {dominio for _, dominio in pares}
    cobertos = len({alvo for alvo, _ in pares})
    corretos = len(pares.intersection(r.referencia))
    motores = _trafego(r)
    totais = Totais(
        alvos=len(r.amostra),
        cobertos=cobertos,
        pares=len(pares),
        corretos=corretos,
        dominios=len(dominios),
        precisao=_razao(corretos, len(pares)),
        cobertura=_razao(cobertos, len(r.amostra)),
        consultas=r.consultas,
        sem_retorno=r.sem_retorno,
        por_motor=motores,
        requisicoes=sum(total for total, _ in motores),
        repeticoes=sum(extras for _, extras in motores),
        gasto=r.gasto,
        total=r.gasto.liquido(),
    )
    return totais, dominios


def comparar(base: Rodada, opcao: Rodada) -> Comparacao:
    """A base não inicia buscas. Ambas as rodadas usam o mesmo protocolo."""
    if _contexto(base) != _contexto(opcao):
        raise ValueError("rodadas não comparáveis")
    anterior, conhecidos = _resumir(base)
    if anterior.consultas:
        raise ValueError("base com busca")
    atual, encontrados = _resumir(opcao)
    novos = len(encontrados - conhecidos)
    with localcontext(Context(prec=32)):
        marginal = atual.total - anterior.total
    return Comparacao(
        base.natureza,
        base.moeda,
        anterior,
        atual,
        novos,
        marginal,
        _razao(marginal, atual.consultas),
        _razao(marginal, novos),
    )
