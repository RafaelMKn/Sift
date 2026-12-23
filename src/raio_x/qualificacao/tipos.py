"""Tipos públicos da qualificação (#306, parte 1 da #46). Imutáveis e validados na criação.

Contrato e regras: `docs/engenharia/qualificacao.md`.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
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


# O único resultado que cada código explica.
_RESULTADO_DO_CODIGO = {
    CodigoDoGate.ATENDIDO: Resultado.PASSOU,
    CodigoDoGate.NAO_ATENDIDO: Resultado.FALHOU,
    CodigoDoGate.SEM_DADO: Resultado.DESCONHECIDO,
    CodigoDoGate.SEM_REFERENCIA: Resultado.DESCONHECIDO,
    CodigoDoGate.BLOQUEADO: Resultado.BLOQUEADO,
    CodigoDoGate.FIT_NULO: Resultado.DESCONHECIDO,
    CodigoDoGate.FIT_ABAIXO_DO_LIMIAR: Resultado.FALHOU,
    CodigoDoGate.CRITERIO_IMPEDITIVO: Resultado.FALHOU,
    CodigoDoGate.CRITERIO_NAO_ATENDIDO: Resultado.FALHOU,
    CodigoDoGate.CRITERIO_SEM_AVALIACAO: Resultado.DESCONHECIDO,
}
# Os códigos que só um gate usa; os outros valem para todos.
_GATE_DO_CODIGO = {
    CodigoDoGate.FIT_NULO: Gate.FIT,
    CodigoDoGate.FIT_ABAIXO_DO_LIMIAR: Gate.FIT,
    CodigoDoGate.CRITERIO_IMPEDITIVO: Gate.ICP,
    CodigoDoGate.CRITERIO_NAO_ATENDIDO: Gate.ICP,
    CodigoDoGate.CRITERIO_SEM_AVALIACAO: Gate.ICP,
}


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
    """Texto não vazio que cabe em UTF-8; sem isso, ele não pode ser gravado."""
    if not isinstance(valor, str) or not valor.strip():
        return False
    try:
        valor.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def texto(valor: object) -> str:
    if not isinstance(valor, str) or not _e_texto(valor):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    return valor


def e_versao(valor: object) -> bool:
    """Inteiro a partir de 1 que cabe num INTEGER do SQLite."""
    return type(valor) is int and 1 <= valor < 2**63


def instante(valor: object) -> datetime:
    """Data com fuso, em UTC. No fuso de origem, a hora repetida do fim do horário de verão engana."""
    if not isinstance(valor, datetime) or valor.utcoffset() is None:
        raise recusar(CodigoDeRecusa.DATA_INVALIDA)
    try:
        return valor.astimezone(UTC)
    except OverflowError:
        raise recusar(CodigoDeRecusa.DATA_INVALIDA) from None


def conferir_alvo(valor: object) -> None:
    if not isinstance(valor, Alvo):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    try:
        exigir(_e_texto(valor.id))
        alvo_valido(valor)
    except IdentidadeInvalida:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA) from None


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
            and e_versao(self.versao),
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
            and e_versao(self.versao)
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
        conferir_alvo(self.alvo)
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


def mesmo_workspace(workspace_id: str, icp: object, politica: object) -> None:
    if not isinstance(icp, Icp):
        raise recusar(CodigoDeRecusa.ICP_INVALIDO)
    if not isinstance(politica, QualificationPolicy):
        raise recusar(CodigoDeRecusa.POLITICA_INVALIDA)
    exigir(
        {icp.workspace_id, politica.workspace_id} == {workspace_id},
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
    )


@dataclass(frozen=True, slots=True)
class GateResult:
    """O código explica o resultado, e o par é conferido.

    Gate que passou cita ao menos uma referência; sem ela, uma mudança não deixaria a
    qualificação `stale`. A exceção é `bloqueios`: não achar bloqueio não tem o que citar.
    """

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
        exigir(
            _RESULTADO_DO_CODIGO[self.codigo] is self.resultado
            and _GATE_DO_CODIGO.get(self.codigo, self.gate) is self.gate
        )
        citadas = _tupla_de(self.referencias, Referencia)
        exigir(
            bool(citadas)
            or self.resultado is not Resultado.PASSOU
            or self.gate is Gate.BLOQUEIOS
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class Qualification:
    """Veredito de um alvo para uma oferta sob um ICP e uma política.

    Não há campo de estado: ele sai dos oito resultados. A que deixou de valer é uma
    `StaleQualification`, e só ela tem motivos. As datas ficam em UTC.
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

    def __post_init__(self) -> None:
        exigir(
            _e_texto(self.workspace_id)
            and _e_texto(self.qualification_id)
            and _e_texto(self.oferta_id)
        )
        conferir_alvo(self.alvo)
        mesmo_workspace(self.workspace_id, self.icp, self.politica)
        exigir(tuple(g.gate for g in _tupla_de(self.gates, GateResult)) == tuple(Gate))
        # A mesma referência com duas marcas, em gates diferentes, é recusada.
        juntar_referencias(r for g in self.gates for r in g.referencias)
        object.__setattr__(self, "criada_em", instante(self.criada_em))
        if self.valida_ate is not None:
            object.__setattr__(self, "valida_ate", instante(self.valida_ate))
            exigir(self.valida_ate >= self.criada_em, CodigoDeRecusa.DATA_INVALIDA)

    @property
    def motivos_de_stale(self) -> tuple[MotivoDeStale, ...]:
        return ()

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


@dataclass(frozen=True, slots=True, kw_only=True)
class StaleQualification(Qualification):
    """Qualificação que deixou de valer, com os resultados antigos e ao menos um motivo.

    É um tipo à parte para `dataclasses.replace` não a devolver a um estado válido.
    """

    motivos_de_stale: tuple[MotivoDeStale, ...] = field()

    def __post_init__(self) -> None:
        # Com `slots=True`, `super()` sem argumentos aponta para a classe errada.
        Qualification.__post_init__(self)
        exigir(bool(_tupla_de(self.motivos_de_stale, MotivoDeStale)))
