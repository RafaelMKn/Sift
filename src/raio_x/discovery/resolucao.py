"""Resolução de candidatos contra a identidade de empresas do Workspace (ADR 0010).

Regras (só leitura; nada é gravado):

1. CNPJ completo igual ao de uma Establishment do Workspace: `conhecida`, com a Company
   e a unidade dela. O CNPJ completo é único por Workspace.
2. Sem unidade igual, CNPJ raiz com exatamente uma Company: `conhecida`, só a Company
   (a unidade é nova). Com mais de uma Company na raiz: `ambigua`, que não é promovida.
3. Sem correspondência, ou sem CNPJ: `nova`.

Nunca se funde por nome nem por domínio: nenhum dos dois é consultado.

O CNPJ do candidato já chega conferido: `Candidato` aplica `empresas.normalizar_cnpj` (14 dígitos
com os verificadores corretos), então nenhum CNPJ inválido é resolvido por igualdade ou por raiz.

`ServicoEmpresas` não tem consulta por CNPJ e esta parte não altera `empresas.py`; por isso
o resolvedor usa a porta `ArmazenamentoEmpresas`, a mesma que o `ServicoEmpresas` usa.
"""

from __future__ import annotations

from dataclasses import dataclass

from raio_x.discovery.candidato import Candidato
from raio_x.empresas import ArmazenamentoEmpresas, validar_workspace

SITUACOES = ("nova", "conhecida", "ambigua")


@dataclass(frozen=True, slots=True)
class Resolucao:
    situacao: str
    criterio: str
    company_ids: tuple[str, ...] = ()
    establishment_id: str | None = None


@dataclass(frozen=True, slots=True)
class CandidatoResolvido:
    candidato: Candidato
    resolucao: Resolucao


class ResolvedorDeEmpresas:
    def __init__(self, armazenamento: ArmazenamentoEmpresas, workspace_id: str) -> None:
        self._arm = armazenamento
        self._workspace = validar_workspace(workspace_id)

    def resolver(self, candidato: Candidato) -> Resolucao:
        cnpj = candidato.cnpj
        if cnpj is None:
            return Resolucao("nova", "sem_cnpj")
        unidade = self._arm.obter_estabelecimento_por_cnpj(self._workspace, cnpj)
        if unidade is not None:
            return Resolucao(
                "conhecida",
                "cnpj_completo",
                (unidade["company_id"],),
                unidade["establishment_id"],
            )
        companies = self._arm.listar_companies_da_raiz(self._workspace, cnpj[:8])
        ids = tuple(sorted({c["company_id"] for c in companies}))
        if not ids:
            return Resolucao("nova", "sem_correspondencia")
        situacao = "conhecida" if len(ids) == 1 else "ambigua"
        return Resolucao(situacao, "cnpj_raiz", ids)
