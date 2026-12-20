"""Erros da descoberta de candidatos. Nenhuma mensagem repete o valor recusado."""

from __future__ import annotations

from raio_x.erros import ErroSift


class ErroDiscovery(ErroSift):
    """Base das falhas esperadas da descoberta."""


class PlanoInvalido(ErroDiscovery, ValueError):
    """O QueryPlan recusado: campo ausente, de tipo errado, fora do domínio ou incoerente."""


class CandidatoInvalido(ErroDiscovery, ValueError):
    """O registro de uma fonte não virou um Candidato válido. `codigo` é estável e sem o valor."""

    codigo = "registro_nao_normalizado"


class CnpjInvalido(CandidatoInvalido):
    """O CNPJ do registro não passa na conferência dos dígitos verificadores."""

    codigo = "cnpj_invalido"


class FonteNaoAutorizada(ErroDiscovery):
    """O manifesto de fontes não autoriza o adaptador para descoberta; nada foi consultado."""


class AdaptadorInvalido(ErroDiscovery):
    """O adaptador quebrou o contrato: página incoerente, versão trocada ou cursor sem avanço."""


class CursorInvalido(ErroDiscovery, ValueError):
    """O cursor de página não pertence a este resultado ou está malformado."""
