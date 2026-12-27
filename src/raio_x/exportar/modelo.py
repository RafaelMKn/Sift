"""Tipos da entrega de uma lista. Valores exportados ficam fora do `repr`."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from raio_x.empresas import Alvo
from raio_x.erros import ErroSift

# P4 de docs/coleta/politicas-fontes.md: o direito sob o qual um contato sai.
DIREITOS = "contato_institucional"
VERSAO_DAS_COLUNAS = 2
COLUNAS_DA_ENTREGA = (
    "alvo_tipo",
    "alvo_id",
    "oferta_id",
    "nome",
    "cnpj",
    "segmento",
    "telefones",
    "emails",
    "fit",
    "posicao",
    "versao_do_ranking",
    "hipotese",
    "pergunta",
    "data",
    "evidencia",
    "fonte",
    "atribuicao",
)


class Finalidade(StrEnum):
    PROSPECCAO_COMERCIAL = "prospeccao_comercial"
    REVISAO_INTERNA = "revisao_interna"


class MotivoDeExclusao(StrEnum):
    """Por que o Lead inteiro ficou fora."""

    SEM_QUALIFICACAO = "sem_qualificacao"
    NAO_ACIONAVEL = "nao_acionavel"
    QUALIFICACAO_DESATUALIZADA = "qualificacao_desatualizada"
    BLOQUEADO = "bloqueado"
    NAO_CONFERIDO = "nao_conferido"


class MotivoDoCampo(StrEnum):
    """Por que um campo de um Lead exportado ficou fora."""

    FONTE_RESTRITA = "fonte_restrita"
    SEM_ORIGEM_CONFIRMADA = "sem_origem_confirmada"
    DESATUALIZADO = "desatualizado"
    CONTATO_NO_TEXTO = "contato_no_texto"
    DADO_VEDADO_NO_TEXTO = "dado_vedado_no_texto"
    SEM_POSICAO = "sem_posicao"
    RANKING_DE_OUTRA_QUALIFICACAO = "ranking_de_outra_qualificacao"


class CodigoDeRecusa(StrEnum):
    ENTRADA_INVALIDA = "entrada_invalida"
    UNIDADE_REPETIDA = "unidade_repetida"
    LIMITE_EXCEDIDO = "limite_excedido"
    ALVO_DESCONHECIDO = "alvo_desconhecido"
    EXPORTACAO_DESCONHECIDA = "exportacao_desconhecida"


class ExportacaoRecusada(ErroSift, ValueError):
    """A mensagem é só o código: nenhum valor recebido ou gravado aparece nela."""

    def __init__(self, codigo: CodigoDeRecusa) -> None:
        super().__init__(codigo.value)
        self.codigo = codigo


@dataclass(frozen=True, slots=True)
class Unidade:
    """Uma oportunidade: o alvo e a oferta."""

    alvo: Alvo
    oferta_id: str


@dataclass(frozen=True, slots=True)
class Colocacao:
    """A posição no ranking vigente e a qualificação em que ela se baseou."""

    ranking_id: str
    posicao: int
    versao: int
    qualification_id: str


@dataclass(frozen=True, slots=True)
class Campo:
    """Um campo exportado ou omitido: código, origem e motivo. Nunca o valor."""

    campo: str
    claim_id: str | None = None
    claim_versao: int | None = None
    evidence_id: str | None = None
    politica_fonte: str | None = None
    motivo: MotivoDoCampo | None = None


@dataclass(frozen=True, slots=True)
class Membro:
    """Um Lead da seleção. `celulas` só existe na prévia e no arquivo; o registro não a tem."""

    unidade: Unidade
    motivo: MotivoDeExclusao | None = None
    detalhe: str | None = None
    qualification_id: str | None = None
    colocacao: Colocacao | None = None
    campos: tuple[Campo, ...] = ()
    celulas: dict[str, str] = field(default_factory=dict, repr=False)

    @property
    def incluido(self) -> bool:
        return self.motivo is None


@dataclass(frozen=True, slots=True)
class Previa:
    membros: tuple[Membro, ...]

    @property
    def incluidos(self) -> tuple[Membro, ...]:
        return tuple(m for m in self.membros if m.incluido)

    @property
    def excluidos(self) -> tuple[Membro, ...]:
        return tuple(m for m in self.membros if not m.incluido)

    @property
    def campos_omitidos(self) -> int:
        return sum(c.motivo is not None for m in self.membros for c in m.campos)


@dataclass(frozen=True, slots=True)
class Entrega:
    """O que foi gravado e, só na geração, o arquivo."""

    export_id: str
    workspace_id: str
    finalidade: Finalidade
    criado_em: datetime
    criado_por: str
    previa: Previa
    arquivo: str = field(default="", repr=False)
