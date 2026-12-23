"""Afirmações propostas a partir de `DadosDoSite` (#283). Função pura: nada é gravado.

Só os campos de `CAMPOS_PROPOSTOS` saem daqui. Nada é inferido da aparência do site, e campo
não encontrado não vira proposta.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from raio_x.empresas import Alvo, IdentidadeInvalida, alvo_valido
from raio_x.evidencias import Dimensao, EvidenciaInvalida, Natureza
from raio_x.site.extracao import (
    TIPOS_DE_ORGANIZACAO,
    Campo,
    DadosDoSite,
    e_tipo_de_pessoa,
)

# Dimensão inicial de cada campo, a calibrar.
_DIMENSOES: Final = {
    "cnpj": Dimensao.RISCO,
    "razao_social": Dimensao.RISCO,
    "telefone": Dimensao.COMERCIAL,
    "email": Dimensao.COMERCIAL,
    "perfil_social": Dimensao.COMERCIAL,
    "endereco": Dimensao.RISCO,
    "descricao_institucional": Dimensao.COMERCIAL,
}
CAMPOS_PROPOSTOS: Final = tuple(_DIMENSOES)

# Propriedade declarada no JSON-LD -> campo do Claim.
_DECLARADOS: Final = {
    "legalName": "razao_social",
    "address": "endereco",
    "description": "descricao_institucional",
}


class MotivoDoDescarte(StrEnum):
    TRECHO_NAO_LITERAL = "trecho_nao_literal"
    FONTE_RESTRITA = "fonte_restrita"
    TIPO_DESCONHECIDO = "tipo_desconhecido"
    ORGANIZACAO_CITADA = "organizacao_citada"


@dataclass(frozen=True, slots=True)
class Descarte:
    """Achado que não foi registrado. Só o campo e o código: nunca o valor."""

    campo: str
    motivo: MotivoDoDescarte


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


def _institucionais(
    dados: DadosDoSite,
) -> Iterator[tuple[str, Campo, MotivoDoDescarte | None]]:
    """(campo, achado, motivo da recusa) do que o JSON-LD declara.

    Nó ou nome de pessoa fica fora."""
    pessoas = frozenset(dados.nomes_de_pessoa)
    citada = MotivoDoDescarte.ORGANIZACAO_CITADA
    for d, motivo in (
        *((d, None) for d in dados.declarados),
        *((d, citada) for d in dados.citados),
    ):
        if e_tipo_de_pessoa(d.tipos) or (
            d.propriedade == "legalName" and d.campo.valor.casefold() in pessoas
        ):
            continue
        if TIPOS_DE_ORGANIZACAO.isdisjoint(d.tipos):
            motivo = MotivoDoDescarte.TIPO_DESCONHECIDO
        yield _DECLARADOS[d.propriedade], d.campo, motivo


def descartes(dados: DadosDoSite) -> tuple[Descarte, ...]:
    """Um por valor que só nó recusado declara. Sem o valor."""
    aceitos: set[tuple[str, str]] = set()
    fora: dict[tuple[str, str], MotivoDoDescarte] = {}
    for campo, achado, motivo in _institucionais(dados):
        if motivo:
            fora.setdefault((campo, achado.valor), motivo)
        else:
            aceitos.add((campo, achado.valor))
    return tuple(Descarte(k[0], m) for k, m in fora.items() if k not in aceitos)


def _fontes(dados: DadosDoSite) -> Iterator[tuple[str, Campo]]:
    yield from (("cnpj", c) for c in dados.cnpjs)
    # Só o nome legal declarado; `name` é nome de exibição, não razão social.
    yield from ((campo, c) for campo, c, motivo in _institucionais(dados) if not motivo)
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
