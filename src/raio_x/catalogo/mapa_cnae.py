"""Mapa de CNAE do recorte do Beta: 98 subclasses e a regra de entrada da A14.

Fonte: `docs/coleta/cnae-tipos-de-negocio.md` (decisão #83). Um teste compara este mapa
com as tabelas do documento. Os códigos são os sete dígitos da CONCLA, sem pontuação.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

VALE_COMO = ("principal", "secundario", "ambos")


@dataclass(frozen=True)
class Subclasse:
    """Linha do mapa: perfil esperado, onde o CNAE vale e a situação da decisão."""

    tipo_negocio: str
    vale_como: str
    situacao_decisao: str


@dataclass(frozen=True)
class Classificacao:
    """Resultado da entrada de uma empresa no mapa (regra A14).

    `tipo_negocio` é `None` quando só há secundários `ambos` de tipos diferentes.
    `situacao_decisao` é a da decisão que sustenta o perfil esperado.
    """

    tipo_negocio: str | None
    situacao_decisao: str


# Código → (tipo de negócio, vale como). 8599604 é Proposta (A4); o resto, Aceita.
_LINHAS = {
    "4713002": ("ecommerce", "ambos"),
    "4713004": ("ecommerce", "ambos"),
    "4751201": ("ecommerce", "principal"),
    "4752100": ("ecommerce", "principal"),
    "4753900": ("ecommerce", "principal"),
    "4754701": ("ecommerce", "principal"),
    "4754702": ("ecommerce", "principal"),
    "4754703": ("ecommerce", "principal"),
    "4755501": ("ecommerce", "principal"),
    "4755502": ("ecommerce", "principal"),
    "4755503": ("ecommerce", "principal"),
    "4756300": ("ecommerce", "principal"),
    "4757100": ("ecommerce", "principal"),
    "4759801": ("ecommerce", "principal"),
    "4759899": ("ecommerce", "principal"),
    "4761001": ("ecommerce", "principal"),
    "4761002": ("ecommerce", "principal"),
    "4761003": ("ecommerce", "principal"),
    "4762800": ("ecommerce", "principal"),
    "4763601": ("ecommerce", "principal"),
    "4763602": ("ecommerce", "principal"),
    "4763603": ("ecommerce", "principal"),
    "4763604": ("ecommerce", "principal"),
    "4772500": ("ecommerce", "principal"),
    "4773300": ("ecommerce", "principal"),
    "4774100": ("ecommerce", "principal"),
    "4781400": ("ecommerce", "principal"),
    "4782201": ("ecommerce", "principal"),
    "4782202": ("ecommerce", "principal"),
    "4783101": ("ecommerce", "principal"),
    "4783102": ("ecommerce", "principal"),
    "4785701": ("ecommerce", "principal"),
    "4785799": ("ecommerce", "principal"),
    "4789001": ("ecommerce", "principal"),
    "4789003": ("ecommerce", "principal"),
    "4789004": ("ecommerce", "principal"),
    "4789005": ("ecommerce", "principal"),
    "4789007": ("ecommerce", "principal"),
    "4789008": ("ecommerce", "principal"),
    "4789099": ("ecommerce", "principal"),
    "7020400": ("b2b_servicos", "principal"),
    "6204000": ("b2b_servicos", "principal"),
    "6201501": ("b2b_servicos", "principal"),
    "6201502": ("b2b_servicos", "principal"),
    "6209100": ("b2b_servicos", "principal"),
    "7311400": ("b2b_servicos", "principal"),
    "7319003": ("b2b_servicos", "principal"),
    "7319004": ("b2b_servicos", "principal"),
    "7320300": ("b2b_servicos", "principal"),
    "7112000": ("b2b_servicos", "principal"),
    "6920601": ("b2b_servicos", "principal"),
    "6920602": ("b2b_servicos", "principal"),
    "7810800": ("b2b_servicos", "principal"),
    "7820500": ("b2b_servicos", "principal"),
    "7830200": ("b2b_servicos", "principal"),
    "8211300": ("b2b_servicos", "principal"),
    "8220200": ("b2b_servicos", "principal"),
    "8291100": ("b2b_servicos", "principal"),
    "8011101": ("b2b_servicos", "principal"),
    "8599604": ("b2b_servicos", "principal"),
    "8630501": ("clinica", "principal"),
    "8630502": ("clinica", "principal"),
    "8630503": ("clinica", "principal"),
    "8630504": ("clinica", "principal"),
    "8640201": ("clinica", "principal"),
    "8640202": ("clinica", "principal"),
    "8640203": ("clinica", "principal"),
    "8640204": ("clinica", "principal"),
    "8640205": ("clinica", "principal"),
    "8640206": ("clinica", "principal"),
    "8640207": ("clinica", "principal"),
    "8640208": ("clinica", "principal"),
    "8640209": ("clinica", "principal"),
    "8640210": ("clinica", "principal"),
    "8640211": ("clinica", "principal"),
    "8640212": ("clinica", "principal"),
    "8640213": ("clinica", "principal"),
    "8640299": ("clinica", "principal"),
    "8650002": ("clinica", "principal"),
    "8650003": ("clinica", "principal"),
    "8650004": ("clinica", "principal"),
    "8650005": ("clinica", "principal"),
    "8650006": ("clinica", "principal"),
    "7500100": ("clinica", "principal"),
    "9602502": ("clinica", "principal"),
    "8610101": ("clinica", "principal"),
    "6203100": ("saas", "ambos"),
    "6202300": ("saas", "principal"),
    "6311900": ("saas", "principal"),
    "8593700": ("outro", "principal"),
    "8599603": ("outro", "principal"),
    "8599605": ("outro", "principal"),
    "5510801": ("outro", "principal"),
    "5510802": ("outro", "principal"),
    "7911200": ("outro", "principal"),
    "6821801": ("outro", "principal"),
    "6821802": ("outro", "principal"),
    "9313100": ("outro", "principal"),
}
_PROPOSTAS = frozenset({"8599604"})

MAPA_CNAE: dict[str, Subclasse] = {
    codigo: Subclasse(tipo, vale, "proposta" if codigo in _PROPOSTAS else "aceita")
    for codigo, (tipo, vale) in _LINHAS.items()
}


def _vale(codigo: str, onde: tuple[str, ...]) -> Subclasse | None:
    subclasse = MAPA_CNAE.get(codigo)
    if subclasse is not None and subclasse.vale_como in onde:
        return subclasse
    return None


def classificar_cnae(
    principal: str, secundarios: Iterable[str]
) -> Classificacao | None:
    """Aplica a regra de entrada; `None` se a empresa não entra no mapa.

    - Principal no mapa (`principal` ou `ambos`): perfil e situação da própria subclasse.
    - Senão, secundários que valem (`secundario` ou `ambos`): um só tipo dá esse perfil;
      tipos diferentes não dão perfil. Nos dois casos a situação é `proposta`, porque o
      perfil esperado por secundário ainda é Proposta (A14).
    """
    direta = _vale(principal, ("principal", "ambos"))
    if direta is not None:
        return Classificacao(direta.tipo_negocio, direta.situacao_decisao)
    tipos = {
        s.tipo_negocio
        for s in (_vale(c, ("secundario", "ambos")) for c in secundarios)
        if s is not None
    }
    if not tipos:
        return None
    return Classificacao(next(iter(tipos)) if len(tipos) == 1 else None, "proposta")
