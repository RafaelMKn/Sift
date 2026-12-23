"""Afirmações propostas a partir de `DadosDoSite` (#283). Função pura: nada é gravado.

Só os campos de `CAMPOS_PROPOSTOS` saem daqui. Nada é inferido da aparência do site, e campo
não encontrado não vira proposta. `endereco` e `descricao_institucional` ficam de fora porque
`DadosDoSite` não os carrega.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Final

from raio_x.empresas import Alvo, IdentidadeInvalida, alvo_valido
from raio_x.evidencias import Dimensao, EvidenciaInvalida, Natureza
from raio_x.site.extracao import Campo, DadosDoSite

# Dimensão inicial de cada campo, a calibrar.
_DIMENSOES: Final = {
    "cnpj": Dimensao.RISCO,
    "razao_social": Dimensao.RISCO,
    "telefone": Dimensao.COMERCIAL,
    "email": Dimensao.COMERCIAL,
    "perfil_social": Dimensao.COMERCIAL,
}
CAMPOS_PROPOSTOS: Final = tuple(_DIMENSOES)

# `@type` de organização aceitos para o nome legal. Tipo fora da lista não vira razão social.
_TIPOS_DE_ORGANIZACAO: Final = frozenset(
    {
        "Organization",
        "Corporation",
        "LocalBusiness",
        "MedicalBusiness",
        "MedicalClinic",
        "MedicalOrganization",
        "Dentist",
        "OnlineBusiness",
        "OnlineStore",
        "ProfessionalService",
        "Store",
    }
)


@dataclass(frozen=True, slots=True)
class Proposta:
    """Uma afirmação proposta. `valor`, `trecho` e `url` ficam fora do `repr`, para não ir a log."""

    alvo: Alvo
    campo: str
    valor: str = field(repr=False)
    trecho: str = field(repr=False)
    url: str = field(repr=False)
    dimensao: Dimensao
    natureza: Natureza = Natureza.FATO


def conferir_entrada(dados: object, alvo: object) -> None:
    """Recusa sem repetir o que foi recebido."""
    if not isinstance(dados, DadosDoSite):
        raise EvidenciaInvalida("Os dados precisam ser um DadosDoSite.")
    if not isinstance(alvo, Alvo):
        raise EvidenciaInvalida("O alvo é obrigatório.")
    try:
        alvo_valido(alvo)
    except IdentidadeInvalida:
        raise EvidenciaInvalida("Alvo fora do contrato.") from None


def _nomes_legais(dados: DadosDoSite) -> Iterator[Campo]:
    """`legalName` de organização. O que um nó `Person` também declara fica de fora.

    Um nó com os dois tipos sai da extração uma vez por tipo, então a recusa é pelo valor.
    """
    legais = []
    for achado in dados.json_ld:
        tipo, _, propriedade = achado.rotulo.rpartition(".")
        if propriedade == "legalName":
            legais.append((tipo.rpartition(":")[2], achado))
    de_pessoa = {c.valor.casefold() for tipo, c in legais if tipo == "Person"}
    yield from (
        c
        for tipo, c in legais
        if tipo in _TIPOS_DE_ORGANIZACAO and c.valor.casefold() not in de_pessoa
    )


def _fontes(dados: DadosDoSite) -> Iterator[tuple[str, Campo]]:
    yield from (("cnpj", c) for c in dados.cnpjs)
    # Só o nome legal declarado; `name` é nome de exibição, não razão social.
    yield from (("razao_social", c) for c in _nomes_legais(dados))
    yield from (("telefone", c) for c in (*dados.telefones, *dados.whatsapps))
    yield from (("email", c) for c in dados.emails)
    yield from (("perfil_social", c) for c in dados.perfis_declarados)


def propor(dados: DadosDoSite, alvo: Alvo) -> tuple[Proposta, ...]:
    """Uma proposta por par (campo, valor), na ordem de `CAMPOS_PROPOSTOS`."""
    conferir_entrada(dados, alvo)
    propostas: dict[tuple[str, str], Proposta] = {}
    for campo, achado in _fontes(dados):
        propostas.setdefault(
            (campo, achado.valor),
            Proposta(
                alvo,
                campo,
                achado.valor,
                achado.origem.trecho,
                achado.origem.url,
                _DIMENSOES[campo],
            ),
        )
    return tuple(propostas.values())
