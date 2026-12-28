"""Tipos da proposta de cliente ideal pela web (#544).

Puro, como `historico_icp_modelo`: a borda HTTP importa daqui sem levar banco nem catálogo. A
ordem dos campos é a ordem do JSON das rotas. Contrato: `docs/engenharia/icp-historico.md`.
"""

from dataclasses import dataclass
from typing import Literal

Aviso = Literal["insuficiente"] | None


@dataclass(frozen=True, slots=True)
class ContagemDoCriterio:
    presentes: int
    ausentes: int
    sem_dado: int


@dataclass(frozen=True, slots=True)
class CriterioContado:
    criterio: str
    aviso: Aviso
    ganhos: ContagemDoCriterio
    perdidos: ContagemDoCriterio


@dataclass(frozen=True, slots=True)
class EmpresaDaAmostra:
    linha: int
    resultado: Literal["ganho", "perdido"]
    referencia: str
    company_id: str | None


@dataclass(frozen=True, slots=True)
class ContagemComLinhas:
    presentes: int
    ausentes: int
    sem_dado: int
    linhas: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class CriterioDaProposta:
    criterio: str
    papel: Literal["obrigatorio", "impeditivo", "opcional"] | None
    justificativa: str | None
    aviso: Aviso
    ganhos: ContagemComLinhas
    perdidos: ContagemComLinhas


@dataclass(frozen=True, slots=True)
class GrupoDaValidacao:
    total: int
    passam: int
    barrados: int
    sem_dado: int


@dataclass(frozen=True, slots=True)
class TesteDaProposta:
    aviso: Aviso
    ganhos: GrupoDaValidacao
    perdidos: GrupoDaValidacao


@dataclass(frozen=True, slots=True)
class UltimaProposta:
    criado_em: str
    modelo: str
    parametros_versao: str
    criterios: tuple[CriterioDaProposta, ...]
    teste: TesteDaProposta


@dataclass(frozen=True, slots=True)
class SituacaoDaProposta:
    historico_id: str
    oferta: str | None
    ia_configurada: bool
    limite_de_tokens: int
    ganhos: int
    perdidos: int
    aviso: Aviso
    contagens: tuple[CriterioContado, ...]
    candidatos_omitidos: int
    empresas: tuple[EmpresaDaAmostra, ...]
    ultima: UltimaProposta | None


@dataclass(frozen=True, slots=True)
class Tentativa:
    codigo: str
    tentativas: int
    tokens_reservados: int


@dataclass(frozen=True, slots=True)
class PropostaPedida(SituacaoDaProposta):
    tentativa: Tentativa
