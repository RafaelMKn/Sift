"""Espelho em código do manifesto de fontes (`docs/coleta/politicas-fontes.md`, "Resumo").

Cada linha do quadro "Resumo" do manifesto tem uma entrada aqui, com o nome e o texto do
status exatamente como no documento; um teste compara os dois. `descoberta` diz se o
manifesto deixa a fonte alimentar a descoberta de candidatos nesta parte da #35: só as
fontes com status `permitido` simples e presentes no Beta (RFB e OpenStreetMap, lidas
pelo catálogo). Busca web, sites das empresas e as demais ficam fora.

O adaptador nunca declara a própria autorização: ele só informa os ids das fontes que
usa (`source_policy`), e quem decide é esta tabela.
"""

from __future__ import annotations

from dataclasses import dataclass

from raio_x.discovery.erros import FonteNaoAutorizada


@dataclass(frozen=True, slots=True)
class PoliticaDeFonte:
    id: str
    nome_no_manifesto: str
    status_no_manifesto: str
    descoberta: bool


_PERMITIDO = "`permitido`"
_API = "`só com API/contrato`"
_PROIBIDO = "`proibido`"

POLITICAS: dict[str, PoliticaDeFonte] = {
    p.id: p
    for p in (
        PoliticaDeFonte("rfb", "Dados abertos RFB/CNPJ", _PERMITIDO, True),
        PoliticaDeFonte(
            "osm", "OpenStreetMap (Geofabrik + Pyosmium)", _PERMITIDO, True
        ),
        PoliticaDeFonte(
            "cnes",
            "CNES (estabelecimentos)",
            "`permitido` só com CNPJ próprio válido e atribuição",
            False,
        ),
        PoliticaDeFonte(
            "sites_das_empresas",
            "Sites das empresas",
            "`permitido` só dentro da regra aprovada (decisão 1)",
            False,
        ),
        PoliticaDeFonte("busca_brave", "Busca web: Brave Search API", _API, False),
        PoliticaDeFonte("busca_exa", "Busca web: Exa", _API, False),
        PoliticaDeFonte(
            "busca_google_bing", "Busca web: Google, Bing", "`não testável`", False
        ),
        PoliticaDeFonte(
            "linktree", "Agregadores de links (Linktree)", _PROIBIDO, False
        ),
        PoliticaDeFonte("google_maps", "Google Maps", _API, False),
        PoliticaDeFonte("instagram", "Instagram", "`proibido` (coleta direta)", False),
        PoliticaDeFonte("linkedin", "LinkedIn", _PROIBIDO, False),
        PoliticaDeFonte("reclame_aqui", "Reclame Aqui", "`proibido` (raspagem)", False),
        PoliticaDeFonte(
            "brasilapi_cnpj",
            "BrasilAPI: CNPJ",
            "`permitido` só para consulta avulsa",
            False,
        ),
        PoliticaDeFonte(
            "brasilapi_cep",
            "BrasilAPI: CEP e geocodificação",
            "Desligada (etapa 2)",
            False,
        ),
        PoliticaDeFonte("cnpj_biz", "CNPJ.biz", "Descartada", False),
    )
}


def exigir_autorizadas(fontes: tuple[str, ...]) -> None:
    """Recusa a lista que traga uma fonte desconhecida ou não autorizada para descoberta."""
    if not fontes or any(not isinstance(f, str) for f in fontes):
        raise FonteNaoAutorizada(
            "O adaptador não informou as fontes que consulta; nada foi consultado."
        )
    for fonte in fontes:
        politica = POLITICAS.get(fonte)
        if politica is None:
            raise FonteNaoAutorizada(
                "Fonte desconhecida do manifesto de fontes; nada foi consultado."
            )
        if not politica.descoberta:
            raise FonteNaoAutorizada(
                f"O manifesto de fontes não autoriza `{fonte}` para descoberta; "
                "nada foi consultado."
            )
