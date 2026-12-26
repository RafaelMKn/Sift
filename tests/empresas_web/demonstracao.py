"""Quatro empresas sintéticas que, juntas, mostram todos os estados da base (#322).

Servem à jornada E2E e às capturas de tela. As datas são fixas (`base_sintetica.AGORA`) e o app usa o
relógio de verdade: o que é recente aqui envelhece, então só `Oficina` pode ser conferida como vencida.
"""

from pathlib import Path

from base_sintetica import (
    CNPJ_FILIAL,
    CNPJ_MATRIZ,
    CNPJ_RAIZ,
    CPF_SINTETICO,
    POLITICA_RESTRITA,
    Base,
    company,
    unidade,
)

PAGINA = "https://www.example.com/contato"


def _padaria(base: Base) -> None:
    id_ = base.empresa("Padaria Sintética Aurora", cnpj_raiz=CNPJ_RAIZ)
    matriz = base.unidade(id_, cnpj_completo=CNPJ_MATRIZ, endereco="Rua Exemplo, 10")
    filial = base.unidade(id_, cnpj_completo=CNPJ_FILIAL)
    base.empresas.registrar_alias(
        base.ws, company(id_), "Padaria Aurora", "nome_fantasia"
    )
    base.ler(
        unidade(matriz),
        cnpj=CNPJ_MATRIZ,
        razao_social="PADARIA SINTETICA AURORA",
        uf="SP",
        municipio_nome="Campinas",
        situacao_cadastral="ativa",
        cnae_principal="4721102",
    )
    base.ler(
        unidade(filial),
        uf="RJ",
        municipio_nome="Niterói",
        situacao_cadastral="baixada",
    )
    base.ler(unidade(matriz), PAGINA, telefone="(11) 5555-0101")
    base.ler(company(id_), PAGINA, email="contato@example.com")


def _mercado(base: Base) -> None:
    id_ = base.empresa("Mercado Sintético Brisa")
    base.ler(
        company(id_),
        ha_dias=2,
        uf="SP",
        municipio_nome="Campinas",
        situacao_cadastral="ativa",
    )
    base.ler(company(id_), "osm", municipio_nome="Santos", dominio="example.org")


def _oficina(base: Base) -> None:
    id_ = base.empresa("Oficina Sintética")
    base.ler(
        company(id_),
        ha_dias=400,
        uf="MG",
        municipio_nome="Uberaba",
        situacao_cadastral="ativa",
        dominio="example.net",
    )


def _pessoa(base: Base) -> None:
    id_ = base.empresa(f"Fulana Exemplo {CPF_SINTETICO}")
    base.marcar_restrita(
        base.ler(
            company(id_),
            "osm",
            politica=POLITICA_RESTRITA,
            uf="BA",
            telefone="(71) 5555-0102",
            dominio="example.net",
        )
    )


def semear(saida: Path) -> None:
    with Base(saida) as base:
        for gravar in (_padaria, _mercado, _oficina, _pessoa):
            gravar(base)
