"""Modelo do catálogo regional: o contrato das partes 2 a 4 da #33.

Duas tabelas, uma por origem: `estabelecimento` (RFB) e `ponto_osm` (OpenStreetMap,
ODbL). Cada tabela declara fonte, versão da fonte, licença e atribuição, e é gravada
em arquivos Parquet próprios dentro de cada versão. Os textos padrão de licença e de
atribuição são os do manifesto de fontes (`docs/coleta/politicas-fontes.md`, P1 e P2),
que seguem a confirmar.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar
from urllib.parse import urlsplit

from raio_x.empresas import IdentidadeInvalida, normalizar_recurso
from raio_x.guardrails_url import avaliar_url

VERSAO_ESQUEMA = 1

TABELA_ESTABELECIMENTO = "estabelecimento"
TABELA_PONTO_OSM = "ponto_osm"
TABELAS = (TABELA_ESTABELECIMENTO, TABELA_PONTO_OSM)

# Recorte do Beta (#33): UF RJ e só os CNAEs do mapa.
UFS_RECORTE = frozenset({"RJ"})
TIPOS_NEGOCIO = ("ecommerce", "b2b_servicos", "clinica", "saas", "outro")
PRECISOES_GEO = ("municipio", "indisponivel")
SITUACOES_DECISAO = ("aceita", "proposta")
TIPOS_OBJETO_OSM = ("node", "way", "relation")

# Lista local, sem resolver redirecionamentos ou abrir o site.
ENCURTADORES = frozenset(
    {
        "bit.ly",
        "tinyurl.com",
        "t.co",
        "goo.gl",
        "is.gd",
        "ow.ly",
        "buff.ly",
        "cutt.ly",
        "rb.gy",
        "shorturl.at",
        "rebrand.ly",
        "tiny.cc",
        "encurtador.com.br",
        "s.id",
        "lnkd.in",
        "linktr.ee",
        "abre.ai",
        "bityli.com",
        "bitly.com",
    }
)
PERFIS_SOCIAIS = frozenset(
    {"youtube.com", "youtu.be", "linkedin.com", "pinterest.com", "threads.net", "t.me"}
)


def dominio_osm(valor: str) -> str | None:
    """Sugestão local: aplica as proteções da URL e a identidade de domínio do candidato."""
    texto = valor.strip()
    if ";https://" in texto.lower() or ";http://" in texto.lower():
        return None
    if any(c.isspace() or not c.isprintable() for c in texto) or "\\" in texto:
        return None
    try:
        if avaliar_url(texto)["decisao"] == "BLOQUEADA":
            return None
        url = texto if "://" in texto else "https://" + texto
        partes = urlsplit(url)
        if "@" in partes.netloc or partes.netloc.endswith(":") or partes.port == 0:
            return None
        dominio = normalizar_recurso("dominio", partes.hostname or "")
    except (IdentidadeInvalida, ValueError):
        return None
    if dominio in ENCURTADORES or dominio in PERFIS_SOCIAIS:
        return None
    return dominio


# Nome da coluna e tipo DuckDB, na ordem gravada nos arquivos Parquet.
COLUNAS_ESTABELECIMENTO = (
    ("cnpj", "VARCHAR"),
    ("nome_empresarial", "VARCHAR"),
    ("nome_fantasia", "VARCHAR"),
    ("cnae_principal", "VARCHAR"),
    ("cnaes_secundarios", "VARCHAR[]"),
    ("natureza_juridica", "VARCHAR"),
    ("empresario_individual", "BOOLEAN"),
    ("situacao_cadastral", "VARCHAR"),
    ("uf", "VARCHAR"),
    ("municipio_codigo", "VARCHAR"),
    ("municipio_nome", "VARCHAR"),
    ("latitude", "DOUBLE"),
    ("longitude", "DOUBLE"),
    ("precisao_geo", "VARCHAR"),
    ("tipo_negocio_esperado", "VARCHAR"),
    ("situacao_decisao_cnae", "VARCHAR"),
)
COLUNAS_PONTO_OSM = (
    ("osm_id", "BIGINT"),
    ("tipo_objeto", "VARCHAR"),
    ("nome", "VARCHAR"),
    ("etiquetas_json", "VARCHAR"),
    ("latitude", "DOUBLE"),
    ("longitude", "DOUBLE"),
    ("uf", "VARCHAR"),
    ("municipio_codigo", "VARCHAR"),
    ("municipio_nome", "VARCHAR"),
    ("dominio", "VARCHAR"),
)


@dataclass(frozen=True)
class FonteTabela:
    """Origem de uma tabela: o que o manifesto registra por tabela e por versão."""

    fonte: str
    versao_fonte: str
    licenca: str
    atribuicao: str


def fonte_rfb(versao_fonte: str) -> FonteTabela:
    """Fonte da tabela de estabelecimentos, com os padrões do manifesto (P1)."""
    return FonteTabela(
        fonte="Receita Federal do Brasil, dados abertos do CNPJ",
        versao_fonte=versao_fonte,
        licenca="Creative Commons Attribution (versão a confirmar, P1)",
        atribuicao="Fonte: Receita Federal do Brasil, dados abertos do CNPJ",
    )


def fonte_osm(versao_fonte: str) -> FonteTabela:
    """Fonte da tabela de pontos do OSM, com os padrões do manifesto (P2)."""
    return FonteTabela(
        fonte="OpenStreetMap",
        versao_fonte=versao_fonte,
        licenca="Open Database License (ODbL)",
        atribuicao=(
            "Dados do OpenStreetMap e seus contribuidores, licença ODbL: "
            "https://opendatacommons.org/licenses/odbl/1-0/"
        ),
    )


@dataclass(frozen=True)
class Estabelecimento:
    """Linha da tabela `estabelecimento` (origem RFB)."""

    cnpj: str
    nome_empresarial: str
    nome_fantasia: str | None
    cnae_principal: str
    cnaes_secundarios: tuple[str, ...]
    natureza_juridica: str
    empresario_individual: bool
    situacao_cadastral: str
    uf: str
    municipio_codigo: str
    municipio_nome: str
    latitude: float | None
    longitude: float | None
    precisao_geo: str
    tipo_negocio_esperado: str | None
    situacao_decisao_cnae: str


@dataclass(frozen=True)
class PontoOsm:
    """Linha da tabela `ponto_osm` (origem OSM, ODbL)."""

    osm_id: int
    tipo_objeto: str
    nome: str | None
    etiquetas: dict[str, str]
    latitude: float
    longitude: float
    uf: str | None
    municipio_codigo: str | None
    municipio_nome: str | None
    dominio: str | None = None


T = TypeVar("T")


@dataclass(frozen=True)
class Pagina(Generic[T]):  # noqa: UP046 — `Generic` explícito mantém o mypy da camada simples.
    """Uma página de resultado. `proximo` é o cursor para `apos`; `None` na última."""

    itens: tuple[T, ...]
    proximo: str | None
    versao: str
