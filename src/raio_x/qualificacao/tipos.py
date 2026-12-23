"""Tipos públicos da qualificação (#306, parte 1 da #46). Imutáveis e validados na criação.

Contrato e regras: `docs/engenharia/qualificacao.md`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from raio_x.empresas import Alvo, IdentidadeInvalida, alvo_valido
from raio_x.qualificacao.erros import CodigoDeRecusa, QualificacaoRecusada

# Escala do Fit; a mesma de `raio_x.analise.Fit`. O limiar não mora aqui: é da política.
ESCALA_DO_FIT = (0, 1, 3, 7, 10)


class Gate(StrEnum):
    """Os oito gates obrigatórios, na ordem do contrato da M4."""

    IDENTIDADE = "identidade"
    CADASTRO_ATIVO = "cadastro_ativo"
    ICP = "icp"
    FIT = "fit"
    OPORTUNIDADE = "oportunidade"
    CONTATO = "contato"
    ABORDAGEM = "abordagem"
    BLOQUEIOS = "bloqueios"


class Resultado(StrEnum):
    PASSOU = "passou"
    FALHOU = "falhou"
    DESCONHECIDO = "desconhecido"
    BLOQUEADO = "bloqueado"


class Estado(StrEnum):
    ACTIONABLE = "actionable"
    PENDING = "pending"
    INELIGIBLE = "ineligible"
    BLOCKED = "blocked"
    STALE = "stale"


class CodigoDoGate(StrEnum):
    """Por que um gate teve o resultado que teve."""

    ATENDIDO = "atendido"
    NAO_ATENDIDO = "nao_atendido"
    SEM_DADO = "sem_dado"
    SEM_REFERENCIA = "sem_referencia"
    BLOQUEADO = "bloqueado"
    FIT_NULO = "fit_nulo"
    FIT_ABAIXO_DO_LIMIAR = "fit_abaixo_do_limiar"
    CRITERIO_IMPEDITIVO = "criterio_impeditivo"
    CRITERIO_NAO_ATENDIDO = "criterio_nao_atendido"
    CRITERIO_SEM_AVALIACAO = "criterio_sem_avaliacao"


class MotivoDeStale(StrEnum):
    ICP_MUDOU = "icp_mudou"
    POLITICA_MUDOU = "politica_mudou"
    REFERENCIA_MUDOU = "referencia_mudou"
    VENCIDA = "vencida"


class TipoDeReferencia(StrEnum):
    CLAIM = "claim"
    EVIDENCE = "evidence"


def recusar(codigo: CodigoDeRecusa) -> QualificacaoRecusada:
    return QualificacaoRecusada(codigo)


def exigir(
    vale: bool, codigo: CodigoDeRecusa = CodigoDeRecusa.ENTRADA_INVALIDA
) -> None:
    if not vale:
        raise recusar(codigo)


def _e_texto(valor: object) -> bool:
    return isinstance(valor, str) and bool(valor.strip())


def _e_versao(valor: object) -> bool:
    return type(valor) is int and valor >= 1


def instante(valor: object) -> datetime:
    """Data com fuso."""
    if not isinstance(valor, datetime) or valor.utcoffset() is None:
        raise recusar(CodigoDeRecusa.DATA_INVALIDA)
    return valor


def _tupla_de[T](valor: object, tipo: type[T]) -> tuple[T, ...]:
    if not isinstance(valor, tuple) or not all(isinstance(v, tipo) for v in valor):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    return valor


@dataclass(frozen=True, slots=True, order=True)
class Referencia:
    """Um Claim ou uma Evidence que sustenta um dado.

    `marca` é a versão do registro, escolhida por quem chama (por exemplo, um hash do valor
    vigente). Marca diferente na hora da conferência deixa a qualificação `stale`.
    """

    tipo: TipoDeReferencia
    id: str
    marca: str

    def __post_init__(self) -> None:
        exigir(
            isinstance(self.tipo, TipoDeReferencia)
            and _e_texto(self.id)
            and _e_texto(self.marca)
        )


def juntar_referencias(grupos: Iterable[Referencia]) -> tuple[Referencia, ...]:
    """Sem repetição e em ordem; a mesma referência com duas marcas é recusada."""
    unicas: dict[tuple[str, str], Referencia] = {}
    divergente = False
    for ref in grupos:
        divergente |= unicas.setdefault((ref.tipo, ref.id), ref) != ref
    exigir(not divergente, CodigoDeRecusa.REFERENCIA_DIVERGENTE)
    return tuple(unicas[chave] for chave in sorted(unicas))


def _conferir_dado(oferta_id: object, referencias: object, bloqueado: object) -> None:
    exigir(_e_texto(oferta_id) and type(bloqueado) is bool)
    _tupla_de(referencias, Referencia)


@dataclass(frozen=True, slots=True)
class Dado:
    """Dado de um gate de sim ou não. `atendido=None` é desconhecido.

    No gate `bloqueios`, `atendido=True` diz que a conferência não achou bloqueio; bloqueio
    ativo entra como `bloqueado=True`. A revisão humana também entra por aqui.
    """

    oferta_id: str
    atendido: bool | None
    referencias: tuple[Referencia, ...] = ()
    bloqueado: bool = False

    def __post_init__(self) -> None:
        exigir(self.atendido is None or type(self.atendido) is bool)
        _conferir_dado(self.oferta_id, self.referencias, self.bloqueado)


@dataclass(frozen=True, slots=True)
class DadoDeFit:
    oferta_id: str
    nota: int | None
    referencias: tuple[Referencia, ...] = ()
    bloqueado: bool = False

    def __post_init__(self) -> None:
        # `7.0` e `True` são iguais a notas da escala, mas não são notas.
        exigir(
            self.nota is None
            or (type(self.nota) is int and self.nota in ESCALA_DO_FIT),
            CodigoDeRecusa.FIT_INVALIDO,
        )
        _conferir_dado(self.oferta_id, self.referencias, self.bloqueado)


@dataclass(frozen=True, slots=True)
class CriterioAvaliado:
    criterio_id: str
    atendido: bool | None
    referencias: tuple[Referencia, ...] = ()

    def __post_init__(self) -> None:
        exigir(
            _e_texto(self.criterio_id)
            and (self.atendido is None or type(self.atendido) is bool)
        )
        _tupla_de(self.referencias, Referencia)


@dataclass(frozen=True, slots=True)
class DadoDeIcp:
    """Avaliação dos critérios do ICP para o alvo."""

    oferta_id: str
    criterios: tuple[CriterioAvaliado, ...]
    bloqueado: bool = False

    def __post_init__(self) -> None:
        _conferir_dado(self.oferta_id, (), self.bloqueado)
        _tupla_de(self.criterios, CriterioAvaliado)


@dataclass(frozen=True, slots=True)
class Icp:
    """Cliente ideal, chave `(workspace_id, icp_id, versao)`. Mudar é criar outra versão."""

    workspace_id: str
    icp_id: str
    versao: int
    obrigatorios: tuple[str, ...]
    impeditivos: tuple[str, ...] = ()
    opcionais: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        invalido = CodigoDeRecusa.ICP_INVALIDO
        exigir(
            _e_texto(self.workspace_id)
            and _e_texto(self.icp_id)
            and _e_versao(self.versao),
            invalido,
        )
        listas = (self.obrigatorios, self.impeditivos, self.opcionais)
        exigir(all(isinstance(lista, tuple) for lista in listas), invalido)
        todos = [c for lista in listas for c in lista]
        exigir(all(_e_texto(c) for c in todos), invalido)
        exigir(bool(self.obrigatorios) and len(set(todos)) == len(todos), invalido)
        # A ordem dos critérios não faz parte da identidade.
        for nome in ("obrigatorios", "impeditivos", "opcionais"):
            object.__setattr__(self, nome, tuple(sorted(getattr(self, nome))))


@dataclass(frozen=True, slots=True)
class QualificationPolicy:
    """Chave `(workspace_id, policy_id, versao)`. O limiar não tem valor padrão no código."""

    workspace_id: str
    policy_id: str
    versao: int
    limiar_de_fit: int

    def __post_init__(self) -> None:
        # Limiar 0 liberaria o Fit proibido.
        exigir(
            _e_texto(self.workspace_id)
            and _e_texto(self.policy_id)
            and _e_versao(self.versao)
            and type(self.limiar_de_fit) is int
            and self.limiar_de_fit in ESCALA_DO_FIT[1:],
            CodigoDeRecusa.POLITICA_INVALIDA,
        )


_TIPOS_DOS_DADOS: dict[Gate, type] = {Gate.ICP: DadoDeIcp, Gate.FIT: DadoDeFit}


@dataclass(frozen=True, slots=True, kw_only=True)
class EntradaDaQualificacao:
    """Um alvo, uma oferta e um dado por gate. Os campos têm o código do gate.

    Gate sem dado (`None`) fica `desconhecido`. Dado de outra oferta é recusado.
    """

    workspace_id: str
    alvo: Alvo
    oferta_id: str
    identidade: Dado | None = None
    cadastro_ativo: Dado | None = None
    icp: DadoDeIcp | None = None
    fit: DadoDeFit | None = None
    oportunidade: Dado | None = None
    contato: Dado | None = None
    abordagem: Dado | None = None
    bloqueios: Dado | None = None

    def __post_init__(self) -> None:
        exigir(_e_texto(self.workspace_id) and _e_texto(self.oferta_id))
        exigir(isinstance(self.alvo, Alvo) and _e_texto(self.alvo.id))
        try:
            alvo_valido(self.alvo)
        except IdentidadeInvalida:
            raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA) from None
        dados = {gate: getattr(self, gate.value) for gate in Gate}
        exigir(
            all(
                d is None or type(d) is _TIPOS_DOS_DADOS.get(g, Dado)
                for g, d in dados.items()
            )
        )
        exigir(
            all(d is None or d.oferta_id == self.oferta_id for d in dados.values()),
            CodigoDeRecusa.OFERTA_DIVERGENTE,
        )


@dataclass(frozen=True, slots=True)
class GateResult:
    gate: Gate
    resultado: Resultado
    codigo: CodigoDoGate
    referencias: tuple[Referencia, ...] = ()

    def __post_init__(self) -> None:
        exigir(
            isinstance(self.gate, Gate)
            and isinstance(self.resultado, Resultado)
            and isinstance(self.codigo, CodigoDoGate)
        )
        _tupla_de(self.referencias, Referencia)


@dataclass(frozen=True, slots=True, kw_only=True)
class Qualification:
    """Veredito de um alvo para uma oferta sob um ICP e uma política.

    Não há campo de estado: ele sai dos oito resultados e dos motivos de `stale`.
    """

    workspace_id: str
    qualification_id: str
    alvo: Alvo
    oferta_id: str
    icp: Icp
    politica: QualificationPolicy
    gates: tuple[GateResult, ...]
    criada_em: datetime
    valida_ate: datetime | None
    motivos_de_stale: tuple[MotivoDeStale, ...] = ()

    def __post_init__(self) -> None:
        exigir(_e_texto(self.qualification_id))
        exigir(tuple(g.gate for g in _tupla_de(self.gates, GateResult)) == tuple(Gate))
        _tupla_de(self.motivos_de_stale, MotivoDeStale)
        instante(self.criada_em)
        if self.valida_ate is not None:
            exigir(
                instante(self.valida_ate) >= self.criada_em,
                CodigoDeRecusa.DATA_INVALIDA,
            )

    @property
    def estado(self) -> Estado:
        if self.motivos_de_stale:
            return Estado.STALE
        resultados = {g.resultado for g in self.gates}
        for resultado, estado in (
            (Resultado.BLOQUEADO, Estado.BLOCKED),
            (Resultado.FALHOU, Estado.INELIGIBLE),
            (Resultado.DESCONHECIDO, Estado.PENDING),
        ):
            if resultado in resultados:
                return estado
        return Estado.ACTIONABLE

    @property
    def lacunas(self) -> tuple[Gate, ...]:
        """Gates desconhecidos, na ordem do contrato."""
        return tuple(
            g.gate for g in self.gates if g.resultado is Resultado.DESCONHECIDO
        )

    @property
    def referencias(self) -> tuple[Referencia, ...]:
        return juntar_referencias(r for g in self.gates for r in g.referencias)
