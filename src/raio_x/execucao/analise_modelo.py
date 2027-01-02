"""Identidade, resultados e leitura da análise de uma investigação (#374)."""

import hashlib
import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Literal

from raio_x.empresas import validar_workspace
from raio_x.evidencias import SituacaoDoSite
from raio_x.oportunidades import EstadoDaOportunidade, FitDaOferta, MotivoDoEstado
from raio_x.proposicao_ia import CodigoDaProposicao


def id_da_analise(workspace_id: str, investigation_run_id: str) -> str:
    if not isinstance(investigation_run_id, str) or not investigation_run_id.strip():
        raise ValueError("Informe a investigação.")
    partes = ["analise", validar_workspace(workspace_id), investigation_run_id]
    return "ana-" + hashlib.sha256(json.dumps(partes).encode()).hexdigest()


class Passo(StrEnum):
    PREPARAR = "preparar_analise"
    CADASTRO = "registrar_cadastro"
    CLAIMS = "registrar_claims"
    COBERTURA = "avaliar_cobertura"
    FIT = "avaliar_fit"
    OPORTUNIDADE = "montar_oportunidade"
    QUALIFICAR = "qualificar"
    ORDENAR = "ordenar"


class CodigoDoSite(StrEnum):
    OUTRO_CNPJ = "outro_cnpj"
    CNPJ_SEM_VINCULO = "cnpj_sem_vinculo"

    @property
    def texto(self) -> str:
        if self is CodigoDoSite.OUTRO_CNPJ:
            return "O site mostra outro CNPJ."
        return "O site mostra um CNPJ que não foi possível ligar a esta empresa."


class CodigoDaAnalise(StrEnum):
    SEM_IA = "ia_nao_configurada"
    SEM_SALDO = "sem_orcamento_de_tokens"
    ABAIXO = "fit_abaixo_do_minimo"
    SEM_PAGINA = "sem_pagina"
    PAGINA_DE_ERRO = "pagina_de_erro"
    SEM_TRECHO = "sem_trecho_valido"
    SEM_DADOS = "sem_dados"
    AVALIADO = "avaliado"
    # Ofertas ou critérios acima do teto: nada foi pedido à IA.
    CRITERIOS_DEMAIS = "criterios_demais"


type CodigoIA = CodigoDaAnalise | CodigoDaProposicao


@dataclass(frozen=True, slots=True)
class ResultadoDoPasso:
    passo: Passo
    estado: Literal["concluido", "falhou", "precisa_nova_leitura"] = "concluido"
    codigo: str | None = field(default=None, repr=False)

    @classmethod
    def falha(cls, passo: Passo) -> "ResultadoDoPasso":
        return cls(passo, "falhou", f"{passo.value}_falhou")

    @property
    def encerra(self) -> bool:
        if self.estado == "precisa_nova_leitura":
            return True
        return self.estado == "falhou" and self.passo in (
            Passo.PREPARAR,
            Passo.OPORTUNIDADE,
        )


@dataclass(frozen=True, slots=True, repr=False)
class RegistroDoFit:
    """Mesmos campos do contrato de gravação da #315, inclusive quando a nota é nula."""

    chave_do_fit: str
    codigo: str
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, repr=False)
class FitAvaliado:
    fit: FitDaOferta
    registro_do_fit: RegistroDoFit


@dataclass(frozen=True, slots=True)
class ResultadoDaOferta:
    oferta_id: str = field(repr=False)
    estado: EstadoDaOportunidade
    motivos: tuple[MotivoDoEstado, ...]
    codigo_da_ia: CodigoIA


@dataclass(frozen=True, slots=True, repr=False)
class Analise:
    investigation_run_id: str
    estado: str
    situacao_do_alvo: Literal["resolvido", "ambiguo"] | None
    situacao_do_site: SituacaoDoSite | None
    passos: tuple[ResultadoDoPasso, ...]
    ofertas: tuple[ResultadoDaOferta, ...]

    def como_dict(self) -> dict[str, object]:
        """Projeção pública da #326. Não inclui o conteúdo dos itens."""
        return {
            "investigation_run_id": self.investigation_run_id,
            "estado": self.estado,
            "situacao_do_alvo": self.situacao_do_alvo,
            "situacao_do_site": self.situacao_do_site,
            "passos": [asdict(p) for p in self.passos],
            "ofertas": [asdict(o) for o in self.ofertas],
        }
