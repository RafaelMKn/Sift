"""Catálogo regional em Parquet versionado, com publicação atômica (#33, parte 1).

Contrato estável das partes seguintes (importadores, CLI): ver
`docs/engenharia/catalogo.md`. O importador da RFB é `rfb.py` (#113); este pacote ainda
não lê arquivos do OSM.
"""

from raio_x.catalogo.consulta import VersaoCatalogo, abrir
from raio_x.catalogo.erros import (
    CatalogoIndisponivel,
    ErroCatalogo,
    LoteRecusado,
    ParametroInvalido,
    Problema,
    PublicacaoFalhou,
    ReversaoImpossivel,
    SemVersaoAtual,
    VersaoIncompleta,
)
from raio_x.catalogo.mapa_cnae import (
    MAPA_CNAE,
    Classificacao,
    Subclasse,
    classificar_cnae,
)
from raio_x.catalogo.modelo import (
    PRECISOES_GEO,
    SITUACOES_DECISAO,
    TABELA_ESTABELECIMENTO,
    TABELA_PONTO_OSM,
    TIPOS_NEGOCIO,
    TIPOS_OBJETO_OSM,
    UFS_RECORTE,
    VERSAO_ESQUEMA,
    Estabelecimento,
    FonteTabela,
    Pagina,
    PontoOsm,
    fonte_osm,
    fonte_rfb,
)
from raio_x.catalogo.publicacao import (
    ResultadoPoda,
    ResultadoPublicacao,
    listar_versoes,
    podar,
    publicar,
    reverter,
    versao_atual,
)
from raio_x.catalogo.rfb import RecorteRfb, importar_rfb, ler_recorte_rfb
from raio_x.catalogo.validacao import validar_estabelecimentos, validar_pontos_osm

__all__ = [
    "MAPA_CNAE",
    "PRECISOES_GEO",
    "SITUACOES_DECISAO",
    "TABELA_ESTABELECIMENTO",
    "TABELA_PONTO_OSM",
    "TIPOS_NEGOCIO",
    "TIPOS_OBJETO_OSM",
    "UFS_RECORTE",
    "VERSAO_ESQUEMA",
    "CatalogoIndisponivel",
    "Classificacao",
    "ErroCatalogo",
    "Estabelecimento",
    "FonteTabela",
    "LoteRecusado",
    "Pagina",
    "ParametroInvalido",
    "PontoOsm",
    "Problema",
    "PublicacaoFalhou",
    "RecorteRfb",
    "ResultadoPoda",
    "ResultadoPublicacao",
    "ReversaoImpossivel",
    "SemVersaoAtual",
    "Subclasse",
    "VersaoCatalogo",
    "VersaoIncompleta",
    "abrir",
    "classificar_cnae",
    "fonte_osm",
    "fonte_rfb",
    "importar_rfb",
    "ler_recorte_rfb",
    "listar_versoes",
    "podar",
    "publicar",
    "reverter",
    "validar_estabelecimentos",
    "validar_pontos_osm",
    "versao_atual",
]
