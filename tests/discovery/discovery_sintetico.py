"""Dados sintéticos da descoberta (#153). Nada vem de coleta nem de empresa real.

Os CNPJs válidos vêm de `catalogo_sintetico.cnpj_sintetico` (contador, dígitos corretos, sem
empresa real). `cnpj_invalido` só serve ao teste de recusa: a descoberta confere os dígitos
verificadores com `empresas.normalizar_cnpj` e descarta o que não passa. Os domínios são
`example.com` (reservado) e `example.com.br` (aceito pelo canário de domínios).
"""

from __future__ import annotations

from typing import Any

from catalogo_sintetico import cnpj_sintetico

from raio_x.discovery import (
    Candidato,
    CandidatoInvalido,
    Capacidades,
    PaginaBruta,
    QueryPlan,
)

WS = "ws-descoberta"
SITE_A = "www.example.com"
SITE_B = "example.com.br"


def cnpj_invalido(n: int) -> str:
    """CNPJ de 14 dígitos com o último dígito verificador trocado (nunca é válido)."""
    valido = cnpj_sintetico(n)
    return valido[:-1] + str((int(valido[-1]) + 1) % 10)


def plano(**sobre: Any) -> QueryPlan:
    base: dict[str, Any] = {"ufs": ["RJ"], "meta": 50, "orcamento": 500}
    base.update(sobre)
    return QueryPlan(**base)


class ArmazenamentoFalso:
    """Porta `ArmazenamentoEmpresas` em memória, só com o que a descoberta lê.

    Registra cada chamada e nunca grava: qualquer método de escrita levanta.
    """

    def __init__(self) -> None:
        self.estabelecimentos: dict[tuple[str, str], dict[str, Any]] = {}
        self.companies: list[dict[str, Any]] = []
        self.chamadas: list[str] = []

    def com_unidade(
        self, ws: str, cnpj: str, company_id: str, establishment_id: str
    ) -> None:
        self.estabelecimentos[(ws, cnpj)] = {
            "company_id": company_id,
            "establishment_id": establishment_id,
            "cnpj_completo": cnpj,
        }

    def com_company(
        self, ws: str, company_id: str, nome: str, cnpj_raiz: str | None
    ) -> None:
        self.companies.append(
            {
                "workspace_id": ws,
                "company_id": company_id,
                "nome": nome,
                "cnpj_raiz": cnpj_raiz,
            }
        )

    def obter_estabelecimento_por_cnpj(
        self, workspace_id: str, cnpj_completo: str
    ) -> dict[str, Any] | None:
        self.chamadas.append("obter_estabelecimento_por_cnpj")
        return self.estabelecimentos.get((workspace_id, cnpj_completo))

    def listar_companies_da_raiz(
        self, workspace_id: str, cnpj_raiz: str
    ) -> list[dict[str, Any]]:
        self.chamadas.append("listar_companies_da_raiz")
        return [
            c
            for c in self.companies
            if c["workspace_id"] == workspace_id and c["cnpj_raiz"] == cnpj_raiz
        ]


class AdaptadorFalso:
    """Adaptador que devolve páginas prontas; `falha_se_chamado` o torna uma armadilha."""

    def __init__(
        self,
        nome: str,
        fontes: tuple[str, ...],
        paginas: list[PaginaBruta] | None = None,
        *,
        falha_se_chamado: bool = False,
        filtros: frozenset[str] = frozenset(),
    ) -> None:
        self.nome = nome
        self.fontes = fontes
        self.paginas = paginas or []
        self.falha_se_chamado = falha_se_chamado
        self.filtros = filtros
        self.chamadas: list[str | None] = []

    def capabilities(self) -> Capacidades:
        return Capacidades(self.nome, self.filtros)

    def source_policy(self) -> tuple[str, ...]:
        return self.fontes

    def discover(
        self, plano: QueryPlan, *, limite: int, apos: str | None
    ) -> PaginaBruta:
        assert not self.falha_se_chamado, "adaptador de fonte não autorizada consultado"
        self.chamadas.append(apos)
        return self.paginas[len(self.chamadas) - 1]

    def normalize(self, bruto: object) -> Candidato:
        assert not self.falha_se_chamado, "adaptador de fonte não autorizada consultado"
        if isinstance(bruto, str):
            raise CandidatoInvalido("Registro sintético recusado.")
        assert isinstance(bruto, Candidato)
        return bruto


def pagina(
    *itens: object,
    proximo: str | None = None,
    versao: str = "v1",
    lidos: int | None = None,
) -> PaginaBruta:
    return PaginaBruta(
        tuple(itens), proximo, versao, len(itens) if lidos is None else lidos
    )


def candidato(n: int, **sobre: Any) -> Candidato:
    campos: dict[str, Any] = {
        "fonte": "rfb",
        "chave": cnpj_sintetico(n),
        "cnpj": cnpj_sintetico(n),
        "nome": f"Empresa Sintética {n:04d}",
    }
    campos.update(sobre)
    return Candidato(**campos)
