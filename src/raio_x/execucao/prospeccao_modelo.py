"""Tipos, erros e a porta da ProspectingRun (#154): o que a borda HTTP conhece.

Camada de Aplicação, sem importar `raio_x.discovery`, `raio_x.catalogo` nem `raio_x.db`: a `web`
usa só este módulo (o contrato `web-sem-catalogo` do `.importlinter` proíbe o caminho indireto), e
o serviço de verdade, em `raio_x.execucao.prospeccao`, é ligado a ela por injeção.

Cada erro tem um `codigo` estável, que a API devolve, e uma mensagem fixa: nenhuma repete o valor
recebido (plano, identidade, cursor) nem o que está gravado.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from raio_x.erros import ErroSift

__all__ = [
    "ESTADOS_DA_PROSPECCAO",
    "MAX_AMBIGUOS_NA_PREVIA",
    "MAX_SELECIONADOS",
    "MODOS_DE_SELECAO",
    "TAMANHO_DA_PAGINA",
    "TAMANHO_MAXIMO_DA_PAGINA",
    "CorpoInvalido",
    "CursorInvalidoNaPrevia",
    "ErroProspeccao",
    "FonteIndisponivel",
    "ItemDaPrevia",
    "OrcamentoNaoConfirmado",
    "PaginaDaPrevia",
    "PlanoRecusado",
    "PortaProspeccao",
    "ProspeccaoIndisponivel",
    "Prospeccao",
    "ProspeccaoInexistente",
    "ResultadoDaSelecao",
    "SelecaoInvalida",
    "SelecaoJaFeita",
]

ESTADOS_DA_PROSPECCAO = ("previa_pronta", "selecionada")
MODOS_DE_SELECAO = ("automatica", "manual")
TAMANHO_DA_PAGINA = 50
TAMANHO_MAXIMO_DA_PAGINA = 1000  # o mesmo de `Descoberta.pagina`
# Os ambíguos não são promovidos nem paginados; a prévia mostra os primeiros e o total.
MAX_AMBIGUOS_NA_PREVIA = 200
MAX_SELECIONADOS = 10_000  # o teto da `meta` do QueryPlan


class ErroProspeccao(ErroSift):
    """Base das recusas da ProspectingRun. `codigo` é estável e vai para a API; sem valores."""

    codigo = "erro_de_prospeccao"


class PlanoRecusado(ErroProspeccao, ValueError):
    """O plano não é um QueryPlan válido (campo ausente, fora do formato ou incoerente)."""

    codigo = "plano_invalido"


class ProspeccaoInexistente(ErroProspeccao):
    """Não há prospecção com esse id neste Workspace."""

    codigo = "prospeccao_inexistente"


class CursorInvalidoNaPrevia(ErroProspeccao, ValueError):
    """Cursor malformado ou de outra prospecção, ou tamanho de página fora de 1 a 1.000."""

    codigo = "cursor_invalido"


class SelecaoInvalida(ErroProspeccao, ValueError):
    """A seleção está vazia, repete uma identidade, ou cita quem não é candidato da prospecção."""

    codigo = "selecao_invalida"


class OrcamentoNaoConfirmado(ErroProspeccao, ValueError):
    """A confirmação do orçamento falta ou não é a `meta` e o `orcamento` do plano congelado."""

    codigo = "orcamento_nao_confirmado"


class SelecaoJaFeita(ErroProspeccao):
    """A prospecção já foi selecionada de outro modo ou com outros candidatos; nada foi alterado."""

    codigo = "selecao_ja_feita"


class FonteIndisponivel(ErroProspeccao):
    """A fonte de descoberta não pôde ser lida (por exemplo, nenhum catálogo publicado)."""

    codigo = "fonte_indisponivel"


class ProspeccaoIndisponivel(ErroProspeccao):
    """Esta instância do app não tem a prospecção ligada (sem banco ou sem catálogo configurado)."""

    codigo = "prospeccao_indisponivel"


class CorpoInvalido(ErroProspeccao, ValueError):
    """O corpo do pedido não tem a forma esperada."""

    codigo = "corpo_invalido"


@dataclass(frozen=True, slots=True)
class Prospeccao:
    """A ProspectingRun: o plano congelado e o resultado congelado da descoberta."""

    workspace_id: str
    prospecting_run_id: str
    estado: str
    plano_sha256: str
    plano: Mapping[str, Any]
    duplicada_de: str | None
    versoes: Sequence[Mapping[str, str]]
    contagens: Mapping[str, int]
    recusas: Sequence[Mapping[str, str]]
    avisos: Sequence[str]
    orcamento_esgotado: bool
    total_candidatos: int
    total_ambiguos: int
    modo_selecao: str | None
    total_selecionados: int | None
    criada_em: str
    selecionada_em: str | None

    def como_dict(self) -> dict[str, Any]:
        """O corpo da API, sem o `workspace_id`: o Workspace é do servidor, não do pedido."""
        return {
            "prospecting_run_id": self.prospecting_run_id,
            "estado": self.estado,
            "plano_sha256": self.plano_sha256,
            "plano": dict(self.plano),
            "duplicada_de": self.duplicada_de,
            "versoes": [dict(v) for v in self.versoes],
            "contagens": dict(self.contagens),
            "recusas": [dict(r) for r in self.recusas],
            "avisos": list(self.avisos),
            "orcamento_esgotado": self.orcamento_esgotado,
            "total": self.total_candidatos,
            "total_ambiguos": self.total_ambiguos,
            "modo_selecao": self.modo_selecao,
            "total_selecionados": self.total_selecionados,
            "criada_em": self.criada_em,
            "selecionada_em": self.selecionada_em,
        }


@dataclass(frozen=True, slots=True)
class ItemDaPrevia:
    """Um candidato resolvido da prévia e a marca de seleção dele."""

    identidade: str
    candidato: Mapping[str, Any]
    resolucao: Mapping[str, Any]
    selecionado: bool
    investigation_run_id: str | None

    def como_dict(self) -> dict[str, Any]:
        return {
            "identidade": self.identidade,
            "candidato": dict(self.candidato),
            "resolucao": dict(self.resolucao),
            "selecionado": self.selecionado,
            "investigation_run_id": self.investigation_run_id,
        }


@dataclass(frozen=True, slots=True)
class PaginaDaPrevia:
    """Uma página da prévia (`itens`, `proximo`, `total`) e o resumo que vale para a prévia inteira."""

    prospeccao: Prospeccao
    itens: Sequence[ItemDaPrevia]
    proximo: str | None
    ambiguos: Sequence[ItemDaPrevia]

    def como_dict(self) -> dict[str, Any]:
        p = self.prospeccao
        return {
            "prospecting_run_id": p.prospecting_run_id,
            "plano_sha256": p.plano_sha256,
            "estado": p.estado,
            "itens": [i.como_dict() for i in self.itens],
            "proximo": self.proximo,
            "total": p.total_candidatos,
            "ambiguos": [i.como_dict() for i in self.ambiguos],
            "total_ambiguos": p.total_ambiguos,
            "contagens": dict(p.contagens),
            "recusas": [dict(r) for r in p.recusas],
            "avisos": list(p.avisos),
            "orcamento_esgotado": p.orcamento_esgotado,
            "versoes": [dict(v) for v in p.versoes],
        }


@dataclass(frozen=True, slots=True)
class ResultadoDaSelecao:
    """A seleção gravada: quem foi escolhido e a InvestigationRun criada para cada um.

    `criada` é falso quando o pedido repetiu uma seleção já feita (nada novo foi gravado).
    """

    prospecting_run_id: str
    plano_sha256: str
    modo: str
    execucoes: Sequence[tuple[str, str]]
    criada: bool

    def como_dict(self) -> dict[str, Any]:
        return {
            "prospecting_run_id": self.prospecting_run_id,
            "plano_sha256": self.plano_sha256,
            "modo": self.modo,
            "identidades": [identidade for identidade, _ in self.execucoes],
            "execucoes": [
                {"identidade": identidade, "investigation_run_id": execucao}
                for identidade, execucao in self.execucoes
            ],
            "criada": self.criada,
        }


class PortaProspeccao(Protocol):
    """O que a borda HTTP usa do serviço. Toda operação vale para o Workspace do serviço."""

    def criar(
        self, plano: object, confirmacao: Mapping[str, Any] | None = None
    ) -> Prospeccao: ...

    def duplicar(
        self, prospecting_run_id: str, confirmacao: Mapping[str, Any] | None = None
    ) -> Prospeccao: ...

    def obter(self, prospecting_run_id: str) -> Prospeccao: ...

    def previa(
        self,
        prospecting_run_id: str,
        *,
        tamanho: int = TAMANHO_DA_PAGINA,
        apos: str | None = None,
    ) -> PaginaDaPrevia: ...

    def selecionar(
        self,
        prospecting_run_id: str,
        *,
        modo: str,
        identidades: Sequence[str] | None,
    ) -> ResultadoDaSelecao: ...
