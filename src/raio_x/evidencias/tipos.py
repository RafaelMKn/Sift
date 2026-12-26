"""Tipos de evidências (ADR 0010, #200): Claim, Evidence, EvidenceRef e Revisao.

Todos são imutáveis. As chaves seguem a ADR 0010:

- Claim: `(workspace_id, claim_id)`.
- Evidence: `(workspace_id, evidence_id)`.
- EvidenceRef: `(workspace_id, claim_id, evidence_id)`.
- Revisao: `(workspace_id, claim_id, versao)`.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from raio_x.empresas import Alvo
from raio_x.frescor import PrazoAplicado


class EstadoClaim(StrEnum):
    OBSERVADO = "observado"
    ESTIMADO = "estimado"
    DESCONHECIDO = "desconhecido"
    CONFLITANTE = "conflitante"
    RESTRITO = "restrito"
    DESATUALIZADO = "desatualizado"


class Natureza(StrEnum):
    FATO = "fato"
    RELATO_DE_TERCEIRO = "relato_de_terceiro"
    HIPOTESE = "hipotese"


class Dimensao(StrEnum):
    COMERCIAL = "comercial"
    CS = "cs"
    SUPORTE = "suporte"
    RISCO = "risco"


class TipoEvidencia(StrEnum):
    OBSERVADO = "observado"
    ESTIMADO = "estimado"


class Veredito(StrEnum):
    """Resposta sobre a relevância do trecho para o Claim (`ValidadorSemantico` e `EvidenceRef.relevancia`)."""

    SUSTENTA = "sustenta"
    NAO_SUSTENTA = "nao_sustenta"
    INCONCLUSIVO = "inconclusivo"


class Metodo(StrEnum):
    """Como a relevância de um EvidenceRef foi decidida."""

    CAMPO = "campo"
    VALOR_NO_TRECHO = "valor_no_trecho"
    VALIDADOR_SEMANTICO = "validador_semantico"
    NENHUM = "nenhum"


@dataclass(frozen=True, slots=True)
class Claim:
    """Afirmação sobre um alvo. O valor original nunca muda; as correções são `Revisao`."""

    workspace_id: str
    claim_id: str
    alvo: Alvo
    campo: str
    valor: str
    dimensao: Dimensao
    natureza: Natureza
    criado_em: str


@dataclass(frozen=True, slots=True)
class Evidence:
    """Trecho literal de um Snapshot.

    Numa fonte restrita, `trecho` é `None`: só ficam a referência (`snapshot_id`) e o hash
    (`trecho_sha256`). `coletada_em` vem do Snapshot, nunca do chamador.
    """

    workspace_id: str
    evidence_id: str
    snapshot_id: str
    observation_id: str | None
    url_origem: str
    coletada_em: str
    tipo: TipoEvidencia
    trecho: str | None
    trecho_sha256: str
    restrita: bool
    criado_em: str


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    """Ligação de muitos para muitos entre Claim e Evidence, com a decisão de relevância.

    `valor_evidenciado` é o valor que a evidência mostra para o campo: o da FieldObservation
    (método `campo`) ou o do próprio Claim (método `valor_no_trecho` ou `validador_semantico`).
    `valor_sha256` é o SHA-256 do valor normalizado e serve para comparar valores sem guardá-los.

    Numa Evidence de fonte restrita o EvidenceRef guarda só o hash: `valor_evidenciado` é
    `None`, como o `trecho` da própria Evidence (L-103).
    """

    workspace_id: str
    claim_id: str
    evidence_id: str
    relevancia: Veredito
    metodo: Metodo
    valor_evidenciado: str | None
    valor_sha256: str | None
    criado_em: str


@dataclass(frozen=True, slots=True)
class Revisao:
    """Correção humana do valor de um Claim, só de acréscimo. A versão 1 é o Claim original."""

    workspace_id: str
    claim_id: str
    versao: int
    revisor: str
    motivo: str
    valor_corrigido: str
    revisado_em: str


@dataclass(frozen=True, slots=True)
class VersaoDoClaim:
    """Uma linha do histórico: a versão 1 é o original (sem revisor nem motivo)."""

    versao: int
    valor: str
    revisor: str | None
    motivo: str | None
    em: str


@dataclass(frozen=True, slots=True)
class EvidenciaDoClaim:
    """Evidence com o EvidenceRef que a liga a um Claim."""

    ref: EvidenceRef
    evidencia: Evidence


@dataclass(frozen=True, slots=True)
class SituacaoDoClaim:
    """Estado derivado de um Claim, num instante e com um prazo de frescor."""

    claim: Claim
    estado: EstadoClaim
    valor_vigente: str
    evidencias: tuple[EvidenciaDoClaim, ...]


@dataclass(frozen=True, slots=True)
class SituacaoPorPolitica(SituacaoDoClaim):
    """O prazo do último apoio a vencer, quando o estado depende do frescor."""

    prazo: PrazoAplicado | None
    vence_em: datetime | None
    politica: str
    """Hash da política consultada."""
